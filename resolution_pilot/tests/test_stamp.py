"""Round-trip tests for the timestamp grid (Python and JS decoders).

  python tests/test_stamp.py            # synthetic frames only
  python tests/test_stamp.py video.flv  # also decode a recorded/encoded file
"""
import json, os, subprocess, sys, tempfile
import numpy as np, cv2
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common.stamp import draw_grid, decode_frame, LAYOUT, COLS, ROWS, SAMPLE, REF_W, REF_H

HERE = os.path.dirname(os.path.abspath(__file__))


def region_rgba(frame):
    h, w = frame.shape[:2]
    x0, y0 = int(round(LAYOUT["x0"] * w)), int(round(LAYOUT["y0"] * h))
    x1, y1 = int(round((LAYOUT["x0"] + LAYOUT["w"]) * w)), int(round((LAYOUT["y0"] + LAYOUT["h"]) * h))
    small = cv2.resize(frame[y0:y1, x0:x1], (COLS * SAMPLE, (ROWS + 1) * SAMPLE), interpolation=cv2.INTER_LINEAR)
    return cv2.cvtColor(small, cv2.COLOR_BGR2RGBA)


def main():
    rng = np.random.default_rng(0)
    stamps = [int(1.79e12 + rng.integers(0, 1e10)) for _ in range(200)]
    regions = []
    for ts in stamps:
        fr = np.full((REF_H, REF_W, 3), 40, np.uint8)
        draw_grid(fr, ts)
        noisy = np.clip(fr.astype(int) + rng.normal(0, 12, fr.shape), 0, 255).astype(np.uint8)
        small = cv2.resize(noisy, (854, 480), interpolation=cv2.INTER_AREA)
        assert decode_frame(small) == ts
        regions.append(region_rgba(small).flatten().tolist())
    print("python decoder: 200/200 ok (noise + 480p rescale)")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"stamps": stamps, "regions": regions}, f)
    js = f"""const S=require(process.argv[1]);
const d=require(process.argv[2]); let ok=0;
d.regions.forEach((r,i)=>{{ if(S.decodeRegion(r,{COLS},{ROWS})===d.stamps[i]) ok++; }});
console.log('js decoder: '+ok+'/'+d.stamps.length+' ok'); if(ok!==d.stamps.length) process.exit(1);"""
    try:
        core = os.path.abspath(os.path.join(HERE, "..", "viewer", "stampcore.js"))
        subprocess.run(["node", "-e", js, core, f.name], check=True)
    finally:
        os.unlink(f.name)
    if len(sys.argv) > 1:
        cap = cv2.VideoCapture(sys.argv[1]); n = ok = 0
        while True:
            r, fr = cap.read()
            if not r:
                break
            n += 1; ok += decode_frame(fr) is not None
        print(f"{sys.argv[1]}: decoded {ok}/{n} frames")


if __name__ == "__main__":
    main()
