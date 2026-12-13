"""Experiment orchestrator.

  python orchestrate.py plan config.yaml                 # writes runs/<name>/plan.csv
  sudo -E python orchestrate.py run config.yaml          # runs every block not yet done
  sudo -E python orchestrate.py run config.yaml --blocks 1   # pilot: one block
  python orchestrate.py smoke config.yaml                # sender -> local file, decode check (no YouTube)

A *block* runs one session per lane at the same time. In `paired` mode the
three lanes are Normal / Low / Ultra-low watching three simultaneous streams,
all receiving the same outage at the same moment, so the three modes are
compared under the same Internet conditions. In `sequential` mode a block is
a single session (lane 1). Every block is timed from T0 = the moment all its
viewers decode their first timestamp:
  [T0, T0+warmup)            excluded warmup
  [T0+warmup, T0+impair_at)  steady-state baseline
  T0+impair_at               impairment (outage of D s, or rate limit), or a sham marker for D=0
  ... until T0+session_s     recovery observation
Must run as root (namespaces, tc, tcpdump); viewers are dropped to viewer.user.
"""
import argparse, csv, json, os, random, shutil, signal, subprocess, sys, threading, time
import select
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
from common.video_format import FRAME_SIZES  # noqa: E402
import clocksync  # noqa: E402

now_ms = lambda: int(time.time() * 1000)  # noqa: E731


def log(run_dir, msg):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(os.path.join(run_dir, "orchestrator.log"), "a") as f:
        f.write(line + "\n")


# ----------------------------------------------------------------- plan
def make_plan(cfg):
    rng = random.Random(cfg.get("seed", 0))
    modes = cfg["modes"]
    exp = cfg.get("experiment", "outage")
    levels = cfg["outages_s"] if exp == "outage" else cfg["ratelimits_mbit"]
    rows, block = [], 0
    for rnd in range(1, cfg["rounds"] + 1):
        if cfg["parallel"] == "paired":          # all modes at once, one impairment level per block
            lv = levels[:]; rng.shuffle(lv)
            for level in lv:
                block += 1
                perm = modes[:]; rng.shuffle(perm)  # rotate mode->lane so no lane is tied to one mode
                for lane, mode in enumerate(perm, 1):
                    rows.append(dict(block=block, round=rnd, lane=lane, mode=mode, experiment=exp, level=level))
        else:                                     # one session per block
            combos = [(m, lv) for m in modes for lv in levels]; rng.shuffle(combos)
            for mode, level in combos:
                block += 1
                rows.append(dict(block=block, round=rnd, lane=1, mode=mode, experiment=exp, level=level))
    return rows


def read_plan(path):
    with open(path) as f:
        return [dict(r, block=int(r["block"]), round=int(r["round"]), lane=int(r["lane"]),
                     level=float(r["level"])) for r in csv.DictReader(f)]


