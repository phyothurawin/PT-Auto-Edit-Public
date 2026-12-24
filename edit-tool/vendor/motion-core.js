/* motion-core.js: builds the text of a "Motion" layer. The editor preview and the export frame renderer both use this, so they look the same. */
(function () {
  window.MOCORE = {
    shadow(L, H) {
      if (!L.shadowOn) return "";
      const color = /^#[0-9a-f]{6}$/i.test(L.shadowColor) ? L.shadowColor : "#000000";
      const channels = [1, 3, 5].map(i => parseInt(color.slice(i, i + 2), 16)).join(",");
      const px = (v, fallback) => ((v ?? fallback) * H * (L.placeScale ?? 1) / 100).toFixed(2) + "px";
      const opacity = Math.min(100, Math.max(0, L.shadowOpacity ?? 65)) / 100;
      return `drop-shadow(${px(L.shadowX, .35)} ${px(L.shadowY, .55)} ${px(L.shadowBlur, .45)} rgba(${channels},${opacity}))`;
    },
    words(text) { return String(text || "").match(/\S+/g) || []; },
    appearance(L, stackPreset) {
      return stackPreset && L.stack == null ? {...L, stack: true, shadow: L.shadow || .006} : L;
    },
    // The ease the presets for motion graphics use: Smooth, Elastic (springy overshoot), Bounce or Back; `ea` (0-1) is how strong.
    easeFor(L) {
      const a = Math.min(1, Math.max(0, L.ea ?? .5));
      return L.eo == "elastic" ? `elastic.out(1, ${(.65 - .4 * a).toFixed(2)})` : L.eo == "bounce" ? "bounce.out" : L.eo == "back" ? `back.out(${(1 + 2.5 * a).toFixed(2)})` : "power3.out";
    },
    // Apply overrides as the preset builds its entrance. Staggers, offsets, holds and exits keep their own timing.
    entrance(code, tl, targets, layer = {}) {
      const build = new Function("gsap", "tl", "T", code);
      if (!["smooth", "elastic", "bounce"].includes(layer.textEase)) {
        return build(gsap, tl, targets);
      }
      const ease = MOCORE.keyEase({e: layer.textEase, strength: layer.textEaseStrength ?? .75});
      const methods = ["from", "to", "fromTo"];
      for (const name of methods) {
        const original = tl[name];
        tl[name] = function (...args) {
          let idx = name === "fromTo" ? 2 : 1;
          if (typeof args[1] === "number") idx++; // GSAP also accepts duration before the vars.
          args[idx] = {...args[idx], ease};
          return original.apply(this, args);
        };
      }
      try {
        return build(gsap, tl, {...targets, ease});
      } finally {
        for (const name of methods) delete tl[name];
      }
    },
    // Exit animations (L.out, length L.od seconds). They move a wrapper around the layer, so they never fight the entrance animation.
    OUTS: [["", "None"], ["fade", "Fade"], ["up", "Slide up"], ["down", "Slide down"], ["left", "Slide left"], ["right", "Slide right"], ["shrink", "Shrink"], ["grow", "Grow and fade"], ["blur", "Blur"], ["wipe", "Wipe"]],
    wrap(box) { const w = document.createElement("div"); w.appendChild(box); return w; },
    // Composite the fill and the contour separately, including on tapered lines and animated silhouettes.
    paintAlpha(host, fill, radius, color, opacity, outside = false) {
      if (!(radius > 0)) { host.style.opacity = fill; return; }
      const id = "paint-" + crypto.randomUUID();
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.style.cssText = "position:absolute;width:0;height:0;pointer-events:none";
      const ink = /^#[0-9a-f]{3,8}$/i.test(color) ? color : "#000000";
      const mask = outside ? 'in="edge" in2="SourceAlpha"' : 'in="SourceAlpha" in2="edge"';
      svg.innerHTML = `<defs><filter id="${id}" x="-100%" y="-100%" width="300%" height="300%" color-interpolation-filters="sRGB">
        <feMorphology in="SourceAlpha" operator="${outside ? "dilate" : "erode"}" radius="${radius}" result="edge"/>
        <feComposite ${mask} operator="out" result="ring"/>
        <feFlood flood-color="${ink}" flood-opacity="${opacity}"/><feComposite in2="ring" operator="in" result="ink"/>
        ${outside ? "" : '<feComposite in="SourceGraphic" in2="ring" operator="out" result="interior"/>'}
        <feComponentTransfer in="${outside ? "SourceGraphic" : "interior"}" result="fill"><feFuncA type="linear" slope="${fill}"/></feComponentTransfer>
        <feMerge><feMergeNode in="fill"/><feMergeNode in="ink"/></feMerge></filter></defs>`;
      host.appendChild(svg);
      host.style.filter = `url(#${id})`;
    },
    // Adds the exit to `tl` at `at` seconds. Returns false when the layer has none.
    outro(tl, el, L, at = 0) {
      const to = {fade: {opacity: 0}, up: {yPercent: -90, opacity: 0}, down: {yPercent: 90, opacity: 0}, left: {xPercent: -90, opacity: 0}, right: {xPercent: 90, opacity: 0},
        shrink: {scale: 0}, grow: {scale: 1.6, opacity: 0}, blur: {filter: "blur(24px)", opacity: 0}, wipe: {clipPath: "inset(0% 100% 0% 0%)"}}[L.out];
      if (!to) return false;
      const rest = {opacity: 1, xPercent: 0, yPercent: 0, scale: 1, filter: "blur(0px)", clipPath: "inset(0% 0% 0% 0%)"};
      tl.fromTo(el, Object.fromEntries(Object.keys(to).map(k => [k, rest[k]])), {...to, duration: MOCORE.outLen(L), ease: L.eo == "back" ? "back.in(1.7)" : "power2.in", immediateRender: false}, at);
      return true;
    },
    outLen(L) { return Math.min(3, Math.max(.1, L.od ?? .4)); },
    // Keyframes, L.kf = [{t, dx, dy, s, r, o, e}]: t = seconds from the layer's start; dx / dy move it by a fraction of the frame, s scales, r turns (degrees), o is opacity, e the ease into that key.
    // They move a wrapper of their own (outside the exit's), so entrance, keyframes and exit all add up. Before the first key it holds the first; after the last, the last.
    KEASE: {smooth: "power2.inOut", linear: "none", elastic: "elastic.out(1, .45)", bounce: "bounce.out", back: "back.out(1.7)"},
    keyEase(key) {
      const ease = MOCORE.KEASE[key.e] || MOCORE.KEASE.smooth;
      if (key.strength == null || key.strength === 1) return ease;
      const curve = gsap.parseEase(ease), strength = Math.min(1, Math.max(0, key.strength));
      return t => t + (curve(t) - t) * strength;
    },
    shapeGeometry(layer) {
      const {shape, sw = .5, sh = .28, rad = .25, tps = 0, tpe = .8} = layer;
      const radius = shape === "pill" ? Math.min(sw, sh) / 2 : shape === "rounded" ? Math.min(sw, sh) * rad : 0;
      return {shape, sw, sh, rad, tps, tpe, rx: shape === "circle" ? sw / 2 : radius,
        ry: shape === "circle" ? sh / 2 : radius, left: shape === "line" ? tps * 50 : 0,
        right: shape === "line" ? tpe * 50 : 0};
    },
    geometryAt(L, time) {
      const base = MOCORE.shapeGeometry(L), keys = L.kf || [];
      const geometry = k => ({...base, ...k.geom});
      if (!keys.length) return base;
      if (time <= keys[0].t) return geometry(keys[0]);
      const i = keys.findIndex(k => k.t >= time);
      if (i < 0) return geometry(keys[keys.length - 1]);
      const a = geometry(keys[i - 1]), b = geometry(keys[i]);
      const eased = gsap.parseEase(MOCORE.keyEase(keys[i]))((time - keys[i-1].t) / (keys[i].t - keys[i-1].t));
      const result = {...b};
      for (const k of Object.keys(b)) if (typeof b[k] === "number") result[k] = a[k] + eased * (b[k] - a[k]);
      return result;
    },
    keyframes(tl, el, L, W, H, box) {
      const ks = (L.kf || []).filter(k => k && isFinite(k.t)).slice().sort((a, b) => a.t - b.t); if (!ks.length) return false;
      const v = k => ({x: (k.dx || 0) * W, y: (k.dy || 0) * H, scale: k.s ?? 1, rotation: k.r || 0, opacity: k.o ?? 1});
      const x = L.kax ?? .5, y = L.kay ?? .5;
      if (x !== .5 || y !== .5) el.style.transformOrigin = `${x * 100}% ${y * 100}%`;
      tl.set(el, v(ks[0]), 0);
      for (let i = 1; i < ks.length; i++) tl.to(el, {...v(ks[i]), duration: Math.max(.001, ks[i].t - ks[i - 1].t), ease: MOCORE.keyEase(ks[i]), immediateRender: false}, ks[i - 1].t);
      if (box?._morphBody) {
        const base = MOCORE.shapeGeometry(L);
        // Keep the two axes as separate values. CSS can collapse equal corner radii
        // to one value, which otherwise makes the second radius jump during a morph.
        box._morphBody.style.borderRadius = "var(--pt-rx) / var(--pt-ry)";
        ks.forEach((k, i) => {
          const g = {...base, ...k.geom};
          const size = {width: g.sw * W, height: g.sh * W};
          const look = {"--pt-rx": g.rx * W + "px", "--pt-ry": g.ry * W + "px",
            clipPath: `polygon(0% ${g.left}%, 100% ${g.right}%, 100% ${100-g.right}%, 0% ${100-g.left}%)`};
          for (const [node, vars] of [[box, size], [box._morphBody, look]]) {
            if (!i) tl.set(node, vars, 0);
            else tl.to(node, {...vars, duration: k.t - ks[i-1].t, ease: MOCORE.keyEase(k), immediateRender: false}, ks[i-1].t);
          }
        });
      }
      return true;
    },
    // The wrappers a layer is drawn in, outermost first: motion blur rig > keyframes (with the text gradient's filter) > exit > the layer itself.
    // Returns {top: what goes on the page, kf: what the keyframes move, out: what the exit moves, mb: the blur rig or null}.
    wraps(box, L) {
      // Keep the uniform placement scale independent of GSAP entrance, exit and keyframe transforms.
      let placed = box;
      if (box._independentPaint) {
        placed = MOCORE.wrap(placed);
        MOCORE.paintAlpha(placed, L.fillTransparent ? 0 : (L.fillOpacity ?? L.op ?? 1),
          (L.bd || 0) * box._W, L.bdc || "#ffffff", L.outlineOpacity ?? L.op ?? 1);
      } else if (!L.shape && (L.op ?? 1) !== 1) {
        placed = MOCORE.wrap(placed); placed.style.opacity = L.op;
      }
      const sx = (L.placeScale ?? 1) * (L.stretchX ?? 1), sy = (L.placeScale ?? 1) * (L.stretchY ?? 1);
      if (sx !== 1 || sy !== 1) {
        placed = MOCORE.wrap(placed);
        placed.style.transform = `scale(${sx}, ${sy})`;
        if (L.kf?.length) placed.style.transformOrigin = `${(L.kax ?? .5)*100}% ${(L.kay ?? .5)*100}%`;
      }
      const out = L.out ? MOCORE.wrap(placed) : placed;
      let top = L.kf?.length ? MOCORE.wrap(out) : out;
      if (L.grad && !L.shape) { top = MOCORE.wrap(top); MOCORE.gradient(top, L, box._W || 1080, box._H || 1920); }
      const kf = top; let mb = null;
      if (L.mb > 0) { const inner = MOCORE.wrap(top), outer = MOCORE.wrap(inner); mb = MOCORE.blurRig(outer, inner); top = outer; }
      return {out, kf, top, mb};
    },
    // Motion blur from speed (L.mb = strength, 0 = off). Each frame the layer's middle is measured now and one frame earlier; it is then blurred along that
    // direction by an amount that grows with the distance moved. The blur only works along x, so the rig turns to the direction of travel and the inside turns back.
    blurRig(outer, inner) {
      const id = "mb" + Math.random().toString(36).slice(2, 10), svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("width", "0"); svg.setAttribute("height", "0"); svg.style.cssText = "position:absolute;left:0;top:0;width:0;height:0;overflow:hidden;pointer-events:none";
      svg.innerHTML = `<filter id="${id}" filterUnits="userSpaceOnUse" x="-4000" y="-4000" width="8000" height="8000" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="0 0"/></filter>`;
      outer.style.position = "relative"; outer.appendChild(svg); return {outer, inner, id, blur: svg.querySelector("feGaussianBlur")};
    },
    // seek(t) puts every timeline of the layer at t; dt is one frame. Leaves the layer at kt.
    blurAt(mb, box, seek, kt, dt, k) {
      const mid = () => { const r = box.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; };
      const c1 = mid(); seek(Math.max(0, kt - dt)); const c0 = mid(); seek(kt);
      const vx = c1[0] - c0[0], vy = c1[1] - c0[1], sd = Math.hypot(vx, vy) * k * .35;  // about a half-frame shutter, like a 180° camera
      if (sd < .3) { mb.outer.style.filter = mb.outer.style.transform = mb.inner.style.transform = ""; return; }
      const a = Math.atan2(vy, vx) * 180 / Math.PI;
      mb.outer.style.transform = `rotate(${a.toFixed(2)}deg)`; mb.inner.style.transform = `rotate(${(-a).toFixed(2)}deg)`;
      mb.blur.setAttribute("stdDeviation", `${sd.toFixed(2)} 0`); mb.outer.style.filter = `url(#${mb.id})`;
    },
    // A motion graphic: one box. Sizes are fractions of the frame WIDTH (so a circle stays round at any size). L.rot turns it (degrees).
    // The fill is a colour or, with L.grad, a gradient from L.fill to L.color2 (direction L.gang, meeting point L.gpos %).
    // A line (shape "line"): sw is its length, sh its thickness; tpe / tps narrow its end / start to a point (1 = sharp).
    buildShape(L, W) {
      const box = document.createElement("div"), w = (L.sw ?? .5) * W, h = (L.sh ?? .28) * W, separate = L.fillOpacity != null || L.outlineOpacity != null || L.fillTransparent;
      const bd = separate ? 0 : (L.bd || 0) * W;
      box.className = "mt"; box._W = W; box._independentPaint = separate;
      const paint = L.grad ? `linear-gradient(${L.gang ?? 90}deg, ${L.fill || "#ff2d55"}, ${L.gpos ?? 50}%, ${L.color2 || "#ffd400"})` : L.fill || "#ff2d55";
      Object.assign(box.style, {width: w + "px", height: h + "px", boxSizing: "border-box", opacity: separate ? 1 : (L.op ?? 1), rotate: L.rot ? L.rot + "deg" : ""});
      if (L.kf?.some(k => k.geom)) {
        const body = document.createElement("div");
        Object.assign(body.style, {width: "100%", height: "100%", boxSizing: "border-box", background: paint,
          border: bd ? `${bd}px solid ${L.bdc || "#ffffff"}` : "0"});
        box.appendChild(body); box._morphBody = body;
      } else if (L.shape == "line") {  // the taper is cut on an inner piece, so presets that clip the box (Wipe, Shoot forward) still work
        const a = Math.min(1, Math.max(0, L.tps || 0)) * 50, b = Math.min(1, Math.max(0, L.tpe ?? .8)) * 50, body = document.createElement("div");
        body.style.cssText = `width:100%;height:100%;clip-path:polygon(0% ${a}%, 100% ${b}%, 100% ${100 - b}%, 0% ${100 - a}%)`; body.style.background = paint; box.appendChild(body);
      } else {
        const rad = L.shape == "circle" ? "50%" : L.shape == "rect" ? "0" : L.shape == "pill" ? "999px" : Math.min(w, h) * (L.rad ?? .25) + "px";
        Object.assign(box.style, {background: paint, border: bd ? `${bd}px solid ${L.bdc || "#ffffff"}` : "0", borderRadius: rad});
      }
      return {box, chars: [box], words: [box]};
    },
    // Colour gradient over the letters. CSS background-clip:text paints nothing under letters that the animation transforms, so the gradient is an SVG filter instead:
    // it fills the finished letter shapes (whatever moves them) from a gradient laid over the text box. Direction is an angle (0 = up, 90 = right); Position (gpos %) is where the blend is halfway.
    gradient(box, L, W, H) {
      const rgb = c => { const m = /^#?([0-9a-f]{6})/i.exec(c || ""); const n = m ? parseInt(m[1], 16) : 0xffffff; return [n >> 16 & 255, n >> 8 & 255, n & 255]; };
      const c1 = rgb(L.color), c2 = rgb(L.color2 || L.color), hex = v => "#" + v.map(x => Math.round(x).toString(16).padStart(2, "0")).join(""), mid = hex(c1.map((x, i) => (x + c2[i]) / 2));
      const a = (L.gang ?? 90) * Math.PI / 180, sn = Math.sin(a), cs = Math.cos(a), pos = Math.min(.95, Math.max(.05, (L.gpos ?? 50) / 100)), r = v => +v.toFixed(4);
      const svg = `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1 1' preserveAspectRatio='none'><defs><linearGradient id='g' x1='${r(.5 - sn / 2)}' y1='${r(.5 + cs / 2)}' x2='${r(.5 + sn / 2)}' y2='${r(.5 - cs / 2)}'><stop offset='0' stop-color='${hex(c1)}'/><stop offset='${pos}' stop-color='${mid}'/><stop offset='1' stop-color='${hex(c2)}'/></linearGradient></defs><rect width='1' height='1' fill='url(#g)'/></svg>`;
      let h = 0; for (const ch of svg) h = (h * 31 + ch.charCodeAt(0)) | 0; const id = "mg" + (h >>> 0).toString(36);
      let defs = document.getElementById("mc-grad-defs");
      if (!defs) { defs = document.createElementNS("http://www.w3.org/2000/svg", "svg"); defs.id = "mc-grad-defs"; defs.setAttribute("width", "0"); defs.setAttribute("height", "0"); defs.style.cssText = "position:absolute;width:0;height:0;pointer-events:none"; document.body.appendChild(defs); }
      if (!defs.querySelector("#" + id)) defs.insertAdjacentHTML("beforeend", `<filter id="${id}" x="-5%" y="-5%" width="110%" height="110%" primitiveUnits="objectBoundingBox" color-interpolation-filters="sRGB"><feImage href="data:image/svg+xml,${encodeURIComponent(svg)}" x="0" y="0" width="1" height="1" preserveAspectRatio="none" result="g"/><feComposite in="g" in2="SourceAlpha" operator="in"/></filter>`);
      // the outline and shadow follow the gradient letters (text-shadow would show through them)
      const ol = (L.stroke || 0) * H, sh = L.shadowOn == null ? (L.shadow || 0) * H : 0, fl = [`url(#${id})`];
      if (ol) for (let k = 0; k < 8; k++) fl.push(`drop-shadow(${(Math.cos(k * .785) * ol).toFixed(1)}px ${(Math.sin(k * .785) * ol).toFixed(1)}px 0 ${L.scolor})`);
      if (sh) fl.push(`drop-shadow(${sh}px ${sh}px ${sh / 2}px rgba(0,0,0,.6))`);
      box.style.width = "fit-content"; box.style.filter = fl.join(" ");  // on the outermost wrapper, so no animation can replace it
    },
    fontFamily(font) { return JSON.stringify("f:" + font); },
    wordStyle(L, index) {
      const individual = L.wordStyles?.[index];
      return L.allWordStyle ? {...L.allWordStyle, ...individual} : individual;
    },
    paintWordPass(wrapper, layer, style, index) {
      if (typeof layer.wordPass === "number") {
        if (index === layer.wordPass) wrapper.style.visibility = "visible";
        else wrapper.style.opacity = "0";
      } else if (layer.wordPass === "base" &&
                 ((style?.blend && style.blend !== (layer.blend || "normal")) || (layer.grad && style?.color))) {
        wrapper.style.opacity = "0";
      }
    },
    sceneWordStyles(L) {
      return L.allWordStyle ? (L.words || []).map((_, i) => MOCORE.wordStyle(L, i)) : L.wordStyles || [];
    },
    fonts(L) {
      return [...new Set([L.font, L.allWordStyle?.font, ...(L.accent || []).map(a => a.font), ...(L.wordStyles || []).map(a => a?.font)].filter(Boolean))];
    },
    build(L, W, H, fixed, probe = false) {
      if (L.media) {
        const {asset, name, width, height, kind} = L.media;
        const box = document.createElement("div");
        box.className = "mt"; box._W = W; box._H = H;
        const w = .6 * W;
        Object.assign(box.style, {width:w+"px", height:w*height/width+"px"});
        if (!probe) {
          if (!/^[a-f0-9]{64}\.(png|webm)$/.test(asset)) throw new Error("Invalid Creation media reference");
          const node = document.createElement(kind === "video" ? "video" : "img");
          node.style.cssText = "display:block;width:100%;height:100%;pointer-events:none";
          if (kind === "video") { node.muted = true; node.playsInline = true; node.preload = "auto"; }
          else node.alt = name;
          node.draggable = false;
          node.src = window.PT_MEDIA_FILES?.[asset] || "/api/ed/media?id=" + asset;
          box.appendChild(node); box._asset = node;
        }
        return {box, chars:[box], words:[box]};
      }
      if (L.shape) return MOCORE.buildShape(L, W);
      const box = document.createElement("div"); box.className = "mt";
      const ol = (L.stroke || 0) * H, sh = L.shadowOn == null ? (L.shadow || 0) * H : 0, sd = [];
      if (ol) for (let a = 0; a < 8; a++) sd.push(`${(Math.cos(a * .785) * ol).toFixed(1)}px ${(Math.sin(a * .785) * ol).toFixed(1)}px 0 ${L.scolor}`);
      if (sh) sd.push(`${sh}px ${sh}px ${sh}px rgba(0,0,0,.6)`);
      Object.assign(box.style, {width: L.autoWidth ? "max-content" : (L.maxw || .8) * W + "px", textAlign: L.align || "center", fontFamily: MOCORE.fontFamily(L.font), fontVariationSettings: L.wght ? `"wght" ${L.wght}` : "", fontSize: L.size * H + "px", lineHeight: L.lh || 1.15, color: L.color, textShadow: L.grad ? "none" : sd.join(","), textTransform: L.upper ? "uppercase" : "none", whiteSpace: "normal"});
      box._W = W; box._H = H;
      // L.accent = [{w:"word", color:"#..", font:"file.ttf", size:.75, italic:true}] styles single words differently (the reference clips mix a green italic accent word into white type)
      const acc = (L.accent || []).map(a => ({...a, w: String(a.w || "").toLowerCase()}));
      const chars = [], words = [], aeChars = [];
      const styled = L.allWordStyle || (L.wordStyles || []).some(Boolean) || L.stack;
      const lines = L.stack ? MOCORE.words(L.text) : (L.text || "").split("\n");
      if (fixed && !styled) box.textContent = (L.text || "").replace(/\n/g, " ");  // the AE presets split the text themselves
      else lines.forEach((line, lineIndex) => {
        const ln = document.createElement("div"); if (L.bg) { ln.style.cssText = `background:${L.bg};display:inline-block;padding:0 .2em;border-radius:.2em`; }
        const token = ch => { const el = document.createElement("span"); el.style.cssText = "display:inline-block;white-space:pre"; el.textContent = ch; return el; };
        const space = () => {
          if (fixed) { const el = token(" "); ln.appendChild(el); aeChars.push(el); }
          else ln.appendChild(document.createTextNode(" "));
        };
        MOCORE.words(line).forEach((w, i, arr) => {
          const style = MOCORE.wordStyle(L, words.length);
          const ws = document.createElement("span"); ws.style.cssText = "display:inline-block;white-space:pre"; words.push(ws);
          const a = acc.find(x => x.w == w.toLowerCase() || x.w == line.toLowerCase());
          if (a) {
            if (a.color) ws.style.color = a.color;
            if (a.font) ws.style.fontFamily = MOCORE.fontFamily(a.font);
            if (a.size) ws.style.fontSize = a.size + "em";
            if (a.italic) ws.style.fontStyle = "italic";
            if (a.weight) ws.style.fontVariationSettings = `"wght" ${a.weight}`;
            if (a.ls) ws.style.letterSpacing = a.ls + "em";
            if (a.indent) ws.style.marginLeft = a.indent + "em";   // push a word right (the reference stacks are ragged, not flush left)
            if (a.gap) ws.style.marginRight = a.gap + "em";        // force a gap before the next word
          }
          if (style?.color) ws.style.color = style.color;
          if (style?.font) { ws.style.fontFamily = MOCORE.fontFamily(style.font); ws.style.fontStyle = "normal"; ws.style.fontVariationSettings = "normal"; }
          for (const ch of w) { const cs = token(ch); ws.appendChild(cs); chars.push(cs); aeChars.push(cs); }
          const wrapper = document.createElement("span"); wrapper.style.cssText = "display:inline-block;white-space:pre";
          if (style) {
            wrapper.style.transform = `translate(${(style.x || 0) * W / 100}px, ${(style.y || 0) * H / 100}px) scale(${(style.scale ?? 100) / 100})`;
          }
          MOCORE.paintWordPass(wrapper, L, style, words.length - 1);
          wrapper.appendChild(ws); ln.appendChild(wrapper);
          if (i < arr.length - 1) space();
        });
        if (fixed && lineIndex < lines.length - 1) space();
        const wrap = document.createElement("div"); wrap.appendChild(ln); box.appendChild(wrap);
      });
      if (fixed && styled) box._motionUnits = {words, chars: aeChars};
      return {box, chars, words};
    }
  };
  // Particle effects for motion graphics presets ("PFX.spark(tl, T);"). A canvas fills the shape box T.el and a ring bursts out from its middle over T.d seconds;
  // the box's colour is the effect's colour. Everything is worked out from the time alone (no Math.random), so the preview and the export draw the same frames.
  const hash = (a, b) => { let h = (a * 374761393 + b * 668265263) | 0; h = Math.imul(h ^ (h >>> 13), 1274126177); return ((h ^ (h >>> 16)) >>> 0) / 4294967296; };
  const rgb = c => { c = String(c || ""); const x = /#([0-9a-f]{6})/i.exec(c); if (x) { const n = parseInt(x[1], 16); return [n >> 16 & 255, n >> 8 & 255, n & 255]; } const m = c.match(/[\d.]+/g); return m && m.length >= 3 ? m.slice(0, 3).map(Number) : [232, 16, 42]; };
  const mix = (a, b, k) => a.map((v, i) => Math.round(v + (b[i] - v) * k));
  // The box is the burst's size (the ring reaches its edge); the canvas is half as big again around it, so the fading ring is never cut square.
  function setup(T) {
    const el = T.el, bw = Math.max(2, parseFloat(el.style.width) || el.offsetWidth || 100), bh = Math.max(2, parseFloat(el.style.height) || el.offsetHeight || 100), w = Math.round(bw * 1.5), h = Math.round(bh * 1.5);
    const col = rgb(el.style.backgroundColor || el.style.background); Object.assign(el.style, {background: "transparent", border: "0", borderRadius: "0", position: "relative"});
    const cv = document.createElement("canvas"); cv.width = w; cv.height = h; cv.style.cssText = "position:absolute;left:-25%;top:-25%;width:150%;height:150%;pointer-events:none"; el.appendChild(cv);
    return {ctx: cv.getContext("2d"), w, h, col, R: Math.min(bw, bh) / 2};
  }
  function run(tl, T, draw) { const o = {p: 0}; tl.to(o, {p: 1, duration: T.d, ease: "none", onUpdate: () => draw(o.p)}, 0); }
  const ring = (d, rr, bw) => { const k = (d - rr) / bw; return Math.exp(-k * k); };
  window.PFX = {
    // Circle spark: a soft ring seen through a grid of round dots (a halftone shock wave)
    spark(tl, T) {
      const {ctx, w, h, col, R} = setup(T), cx = w / 2, cy = h / 2, pitch = Math.max(3, R / 30), n = Math.ceil(Math.max(w, h) / 2 / pitch) + 1;
      run(tl, T, p => {
        ctx.clearRect(0, 0, w, h); if (p <= 0 || p >= 1) return;
        const rr = R * 1.05 * (1 - Math.pow(1 - p, 2.2)), bw = R * (.07 + .22 * p), fade = Math.min(1, p / .08) * (p < .6 ? 1 : 1 - (p - .6) / .4);
        ctx.fillStyle = `rgb(${col.join(",")})`;
        for (let i = -n; i <= n; i++) for (let j = -n; j <= n; j++) {
          const x = cx + i * pitch, y = cy + j * pitch, v = ring(Math.hypot(i, j) * pitch, rr, bw) * fade; if (v < .03) continue;
          ctx.globalAlpha = Math.min(1, v * 1.2); ctx.beginPath(); ctx.arc(x, y, pitch * .34 * (.55 + .45 * v), 0, 6.2832); ctx.fill();
        }
        ctx.globalAlpha = 1;
      });
    },
    // Circle pixel: a thin ring of vivid square pixels (near-white cyan, cyan, the colour, a dim teal) that glow and flicker as it bursts out
    pixel(tl, T) {
      const {ctx, w, h, col, R} = setup(T), cx = w / 2, cy = h / 2, c = Math.max(4, R / 8), n = Math.ceil(Math.max(w, h) / 2 / c) + 1;
      const tones = [mix(col, [190, 250, 255], .6), mix(col, [40, 215, 255], .7), col, mix(col, [30, 95, 115], .6)].map(t => `rgb(${t.join(",")})`), bright = [1, .95, .9, .55];
      run(tl, T, p => {
        ctx.clearRect(0, 0, w, h); if (p <= 0 || p >= 1) return;
        const rr = R * 1.05 * (1 - Math.pow(1 - p, 2)), bw = R * (.08 + .12 * p), fade = Math.min(1, p / .08) * (p < .6 ? 1 : 1 - (p - .6) / .4), f = Math.floor(p * 40);
        ctx.globalCompositeOperation = "lighter";  // glows add up, like light
        for (let i = -n; i <= n; i++) for (let j = -n; j <= n; j++) {
          if (hash(i + 99, j - 77) < .4) continue;  // plenty of cells stay dark, like the reference
          const g = ring(Math.hypot(i, j) * c, rr, bw) * fade; if (g < .08) continue;
          const t = hash(i - 31, j + 17), k = t > .82 ? 0 : t > .58 ? 1 : t > .3 ? 2 : 3;
          const a = Math.min(1, g * bright[k] * (.7 + .3 * hash(i * 7 + f, j * 13 - f)) * 1.5); if (a < .1) continue;
          ctx.globalAlpha = a; ctx.fillStyle = ctx.shadowColor = tones[k]; ctx.shadowBlur = k < 3 ? c * .7 : 0;
          ctx.fillRect(cx + i * c - c * .47, cy + j * c - c * .47, c * .94, c * .94);
        }
        ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = 1; ctx.shadowBlur = 0;
      });
    },
  };
})();
