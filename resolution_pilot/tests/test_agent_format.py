"""Drive the actual sender over loopback, write a temporary FLV, then decode it."""
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common.stamp import decode_frame
from orchestrator.orchestrate import Agent


def free_port(kind):
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_ready(agent, server):
    deadline = time.monotonic() + 12
    while True:
        try:
            return agent.ping()
        except URLError as exc:
            if server.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError(f"Cannot reach local test agent: {exc.reason}") from exc
            time.sleep(0.1)


def main():
    port = free_port(socket.SOCK_STREAM)
    udp = free_port(socket.SOCK_DGRAM)
    token = secrets.token_urlsafe(24)
    agent = Agent(f"http://127.0.0.1:{port}", token)
    with tempfile.TemporaryDirectory(prefix="yt-agent-test-") as tmp:
        movie = Path(tmp) / "control.flv"
        server = subprocess.Popen([
            sys.executable, "-B", str(ROOT / "sender/sender_agent.py"),
            "--host", "127.0.0.1", "--port", str(port), "--udp-port", str(udp),
            "--token", token, "--log-dir", tmp])
        started = False
        try:
            assert 1080 in wait_ready(agent, server)["source_heights"]
            settings = {"height": 1080, "fps": 30, "bitrate": "6M", "gop_s": 2}
            ack = agent.start(1, str(movie), "loopback", settings)
            started = True
            assert (ack["source_width"], ack["source_height"]) == (1920, 1080)
            time.sleep(5)
            end = agent.stop(1)
            started = False
            assert end["returncode"] == 0 and end["progress"]
        finally:
            try:
                if started:
                    agent.stop(1)
            finally:
                server.terminate()
                server.wait(timeout=10)
        probe = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate", "-of", "json", str(movie)])
        stream = json.loads(probe)["streams"][0]
        assert (stream["width"], stream["height"], stream["r_frame_rate"]) == (1920, 1080, "30/1")
        capture = cv2.VideoCapture(str(movie))
        count = 0
        try:
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                assert decode_frame(frame) is not None
                count += 1
        finally:
            capture.release()
        assert count >= 30
        print(f"Agent /start to file: {count}/{count} timestamps at 1920x1080, 30/1 fps")


if __name__ == "__main__":
    main()
