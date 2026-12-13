"""YouTube Live Streaming API helper.

One reusable ingest stream per lane (fixed RTMP key) and a fresh unlisted
broadcast per session, created with the session's latency mode
(contentDetails.latencyPreference = normal | low | ultraLow).

One-time setup (as your normal user, not root; opens a browser for OAuth):
  python yt_api.py auth    --client-secrets client_secret.json --token token.json
  python yt_api.py streams --token token.json --lanes 3 --state yt_streams.json

Manual fallback (no API): see ManualYT, used when config youtube.mode = manual.
"""
import argparse, datetime as dt, json, os, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.video_format import FRAME_SIZES  # noqa: E402

SCOPES = ["https://www.googleapis.com/auth/youtube"]


def service(token_path):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    creds = Credentials.from_authorized_user_file(token_path, SCOPES)
    if not creds.valid and creds.refresh_token:
        creds.refresh(Request())
        open(token_path, "w").write(creds.to_json())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def check_format(api, lane, stream_id, height, fps):
    items = api.liveStreams().list(part="cdn", id=stream_id).execute().get("items", [])
    if not items:
        raise ValueError(f"Lane {lane}: stream is missing from this YouTube account")
    cdn = items[0]["cdn"]
    expected = (f"{height}p", f"{fps}fps")
    actual = (cdn.get("resolution"), cdn.get("frameRate"))
    if actual != expected:
        raise ValueError(f"Lane {lane}: YouTube stream is {actual}, expected {expected}. "
                         "Create a separate stream-state file for this format.")


def save_state(path, state):
    path = Path(path)
    fd, name = tempfile.mkstemp(dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)  # mkstemp creates a private file on Ubuntu.
    finally:
        temp.unlink(missing_ok=True)


def ensure_streams(api, state_path, lanes, height, fps):
    path = Path(state_path)
    with path.with_name(path.name + ".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(path.read_text()) if path.exists() else {}
        for lane in range(1, lanes + 1):
            row = state.get(str(lane))
            if row:
                check_format(api, lane, row["stream_id"], height, fps)
                print(f"lane {lane}: reusing verified {height}p{fps} stream")
                continue
            stream = api.liveStreams().insert(part="snippet,cdn,contentDetails", body={
                "snippet": {"title": f"ytlive-bench {height}p{fps} lane {lane}"},
                "cdn": {"ingestionType": "rtmp", "resolution": f"{height}p", "frameRate": f"{fps}fps"},
                "contentDetails": {"isReusable": True}}).execute()
            info = stream["cdn"]["ingestionInfo"]
            state[str(lane)] = {"stream_id": stream["id"], "ingest": info["ingestionAddress"],
                                "key": info["streamName"], "height": height, "fps": fps}
            save_state(path, state)
            print(f"lane {lane}: created {height}p{fps} stream")


class YT:
    def __init__(self, token_path, state_path, privacy="unlisted"):
        self.y = service(token_path)
        self.state = json.load(open(state_path))
        self.privacy = privacy

    def ingest(self, lane):
        s = self.state[str(lane)]
        return s["stream_id"], s["ingest"].rstrip("/") + "/" + s["key"]

    def check_format(self, lane, height, fps):
        check_format(self.y, lane, self.state[str(lane)]["stream_id"], height, fps)

    def create_broadcast(self, lane, mode, title):
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        b = self.y.liveBroadcasts().insert(part="snippet,status,contentDetails", body={
            "snippet": {"title": title, "scheduledStartTime": now},
            "status": {"privacyStatus": self.privacy, "selfDeclaredMadeForKids": False},
            "contentDetails": {"latencyPreference": mode, "enableAutoStart": True, "enableAutoStop": True,
                               "monitorStream": {"enableMonitorStream": False}},
        }).execute()
        sid, _ = self.ingest(lane)
        self.y.liveBroadcasts().bind(part="id,contentDetails", id=b["id"], streamId=sid).execute()
        return b["id"]

    def status(self, bid):
        it = self.y.liveBroadcasts().list(part="status,contentDetails", id=bid).execute()["items"]
        return it[0] if it else None

    def stream_health(self, lane):
        sid, _ = self.ingest(lane)
        it = self.y.liveStreams().list(part="status", id=sid).execute()["items"]
        return it[0]["status"] if it else None

    def wait_live(self, bid, timeout=180):
        t_end = time.time() + timeout
        while time.time() < t_end:
            st = self.status(bid)
            life = st["status"]["lifeCycleStatus"] if st else None
            if life == "live":
                return st
            time.sleep(5)
        raise TimeoutError(f"broadcast {bid} not live after {timeout}s (last: {life})")

    def end(self, bid):
        try:
            self.y.liveBroadcasts().transition(broadcastStatus="complete", id=bid, part="status").execute()
        except Exception as e:  # already ended by auto-stop, etc.
            return str(e)
        return "complete"


class ManualYT:
    """No API: you set the latency mode in YouTube Studio when prompted and paste the video ID."""

    def __init__(self, lanes_cfg):
        self.lanes = {str(i + 1): l for i, l in enumerate(lanes_cfg)}

    def ingest(self, lane):
        l = self.lanes[str(lane)]
        return None, l.get("ingest", "rtmp://a.rtmp.youtube.com/live2").rstrip("/") + "/" + l["stream_key"]

    def create_broadcast(self, lane, mode, title):
        return input(f"[lane {lane}] In Studio set latency = {mode} for this lane's stream key, "
                     f"then paste the video ID ({title}): ").strip()

    def wait_live(self, bid, timeout=180):
        input(f"Press Enter once https://www.youtube.com/watch?v={bid} is live... ")
        return {}

    def stream_health(self, lane):
        return None

    def end(self, bid):
        input(f"End broadcast {bid} in Studio (or let auto-stop do it), then press Enter... ")
        return "manual"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["auth", "streams"])
    p.add_argument("--client-secrets", default="client_secret.json")
    p.add_argument("--token", default="token.json")
    p.add_argument("--lanes", type=int, default=3)
    p.add_argument("--state", default="yt_streams.json")
    p.add_argument("--height", type=int, choices=FRAME_SIZES, default=720)
    p.add_argument("--fps", type=int, choices=(30, 60), default=30)
    a = p.parse_args()
    if a.cmd == "auth":
        from google_auth_oauthlib.flow import InstalledAppFlow
        creds = InstalledAppFlow.from_client_secrets_file(a.client_secrets, SCOPES).run_local_server(port=0)
        open(a.token, "w").write(creds.to_json())
        print("saved", a.token)
    else:
        ensure_streams(service(a.token), a.state, a.lanes, a.height, a.fps)


if __name__ == "__main__":
    main()
