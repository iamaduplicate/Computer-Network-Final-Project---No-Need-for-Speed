"""Time from the end of the outage until latency returned to baseline.

One line per stalled trial. A dot marks recovery (back within 0.5 s of
baseline); an arrow marks a session that ended first, so those bars are
lower bounds set by the 300 s observation window.
"""
import numpy as np

from common import COL, MODES, ONE, Line2D, figure, legend_top, size


def plot(data):
    k = data.stalled.assign(order=lambda f: f["mode"].map(MODES.index)).sort_values(["order", "stall"])
    fig, ax = figure(ONE, 3.0)
    for y, r in enumerate(k.itertuples()):
        done = not np.isnan(r.latrec)
        end = r.latrec if done else r.window
        ax.plot([0, end], [y, y], color=COL[r.mode], lw=1.6 if done else 1.0, alpha=1 if done else 0.45)
        ax.plot(end, y, "o" if done else ">", ms=size(3.5), color=COL[r.mode], alpha=1 if done else 0.6)
    for m in MODES:
        ax.text(-4, np.flatnonzero(k["mode"].to_numpy() == m).mean(), m, ha="right", va="center", color=COL[m])
    ax.set(yticks=[], ylim=(-1, len(k)), xlabel="Time after outage ends (s)")
    ax.spines["left"].set_visible(False)
    legend_top(fig, [Line2D([], [], color="0.3", marker="o", lw=1.6, label="back within 0.5 s of baseline"),
                     Line2D([], [], color="0.3", marker=">", lw=1.0, alpha=0.45, label="session ended first")])
    return fig
