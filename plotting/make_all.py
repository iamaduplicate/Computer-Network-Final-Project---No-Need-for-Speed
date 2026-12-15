"""Render every figure of the YouTube Live latency-mode study.

Usage
-----
    python make_all.py en.csv figures/                  # paper style, PDF + PNG
    python make_all.py en.csv slides/ --theme slides    # larger text, deck background
    python make_all.py en.csv figures/ --only stalls rule

Each figure lives in its own module exposing `plot(data) -> Figure`.
"""
import argparse
import importlib
from pathlib import Path

import matplotlib.pyplot as plt

from common import load, set_theme

FIGURES = {  # output name -> module
    "fig1_latency_buffer": "fig_latency_buffer",
    "fig2_stalls_16s": "fig_stalls",
    "fig3_buffer_rule": "fig_buffer_rule",
    "fig4_freeze_delay": "fig_freeze_delay",
    "fig5_before_after": "fig_before_after",
    "fig6_recovery": "fig_recovery",
    "fig7_below_5s": "fig_below5",
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", help="per-trial summary (en.csv)")
    p.add_argument("out", type=Path, help="output directory")
    p.add_argument("--theme", choices=["paper", "slides"], default="paper")
    p.add_argument("--only", nargs="*", help="substrings of figure names to render")
    p.add_argument("--formats", nargs="+", default=["pdf", "png"])
    a = p.parse_args()

    set_theme(a.theme)
    data = load(a.csv)
    a.out.mkdir(parents=True, exist_ok=True)
    for name, module in FIGURES.items():
        if a.only and not any(s in name for s in a.only):
            continue
        fig = importlib.import_module(module).plot(data)
        for ext in a.formats:
            fig.savefig(a.out / f"{name}.{ext}", dpi=250)
        plt.close(fig)
        print("wrote", name)


if __name__ == "__main__":
    main()
