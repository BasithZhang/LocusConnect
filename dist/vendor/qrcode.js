/*!
 * qrcode.js: a small QR Code encoder (ISO/IEC 18004) for the LocusConnect attendee demo.
 * Byte mode (UTF-8), error correction L or M, versions 1-10 (up to 213 bytes at M), automatic mask selection.
 *
 * MIT License
 *
 * Copyright (c) 2026 LocusConnect Group 9
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
 * documentation files (the "Software"), to deal in the Software without restriction, including without limitation
 * the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and
 * to permit persons to whom the Software is furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all copies or substantial portions
 * of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
 * THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
 * CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
 * IN THE SOFTWARE.
 *
 * API: QRCode.encode(text, {ecl: 'L'|'M', mask: -1..7}) -> {version, size, ecl, mask, modules: boolean[y][x]}
 *      QRCode.toSvg(text, {ecl, border: 4, dark: '#000', light: '#fff'}) -> an <svg> string (1 user unit per module)
 */
(function (global) {
  'use strict';

  // per version 1..10 (index 0 unused): error-correction codewords per block, and number of blocks
  const ECC_PER_BLOCK = {
    L: [0, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18],
    M: [0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26],
  };
  const NUM_BLOCKS = {
    L: [0, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4],
    M: [0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5],
  };
  const ECL_BITS = { L: 1, M: 0 };
  const MAX_VERSION = 10;

  // ---- GF(256) with the QR polynomial x^8 + x^4 + x^3 + x^2 + 1
  const EXP = new Uint8Array(512), LOG = new Uint8Array(256);
  (function () {
    let x = 1;
    for (let i = 0; i < 255; i++) {
      EXP[i] = x; LOG[x] = i;
      x <<= 1;
      if (x & 0x100) x ^= 0x11D;
    }
    for (let i = 255; i < 512; i++) EXP[i] = EXP[i - 255];
  })();
  const mul = (a, b) => (a === 0 || b === 0) ? 0 : EXP[LOG[a] + LOG[b]];

  // generator polynomial (x - a^0)(x - a^1)...(x - a^(n-1)), highest coefficient (1) dropped
  function rsDivisor(degree) {
    const res = new Uint8Array(degree);
    res[degree - 1] = 1;
    let root = 1;
    for (let i = 0; i < degree; i++) {
      for (let j = 0; j < degree; j++) {
        res[j] = mul(res[j], root);
        if (j + 1 < degree) res[j] ^= res[j + 1];
      }
      root = mul(root, 2);
    }
    return res;
  }
  function rsRemainder(data, divisor) {
    const res = new Uint8Array(divisor.length);
    for (const b of data) {
      const factor = b ^ res[0];
      res.copyWithin(0, 1);
      res[res.length - 1] = 0;
      for (let i = 0; i < res.length; i++) res[i] ^= mul(divisor[i], factor);
    }
    return res;
  }

  function rawDataModules(ver) {
    let result = (16 * ver + 128) * ver + 64;
    if (ver >= 2) {
      const numAlign = Math.floor(ver / 7) + 2;
      result -= (25 * numAlign - 10) * numAlign - 55;
      if (ver >= 7) result -= 36;
    }
    return result;
  }
  const rawCodewords = ver => Math.floor(rawDataModules(ver) / 8);
  const dataCodewords = (ver, ecl) => rawCodewords(ver) - ECC_PER_BLOCK[ecl][ver] * NUM_BLOCKS[ecl][ver];

  function alignmentPositions(ver, size) {
    if (ver === 1) return [];
    const numAlign = Math.floor(ver / 7) + 2;
    const step = Math.ceil((ver * 4 + 4) / (numAlign * 2 - 2)) * 2;
    const res = [6];
    for (let pos = size - 7; res.length < numAlign; pos -= step) res.splice(1, 0, pos);
    return res;
  }

  function utf8(text) {
    if (typeof TextEncoder !== 'undefined') return Array.from(new TextEncoder().encode(text));
    return Array.from(unescape(encodeURIComponent(text)), c => c.charCodeAt(0));
  }

  // ---- data codewords: byte mode segment, terminator, padding, then RS blocks interleaved
  function buildCodewords(bytes, ver, ecl) {
    const bits = [];
    const put = (val, len) => { for (let i = len - 1; i >= 0; i--) bits.push((val >>> i) & 1); };
    put(4, 4);                                       // mode indicator: byte
    put(bytes.length, ver <= 9 ? 8 : 16);            // character count
    for (const b of bytes) put(b, 8);
    const capacity = dataCodewords(ver, ecl) * 8;
    put(0, Math.min(4, capacity - bits.length));     // terminator
    put(0, (8 - bits.length % 8) % 8);               // to a byte boundary
    for (let pad = 0xEC; bits.length < capacity; pad ^= 0xEC ^ 0x11) put(pad, 8);
    const data = [];
    for (let i = 0; i < bits.length; i += 8) {
      let v = 0;
      for (let j = 0; j < 8; j++) v = (v << 1) | bits[i + j];
      data.push(v);
    }

    const numBlocks = NUM_BLOCKS[ecl][ver], eccLen = ECC_PER_BLOCK[ecl][ver];
    const raw = rawCodewords(ver);
    const numShort = numBlocks - raw % numBlocks;
    const shortLen = Math.floor(raw / numBlocks);
    const divisor = rsDivisor(eccLen);
    const blocks = [];
    for (let i = 0, k = 0; i < numBlocks; i++) {
      const dat = data.slice(k, k + shortLen - eccLen + (i < numShort ? 0 : 1));
      k += dat.length;
      const ecc = rsRemainder(dat, divisor);
      if (i < numShort) dat.push(0);                 // placeholder, skipped when interleaving
      blocks.push(dat.concat(Array.from(ecc)));
    }
    const out = [];
    for (let i = 0; i < blocks[0].length; i++) {
      blocks.forEach((blk, j) => {
        if (i !== shortLen - eccLen || j >= numShort) out.push(blk[i]);
      });
    }
    return out;
  }

  // ---- the symbol
  function Grid(ver) {
    const size = ver * 4 + 17;
    this.ver = ver; this.size = size;
    this.m = Array.from({ length: size }, () => new Array(size).fill(false));
    this.fn = Array.from({ length: size }, () => new Array(size).fill(false));
  }
  Grid.prototype.set = function (x, y, dark) { this.m[y][x] = !!dark; this.fn[y][x] = true; };

  function drawFunctionPatterns(g) {
    const size = g.size;
    for (let i = 0; i < size; i++) { g.set(6, i, i % 2 === 0); g.set(i, 6, i % 2 === 0); }   // timing
    const finder = (cx, cy) => {
      for (let dy = -4; dy <= 4; dy++) {
        for (let dx = -4; dx <= 4; dx++) {
          const x = cx + dx, y = cy + dy;
          if (x < 0 || y < 0 || x >= size || y >= size) continue;
          const d = Math.max(Math.abs(dx), Math.abs(dy));
          g.set(x, y, d !== 2 && d !== 4);
        }
      }
    };
    finder(3, 3); finder(size - 4, 3); finder(3, size - 4);
    const al = alignmentPositions(g.ver, size), n = al.length;
    for (let i = 0; i < n; i++) {
      for (let j = 0; j < n; j++) {
        if ((i === 0 && j === 0) || (i === 0 && j === n - 1) || (i === n - 1 && j === 0)) continue;
        for (let dy = -2; dy <= 2; dy++) {
          for (let dx = -2; dx <= 2; dx++) g.set(al[i] + dx, al[j] + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
        }
      }
    }
    drawFormat(g, 'M', 0);                           // reserve the format areas (overwritten later)
    if (g.ver >= 7) {
      let rem = g.ver;
      for (let i = 0; i < 12; i++) rem = (rem << 1) ^ ((rem >>> 11) * 0x1F25);
      const bits = (g.ver << 12) | rem;
      for (let i = 0; i < 18; i++) {
        const bit = (bits >>> i) & 1, a = size - 11 + i % 3, b = Math.floor(i / 3);
        g.set(a, b, bit); g.set(b, a, bit);
      }
    }
  }

  function drawFormat(g, ecl, mask) {
    const data = (ECL_BITS[ecl] << 3) | mask;
    let rem = data;
    for (let i = 0; i < 10; i++) rem = (rem << 1) ^ ((rem >>> 9) * 0x537);
    const bits = ((data << 10) | rem) ^ 0x5412;
    const bit = i => (bits >>> i) & 1;
    const size = g.size;
    for (let i = 0; i <= 5; i++) g.set(8, i, bit(i));
    g.set(8, 7, bit(6)); g.set(8, 8, bit(7)); g.set(7, 8, bit(8));
    for (let i = 9; i < 15; i++) g.set(14 - i, 8, bit(i));
    for (let i = 0; i < 8; i++) g.set(size - 1 - i, 8, bit(i));
    for (let i = 8; i < 15; i++) g.set(8, size - 15 + i, bit(i));
    g.set(8, size - 8, true);                        // the dark module
  }

  function drawCodewords(g, data) {
    const size = g.size;
    let i = 0;
    for (let right = size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;                    // skip the vertical timing column
      for (let vert = 0; vert < size; vert++) {
        for (let j = 0; j < 2; j++) {
          const x = right - j;
          const upward = ((right + 1) & 2) === 0;
          const y = upward ? size - 1 - vert : vert;
          if (!g.fn[y][x] && i < data.length * 8) {
            g.m[y][x] = ((data[i >>> 3] >>> (7 - (i & 7))) & 1) === 1;
            i++;
          }                                          // remainder bits stay light (false)
        }
      }
    }
  }

  const MASKS = [
    (x, y) => (x + y) % 2 === 0,
    (x, y) => y % 2 === 0,
    (x, y) => x % 3 === 0,
    (x, y) => (x + y) % 3 === 0,
    (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0,
    (x, y) => (x * y) % 2 + (x * y) % 3 === 0,
    (x, y) => ((x * y) % 2 + (x * y) % 3) % 2 === 0,
    (x, y) => ((x + y) % 2 + (x * y) % 3) % 2 === 0,
  ];
  function applyMask(g, mask) {
    const f = MASKS[mask];
    for (let y = 0; y < g.size; y++) {
      for (let x = 0; x < g.size; x++) if (!g.fn[y][x] && f(x, y)) g.m[y][x] = !g.m[y][x];
    }
  }

  // penalty score (ISO/IEC 18004 section 7.8.3): runs, 2x2 blocks, finder-like patterns, dark balance
  function penalty(g) {
    const size = g.size, m = g.m;
    let score = 0, dark = 0;
    const lineScore = get => {
      let s = 0, run = 0, prev = null;
      for (let i = 0; i < size; i++) {
        const v = get(i);
        if (v === prev) run++;
        else { if (run >= 5) s += 3 + run - 5; run = 1; prev = v; }
      }
      if (run >= 5) s += 3 + run - 5;
      const at = i => (i < 0 || i >= size) ? false : get(i);
      for (let i = -4; i < size; i++) {             // 1:1:3:1:1 with 4 light modules on one side
        if (at(i + 4) && !at(i + 5) && at(i + 6) && at(i + 7) && at(i + 8) && !at(i + 9) && at(i + 10)) {
          const before = !at(i) && !at(i + 1) && !at(i + 2) && !at(i + 3);
          const after = !at(i + 11) && !at(i + 12) && !at(i + 13) && !at(i + 14);
          if (before) s += 40;
          if (after) s += 40;
        }
      }
      return s;
    };
    for (let y = 0; y < size; y++) score += lineScore(x => m[y][x]);
    for (let x = 0; x < size; x++) score += lineScore(y => m[y][x]);
    for (let y = 0; y < size - 1; y++) {
      for (let x = 0; x < size - 1; x++) {
        const c = m[y][x];
        if (c === m[y][x + 1] && c === m[y + 1][x] && c === m[y + 1][x + 1]) score += 3;
      }
    }
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (m[y][x]) dark++;
    const total = size * size;
    score += (Math.ceil(Math.abs(dark * 20 - total * 10) / total) - 1) * 10;
    return score;
  }

  function encode(text, opts) {
    const o = opts || {};
    const ecl = o.ecl === 'L' ? 'L' : 'M';
    const bytes = utf8(String(text));
    let ver = 1;
    for (; ver <= MAX_VERSION; ver++) {
      const countBits = ver <= 9 ? 8 : 16;
      if (4 + countBits + bytes.length * 8 <= dataCodewords(ver, ecl) * 8) break;
    }
    if (ver > MAX_VERSION) throw new RangeError('Text too long for a version 1-10 QR code');
    if (typeof o.minVersion === 'number' && o.minVersion > ver && o.minVersion <= MAX_VERSION) ver = o.minVersion;
    const data = buildCodewords(bytes, ver, ecl);
    const g = new Grid(ver);
    drawFunctionPatterns(g);
    drawCodewords(g, data);

    let mask = typeof o.mask === 'number' && o.mask >= 0 && o.mask <= 7 ? o.mask : -1;
    if (mask < 0) {
      let best = Infinity;
      for (let k = 0; k < 8; k++) {
        applyMask(g, k); drawFormat(g, ecl, k);
        const p = penalty(g);
        if (p < best) { best = p; mask = k; }
        applyMask(g, k);                             // XOR again undoes it
      }
    }
    applyMask(g, mask);
    drawFormat(g, ecl, mask);
    return { version: ver, size: g.size, ecl, mask, modules: g.m };
  }

  function toSvg(text, opts) {
    const o = opts || {};
    const q = encode(text, o);
    const border = typeof o.border === 'number' ? o.border : 4;
    const dim = q.size + border * 2;
    let d = '';
    for (let y = 0; y < q.size; y++) {
      for (let x = 0; x < q.size; x++) if (q.modules[y][x]) d += 'M' + (x + border) + ' ' + (y + border) + 'h1v1h-1z';
    }
    const attr = s => String(s).replace(/[^#0-9a-zA-Z(),.% ]/g, '');
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + dim + ' ' + dim + '" shape-rendering="crispEdges">' +
      '<rect width="100%" height="100%" fill="' + attr(o.light || '#fff') + '"/>' +
      '<path d="' + d + '" fill="' + attr(o.dark || '#000') + '"/></svg>';
  }

  global.QRCode = { encode, toSvg };
})(typeof window !== 'undefined' ? window : this);
