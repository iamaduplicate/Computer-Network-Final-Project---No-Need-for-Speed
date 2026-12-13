"""Synthetic live source: native 480p, 720p or 1080p frames -> FFmpeg -> RTMP.

The timestamp is taken when the frame is built, before encoding, so the
measured latency includes local frame preparation, encoder queueing and
upload (the paper's "estimated source-to-player latency").

  python source.py --dest rtmp://a.rtmp.youtube.com/live2/<KEY> --progress-log lane1_ffmpeg.jsonl
  python source.py --dest test.flv --duration 20          # offline smoke test
"""
import argparse, json, os, subprocess, sys, threading, time
import numpy as np
import cv2

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common.stamp import draw_grid, REF_W, REF_H  # noqa: E402
from common.video_format import FRAME_SIZES  # noqa: E402


def ffmpeg_cmd(a):
    width, height = FRAME_SIZES[a.height]
    # For a finite local recording, stop the silent audio input with the video.
    out_fmt = (["-shortest"] if a.duration else []) + ["-f", "flv"]
    return [a.ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
            "-framerate", str(a.fps), "-i", "pipe:0",
            "-re", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",  # -re: pace audio to real time
            "-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency",
            "-b:v", a.bitrate, "-maxrate", a.bitrate, "-bufsize", a.bitrate,
            "-g", str(a.fps * a.gop_s), "-keyint_min", str(a.fps * a.gop_s),
            "-sc_threshold", "0", "-pix_fmt", "yuv420p",
            # CBR with filler: synthetic content would otherwise encode at ~0.6 Mbps,
            # far below the configured target; this keeps the delivered load at the target.
            "-x264-params", "nal-hrd=cbr:force-cfr=1",
            "-c:a", "aac", "-b:a", "128k",
            "-progress", "pipe:1", "-stats_period", "1",
            *out_fmt, a.dest]


def progress_reader(proc, path, state):
    """FFmpeg -progress output -> JSONL with wall-clock timestamps."""
    cur = {}
    with open(path, "a") as f:
        for line in proc.stdout:
            line = line.decode(errors="ignore").strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            cur[k] = v
            if k == "progress":
                cur["wall_ms"] = int(time.time() * 1000)
                cur["src_late_frames"] = state["late"]
                cur["src_frames"] = state["n"]
                f.write(json.dumps(cur) + "\n"); f.flush()
                cur = {}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dest", required=True)
    p.add_argument("--height", type=int, choices=FRAME_SIZES, default=720)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--bitrate", default="3M")
    p.add_argument("--gop-s", type=int, default=2)
    p.add_argument("--duration", type=float, default=0, help="0 = until killed")
    p.add_argument("--label", default="")
    p.add_argument("--progress-log", default="ffmpeg_progress.jsonl")
    p.add_argument("--ffmpeg", default="ffmpeg")
    p.add_argument("--stop-file", default=None, help="stop cleanly when this file appears (works on Windows)")
    a = p.parse_args()

    proc = subprocess.Popen(ffmpeg_cmd(a), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    state = {"late": 0, "n": 0}
    reader = threading.Thread(target=progress_reader, args=(proc, a.progress_log, state), daemon=True)
    reader.start()

    width, height = FRAME_SIZES[a.height]
    sy = height / REF_H
    sx = width / REF_W
    text_x = round(420 * sx)
    bar_width = round(60 * sx)
    bar_top, bar_bottom = round(400 * sy), round(560 * sy)
    thin, thick = max(1, round(2 * sy)), max(1, round(4 * sy))
    base = np.full((height, width, 3), 40, np.uint8)
    cv2.putText(base, f"ytlive-bench {a.label}", (text_x, round(620 * sy)),
                cv2.FONT_HERSHEY_SIMPLEX, 1.2 * sy, (200, 200, 200), thin)
    period = 1.0 / a.fps
    t_start = time.perf_counter()
    n = 0
    try:
        while True:
            target = t_start + n * period
            now = time.perf_counter()
            if now < target:
                time.sleep(target - now)
            elif now - target > period:
                state["late"] += 1
            ts = time.time_ns() // 1_000_000           # source timestamp (ms)
            fr = base.copy()
            x = round((n * 8 % (REF_W - 60)) * sx)
            fr[bar_top:bar_bottom, x:x + bar_width] = (90, 160, 230)
            cv2.putText(fr, time.strftime("%H:%M:%S", time.localtime(ts / 1000)) + f".{ts % 1000:03d}",
                        (text_x, round(200 * sy)), cv2.FONT_HERSHEY_SIMPLEX, 2.2 * sy, (255, 255, 255), thick)
            cv2.putText(fr, f"frame {n}", (text_x, round(280 * sy)),
                        cv2.FONT_HERSHEY_SIMPLEX, 1.2 * sy, (180, 180, 180), thin)
            draw_grid(fr, ts)
            proc.stdin.write(memoryview(fr).cast("B"))
            n += 1
            state["n"] = n
            if a.duration and n >= a.duration * a.fps:
                break
            if a.stop_file and n % a.fps == 0 and os.path.exists(a.stop_file):
                break
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=15 if a.duration else 3)
        except subprocess.TimeoutExpired:
            proc.terminate()               # SIGTERM -> FFmpeg flushes and closes the output
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        reader.join(timeout=5)
    if a.duration and proc.returncode:
        raise SystemExit(f"FFmpeg exited with code {proc.returncode}")


if __name__ == "__main__":
    main()
