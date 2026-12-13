"""Per-session metrics + summary tables.

  python analysis/analyze.py runs/main_outage            # -> runs/main_outage/results/{sessions.csv, table_*.{csv,md,tex}}

Definitions (all times in viewer wall-clock):
  latency L        = present_time - source_ts + clock_offset           (s)
  baseline window  = [T0 + warmup, impairment start)
  freeze           = the largest gap between presented frames (> FREEZE_MS) that starts
                     between 2 s before the impairment and 30 s after it ends
  stall_s          = freeze duration (picture not moving)
  skipped_s        = source time jumped over at the freeze = (S_after - S_before) - 1 frame
  latency_jump_s   = L right after the freeze - L right before it
                     (stall_s ~= skipped_s + latency_jump_s: every second of freeze is either
                      content skipped or delay added)
  net_recovery_s   = first inbound media packet after the impairment is removed (from pcap)
  play_recovery_s  = first new frame after the impairment is removed
  lat_recovery_s   = first time latency stays within TOL_S of the baseline median for HOLD_S
"""
import argparse, glob, json, os, socket, sys
import numpy as np
import pandas as pd

FREEZE_MS = 500
TOL_S = 0.5
HOLD_S = 10
FPS = 30
MODE_ORDER = ["normal", "low", "ultraLow"]
MODE_LABEL = {"normal": "Normal", "low": "Low", "ultraLow": "Ultra-low"}


# ----------------------------------------------------------------- loading
def read_jsonl(path):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return pd.DataFrame()
    return pd.read_json(path, lines=True)


def read_inbound(pcap_path, min_len=500):
    """Inbound (to the viewer namespace 10.200.x.x) IPv4 packets -> DataFrame(w ms, bytes)."""
    if not os.path.exists(pcap_path):
        return pd.DataFrame(columns=["w", "bytes"])
    import dpkt
    rows = []
    with open(pcap_path, "rb") as f:
        for ts, buf in dpkt.pcap.Reader(f):
            try:
                ip = dpkt.ethernet.Ethernet(buf).data
                if not isinstance(ip, dpkt.ip.IP):
                    continue
                dst = socket.inet_ntoa(ip.dst)
            except Exception:
                continue
            if dst.startswith("10.200.") and ip.len >= min_len:
                rows.append((ts * 1000.0, ip.len))
    return pd.DataFrame(rows, columns=["w", "bytes"])


def load_session(sdir):
    meta = json.load(open(os.path.join(sdir, "meta.json")))
    clk = meta.get("clock") or {}
    offs = [c["offset_ms"] for c in (clk.get("before"), clk.get("after")) if c and c.get("ok")]
    theta = float(np.mean(offs)) if offs else 0.0
    fr = read_jsonl(os.path.join(sdir, "frames.jsonl"))
    if len(fr):
        fr = fr.sort_values("w").reset_index(drop=True)
        fr["L"] = (fr["w"] - fr["ts"] + theta) / 1000.0
    return dict(dir=sdir, meta=meta, marks=meta["marks"], theta=theta,
                clock_drift_ms=(offs[1] - offs[0]) if len(offs) == 2 else np.nan,
                frames=fr, player=read_jsonl(os.path.join(sdir, "player.jsonl")),
                events=read_jsonl(os.path.join(sdir, "events.jsonl")),
                ffmpeg=read_jsonl(os.path.join(sdir, "ffmpeg_progress.jsonl")),
                net=read_inbound(os.path.join(sdir, "capture.pcap")))


