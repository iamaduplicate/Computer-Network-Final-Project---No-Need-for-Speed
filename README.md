# YouTube Live Benchmark: Quick Start

Run one unlisted YouTube Live session in Normal latency mode with a fixed 720p, 30 fps source and player quality. Windows sends the stream at 3 Mbit/s. Ubuntu observes playback for 300 seconds with no induced outage and writes one row of measurements to `results/sessions.csv`. Allow additional time for stream startup and authorization.

## 1. Set up the Windows sender

Use the same source snapshot on both machines. From the project root in Windows PowerShell, verify that Python and FFmpeg (with libx264) are installed and that FFmpeg is on PATH.

```powershell
ffmpeg -version
ffmpeg -hide_banner -encoders | Select-String libx264
py -m venv .venv-win
.\.venv-win\Scripts\python.exe -m pip install numpy opencv-python-headless
.\.venv-win\Scripts\python.exe .\resolution_pilot\sender\sender_agent.py
```

At the prompts, enter the Windows IP reachable from Ubuntu (for VMware, the reachable Windows adapter address) and a private agent token. Keep the agent running. Allow the Ubuntu viewer host to reach TCP 8765 for agent control and UDP 8766 for clock synchronization on that address.

## 2. Set up the Ubuntu viewer

Use a terminal in the Ubuntu desktop session as the viewer account. The network namespace setup and experiment controller use sudo where needed. Run these commands from the project root.

```bash
sudo apt install -y ffmpeg tcpdump iproute2 iptables curl nodejs python3-venv
python3 -m venv .venv
.venv/bin/python -m pip install -r resolution_pilot/requirements.txt
.venv/bin/python resolution_pilot/tests/test_stamp.py
```

Install Google Chrome so the CDP launcher can find it. Use a YouTube channel with live streaming enabled. Enable YouTube Data API v3 in your Google Cloud project and create a Desktop OAuth client. Save your downloaded credentials as `client_secret.json` in the project root, then authorize the broadcasting account in the browser.

```bash
.venv/bin/python resolution_pilot/orchestrator/yt_api.py auth --client-secrets client_secret.json --token token.json
```

Find the Ubuntu interface used by the default route and replace `enp0s3` below with that interface. Set up the namespace once per boot and check that it can reach YouTube.

```bash
ip route show default
sudo bash resolution_pilot/orchestrator/netns.sh up 1 enp0s3
sudo bash resolution_pilot/orchestrator/netns.sh check 1
```

Create a private configuration from the repository example on first setup. Edit the copy with the settings below.

```bash
umask 077
cp -i teammate_handoff/config.teammate.example.yaml config.artifact.local.yaml
chmod 600 config.artifact.local.yaml
whoami
printf '%s\n' "$PWD/.venv/bin/python"
nano config.artifact.local.yaml
```

Set `sender.agent_url` to `http://<WINDOWS_IP>:8765`, `sender.clock_host` to the Windows IP alone, and `sender.token` to the agent token. Set `viewer.user` to your Ubuntu username and `viewer.python` to the absolute path ending in `.venv/bin/python`. Keep `youtube.mode: api` and point `youtube.token` to your OAuth token file. The trial command sets the mode, outage, timing, resolution and single-lane configuration. Keep OAuth files, ingest state and run configurations containing credentials private.

## 3. Run one control session on Ubuntu

Use the Ubuntu desktop terminal and keep the Windows sender running. Preview the plan. Its single row should end in `normal,outage,0`.

```bash
.venv/bin/python resolution_pilot/trial.py config.artifact.local.yaml --height 720 --outage-s 0
```

Run the following command as your Ubuntu desktop user to start the broadcast.

```bash
sudo -v
.venv/bin/python resolution_pilot/trial.py config.artifact.local.yaml --height 720 --outage-s 0 --live
```

The controller starts or reuses Chrome, prepares an ingest stream and opens the watch tab. Select the explicit **720p** quality setting and start playback. When the timestamp and color bar are moving, press **Enter** in the experiment terminal and return the video tab to the foreground. T0 is logged when the viewer is ready and has decoded the timestamp.

## 4. Read the results on Ubuntu

After collection, the trial checks for `block01/DONE`, analyzes the session and prints sampling statistics. At the `Results:` line, copy the run directory path. Enter that path when prompted below.

```bash
read -r -p "Completed run directory: " run
test -f "$run/block01/DONE" && cat "$run/results/sessions.csv"
```

Look for one row with `mode=normal`, `level=0` and `status=ok`. The first 60 seconds are warm-up. The analyzer calculates baseline metrics from the end of warm-up to the 150-second marker. At this marker, playback continues normally.

| Field | What to check |
|---|---|
| `base_height` | The most frequent player height during baseline should be 720. |
| `base_med_s` | Median source-to-player latency in seconds. This should be a numeric measurement and will vary between sessions. |
| `decode_rate` | Fraction of sampled baseline frames with a readable timestamp. A value of 1.0 means all sampled timestamps decoded. |
| `base_stalls` | Number of baseline frame gaps exceeding 0.5 seconds. A control can still experience a natural playback or sampling gap. |

Check the sampling output as well. Look for decoded frames in each reported time window and a playback height of 720. A high decode rate can coexist with missing windows.

To repeat the analysis on the same recording, use the run path selected above:

```bash
.venv/bin/python resolution_pilot/analysis/analyze.py "$run" &&
  .venv/bin/python resolution_pilot/multimode_cdp/check_sampling.py "$run"
```

If the analyzer reports a permission error reading the capture, repeat its command with `sudo .venv/bin/python`. If collection failed before `DONE`, inspect `orchestrator.log` and `sessions/*/viewer.stdout.log` in the failed run directory.

## 5. Generate the figures from the published measurements

You can run this analysis offline after installing the dependencies. It reads the checked-in measurements and requires no YouTube credentials, sender, or live session. From the repository root on Ubuntu, use the Python environment from the Quick Start:

```bash
.venv/bin/python -m pip install numpy pandas matplotlib
.venv/bin/python plotting/make_all.py plotting/en.csv figures/paper
.venv/bin/python plotting/make_all.py plotting/en.csv figures/slides --theme slides
```

Each command writes seven figures in both PDF and PNG format. To generate only the buffer-deficit figure, append `--only rule` to either command. See the [figure index](plotting/README.md) for output names and modules.

The input table, `plotting/en.csv`, contains the 60 fixed-quality sessions. The buffer-deficit comparison also draws on six Auto-quality or overseas-sender outage observations stored in `EXTRA` in `plotting/common.py`. The plotting commands read the published dataset directly. Running a new live trial produces a separate per-session CSV.

The figures cover baseline latency and buffer, stalls during 16-second outages, the buffer-deficit model, delay added during a freeze, latency after playback resumes, recovery time, and baseline time below five seconds. The presentation combines some panels and includes a separate experimental-design diagram. Output numbering follows the plotting scripts.

Two details matter when interpreting these plots. The before/after plot estimates latency at resume by adding the measured delay increase to baseline latency. For sessions that did not recover, the recovery plot uses the nominal observation window derived from the session schedule and effective outage duration. An arrow indicates that recovery was not observed within that window.
