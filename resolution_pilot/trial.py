"""Prepare or run a 300-second, single-lane, fixed-height trial.

Run from the existing Ubuntu project, with a working private CDP/API config.
The default previews the plan. --live also creates/reuses an ingest stream
and runs one unlisted broadcast. Each invocation gets a new run directory.
"""
import argparse
import csv
import os
from datetime import datetime
from pathlib import Path
import subprocess
import sys
from urllib.error import URLError

import yaml

from common.video_format import FRAME_SIZES
from orchestrator.orchestrate import Agent

HERE = Path(__file__).resolve().parent


def build_config(base, height, bitrate, stamp, outage_s=0):
    if base["youtube"]["mode"] != "api":
        raise ValueError("Select a working base config with youtube.mode set to api")
    for key in ("agent_url", "clock_host", "token"):
        if not base["sender"].get(key):
            raise ValueError(f"The base config is missing sender.{key}")
    out = Path(base.get("out_root", "runs")).resolve()
    sender = dict(base["sender"], height=height, fps=30, bitrate=bitrate, gop_s=2)
    viewer = dict(base["viewer"], channel="cdp", headless=False, decode_every=1, confirm_fixed_quality=True,
                  quality={480: "large", 720: "hd720", 1080: "hd1080"}[height],
                  cdp_urls={1: "http://127.0.0.1:9222"})
    state = out / ".resolution-ingest" / f"yt_streams_{height}p30.json"
    if not 0 <= outage_s < 150:
        raise ValueError("The outage must leave time for observation after T0+150 s.")
    condition = f"outage{outage_s}" if outage_s else "control"
    return {
        "run_name": f"cdp_normal_{height}p30_{condition}_{stamp}",
        "out_root": str(out), "seed": base.get("seed", 7), "experiment": "outage",
        "modes": ["normal"], "outages_s": [outage_s], "rounds": 1, "parallel": "sequential",
        "timing": dict(base["timing"], warmup_s=60, impair_at_s=150, session_s=300,
                       gap_between_blocks_s=0),
        "sender": sender, "viewer": viewer,
        "youtube": {"mode": "api", "privacy": "unlisted", "token": base["youtube"]["token"],
                    "streams_state": str(state)},
    }


def preflight(cfg):
    if sys.platform != "linux" or os.geteuid() == 0:
        raise SystemExit("Use a terminal on the Ubuntu desktop as your normal user for --live.")
    import pwd
    if pwd.getpwuid(os.getuid()).pw_name != cfg["viewer"]["user"]:
        raise SystemExit("Run as the viewer.user named in your working base config.")
    if not Path(cfg["viewer"]["python"]).is_file():
        raise SystemExit("viewer.python in the base config could not be found.")
    if not Path(cfg["youtube"]["token"]).is_file():
        raise SystemExit("The OAuth token named in the base config could not be found.")
    sender = cfg["sender"]
    try:
        status = Agent(sender["agent_url"], sender["token"]).ping()
    except (URLError, TimeoutError) as exc:
        raise SystemExit(f"Windows sender /ping failed: {exc}") from exc
    if sender["height"] not in status.get("source_heights", []):
        raise SystemExit("The running Windows agent is the old version. Start resolution_pilot/sender/sender_agent.py.")
    if any(status.get("lanes", {}).values()):
        raise SystemExit("The Windows sender has a running lane. Let that experiment finish first.")
    subprocess.run([sys.executable, str(HERE / "multimode_cdp/launch_cdp_lanes.py"), "--lanes", "1"], check=True)


def report(run):
    subprocess.run([sys.executable, str(HERE / "analysis/analyze.py"), str(run)], check=True)
    subprocess.run([sys.executable, str(HERE / "multimode_cdp/check_sampling.py"), str(run)], check=True)
    with (run / "results/sessions.csv").open(newline="") as f:
        for row in csv.DictReader(f):
            for key in ("status", "base_n", "base_height", "decode_rate", "sender_speed_min", "base_stalls",
                        "buf_at_impair_s", "bytes_during_impair", "event_stall_s"):
                print(f"{key}: {row.get(key) or 'missing'}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path, help="An existing private, working CDP/API YAML")
    p.add_argument("--height", type=int, choices=FRAME_SIZES, default=1080)
    p.add_argument("--bitrate", help="H.264 target, e.g. 6M")
    p.add_argument("--outage-s", type=int, default=0, help="Viewer outage at T0+150 s (0 = control)")
    p.add_argument("--live", action="store_true", help="Start one unlisted YouTube trial")
    a = p.parse_args()
    if not 0 <= a.outage_s < 150:
        p.error("--outage-s must be between 0 and 149 seconds")
    bitrate = a.bitrate or ("6M" if a.height == 1080 else "3M")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    if not a.base.is_file():
        p.error(f"Could not find the base config: {a.base}")
    with a.base.open(encoding="utf-8-sig") as f:
        cfg = build_config(yaml.safe_load(f), a.height, bitrate, stamp, a.outage_s)
    print(f"Normal | {a.height}p30 | H.264 {bitrate} | manual {a.height}p | {a.outage_s} s outage | 300 s after T0", flush=True)
    if a.live:
        preflight(cfg)
    run = Path(cfg["out_root"]) / cfg["run_name"]
    run.mkdir(mode=0o700, parents=True, exist_ok=False)
    config_path = run / "config.local.yaml"
    fd = os.open(config_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)
    orch = [sys.executable, "-u", str(HERE / "orchestrator/orchestrate.py")]
    subprocess.run([*orch, "plan", str(config_path)], check=True)
    if not a.live:
        print("Plan prepared. Add --live to the same control.py command to start a fresh run.")
        return
    state = Path(cfg["youtube"]["streams_state"])
    state.parent.mkdir(mode=0o700, exist_ok=True)
    subprocess.run([sys.executable, str(HERE / "orchestrator/yt_api.py"), "streams",
                    "--height", str(a.height), "--fps", "30", "--lanes", "1",
                    "--token", cfg["youtube"]["token"], "--state", str(state)], check=True)
    print(f"When the watch tab opens, select fixed {a.height}p, press Enter here, then keep the video visible.", flush=True)
    subprocess.run(["sudo", *orch, "run", str(config_path), "--blocks", "1"], check=True)
    if not (run / "block01/DONE").is_file():
        raise SystemExit(f"Block did not finish. See {run}/orchestrator.log and sessions/*/viewer.stdout.log")
    report(run)
    print(f"Results: {run}")


if __name__ == "__main__":
    main()
