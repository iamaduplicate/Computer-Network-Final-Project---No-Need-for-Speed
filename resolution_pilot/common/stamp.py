"""Timestamp grid embedded in every source frame.

Layout (reference frame 1280x720, any 16:9 resolution works because the
viewer decodes in normalized coordinates):
  * 8x8 data cells: 48-bit Unix time in ms (MSB first) + CRC-16/CCITT-FALSE
  * one reference row underneath: alternating white/black cells, used to
    set the decision threshold per frame (robust to brightness shifts).
The JS decoder (viewer/stampcore.js) mirrors decode_region() exactly.
"""
import numpy as np

REF_W, REF_H = 1280, 720
COLS, ROWS = 8, 8              # data cells
CELL = 36                      # px at 1280x720
X0, Y0 = 48, 48                # top-left of grid
QUIET = 12                     # mid-gray quiet zone around the grid
BITS_TS, BITS_CRC = 48, 16

# normalized region (data rows + 1 reference row)
LAYOUT = {
    "x0": X0 / REF_W, "y0": Y0 / REF_H,
    "w": COLS * CELL / REF_W, "h": (ROWS + 1) * CELL / REF_H,
    "cols": COLS, "rows": ROWS,
}
SAMPLE = 8  # each cell is resampled to SAMPLE x SAMPLE px before reading


def crc16(data: bytes) -> int:
    c = 0xFFFF
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
    return c


def ts_bits(ts_ms: int):
    crc = crc16(int(ts_ms).to_bytes(6, "big"))
    word = (int(ts_ms) << 16) | crc
    return [(word >> (63 - i)) & 1 for i in range(64)]


def draw_grid(frame: np.ndarray, ts_ms: int) -> None:
    """Draw at native size using the same normalized edges as the decoder."""
    height, width = frame.shape[:2]
    xs = [round((X0 + c * CELL) * width / REF_W) for c in range(COLS + 1)]
    ys = [round((Y0 + r * CELL) * height / REF_H) for r in range(ROWS + 2)]
    left = round((X0 - QUIET) * width / REF_W)
    right = round((X0 + COLS * CELL + QUIET) * width / REF_W)
    top = round((Y0 - QUIET) * height / REF_H)
    bottom = round((Y0 + (ROWS + 1) * CELL + QUIET) * height / REF_H)
    frame[top:bottom, left:right] = 128
    bits = ts_bits(ts_ms) + [int(c % 2 == 0) for c in range(COLS)]
    for i, bit in enumerate(bits):
        r, c = divmod(i, COLS)
        frame[ys[r]:ys[r + 1], xs[c]:xs[c + 1]] = 255 if bit else 0


def decode_region(rgb_small: np.ndarray, min_contrast: float = 40.0):
    """Decode from the grid region already resampled to (ROWS+1)*8 x COLS*8.

    rgb_small: uint8 array (H, W, 3 or 4). Returns ts_ms or None.
    """
    a = rgb_small[..., :3].astype(np.float32).mean(axis=2)

    def cell(r, c):
        return a[r * SAMPLE + 2:r * SAMPLE + 6, c * SAMPLE + 2:c * SAMPLE + 6].mean()

    whites = [cell(ROWS, c) for c in range(0, COLS, 2)]
    blacks = [cell(ROWS, c) for c in range(1, COLS, 2)]
    w, b = float(np.mean(whites)), float(np.mean(blacks))
    if w - b < min_contrast:
        return None
    thr = (w + b) / 2
    bits = [1 if cell(*divmod(i, COLS)) > thr else 0 for i in range(64)]
    word = 0
    for bit in bits:
        word = (word << 1) | bit
    ts, crc = word >> 16, word & 0xFFFF
    return ts if crc16(ts.to_bytes(6, "big")) == crc else None


def decode_frame(frame_bgr: np.ndarray):
    """Decode a full decoded video frame of any 16:9 size (BGR or RGB)."""
    import cv2
    h, w = frame_bgr.shape[:2]
    x0, y0 = int(round(LAYOUT["x0"] * w)), int(round(LAYOUT["y0"] * h))
    x1 = int(round((LAYOUT["x0"] + LAYOUT["w"]) * w))
    y1 = int(round((LAYOUT["y0"] + LAYOUT["h"]) * h))
    crop = frame_bgr[y0:y1, x0:x1]
    small = cv2.resize(crop, (COLS * SAMPLE, (ROWS + 1) * SAMPLE), interpolation=cv2.INTER_AREA)
    return decode_region(small)
