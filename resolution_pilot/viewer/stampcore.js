// Pure decoding functions, mirrored from common/stamp.py.
// Loaded into the page before probe.js; also require()-able from node for tests.
var YTB_STAMP = (function () {
  const SAMPLE = 8;

  function crc16(bytes) {
    let c = 0xFFFF;
    for (const b of bytes) {
      c ^= b << 8;
      for (let i = 0; i < 8; i++) c = (c & 0x8000) ? ((c << 1) ^ 0x1021) & 0xFFFF : (c << 1) & 0xFFFF;
    }
    return c;
  }

  // data: RGBA array of size (cols*8) x ((rows+1)*8)
  function decodeRegion(data, cols, rows, minContrast) {
    const W = cols * SAMPLE;
    const cell = (r, c) => {
      let s = 0;
      for (let y = 2; y < 6; y++) for (let x = 2; x < 6; x++) {
        const i = ((r * SAMPLE + y) * W + c * SAMPLE + x) * 4;
        s += data[i] + data[i + 1] + data[i + 2];
      }
      return s / 48;
    };
    let w = 0, b = 0;
    for (let c = 0; c < cols; c++) { if (c % 2 === 0) w += cell(rows, c); else b += cell(rows, c); }
    w /= cols / 2; b /= cols / 2;
    if (w - b < (minContrast || 40)) return null;
    const thr = (w + b) / 2;
    let ts = 0, crc = 0;
    for (let i = 0; i < 64; i++) {
      const bit = cell(Math.floor(i / cols), i % cols) > thr ? 1 : 0;
      if (i < 48) ts = ts * 2 + bit; else crc = crc * 2 + bit;
    }
    const bytes = [];
    for (let k = 5; k >= 0; k--) bytes.push(Math.floor(ts / Math.pow(2, 8 * k)) % 256);
    return crc16(bytes) === crc ? ts : null;
  }

  return { SAMPLE, crc16, decodeRegion };
})();
if (typeof module !== 'undefined') module.exports = YTB_STAMP;
