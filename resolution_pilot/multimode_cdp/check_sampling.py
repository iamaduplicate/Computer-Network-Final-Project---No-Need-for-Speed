"""Read existing measurements without declaring a run valid merely because it ended."""
import argparse
import json
from pathlib import Path


def rows(path):
    if not path.exists():
        return []
    with path.open() as f:
        return [json.loads(line) for line in f if line.strip()]


parser = argparse.ArgumentParser()
parser.add_argument('run_dir', type=Path)
args = parser.parse_args()
for folder in sorted((args.run_dir / 'sessions').glob('*')):
    if not (folder / 'meta.json').exists():
        print(folder.name, 'missing meta.json')
        continue
    meta = json.loads((folder / 'meta.json').read_text())
    marks = meta.get('marks')
    print('\n', folder.name)
    if not marks:
        print('No T0; startup failed.')
        continue
    frames = rows(folder / 'frames.jsonl')
    player = rows(folder / 'player.jsonl')
    start, end = marks['warmup_end'], marks['session_end']
    # Control pilot: report 30-second coverage, including later observation.
    for left in range(int(start), int(end), 30000):
        right = min(left + 30000, end)
        f = [r for r in frames if left <= r['w'] < right]
        p = [r for r in player if left <= r['w'] < right]
        heights = sorted({r['vh'] for r in p if r.get('vh') is not None})
        frame_heights = sorted({r['fh'] for r in f if r.get('fh') is not None})
        fps = len(f) / ((right-left)/1000)
        ok = sum(r.get('ts') is not None for r in f)
        print(f"T0+{(left-marks['T0'])/1000:.0f}s: fps={fps:.1f}, "
              f"decoded={ok}/{len(f)}, player_heights={heights}, frame_heights={frame_heights}")
