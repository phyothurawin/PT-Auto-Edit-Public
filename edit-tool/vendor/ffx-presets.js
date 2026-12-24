/* ffx-presets.js: reusable motion preset parameters.
 * Preset parameters are defined below.
 * Seek-safe: every motion is a pure function of timeline progress (no random, no Date, no accumulation).
 * Load once in index.html:  <script src="assets/ffx-presets.js"></script>   then:   FFX.rightLeft(tl, el, at, opts)
 */
(function () {
  const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));

  // After Effects temporal ease -> easing function. AE stores "influence" (%) at each keyframe handle:
  // first key OUT influence p, second key IN influence q  =>  cubic-bezier(p, 0, 1 - q, 1)   (speed 0 on both ends = Easy Ease)
  function bez(x1, y1, x2, y2) {
    const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx, cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
    const X = (t) => ((ax * t + bx) * t + cx) * t, Y = (t) => ((ay * t + by) * t + cy) * t, dX = (t) => (3 * ax * t + 2 * bx) * t + cx;
    return (x) => {
      if (x <= 0) return 0; if (x >= 1) return 1;
      let t = x;
      for (let i = 0; i < 8; i++) { const e = X(t) - x; if (Math.abs(e) < 1e-6) break; const d = dX(t); if (Math.abs(d) < 1e-6) break; t -= e / d; }
      if (Math.abs(X(t) - x) > 1e-5) { let lo = 0, hi = 1; t = x; for (let i = 0; i < 40; i++) { if (X(t) < x) lo = t; else hi = t; t = (lo + hi) / 2; } }
      return Y(t);
    };
  }
  const aeEase = (p, q) => bez(p, 0, 1 - q, 1);
  const EASE = {
    slide: aeEase(0.75, 0.75),     // right left text: range Start 50->100 and Animator 2 position 100->0 (0.8 s)
    pop: aeEase(0.90, 0.83),       // Pop Up: scale 0 -> 100 (0.8 s)
    eclipse: aeEase(0.14, 1.00),   // eclipse path: circle size 0 -> 4235 (2.883 s)
    linear: (x) => clamp(x),
  };

  const fontScale = (el) => (parseFloat(getComputedStyle(el).fontSize) || 120) / 120;   // AE test text was 120 px: distances scale with the real font size

  // run fn(progress) from `at` for `dur` seconds; progress is eased by `ease`. Pure function of timeline time.
  function drive(tl, at, dur, fn, ease) {
    const o = { p: 0 };
    tl.fromTo(o, { p: 0 }, { p: 1, duration: dur, ease: 'none', immediateRender: false, onUpdate: () => fn((ease || EASE.linear)(o.p)) }, at);
  }

  // split text into spans. by: 'chars' (spaces count, like AE "Characters"), 'words'
  function split(el, by) {
    if (el._motionUnits) return el._motionUnits[by];
    const text = el.textContent; el.textContent = '';
    const units = [];
    const mk = (s) => { const sp = document.createElement('span'); sp.style.cssText = 'display:inline-block;white-space:pre'; sp.textContent = s; el.appendChild(sp); return sp; };
    if (by === 'words') text.split(/(\s+)/).forEach((tok) => { if (!tok) return; const sp = mk(tok); if (!/^\s+$/.test(tok)) units.push(sp); });
    else [...text].forEach((ch) => units.push(mk(ch)));
    return units;
  }

  // AE Range Selector -> per-unit amount 0..1. o: {start,end,offset (all %), shape 1 square|2 ramp up|3 ramp down|4 triangle, smooth %, easeHigh}
  function amounts(n, o) {
    const s = (o.start == null ? 0 : o.start) + (o.offset || 0), e = (o.end == null ? 100 : o.end) + (o.offset || 0);
    const w = Math.max(1e-6, ((o.smooth == null ? 100 : o.smooth) / 100) * (100 / n));
    return Array.from({ length: n }, (_, i) => {
      const c = ((i + 0.5) / n) * 100;
      const shape = o.shape || 1;
      if (shape === 1) return Math.min(clamp((c - s) / w + 0.5), clamp((e - c) / w + 0.5));
      const t = clamp((c - s) / Math.max(1e-6, e - s));
      if (c < s || c > e) return 0;
      if (shape === 2) return t; if (shape === 3) return 1 - t; return 1 - Math.abs(2 * t - 1);
    });
  }

  // CSS blur(px) from AE "Blurriness". ASSUMPTION: AE blurriness ~ 2 x CSS sigma, so 0.5. Adjust with opts.blurScale by eye.
  const BLUR_K = 0.5;

  const FFX = { bez, aeEase, EASE, split, amounts, drive };

  /* 1. right left text.ffx : 0.8 s. Animator 1 (characters): Start 50->100 (smooth 75), Position +60 px, Opacity 0 for chars in range.
   *    Animator 2 (whole text): Position X 100 -> 0.  Result: text slides in from the right while the second half fades in left to right. */
  FFX.rightLeft = function (tl, el, at = 0, o = {}) {
    const units = split(el, 'chars'), n = units.length, u = (o.u || fontScale(el)), dur = o.dur || 0.8;
    const apply = (p) => {
      const a = amounts(n, { start: 50 + 50 * p, end: 100, smooth: 75 });
      units.forEach((sp, i) => { sp.style.transform = 'translateX(' + (60 * u * a[i] + 100 * u * (1 - p)) + 'px)'; sp.style.opacity = String(1 - a[i]); });
    };
    apply(0); drive(tl, at, dur, apply, EASE.slide);
  };

  const emPx = (el) => parseFloat(getComputedStyle(el).fontSize) || 120;
  const pow4out = (x) => 1 - Math.pow(1 - clamp(x), 4);
  let uid = 0;

  /* 2. Blur and Up text / character up blur text. MEASURED frame by frame from "Blur and up.mp4" (Hello / There, 2160x3840, em about 387 px). The .ffx extraction lost these
   *    animator values (it shows no Position or Opacity), the render does not:
   *    - the whole text rises 0.47 em (181 px) to rest over 0.8 s on the 75/75 ease; check: 90 px left at 0.4 s, 171 px at 0.2 s;
   *    - characters in the range [Start..100] (Start 50 -> 100, smooth 75, same 0.8 s ease) are hidden and sit a further ~0.28 em lower (approximate): letters appear left to right;
   *    - Gaussian blur sigma 0.075 em (29 px) at frame 0 falling LINEAR to 0 at frame 19 (0.633 s). Blurriness 67.7 -> sigma 29 px: k = 0.43 in comp pixels. */
  FFX.blurUp = function (tl, el, at = 0, o = {}) {
    const em = emPx(el), units = split(el, o.by || 'chars'), n = units.length;
    const rise = (o.rise == null ? 0.47 : o.rise) * em, rise2 = (o.rise2 == null ? 0.28 : o.rise2) * em, s0 = (o.sigma == null ? 0.075 : o.sigma) * em;
    const apply = (p) => {
      const a = amounts(n, { start: 50 + 50 * p, end: 100, smooth: 75 });
      units.forEach((sp, i) => { sp.style.transform = 'translateY(' + (rise * (1 - p) + rise2 * a[i]) + 'px)'; sp.style.opacity = String(1 - a[i]); });
    };
    apply(0); drive(tl, at, o.dur || 0.8, apply, EASE.slide);
    el.style.filter = 'blur(' + s0 + 'px)';
    tl.fromTo(el, { filter: 'blur(' + s0 + 'px)' }, { filter: 'blur(0px)', duration: o.blurDur || 0.633, ease: 'none', immediateRender: false }, at);
  };
  FFX.charUpBlur = FFX.blurUp;
  /* 3. Blur and wide up text.ffx : same, words instead of characters, blurriness 107.6 instead of 67.7 so sigma 0.119 em (scaled by the ratio; not measured separately). */
  FFX.blurWideUp = function (tl, el, at = 0, o = {}) { FFX.blurUp(tl, el, at, Object.assign({ by: 'words', sigma: 0.119 }, o)); };

  /* 4. chroma text reveal. MEASURED from "Chroma Reveal.mp4" (1080x1080, em about 200 px). Text is invisible until 0.23 s, then: opacity 0 -> 1 linear from 0.2 to 0.6 s;
   *    rises 0.43-0.47 em on a strong ease-out (87 px at 0.27 s, 24 px at 0.4 s, 0 at 0.7 s); horizontal blur sigma 0.07 em at 0.133 s falling linear to 0 at 0.833 s (matches the .ffx
   *    Directional Blur 48.8 -> 0); colour dark blue -> green (full green at 0.4 s) -> white by 0.57 s (the .ffx Fill keys: red 0, blue 0.2, green 0.4, white 0.567). */
  const KEYS = [[0, [1, 0, 0]], [0.2, [0, 0.24941, 1]], [0.4, [0.28235, 1, 0]], [0.567, [1, 1, 1]]];
  FFX.chromaReveal = function (tl, el, at = 0, o = {}) {
    const em = emPx(el), id = 'ffx-db-' + (++uid);
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); svg.setAttribute('width', '0'); svg.setAttribute('height', '0'); svg.style.position = 'absolute';
    svg.innerHTML = '<filter id="' + id + '" x="-20%" y="-30%" width="140%" height="160%"><feGaussianBlur stdDeviation="0 0"/></filter>';
    (el.ownerDocument.body || el.parentNode).appendChild(svg);
    const fe = svg.querySelector('feGaussianBlur'); el.style.filter = 'url(#' + id + ')';
    const end = o.endColor || [1, 1, 1], rise = (o.rise == null ? 0.47 : o.rise) * em;
    const col = (t) => {
      if (t >= KEYS[3][0]) return end;
      let i = 0; while (i < 2 && t > KEYS[i + 1][0]) i++;
      const [t0, c0] = KEYS[i], [t1, c1] = KEYS[i + 1], k = clamp((t - t0) / (t1 - t0));
      return c0.map((v, j) => v + (c1[j] - v) * k);
    };
    const dur = 0.85;
    const apply = (p) => {
      const t = p * dur;
      fe.setAttribute('stdDeviation', (0.07 * em * (1 - clamp((t - 0.133) / 0.7))) + ' 0');
      const c = col(t).map((v) => Math.round(clamp(v) * 255)); el.style.color = 'rgb(' + c.join(',') + ')';
      el.style.opacity = String(clamp((t - 0.2) / 0.4));
      el.style.transform = 'translateY(' + (rise * (1 - pow4out((t - 0.24) / 0.5))) + 'px)';
    };
    apply(0); drive(tl, at, dur, apply, EASE.linear);
  };

  /* 5. Pop Up.ffx (object, works on text): Transform scale 0 -> 100 over 0.8 s, ease out influence 90 / in influence 83. */
  FFX.popUp = function (tl, el, at = 0, o = {}) {
    const dur = o.dur || 0.8; el.style.transformOrigin = o.origin || '50% 50%';
    const apply = (p) => { el.style.transform = 'scale(' + p + ')'; };
    apply(0); drive(tl, at, dur, apply, EASE.pop);
  };

  /* 6. eclipse path.ffx (shape): circle size 0 -> 4235 px over 2.883 s, ease out 14 / in 100. Edge: Gaussian blur 103.5 + legacy blur 136.2 (+ turbulent displace 500/20, glow 205/10).
   *    el = a div; we size it as a circle centred in its parent. opts: color, max (px), turbulence (SVG displacement, slow). */
  FFX.eclipse = function (tl, el, at = 0, o = {}) {
    const dur = o.dur || 2.883, max = o.max || 4235 * ((o.canvas || 1920) / 1920);
    const B = Math.sqrt(103.5 * 103.5 + 136.2 * 136.2) * (o.blurScale || BLUR_K) * ((o.canvas || 1920) / 1920);
    Object.assign(el.style, { position: 'absolute', left: '50%', top: '50%', borderRadius: '50%', background: o.color || '#fff', filter: 'blur(' + B + 'px)', transform: 'translate(-50%,-50%) scale(0)' });
    el.style.width = max + 'px'; el.style.height = max + 'px';
    const apply = (p) => { el.style.transform = 'translate(-50%,-50%) scale(' + p + ')'; };
    apply(0); drive(tl, at, dur, apply, EASE.eclipse);
  };

  /* 8. Circle Pixel / Circle Spark (renders, 1920x1920): a ring expanding from the frame centre. MEASURED per frame: inner / outer radius = 10th / 90th percentile of lit pixels.
   *    pixel: ~98 px random blue blocks (58,138,210), 0.03-0.53 s.   spark: halftone red dots, pitch ~30 px, dot ~20 px, (183,5,24), 0.13-0.77 s.
   *    el = an absolutely positioned full-canvas div. opts: k (scale vs 1920, default canvas width/1920). */
  const RING = {
    pixel: { ri: [0, 20, 25, 45, 74, 107, 198, 308, 436, 579, 712, 836, 925, 1050, 1152, 1226, 1263], ro: [0, 168, 186, 230, 282, 354, 466, 596, 721, 879, 968, 1087, 1182, 1247, 1310, 1329, 1338],
      a: [0, 0.36, 0.4, 0.51, 0.91, 0.99, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0.94, 0.41], rgb: [58, 138, 210] },
    spark: { ri: [0, 0, 0, 0, 87, 121, 204, 301, 398, 492, 582, 664, 732, 804, 864, 921, 973, 1025, 1072, 1121, 1156, 1203, 1240, 1301], ro: [0, 0, 0, 0, 279, 362, 448, 554, 660, 760, 832, 906, 971, 1022, 1082, 1141, 1188, 1230, 1262, 1285, 1301, 1316, 1321, 1332],
      a: [0, 0, 0, 0, 0.89, 0.95, 0.96, 0.93, 0.96, 0.98, 0.95, 0.96, 0.97, 0.97, 0.96, 0.94, 0.96, 0.95, 0.95, 0.94, 0.87, 0.71, 0.44, 0.16], rgb: [183, 5, 24] },
  };
  const lerpArr = (arr, f) => { const i = Math.floor(f), a = arr[Math.min(i, arr.length - 1)], b = arr[Math.min(i + 1, arr.length - 1)]; return i >= arr.length - 1 ? 0 : a + (b - a) * (f - i); };
  FFX.ring = function (tl, el, at = 0, o = {}) {
    const kind = o.kind || 'spark', R = RING[kind], k = o.k || ((o.canvas || 1920) / 1920), rgb = (o.rgb || R.rgb).join(','), size = Math.ceil(2 * 1400 * k);
    const hash = (x, y) => { const s = Math.sin(x * 127.1 + y * 311.7) * 43758.5453; return s - Math.floor(s); };
    el.style.cssText += ';position:absolute;inset:0;overflow:hidden;pointer-events:none';
    const pat = document.createElement('div');
    pat.style.cssText = 'position:absolute;left:50%;top:50%;width:' + size + 'px;height:' + size + 'px;margin:' + (-size / 2) + 'px 0 0 ' + (-size / 2) + 'px';
    if (kind === 'pixel') {
      const cell = 98 * k, nc = Math.ceil(size / cell), cv = document.createElement('canvas'); cv.width = nc; cv.height = nc;
      const g = cv.getContext('2d');
      for (let y = 0; y < nc; y++) for (let x = 0; x < nc; x++) { const b = Math.pow(hash(x, y), 1.6); g.fillStyle = 'rgba(' + rgb + ',' + (0.15 + 0.85 * b) + ')'; g.fillRect(x, y, 1, 1); }
      cv.style.cssText = 'width:' + nc * cell + 'px;height:' + nc * cell + 'px;image-rendering:pixelated;display:block';
      pat.appendChild(cv);
    } else {
      const pitch = 30 * k;
      pat.style.backgroundImage = 'radial-gradient(circle at center, rgb(' + rgb + ') ' + (9 * k) + 'px, rgba(' + rgb + ',0) ' + (10.5 * k) + 'px)';
      pat.style.backgroundSize = pitch + 'px ' + pitch + 'px';
    }
    el.appendChild(pat);
    const total = (R.ri.length) / 30;
    const apply = (p) => {
      const f = p * total * 30, ri = lerpArr(R.ri, f) * k, ro = lerpArr(R.ro, f) * k, al = lerpArr(R.a, f), soft = Math.max(6 * k, (ro - ri) * 0.35);
      pat.style.opacity = String(al);
      const m = 'radial-gradient(circle at 50% 50%, transparent ' + Math.max(0, ri - soft * 0.2) + 'px, #000 ' + (ri + soft) + 'px, #000 ' + Math.max(ri + soft, ro - soft) + 'px, transparent ' + ro + 'px)';
      pat.style.webkitMaskImage = m; pat.style.maskImage = m;
    };
    apply(0); drive(tl, at, total, apply, EASE.linear);
  };

  /* 7. Vox style effects (adjustment layer): Posterize Time 12 fps, Exposure +0.027 EV with flicker +-0.03 EV, Quick Chromatic Aberration 3 (uniform distort 6, 10 samples),
   *    Add Grain (disabled in the preset). Posterize + chromatic aberration are baked/filtered, see SKILL.md. This helper does the flicker: an overlay div whose opacity
   *    follows a deterministic hash of the 12 fps frame number. kind: 'white' lifts, 'black' darkens. */
  FFX.voxFlicker = function (tl, overlay, at, dur, o = {}) {
    const fps = o.fps || 12, strength = o.strength == null ? 0.03 : o.strength, base = o.base == null ? 0.027 : o.base, k = o.k == null ? 0.7 : o.k;
    const hash = (n) => { const s = Math.sin(n * 127.1 + 311.7) * 43758.5453; return s - Math.floor(s); };
    overlay.style.background = '#fff'; overlay.style.mixBlendMode = 'overlay';
    drive(tl, at, dur, (p) => { const f = Math.floor(p * dur * fps), ev = base + (hash(f) * 2 - 1) * strength; overlay.style.opacity = String(clamp(Math.abs(ev) * k)); overlay.style.background = ev >= 0 ? '#fff' : '#000'; });
  };

  window.FFX = FFX;
})();