# ----------------------------------------------------------------- metrics
def latency_recovery(fr, t_from, base_med, end):
    """Seconds after t_from until 0.5 s-bin median latency stays within TOL_S of baseline for HOLD_S."""
    v = fr[(fr["w"] >= t_from) & (fr["w"] < end) & fr["ts"].notna()]
    if v.empty or pd.isna(base_med):
        return np.nan
    b = v.groupby(((v["w"] - t_from) // 500).astype(int))["L"].median()
    ok = ((b.reindex(range(0, int(b.index.max()) + 1)) - base_med).abs() <= TOL_S).to_numpy()
    need = int(HOLD_S * 2)
    for i in range(len(ok) - need + 1):
        if ok[i:i + need].all():
            return i * 0.5
    return np.nan


def session_metrics(S):
    m, fr, pl, ev, net = S["marks"], S["frames"], S["player"], S["events"], S["net"]
    plan = S["meta"]["plan"]
    r = dict(session=os.path.basename(S["dir"]), block=int(plan["block"]), round=int(plan["round"]),
             lane=int(plan["lane"]), mode=plan["mode"], experiment=plan["experiment"], level=float(plan["level"]),
             clock_offset_ms=S["theta"], clock_drift_ms=S["clock_drift_ms"])
    if m is None or fr.empty:
        r["status"] = "no-data"
        return r
    wu, ia, ie, se = m["warmup_end"], m["impair_start"], m["impair_end"], m["session_end"]
    r["status"] = "ok"

    # --- baseline
    bw = fr[(fr["w"] >= wu) & (fr["w"] < ia)]
    bv = bw[bw["ts"].notna()]
    r["decode_rate"] = len(bv) / max(len(bw), 1)
    r["base_n"] = len(bv)
    r["base_med_s"] = bv["L"].median()
    r["base_p5_s"], r["base_p95_s"] = bv["L"].quantile(0.05), bv["L"].quantile(0.95)
    r["base_iqr_s"] = bv["L"].quantile(0.75) - bv["L"].quantile(0.25)
    r["frac_below_5s"] = (bv["L"] < 5).mean()
    if len(pl):
        pb = pl[(pl["w"] >= wu) & (pl["w"] < ia)]
        r["base_buf_med_s"] = pb["buf"].median()
        r["base_height"] = pb["vh"].mode().iloc[0] if len(pb) else np.nan
        dt = pb["total"].iloc[-1] - pb["total"].iloc[0] if len(pb) > 1 else 0
        r["base_drop_rate"] = (pb["dropped"].iloc[-1] - pb["dropped"].iloc[0]) / dt if dt else np.nan
        before = pl[pl["w"] < ia]
        r["buf_at_impair_s"] = before["buf"].iloc[-1] if len(before) else np.nan
    base_gaps = np.diff(bw["w"].to_numpy())
    r["base_stalls"] = int((base_gaps > FREEZE_MS).sum())

    # --- freeze around the impairment
    w = fr["w"].to_numpy()
    gaps = np.diff(w)
    cand = np.where((gaps > FREEZE_MS) & (w[:-1] >= ia - 2000) & (w[:-1] <= ie + 30000))[0]
    r["stalled"] = len(cand) > 0
    r["n_stalls_after"] = int(((gaps > FREEZE_MS) & (w[:-1] >= ia - 2000)).sum())
    if r["stalled"]:
        i = cand[np.argmax(gaps[cand])]
        fs, fe = w[i], w[i + 1]
        r["stall_s"] = (fe - fs) / 1000.0 - 1 / FPS
        pre = fr[(fr["w"] <= fs) & (fr["w"] >= fs - 1000) & fr["ts"].notna()]
        post = fr[(fr["w"] >= fe) & (fr["w"] <= fe + 1000) & fr["ts"].notna()]
        if len(pre) and len(post):
            r["skipped_s"] = max(0.0, (post["ts"].iloc[0] - pre["ts"].iloc[-1]) / 1000.0 - 1 / FPS)
            r["latency_jump_s"] = post["L"].iloc[0] - pre["L"].iloc[-1]
        r["play_recovery_s"] = (fe - ie) / 1000.0
        t_from = fe
    else:
        r["stall_s"], r["skipped_s"], r["latency_jump_s"], r["play_recovery_s"] = 0.0, 0.0, 0.0, 0.0
        t_from = ie

    # --- event-based cross-check (waiting -> playing)
    if len(ev):
        e = ev[(ev["w"] >= ia - 2000) & (ev["w"] <= ie + 30000)]
        wt = e[e["type"] == "waiting"]["w"]
        if len(wt):
            pl_after = e[(e["type"] == "playing") & (e["w"] > wt.iloc[0])]["w"]
            r["event_stall_s"] = (pl_after.iloc[0] - wt.iloc[0]) / 1000.0 if len(pl_after) else np.nan
        else:
            r["event_stall_s"] = 0.0
        r["seeked"] = bool(((ev["type"] == "seeking") & (ev["w"] >= ia)).any())

    # --- player behaviour after the impairment
    if len(pl):
        pa = pl[(pl["w"] >= ie) & (pl["w"] < se)]
        r["max_rate_after"] = pa["rate"].max() if len(pa) else np.nan
        r["catchup"] = bool(r["max_rate_after"] > 1.01) if len(pa) else False
        if plan["experiment"] == "ratelimit" and len(pl):
            h0 = r.get("base_height", np.nan)
            pi = pl[(pl["w"] >= ia) & (pl["w"] <= ie + 30000)]
            down = pi[pi["vh"] < h0]
            r["time_to_downswitch_s"] = (down["w"].iloc[0] - ia) / 1000.0 if len(down) else np.nan
            r["min_height"] = pi["vh"].min() if len(pi) else np.nan

    # --- network recovery (pcap)
    if len(net) and not m.get("sham"):
        after = net[net["w"] >= ie]
        if len(after):
            r["net_recovery_s"] = (after["w"].iloc[0] - ie) / 1000.0
            r["effective_outage_s"] = (after["w"].iloc[0] - ia) / 1000.0
        during = net[(net["w"] > ia + 200) & (net["w"] < ie)]
        r["bytes_during_impair"] = int(during["bytes"].sum())

    # --- latency recovery and residual delay
    r["lat_recovery_s"] = latency_recovery(fr, t_from, r["base_med_s"], se)
    if not np.isnan(r["lat_recovery_s"]):
        r["lat_recovery_s"] += (t_from - ie) / 1000.0
    r["recovered"] = not np.isnan(r["lat_recovery_s"])
    tail = fr[(fr["w"] >= se - 60000) & (fr["w"] < se) & fr["ts"].notna()]
    r["end_shift_s"] = tail["L"].median() - r["base_med_s"] if len(tail) else np.nan

    # --- sender isolation check: FFmpeg speed around the impairment should stay ~1x
    ff = S["ffmpeg"]
    if len(ff) and "speed" in ff:
        sp = pd.to_numeric(ff["speed"].astype(str).str.strip().str.rstrip("x"), errors="coerce")
        win = (ff["wall_ms"] >= ia - 5000) & (ff["wall_ms"] <= ie + 30000)
        r["sender_speed_min"] = sp[win].min() if win.any() else np.nan

    if not r["stalled"]:
        r["outcome"] = "absorbed"
    elif r.get("skipped_s", 0) >= 0.5 * r["stall_s"]:
        r["outcome"] = "skip-ahead"
    elif r.get("catchup"):
        r["outcome"] = "resume + catch-up"
    else:
        r["outcome"] = "resume, delay kept"
    return r


# ----------------------------------------------------------------- tables
def fmt(x, nd=2):
    return "–" if pd.isna(x) else f"{x:.{nd}f}"


def write_table(df, base, caption):
    df.to_csv(base + ".csv", index=False)
    with open(base + ".md", "w") as f:
        f.write("| " + " | ".join(df.columns) + " |\n|" + "---|" * len(df.columns) + "\n")
        for _, row in df.iterrows():
            f.write("| " + " | ".join(str(v) for v in row) + " |\n")
    esc = lambda s: str(s).replace("%", r"\%").replace("_", r"\_").replace("–", "--").replace("≤", r"$\leq$")  # noqa
    with open(base + ".tex", "w") as f:
        f.write("\\begin{table}[t]\n\\centering\\small\n\\caption{" + caption + "}\n")
        f.write("\\begin{tabular}{" + "l" * 2 + "r" * (len(df.columns) - 2) + "}\n\\toprule\n")
        f.write(" & ".join(esc(c) for c in df.columns) + " \\\\\n\\midrule\n")
        for _, row in df.iterrows():
            f.write(" & ".join(esc(v) for v in row) + " \\\\\n")
        f.write("\\bottomrule\n\\end{tabular}\n\\end{table}\n")


def summarize(sess, outdir):
    ok = sess[sess["status"] == "ok"].copy()
    ok["mode_i"] = ok["mode"].map({m: i for i, m in enumerate(MODE_ORDER)})
    rows = []
    for mode, g in ok.sort_values("mode_i").groupby("mode_i"):
        md = g["mode"].iloc[0]
        rows.append({"Mode": MODE_LABEL[md], "Sessions": len(g),
                     "Median latency (s)": f"{g['base_med_s'].median():.2f} [{g['base_med_s'].min():.2f}–{g['base_med_s'].max():.2f}]",
                     "p95 (s)": fmt(g["base_p95_s"].median()),
                     "Time <5 s (%)": fmt(100 * g["frac_below_5s"].mean(), 1),
                     "Buffer (s)": fmt(g["base_buf_med_s"].median()),
                     "Height (px)": fmt(g["base_height"].median(), 0),
                     "Decode rate (%)": fmt(100 * g["decode_rate"].min(), 1)})
    write_table(pd.DataFrame(rows), os.path.join(outdir, "table_baseline"),
                "Steady-state source-to-player latency per mode (baseline window of every session). "
                "Median latency: median of per-session medians [range across sessions].")

    rows = []
    for (mi, lv), g in ok.sort_values(["mode_i", "level"]).groupby(["mode_i", "level"]):
        md = g["mode"].iloc[0]
        st = g[g["stalled"]]
        rows.append({"Mode": MODE_LABEL[md], "Outage (s)": f"{lv:g}",
                     "Stalled": f"{len(st)}/{len(g)}",
                     "Buffer at outage (s)": fmt(g["buf_at_impair_s"].median(), 1),
                     "Stall (s)": fmt(st["stall_s"].median()) if len(st) else "0",
                     "Skipped (s)": fmt(st["skipped_s"].median()) if len(st) else "0",
                     "Added delay (s)": fmt(st["latency_jump_s"].median()) if len(st) else "0",
                     "Net. rec. (s)": fmt(g["net_recovery_s"].median()) if "net_recovery_s" in g and lv > 0 else "–",
                     "Lat. rec. (s)": fmt(g["lat_recovery_s"].median()),
                     "Not recovered": int((~g["recovered"]).sum()),
                     "Typical outcome": g["outcome"].mode().iloc[0]})
    write_table(pd.DataFrame(rows), os.path.join(outdir, "table_outage"),
                "Response to a delivery outage, per mode and outage length (medians over sessions; "
                "stall, skipped and added delay over stalled sessions only).")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run_dir")
    a = p.parse_args()
    outdir = os.path.join(a.run_dir, "results")
    os.makedirs(outdir, exist_ok=True)
    rows = []
    for sdir in sorted(glob.glob(os.path.join(a.run_dir, "sessions", "*"))):
        if not os.path.exists(os.path.join(sdir, "meta.json")):
            continue
        try:
            rows.append(session_metrics(load_session(sdir)))
        except Exception as e:
            rows.append({"session": os.path.basename(sdir), "status": f"error: {e!r}"})
            print("ERROR", sdir, e, file=sys.stderr)
    sess = pd.DataFrame(rows)
    sess.to_csv(os.path.join(outdir, "sessions.csv"), index=False)
    print(f"{len(sess)} sessions -> {outdir}/sessions.csv")
    if (sess.get("experiment") == "outage").any():
        summarize(sess[sess["experiment"] == "outage"], outdir)
        print(open(os.path.join(outdir, "table_baseline.md")).read())
        print(open(os.path.join(outdir, "table_outage.md")).read())


if __name__ == "__main__":
    main()
