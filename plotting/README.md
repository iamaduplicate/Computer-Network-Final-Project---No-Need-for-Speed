# YouTube Live latency-mode figures

Scripts for seven result figures. Run the commands below from the plotting directory.

```
pip install numpy pandas matplotlib
python make_all.py en.csv figures/                 # paper: 8 pt, ACM widths, PDF + PNG
python make_all.py en.csv slides/ --theme slides   # slides: larger text, deck background
python make_all.py en.csv figures/ --only rule     # one figure
```

| Output | Module | Shows |
|---|---|---|
| fig1_latency_buffer | fig_latency_buffer.py | Baseline latency and buffer per trial, by mode |
| fig2_stalls_16s | fig_stalls.py | Buffer at onset vs 16 s outage, who stalled, stall length |
| fig3_buffer_rule | fig_buffer_rule.py | Stall vs buffer deficit, restart overhead per mode |
| fig4_freeze_delay | fig_freeze_delay.py | Added delay at resume vs stall duration |
| fig5_before_after | fig_before_after.py | Baseline latency and estimated latency at resume |
| fig6_recovery | fig_recovery.py | Time to return to baseline, censored using the nominal observation window |
| fig7_below_5s | fig_below5.py | Share of baseline below 5 s, Low and Ultra-low |

`common.py` holds data loading, the derived quantities (effective outage,
buffer deficit, restart overhead), the palette, both themes and shared helpers.
Every figure module exposes one function, `plot(data) -> Figure`. To add a
figure, write a module with `plot` and add one line to `FIGURES` in `make_all.py`.

The six Auto and overseas outages are not in en.csv. They are hard-coded as
`EXTRA` in `common.py` from the report tables.