# ----------------------------------------------------------------- helpers
class Agent:
    def __init__(self, url, token):
        self.url, self.token = url.rstrip("/"), token

    def _req(self, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.url + path, data=data, method="POST" if data else "GET",
                                   headers={"X-Token": self.token, "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(r, timeout=40).read())

    def ping(self):
        return self._req("/ping")

    def start(self, lane, dest, label, scfg):
        return self._req("/start", dict(lane=lane, dest=dest, label=label, bitrate=scfg.get("bitrate", "3M"),
                                        fps=scfg.get("fps", 30), gop_s=scfg.get("gop_s", 2),
                                        height=scfg.get("height", 720)))

    def stop(self, lane):
        return self._req("/stop", dict(lane=lane))


def tc(*args, check=True):
    return subprocess.run(["tc", *map(str, args)], check=check, capture_output=True, text=True)


def impair_on(dev, experiment, level):
    if experiment == "outage":
        tc("qdisc", "replace", "dev", dev, "root", "netem", "loss", "100%")
    else:
        tc("qdisc", "replace", "dev", dev, "root", "tbf", "rate", f"{level}mbit", "burst", "32kbit", "latency", "400ms")


def impair_off(dev):
    tc("qdisc", "del", "dev", dev, "root", check=False)


def sysmon(path, stop_evt, period=1.0):
    import psutil
    with open(path, "w") as f:
        psutil.cpu_percent(percpu=True)
        while not stop_evt.wait(period):
            per = psutil.cpu_percent(percpu=True)
            procs = {"chrome": 0.0, "ffmpeg": 0.0, "python": 0.0}
            for p in psutil.process_iter(["name", "cpu_percent"]):
                n = (p.info["name"] or "").lower()
                for k in procs:
                    if k in n:
                        procs[k] += p.info["cpu_percent"] or 0.0
            f.write(json.dumps({"w": now_ms(), "cpu": sum(per) / len(per), "cpu_max_core": max(per),
                                "mem": psutil.virtual_memory().percent, "proc_cpu": procs}) + "\n")
            f.flush()


def yt_client(cfg):
    y = cfg["youtube"]
    if y["mode"] == "api":
        from yt_api import YT
        return YT(y["token"], y["streams_state"], y.get("privacy", "unlisted"))
    from yt_api import ManualYT
    return ManualYT(y["lanes"])


# ----------------------------------------------------------------- one block
def run_block(cfg, run_dir, rows, yt, agent):
    T = cfg["timing"]
    source_height = cfg["sender"].get("height", 720)
    blk = rows[0]["block"]
    bdir = os.path.join(run_dir, f"block{blk:02d}")
    os.makedirs(bdir, exist_ok=True)
    exp, level = rows[0]["experiment"], rows[0]["level"]
    lanes = {}
    for r in rows:
        tag = f"b{blk:02d}_L{r['lane']}_{r['mode']}_{exp}{level:g}"
        lanes[r["lane"]] = dict(row=r, tag=tag, dir=os.path.join(run_dir, "sessions", tag),
                                dev=f"vh{r['lane']}", ns=f"ytv{r['lane']}")
        os.makedirs(lanes[r["lane"]]["dir"], exist_ok=True)
        if cfg["viewer"].get("confirm_fixed_quality"):
            if any(os.path.exists(os.path.join(lanes[r["lane"]]["dir"], name))
                   for name in ("STOP", "ready.json", "QUALITY_CONFIRMED")):
                raise RuntimeError("A previous viewer used this session directory. Choose a fresh run_name.")
    log(run_dir, f"block {blk}: {exp}={level:g} lanes=" + ", ".join(f"{k}:{v['row']['mode']}" for k, v in lanes.items()))
    for L in lanes.values():
        subprocess.run(["chown", "-R", "--", cfg["viewer"]["user"], L["dir"]], check=True)
    procs, stop_evt = [], threading.Event()
    clock = {"before": None, "after": None}
    marks = None
    quality_confirmed_ms = None
    try:
        for L in lanes.values():
            impair_off(L["dev"])
        clock["before"] = clocksync.measure(cfg["sender"]["clock_host"], cfg["sender"].get("clock_port", 8766))
        log(run_dir, f"clock before: offset={clock['before'].get('offset_ms')} ms rtt={clock['before'].get('rtt_ms')} ms")
        threading.Thread(target=sysmon, args=(os.path.join(bdir, "sysmon.jsonl"), stop_evt), daemon=True).start()

        # 1. broadcasts + sender lanes
        for lane, L in lanes.items():
            L["video_id"] = yt.create_broadcast(lane, L["row"]["mode"], f"ytlive-bench {L['tag']}")
            _, dest = yt.ingest(lane)
            L["sender_start"] = agent.start(lane, dest, L["tag"], cfg["sender"])
            if L["sender_start"].get("source_height", 720) != source_height:
                raise RuntimeError(f"Lane {lane}: sender did not acknowledge {source_height}p")
            log(run_dir, f"  lane {lane}: broadcast {L['video_id']} ({L['row']['mode']}), sender started at {source_height}p")
        for lane, L in lanes.items():
            L["live_status"] = yt.wait_live(L["video_id"], T.get("live_timeout_s", 180))
        time.sleep(T.get("settle_after_live_s", 15))

        # 2. packet capture + viewers (each in its own namespace)
        V = cfg["viewer"]
        for lane, L in lanes.items():
            # Open the output before tcpdump drops privileges. The trial directory is private.
            with open(os.path.join(L["dir"], "capture.pcap"), "wb") as capture, \
                 open(os.path.join(L["dir"], "tcpdump.log"), "w") as capture_log:
                pc = subprocess.Popen(["tcpdump", "-i", L["dev"], "-s", "128", "-U", "-n", "-w", "-"],
                                      stdout=capture, stderr=capture_log)
            procs.append(("tcpdump", lane, pc))
            L["stop_file"] = os.path.join(L["dir"], "STOP")
            quality = "auto" if exp == "ratelimit" else V.get("quality", "hd720")
            vcmd = [V["python"], "-u", "-X", "importtime", os.path.join(ROOT, "viewer", "viewer.py"),
                    "--url", f"https://www.youtube.com/watch?v={L['video_id']}", "--out", L["dir"],
                    "--duration", str(T["session_s"] + T.get("ready_timeout_s", 240) + 60),
                    "--stop-file", L["stop_file"], "--quality", quality, "--channel", V.get("channel", "chrome"),
                    "--decode-every", str(V.get("decode_every", 1))]
            # MULTILANE_CDP_SUPPORT
            if V.get("channel") == "cdp":
                endpoints = V.get("cdp_urls", {})
                endpoint = endpoints.get(str(lane), endpoints.get(lane))
                if not endpoint:
                    if cfg.get("parallel") == "paired":
                        raise ValueError(f"Missing viewer.cdp_urls for lane {lane}")
                    endpoint = "http://127.0.0.1:9222"
                vcmd += ["--cdp-url", endpoint, "--cdp-height", str(source_height)]
                if V.get("confirm_fixed_quality"):
                    L["confirm_file"] = os.path.join(L["dir"], "QUALITY_CONFIRMED")
                    vcmd += ["--quality-confirm-file", L["confirm_file"]]
            if V.get("headless"):
                vcmd.append("--headless")
            elif V.get("channel") != "cdp":
                vcmd = ["xvfb-run", "-e", "/dev/stderr", "-a", "-s", "-screen 0 1920x1080x24"] + vcmd
            full = ["ip", "netns", "exec", L["ns"], "sudo", "-n", "-u", V["user"], "-H"] + vcmd
            out = open(os.path.join(L["dir"], "viewer.stdout.log"), "w")
            log(run_dir, f"viewer lane {lane}: cwd={os.getcwd()} command={full!r}")
            vp = subprocess.Popen(
                full,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=out,
                start_new_session=True,
            )
            procs.append(("viewer", lane, vp))
            log(run_dir, f"viewer lane {lane}: pid={vp.pid}")

        # 3. wait for every viewer to decode a timestamp -> T0
        wait_confirmation = any("confirm_file" in L for L in lanes.values())
        if wait_confirmation:
            log(run_dir, f"When the new live tab opens, select fixed {source_height}p and play. "
                "Then press Enter in THIS terminal and keep the video visible.")
        t_end = time.time() + T.get("ready_timeout_s", 240)
        while time.time() < t_end:
            if wait_confirmation and select.select([sys.stdin], [], [], 0)[0]:
                if not sys.stdin.readline():
                    raise RuntimeError("Fixed-quality confirmation needs an interactive Ubuntu terminal.")
                quality_confirmed_ms = now_ms()
                for L in lanes.values():
                    with open(L["confirm_file"], "x") as f:
                        f.write(str(quality_confirmed_ms))
                wait_confirmation = False
            if not wait_confirmation and all(os.path.exists(os.path.join(L["dir"], "ready.json")) for L in lanes.values()):
                break
            for kind, lane, proc in procs:
                if kind == "viewer" and proc.poll() is not None:
                    raise RuntimeError(
                        f"viewer lane {lane} exited with code {proc.returncode}; "
                        f"see {lanes[lane]['dir']}/viewer.stdout.log"
                    )
                if kind == "tcpdump" and proc.poll() is not None:
                    raise RuntimeError(f"capture for lane {lane} exited; see {lanes[lane]['dir']}/tcpdump.log")
            time.sleep(1)
        if wait_confirmation:
            raise RuntimeError(f"Timed out waiting for Enter after selecting fixed {source_height}p.")
        missing = [l for l, L in lanes.items() if not os.path.exists(os.path.join(L["dir"], "ready.json"))]
        if missing:
            raise RuntimeError(f"viewers never decoded a timestamp: lanes {missing}")
        T0 = now_ms()
        marks = {"T0": T0, "warmup_end": T0 + T["warmup_s"] * 1000, "impair_scheduled": T0 + T["impair_at_s"] * 1000,
                 "session_end": T0 + T["session_s"] * 1000, "experiment": exp, "level": level}
        log(run_dir, f"  T0 set; impairment at +{T['impair_at_s']} s")

        # 4. impairment (applied to all lanes together)
        time.sleep(max(0, marks["impair_scheduled"] / 1000 - time.time()))
        dur = level if exp == "outage" else T.get("ratelimit_s", 120)
        if level > 0:
            marks["impair_start"] = now_ms()
            for L in lanes.values():
                impair_on(L["dev"], exp, level)
            marks["impair_applied"] = now_ms()
            time.sleep(dur)
            marks["impair_end_cmd"] = now_ms()
            for L in lanes.values():
                impair_off(L["dev"])
            marks["impair_end"] = now_ms()
            log(run_dir, f"  impairment {exp}={level:g} for {dur} s applied "
                         f"({marks['impair_applied'] - marks['impair_start']} ms to apply)")
        else:
            marks["impair_start"] = marks["impair_end"] = now_ms()   # sham marker: same analysis path
            marks["sham"] = True

        # 5. observe recovery
        time.sleep(max(0, marks["session_end"] / 1000 - time.time()))
    finally:
        for L in lanes.values():
            impair_off(L["dev"])
            if L.get("stop_file"):
                open(L["stop_file"], "w").close()
        time.sleep(5)
        for kind, lane, p in procs:
            if kind == "viewer":
                try:
                    p.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    p.kill()
        for kind, lane, p in procs:
            if kind == "tcpdump":
                p.send_signal(signal.SIGINT); p.wait(timeout=10)
        for lane, L in lanes.items():
            if L.get("sender_start"):
                try:
                    L["sender_stop"] = agent.stop(lane)
                    with open(os.path.join(L["dir"], "ffmpeg_progress.jsonl"), "w") as f:
                        for row in L["sender_stop"].pop("progress", []):
                            f.write(json.dumps(row) + "\n")
                except Exception as e:
                    L["sender_stop"] = {"error": str(e)}
            try:
                L["stream_health"] = yt.stream_health(lane)
            except Exception as e:
                L["stream_health"] = str(e)
            if L.get("video_id"):
                L["ended"] = yt.end(L["video_id"])
        stop_evt.set()
        try:
            clock["after"] = clocksync.measure(cfg["sender"]["clock_host"], cfg["sender"].get("clock_port", 8766))
        except Exception as e:
            clock["after"] = {"ok": False, "error": str(e)}
        for lane, L in lanes.items():
            meta = {"session": L["tag"], "plan": L["row"], "video_id": L.get("video_id"),
                    "marks": marks, "clock": clock, "timing": T,
                    "sender": {"width": FRAME_SIZES[source_height][0], "height": source_height,
                               **{k: cfg["sender"].get(k) for k in ("bitrate", "fps", "gop_s")}},
                    "viewer_target_height": source_height if cfg["viewer"].get("channel") == "cdp" else None,
                    "manual_quality_confirmed_ms": quality_confirmed_ms,
                    "stream_health": L.get("stream_health"), "sender_start": L.get("sender_start"),
                    "sender_stop": L.get("sender_stop"), "ended": L.get("ended"),
                    "sysmon": os.path.relpath(os.path.join(bdir, "sysmon.jsonl"), L["dir"])}
            with open(os.path.join(L["dir"], "meta.json"), "w") as f:
                json.dump(meta, f, indent=2, default=str)
            subprocess.run(["chown", "-R", "--", cfg["viewer"]["user"], L["dir"]], check=True)
    return lanes


# ----------------------------------------------------------------- commands
def cmd_plan(cfg, run_dir):
    rows = make_plan(cfg)
    path = os.path.join(run_dir, "plan.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    nb = len({r["block"] for r in rows})
    mins = nb * (cfg["timing"]["session_s"] + 150) / 60
    print(f"{len(rows)} sessions in {nb} blocks -> {path}  (~{mins:.0f} min of wall time)")


def cmd_run(cfg, run_dir, blocks):
    if os.geteuid() != 0:
        sys.exit("run as root: sudo -E python orchestrate.py run ...")
    plan = read_plan(os.path.join(run_dir, "plan.csv"))
    agent = Agent(cfg["sender"]["agent_url"], cfg["sender"]["token"])
    status = agent.ping()
    log(run_dir, f"sender agent: {status}")
    height = cfg["sender"].get("height", 720)
    if height not in status.get("source_heights", [720]):
        sys.exit(f"The Windows agent does not advertise {height}p. Start the updated sender agent.")
    yt = yt_client(cfg)
    if "height" in cfg["sender"] and cfg["youtube"]["mode"] == "api":
        for lane in sorted({r["lane"] for r in plan if not blocks or r["block"] in blocks}):
            yt.check_format(lane, height, cfg["sender"].get("fps", 30))
    shutil.copy(cfg["_path"], os.path.join(run_dir, "config.used.yaml"))
    by_block = {}
    for r in plan:
        by_block.setdefault(r["block"], []).append(r)
    for b in sorted(by_block):
        if blocks and b not in blocks:
            continue
        done = os.path.join(run_dir, f"block{b:02d}", "DONE")
        if os.path.exists(done):
            continue
        try:
            run_block(cfg, run_dir, by_block[b], yt, agent)
            open(done, "w").close()
        except KeyboardInterrupt:
            log(run_dir, "interrupted; rerun the same command to resume"); break
        except Exception as e:
            log(run_dir, f"block {b} FAILED: {e!r} (rerun to retry)")
        time.sleep(cfg["timing"].get("gap_between_blocks_s", 30))


def cmd_smoke(cfg, run_dir):
    """Offline check of the source + timestamp pipeline: no YouTube, no namespaces."""
    import cv2
    sys.path.insert(0, ROOT)
    from common.stamp import decode_frame
    scfg = cfg["sender"]
    height, fps = scfg.get("height", 720), scfg.get("fps", 30)
    width = FRAME_SIZES[height][0]
    out = os.path.join(run_dir, "smoke.flv")
    if os.path.exists(out):
        sys.exit(f"{out} already exists. Choose a fresh run_name.")
    subprocess.run([sys.executable, os.path.join(ROOT, "sender", "source.py"), "--dest", out, "--duration", "10",
                    "--height", str(height), "--fps", str(fps), "--bitrate", scfg.get("bitrate", "3M"),
                    "--gop-s", str(scfg.get("gop_s", 2)),
                    "--progress-log", os.path.join(run_dir, "smoke_ffmpeg.jsonl")], check=True)
    cap, n, ok = cv2.VideoCapture(out), 0, 0
    while True:
        r, fr = cap.read()
        if not r:
            break
        if fr.shape[:2] != (height, width):
            raise RuntimeError(f"Expected {width}x{height}, got {fr.shape[1]}x{fr.shape[0]}")
        n += 1; ok += decode_frame(fr) is not None
    cap.release()
    print(f"smoke: decoded {ok}/{n} frames at {width}x{height} from {out}")
    if ok != n or n != 10 * fps:
        sys.exit("Smoke failed: frame count or timestamp coverage does not match the source")


def main():
    import yaml
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["plan", "run", "smoke"])
    p.add_argument("config")
    p.add_argument("--blocks", default="", help="e.g. 1 or 1,2,5 (default: all not done)")
    a = p.parse_args()
    cfg = yaml.safe_load(open(a.config)); cfg["_path"] = a.config
    if cfg["sender"].get("height", 720) not in FRAME_SIZES:
        p.error("sender.height must be 480, 720, or 1080")
    run_dir = os.path.join(cfg.get("out_root", "runs"), cfg["run_name"])
    os.makedirs(run_dir, exist_ok=True)
    blocks = {int(x) for x in a.blocks.split(",") if x}
    {"plan": lambda: cmd_plan(cfg, run_dir), "run": lambda: cmd_run(cfg, run_dir, blocks),
     "smoke": lambda: cmd_smoke(cfg, run_dir)}[a.cmd]()


if __name__ == "__main__":
    main()
