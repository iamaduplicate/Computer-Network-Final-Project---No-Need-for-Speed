"""Viewer: opens a YouTube Live watch page in Chrome and logs per-frame
timestamps, player state, events and Stats for Nerds to JSONL.

Normally launched by the orchestrator inside a network namespace, but it
runs standalone too (useful for the pilot):

  xvfb-run -a python viewer.py --url https://www.youtube.com/watch?v=VIDEO_ID --out runs/manual --duration 300
"""
import argparse, json, os, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common.stamp import LAYOUT  # noqa: E402
from common.video_format import FRAME_SIZES  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
QUALITY_LABEL = {"hd1080": "1080p", "hd720": "720p", "large": "480p", "medium": "360p"}


def log(out, msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with open(os.path.join(out, "viewer.log"), "a") as f:
        f.write(line + "\n")


def dismiss_consent(page):
    for label in ["Accept all", "Reject all", "I agree"]:
        try:
            page.get_by_role("button", name=label).first.click(timeout=2000)
            return label
        except Exception:
            pass
    return None


def set_quality(page, q, out):
    """Pin playback quality (disables automatic switching). Player API first, menu as fallback."""
    r = page.evaluate("""q => { const mp = document.getElementById('movie_player');
        if (!mp) return 'no-player';
        try { if (mp.setPlaybackQualityRange) mp.setPlaybackQualityRange(q, q);
              if (mp.setPlaybackQuality) mp.setPlaybackQuality(q);
              return 'api:' + (mp.getPlaybackQuality ? mp.getPlaybackQuality() : '?'); }
        catch (e) { return 'err:' + e; } }""", q)
    log(out, f"set_quality api -> {r}")
    time.sleep(8)
    h = page.evaluate("() => { const v = document.querySelector('video'); return v ? v.videoHeight : 0; }")
    want = int(QUALITY_LABEL.get(q, "720p")[:-1])
    if h == want:
        return f"{r}; videoHeight={h}"
    try:  # UI fallback: Settings -> Quality -> 720p
        page.hover("#movie_player", timeout=3000)
        page.click(".ytp-settings-button", timeout=3000)
        page.locator(".ytp-menuitem", has_text="Quality").first.click(timeout=3000)
        page.locator(".ytp-menuitem", has_text=QUALITY_LABEL.get(q, "720p")).first.click(timeout=3000)
        time.sleep(8)
        h = page.evaluate("() => document.querySelector('video').videoHeight")
        return f"{r}; menu; videoHeight={h}"
    except Exception as e:
        return f"{r}; menu-failed:{e}; videoHeight={h}"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--duration", type=float, default=600, help="seconds after page load")
    p.add_argument("--stop-file", default=None, help="exit early when this file appears")
    p.add_argument("--quality", default="hd720", help="hd720 | auto")
    p.add_argument("--channel", default="chrome", help="'chrome' = installed Google Chrome; '' = Playwright Chromium")
    p.add_argument("--headless", action="store_true")
    p.add_argument("--decode-every", type=int, default=1)
    p.add_argument("--poll-ms", type=int, default=250)
    p.add_argument("--sfn-ms", type=int, default=1000)
    # MULTILANE_CDP_SUPPORT
    p.add_argument("--cdp-url", default="http://127.0.0.1:9222")
    p.add_argument("--cdp-height", type=int, choices=FRAME_SIZES, default=720,
                   help="Manually select this playback height in the visible CDP tab")
    p.add_argument("--quality-confirm-file", help="Controller marker after the operator selects fixed quality")
    a = p.parse_args()
    os.makedirs(a.out, exist_ok=True)

    files = {k: open(os.path.join(a.out, f"{k}.jsonl"), "a") for k in ["frames", "player", "events", "sfn"]}
    core = open(os.path.join(HERE, "stampcore.js")).read()
    install_core = "() => {\n" + core + "\nwindow.YTB_STAMP = YTB_STAMP; return true; }"
    probe_fn = "\n".join(l for l in open(os.path.join(HERE, "probe.js")).read().splitlines()
                         if not l.startswith("//"))
    cfg = {"layout": LAYOUT, "decodeEvery": a.decode_every, "pollMs": a.poll_ms, "sfnMs": a.sfn_ms}
    meta = {"url": a.url, "quality_req": a.quality, "start_ms": int(time.time() * 1000)}

    with sync_playwright() as pw:
        # CDP_VIEWER_SUPPORT: reuse the manually launched lane-1 Chrome.
        external_browser = a.channel == "cdp"
        if external_browser:
            browser = pw.chromium.connect_over_cdp(a.cdp_url)
            if not browser.contexts:
                raise RuntimeError("CDP Chrome has no browser context")
            page = browser.contexts[0].new_page()
            meta["browser_version"] = browser.version
            meta["connection"] = "cdp"
            meta["cdp_url"] = a.cdp_url
        else:
            browser = pw.chromium.launch(
                channel=a.channel or None, headless=a.headless,
                args=["--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling",
                      "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows",
                      "--mute-audio"])
            meta["browser_version"] = browser.version
            page = browser.new_context(viewport={"width": 1600, "height": 1000}, locale="en-US").new_page()
            def record_response(response):
                if response.status >= 400:
                    url = response.url.split("?")[0]
                    log(a.out, f"HTTP ERROR {response.status} {url}")

            def record_failure(request):
                url = request.url.split("?")[0]
                log(a.out, f"REQUEST FAILED {request.failure} {url}")

            page.on("response", record_response)
            page.on("requestfailed", record_failure)
        page.goto(a.url, wait_until="domcontentloaded", timeout=60000)
        meta["consent"] = dismiss_consent(page)
        page.wait_for_selector("video", timeout=90000)
        page.evaluate("() => { const v = document.querySelector('video'); v.muted = true; v.play().catch(()=>{}); }")
        if external_browser:
            page.bring_to_front()
            meta["target_height"] = a.cdp_height
            log(a.out, f"CDP: select {a.cdp_height}p manually and keep this tab visible")
            if a.quality_confirm_file:
                deadline = time.monotonic() + a.duration
                while not os.path.exists(a.quality_confirm_file):
                    if time.monotonic() >= deadline or (a.stop_file and os.path.exists(a.stop_file)):
                        raise RuntimeError("Fixed playback quality was not confirmed before the trial stopped")
                    time.sleep(0.25)
            page.wait_for_function(
                "height => { const v = document.querySelector('video.html5-main-video') "
                "|| document.querySelector('video'); "
                "return v && v.videoHeight === height && !v.paused && v.readyState >= 3; }",
                arg=a.cdp_height, timeout=120000,
            )
        page.evaluate(install_core)               # defines window.YTB_STAMP (CDP bypasses page CSP)
        log(a.out, "probe: " + page.evaluate(probe_fn, cfg))
        if external_browser:
            meta["quality_set"] = f"manual:{a.cdp_height}p"
        else:
            meta["quality_set"] = set_quality(page, a.quality, a.out) if a.quality != "auto" else "auto"
        log(a.out, f"quality: {meta['quality_set']}")

        t_end = time.time() + a.duration
        ready_written = False
        last_report = 0
        while time.time() < t_end and not (a.stop_file and os.path.exists(a.stop_file)):
            time.sleep(1.0)
            try:
                d = page.evaluate("() => window.__ytb.drain()")
            except Exception as e:
                log(a.out, f"drain failed: {e}")
                continue
            for k in ["frames", "player", "events", "sfn"]:
                for row in d[k]:
                    files[k].write(json.dumps(row) + "\n")
                files[k].flush()
            first_ok = d["firstOk"]
            if external_browser and not ready_written:
                first_ok = next((r["w"] for r in d["frames"]
                                 if r.get("ts") is not None and r.get("fh") == a.cdp_height), None)
            if first_ok is not None and not ready_written:
                with open(os.path.join(a.out, "ready.json"), "w") as f:
                    json.dump({"first_ok_ms": first_ok,
                               "target_height": a.cdp_height if external_browser else None}, f)
                ready_written = True
                log(a.out, "first timestamp decoded -> ready")
            if time.time() - last_report > 30:
                log(a.out, f"frames={d['nFrames']} decoded={d['nOk']} err={d['err']}")
                if d["player"] and d["player"][-1].get("rs") == 0:
                    try:
                        page.screenshot(path=os.path.join(a.out, "player-empty.png"))
                        text = page.locator("body").inner_text(timeout=5000)
                        log(a.out, "EMPTY PLAYER PAGE: " + text[:6000])
                    except Exception as e:
                        log(a.out, f"page capture failed: {e}")
                last_report = time.time()
        meta["end_ms"] = int(time.time() * 1000)
        if external_browser:
            page.close()
        else:
            browser.close()
    with open(os.path.join(a.out, "viewer_meta.json"), "w") as f:
        json.dump(meta, f, indent=2)


if __name__ == "__main__":
    main()
