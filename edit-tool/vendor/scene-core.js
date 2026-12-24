/* scene-core.js: runs a "text scene" (an After Effects to GSAP export with an initMotion function). The editor preview and the export frame renderer both use this. */
(function () {
  const RE = /const (\w+_text_content) = "((?:[^"\\]|\\.)*)";/g;
  const CRE = /const (\w+_color) = "(#[0-9a-fA-F]{3,8})";/g;  // a scene's editable colours (the UI templates name theirs like accent_color)
  window.SCENE_CORE = {
    words(code) { return [...code.matchAll(RE)].map(m => { try { return JSON.parse('"' + m[2] + '"'); } catch (e) { return m[2]; } }); },
    colors(code) { return [...code.matchAll(CRE)].map(m => m[2]); },
    // readable names for the word and colour boxes: "value_text_content" -> "Value", "accent_color" -> "Accent"
    labels(code, colors) { return [...code.matchAll(colors ? CRE : RE)].map(m => { const n = m[1].replace(/_text_content$|_color$/, "").replace(/_/g, " "); return n.charAt(0).toUpperCase() + n.slice(1); }); },
    // opt.colors replaces the scene's colours in order; opt.scale (1 = as designed) grows or shrinks the whole scene about the frame centre
    build(code, words, host, W, H, styles = [], opt = {}) {
      if (window.CustomEase) gsap.registerPlugin(CustomEase);
      const sz = /\/\/ Size:\s*(\d+)x(\d+)/.exec(code), VW = sz ? +sz[1] : 2160, VH = sz ? +sz[2] : 3840;  // the comp size the plugin wrote in its header; older exports are 2160x3840
      const s = Math.min(5, Math.max(.05, +opt.scale || 1)), vw = VW / s, vh = VH / s;
      host.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${(VW - vw) / 2} ${(VH - vh) / 2} ${vw} ${vh}" width="${W}" height="${H}" preserveAspectRatio="xMidYMid meet" style="display:block;overflow:visible"><g class="main-group"></g></svg>`;
      const indices = new Map();
      let src = code.replace(/export\s+function\s+initMotion/, "function initMotion").replace(RE, (m, n) => {
        const i = indices.size, w = words?.[i];
        indices.set(n, i);
        return w == null ? m : `const ${n} = ${JSON.stringify(String(w))};`;
      });
      let ci = 0; src = src.replace(CRE, (m, n) => { const c = opt.colors?.[ci++]; return /^#[0-9a-fA-F]{3,8}$/.test(c || "") ? `const ${n} = "${c}";` : m; });
      const tagWord = (index, make, ...args) => {
        const result = make(...args);
        (result.g || result).setAttribute("data-motion-word", index);
        return result;
      };
      if (styles.some(Boolean)) {
        src = src.replace(/(\w+)\.textContent\s*=\s*(\w+);/g, (m, node, name) =>
          indices.has(name) ? `${m} ${node}.setAttribute("data-motion-word", "${indices.get(name)}");` : m);
        // The UI templates draw a label as one SVG text node or a group of rolling digits.
        src = src.replace(/\bUI\.(text|odometer)\(([^,\n]+,\s*(?:[^,\n]+,\s*)?)(\w+_text_content)\s*,/g,
          (m, method, args, name) => indices.has(name) ? `tagWord(${indices.get(name)}, UI.${method}, ${args}${name},` : m);
      }
      const tl = new Function("gsap", "CustomEase", "host", "tagWord", src + "\nreturn initMotion(host);")(gsap, window.CustomEase, host, tagWord);
      tl.pause();
      const layer = opt.layer;
      if (layer && (layer.stretchX != null || layer.stretchY != null || layer.op != null || layer.sceneOutline > 0)) {
        const picture = host.querySelector("svg"), frame = document.createElement("div");
        picture.before(frame); frame.appendChild(picture);
        frame.style.width = W + "px"; frame.style.height = H + "px";
        frame.style.transform = `scale(${layer.stretchX ?? 1}, ${layer.stretchY ?? 1})`;
        // Scene opacity covers all its artwork, including its outline.
        frame.style.opacity = layer.op ?? 1;
        if (layer.sceneOutline > 0) MOCORE.paintAlpha(frame, 1, layer.sceneOutline * H, layer.scolor, 1, true);
      }
      if (!styles.some(Boolean) && !opt.allWordStyle) return tl;
      host.querySelectorAll("[data-motion-word], text").forEach(node => {
        if (node.parentElement.closest("[data-motion-word]")) return;
        const text = node.textContent, slot = words?.indexOf(text);
        const index = node.hasAttribute("data-motion-word") ? +node.dataset.motionWord
          : slot >= 0 && slot === words.lastIndexOf(text) ? slot : -1;
        const style = styles[index] || opt.allWordStyle;
        if (!style) return;
        if (style.font) {
          const family = JSON.stringify("f:" + style.font) + ", sans-serif";
          node.style.fontFamily = family;
          node.querySelectorAll("text").forEach(child => child.style.fontFamily = family);
        }
        if (style.color) {
          for (const text of [node, ...node.querySelectorAll("text,tspan")]) text.style.fill = style.color;
        }
        const group = document.createElementNS(node.namespaceURI, "g");
        MOCORE.paintWordPass(group, layer || {}, style, index);
        group.style.transformBox = "fill-box";
        group.style.transformOrigin = "center";
        group.style.transform = `translate(${(style.x || 0) * Math.max(VW, VH * W / H) / 100}px, ${(style.y || 0) * Math.max(VH, VW * H / W) / 100}px) scale(${(style.scale ?? 100) / 100})`;
        node.before(group); group.appendChild(node);
      });
      return tl;
    }
  };
})();
