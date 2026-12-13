"""Sender agent. Runs on the streaming machine (Windows host, the Ubuntu VM
itself, or a remote/overseas computer) and lets the orchestrator start and
stop source lanes and measure clock offset.

  python sender_agent.py --token SECRET                 # listens on 0.0.0.0:8765 (HTTP) and :8766 (UDP)

HTTP (JSON, header X-Token required):
  GET  /ping                      -> {"ok": true, "time_ms": ...}
  POST /start {lane, dest, label, height, bitrate, fps, gop_s}
  POST /stop  {lane}              -> {"progress": [<ffmpeg progress rows>]}
UDP echo: request 8-byte t1 -> reply t1|t2|t3 (ns, big-endian), for NTP-style offset.
Stream keys are sent over this channel: bind to a host-only/LAN interface only.
"""
import argparse, getpass, json, os, socket, struct, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from common.video_format import FRAME_SIZES  # noqa: E402

LANES = {}
ARGS = None


def udp_echo(host, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((host, port))
    while True:
        data, addr = s.recvfrom(64)
        t2 = time.time_ns()
        if len(data) >= 8:
            s.sendto(data[:8] + struct.pack(">qq", t2, time.time_ns()), addr)


class H(BaseHTTPRequestHandler):
    def _reply(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _auth(self):
        if self.headers.get("X-Token") != ARGS.token:
            self._reply(403, {"error": "bad token"}); return False
        return True

    def log_message(self, *a):
        pass

    def do_GET(self):
        if not self._auth():
            return
        if self.path == "/ping":
            self._reply(200, {"ok": True, "time_ms": int(time.time() * 1000),
                              "source_heights": list(FRAME_SIZES),
                              "lanes": {k: v["proc"].poll() is None for k, v in LANES.items()}})
        else:
            self._reply(404, {})

    def do_POST(self):
        if not self._auth():
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        lane = str(body.get("lane", 1))
        if self.path == "/start":
            height = body.get("height", 720)
            if type(height) is not int or height not in FRAME_SIZES:
                return self._reply(400, {"error": "height must be 480, 720, or 1080"})
            if lane in LANES and LANES[lane]["proc"].poll() is None:
                return self._reply(409, {"error": f"lane {lane} already running"})
            os.makedirs(ARGS.log_dir, exist_ok=True)
            plog = os.path.join(ARGS.log_dir, f"lane{lane}_{int(time.time())}_ffmpeg.jsonl")
            cmd = [sys.executable, os.path.join(HERE, "source.py"), "--dest", body["dest"],
                   "--height", str(height),
                   "--label", body.get("label", f"lane{lane}"), "--progress-log", plog,
                   "--bitrate", body.get("bitrate", "3M"), "--fps", str(body.get("fps", 30)),
                   "--gop-s", str(body.get("gop_s", 2)), "--ffmpeg", ARGS.ffmpeg,
                   "--stop-file", plog + ".stop"]
            errf = open(plog.replace(".jsonl", ".stderr.log"), "w")
            LANES[lane] = {"proc": subprocess.Popen(cmd, stdout=errf, stderr=errf), "plog": plog,
                           "start_ms": int(time.time() * 1000)}
            self._reply(200, {"ok": True, "pid": LANES[lane]["proc"].pid, "start_ms": LANES[lane]["start_ms"],
                              "source_width": FRAME_SIZES[height][0], "source_height": height})
        elif self.path == "/stop":
            ln = LANES.pop(lane, None)
            if not ln:
                return self._reply(404, {"error": "no such lane"})
            p = ln["proc"]
            open(ln["plog"] + ".stop", "w").close()   # source.py exits and closes FFmpeg cleanly
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                p.kill()
            rows = []
            if os.path.exists(ln["plog"]):
                rows = [json.loads(l) for l in open(ln["plog"]) if l.strip()]
            self._reply(200, {"ok": True, "progress": rows, "returncode": p.returncode})
        else:
            self._reply(404, {})


def main():
    global ARGS
    p = argparse.ArgumentParser()
    p.add_argument("--host", help="Windows VMware adapter IP reachable from the VM")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--udp-port", type=int, default=8766)
    p.add_argument("--token", help="With no token, prompt locally for the private sender token")
    p.add_argument("--ffmpeg", default="ffmpeg")
    p.add_argument("--log-dir", default=os.path.join(HERE, "agent_logs"))
    ARGS = p.parse_args()
    if ARGS.token is None:
        if not sys.stdin.isatty():
            p.error("Supply --token or start the agent in an interactive terminal.")
        ARGS.host = ARGS.host or input("Windows VMware adapter IP: ").strip()
        if not ARGS.host:
            p.error("Enter the Windows VMware adapter IP used in your Ubuntu config.")
        ARGS.token = getpass.getpass("Existing sender.token (input hidden): ")
    if not ARGS.token:
        p.error("The sender token must be non-empty.")
    ARGS.host = ARGS.host or "0.0.0.0"
    threading.Thread(target=udp_echo, args=(ARGS.host, ARGS.udp_port), daemon=True).start()
    print(f"sender agent on http://{ARGS.host}:{ARGS.port}  udp:{ARGS.udp_port}", flush=True)
    ThreadingHTTPServer((ARGS.host, ARGS.port), H).serve_forever()


if __name__ == "__main__":
    main()
