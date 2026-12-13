// Injected into the YouTube watch page after stampcore.js.
// Everything is kept in memory and drained by viewer.py once per second.
// All times are viewer wall-clock epoch ms.
(cfg) => {
  if (window.__ytb) return 'already-installed';
  const L = cfg.layout, S = YTB_STAMP;
  const st = { frames: [], player: [], events: [], sfn: [], nFrames: 0, nOk: 0, firstOk: null, video: null, err: null };
  const t0 = performance.timeOrigin;
  const cv = document.createElement('canvas');
  cv.width = L.cols * S.SAMPLE; cv.height = (L.rows + 1) * S.SAMPLE;
  const ctx = cv.getContext('2d', { willReadFrequently: true });

  function decode(v) {
    const vw = v.videoWidth, vh = v.videoHeight;
    if (!vw || !vh) return null;
    ctx.drawImage(v, L.x0 * vw, L.y0 * vh, L.w * vw, L.h * vh, 0, 0, cv.width, cv.height);
    return S.decodeRegion(ctx.getImageData(0, 0, cv.width, cv.height).data, L.cols, L.rows);
  }

  function onFrame(now, md) {
    const v = st.video;
    if (!v) return;
    st.nFrames++;
    let ts = null;
    if (st.nFrames % cfg.decodeEvery === 0) {
      try { ts = decode(v); } catch (e) { st.err = String(e); }
    }
    if (ts !== null) { st.nOk++; if (!st.firstOk) st.firstOk = Date.now(); }
    // w: when the frame is expected to be visible; ts: source timestamp (null if not decoded)
    st.frames.push({ w: +(t0 + md.expectedDisplayTime).toFixed(1), mt: md.mediaTime,
                     pf: md.presentedFrames, ts: ts, fw: md.width, fh: md.height });
    v.requestVideoFrameCallback(onFrame);
  }

  const EVENTS = ['waiting', 'playing', 'stalled', 'seeking', 'seeked', 'ratechange', 'resize',
                  'pause', 'play', 'ended', 'emptied', 'error', 'canplay'];
  function attach(v) {
    st.video = v;
    st.events.push({ w: Date.now(), type: 'attach', ct: v.currentTime });
    EVENTS.forEach(e => v.addEventListener(e, () => st.events.push(
      { w: Date.now(), type: e, ct: v.currentTime, rate: v.playbackRate, h: v.videoHeight })));
    v.requestVideoFrameCallback(onFrame);
  }
  const find = () => document.querySelector('video.html5-main-video') || document.querySelector('video');

  setInterval(() => {
    const cur = find();
    if (cur && cur !== st.video) { if (st.video) st.events.push({ w: Date.now(), type: 'video_replaced' }); attach(cur); }
    const v = st.video;
    if (!v) return;
    let buf = null; const b = v.buffered;
    for (let i = 0; i < b.length; i++)
      if (b.start(i) <= v.currentTime + 0.1 && b.end(i) >= v.currentTime) buf = b.end(i) - v.currentTime;
    const q = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality() : {};
    st.player.push({ w: Date.now(), ct: v.currentTime, buf: buf, rate: v.playbackRate,
                     vw: v.videoWidth, vh: v.videoHeight, dropped: q.droppedVideoFrames,
                     total: q.totalVideoFrames, paused: v.paused, rs: v.readyState,
                     bend: b.length ? b.end(b.length - 1) : null });
  }, cfg.pollMs);

  // YouTube's own view (undocumented API; best effort, used only as a cross-check)
  setInterval(() => {
    const mp = document.getElementById('movie_player');
    try { if (mp && mp.getStatsForNerds) st.sfn.push({ w: Date.now(), q: mp.getPlaybackQuality && mp.getPlaybackQuality(), s: mp.getStatsForNerds() }); }
    catch (e) { st.err = String(e); }
  }, cfg.sfnMs);

  window.__ytb = {
    drain() {
      const out = { frames: st.frames, player: st.player, events: st.events, sfn: st.sfn,
                    nFrames: st.nFrames, nOk: st.nOk, firstOk: st.firstOk, err: st.err };
      st.frames = []; st.player = []; st.events = []; st.sfn = [];
      return out;
    }
  };
  return 'installed';
}
