const MOERR = {};
function runMotion(code, tl, T) { return MOCORE.entrance(code, tl, T); }
function drawScene(L, e, t, H, m, cx, loadMotionFonts, toast) {
  const W = cx.W, key = JSON.stringify([m.id, L.words, L.allWordStyle, L.wordStyles, L.wordPass, L.colors, L.sc, L.op, L.stretchX, L.stretchY, L.sceneOutline, L.scolor, W, H]);
  if (e._k != key || e._sceneCode !== m.code) { e._k = key; e._sceneCode = m.code; if (e._tl) e._tl.kill(); e._tl = null; delete MOERR[L.anim]; loadMotionFonts(MOCORE.fonts(L)); try { e._tl = SCENE_CORE.build(m.code, L.words || [], e, W, H, MOCORE.sceneWordStyles(L), {colors: L.colors, scale: L.sc, allWordStyle: L.allWordStyle, layer: L}); } catch (err) { MOERR[L.anim] = err.message; toast("Scene '" + m.name + "' has a mistake: " + err.message); } }
  // a scene is drawn full frame; its x / y (0.5 = where it was designed) slide the whole thing, the export does the same. Only the selected scene takes the mouse, so it never blocks the layers under it.
  Object.assign(e.style, {left: "0", top: "0", width: W + "px", height: H + "px", transform: `translate(${((L.x ?? .5) - .5) * W}px,${((L.y ?? .5) - .5) * H}px) rotate(${L.rot || 0}deg)`, pointerEvents: cx.sel ? "auto" : "none", cursor: cx.sel ? "move" : "default"});
  if (e._tl) e._tl.time(Math.min(e._tl.duration(), cx.kt * (L.templateRate || 1)));
}
function placeClipMotion(frame, anchor, placement, W, H) {
  const {x,y,scale} = placement;
  const sx=scale*(placement.stretchX??1),sy=scale*(placement.stretchY??1);
  const dx=(x-anchor.x*sx)*W,dy=(y-anchor.y*sy)*H;
  frame.style.transformOrigin = "0 0";
  frame.style.transform = sx===1 && sy===1 && dx===0 && dy===0 ? "" : `translate(${dx}px, ${dy}px) scale(${sx},${sy})`;
}

// cx: {W, kt: seconds since the layer started, tot: its whole length, sel}. Left out on the main screen, where time skips the cut parts.
function drawTemplateMotion(L, e, t, H, cx, m, loadMotionFonts, toast) {
  e.style.visibility = typeof L.wordPass === "number" ? "hidden" : "";
  if (typeof L.wordPass === "number" && L.wordStyles?.[L.wordPass]?.color && L.grad) {
    L = {...L, grad: false};
  }
  e.style.filter = MOCORE.shadow(L, H);
  if (m && m.kind == "scene") return drawScene(L, e, t, H, m, cx, loadMotionFonts, toast);
  const code = m ? m.code : "", fixed = !!(m && m.fixed), d = fixed ? 1 : L.d || 1, W = cx.W;
  const look = MOCORE.appearance(L, m?.stackPreset);
  const key = JSON.stringify([L.media, L.tps, L.tpe, L.wght, L.grad, L.color2, L.gang, L.gpos, L.text, L.upper, L.font, L.size, L.color, L.stroke, L.scolor, look.shadow, L.bg, L.pad, L.maxw, L.autoWidth, L.align, L.lh, L.accent, look.stack, L.allWordStyle, L.wordStyles, L.wordPass, L.shape, L.sw, L.sh, L.fill, L.bd, L.bdc, L.rad, L.op, L.fillTransparent, L.fillOpacity, L.outlineOpacity, L.stretchX, L.stretchY, L.eo, L.ea, L.placeScale, L.textEase, L.textEaseStrength, L.out, L.od, L.kf, L.kax, L.kay, code, fixed, d, H, W]);
  if (e._k != key) {
    e._k = key; e.innerHTML = ""; loadMotionFonts(MOCORE.fonts(L)); const {box, chars, words} = MOCORE.build(look, W, H, fixed, cx.probe), wr = MOCORE.wraps(box, L);
    e.appendChild(wr.top); e._content = wr.top; e._exitBox = wr.out; e._maskRig = null;
    if (box._asset) box._asset.addEventListener("error", () => toast("Could not load " + L.media.name + ". Check template-library/media."), {once:true});
    e._motionBox = box; e._keyframeBox = wr.kf; e._motionDuration = d;
    for (const k of ["_tl", "_out", "_kf"]) { if (e[k]) e[k].kill(); e[k] = null; } delete MOERR[L.anim];
    const out = gsap.timeline({paused: true}); if (MOCORE.outro(out, wr.out, L)) e._out = out;  // the exit and the keyframes move wrappers, never the pieces the entrance moves
    const kf = gsap.timeline({paused: true}); if (MOCORE.keyframes(kf, wr.kf, L, W, H, box)) e._kf = kf;
    try { const tl = gsap.timeline({paused: true}); MOCORE.entrance(code, tl, {el: box, chars, words, d, ease: MOCORE.easeFor(L)}, L); e._tl = tl; e._fixed = fixed; } catch (err) { MOERR[L.anim] = err.message; toast("Animation '" + (m ? m.name : L.anim) + "' has a mistake: " + err.message); }
  }
  e.style.left = L.x * 100 + "%"; e.style.top = L.y * 100 + "%";
  e._motionBox.style.rotate = L.rot ? L.rot + "deg" : "";
  seekMotion(e, L, cx.kt, cx.tot);
  if (L.media?.kind === "video" && e._motionBox._asset) {
    const video = e._motionBox._asset;
    video._target = Math.min(Math.max(0, L.media.duration - .0001), Math.max(0, (L.mediaOffset || 0) + cx.kt * (L.templateRate || 1)));
    const rate = L.templateRate || 1;
    video._running = cx.playing && rate >= .0625 && rate <= 16 && video._target < L.media.duration-.001;
    if (video._running) {
      video.playbackRate = rate;
      if (video.paused && !video._starting) {
        video._starting = video.play().catch(()=>{}).finally(()=>{ video._starting=null; });
      }
    } else if (!video.paused) video.pause();
    if (!video._sync) {
      video._sync = () => {
        if (Number.isFinite(video.duration)) video._target = Math.min(video._target,Math.max(0,video.duration-.0001));
        if (video.readyState >= 1 && !video.seeking && Math.abs(video.currentTime - video._target) > (video._running ? .12 : .00001)) video.currentTime = video._target;
      };
      video.addEventListener("loadedmetadata", video._sync);
      video.addEventListener("seeked", video._sync);
    }
    video._sync();
  }
}
function seekMotion(e, L, time, total) {
  if (e._tl) { const du = e._tl.duration(); e._tl.time(du ? Math.min(du, e._fixed ? time * (L.templateRate || 1) : time * du / e._motionDuration) : 0); }
  if (e._out) e._out.time(Math.max(0, time - (total - MOCORE.outLen(L))));
  if (e._kf) e._kf.time(time);
}

// Measure a parent's animated local axes in normalized canvas coordinates. Using the rendered
// box captures authored presets, pivot/keyframe transforms and changing shape dimensions.
const STICK = {
  probes: new WeakMap(),
  chain(child, pieces, endFor = p => p.rt1) {
    if (!child.stickTo) return [];
    const byId = new Map(pieces.filter(p => p.pieceId).map(p => [p.pieceId,p]));
    const seen = new Set([child]), chain = [];
    let node = child;
    while (node.stickTo) {
      const parent = byId.get(node.stickTo);
      if (!parent || seen.has(parent)) break;
      chain.push({parent, offset: child.rt0 - parent.rt0, duration: Math.max(0,endFor(parent)-parent.rt0), bind: node.stickBind});
      seen.add(parent); node = parent;
    }
    return chain;
  },
  array(m) { return [m.a,m.b,m.c,m.d,m.e,m.f]; },
  frame(parent, t, duration, W, H, definition, fonts, mask) {
    let probe = this.probes.get(parent);
    if (!probe) {
      probe = document.createElement("div");
      Object.assign(probe.style,{position:"absolute",transform:"translate(-50%,-50%)"});
      this.probes.set(parent,probe);
    }
    if (!this.stage) {
      this.stage = document.createElement("div");
      this.stage.style.cssText = "position:fixed;left:-10000px;top:0;visibility:hidden;pointer-events:none;overflow:hidden";
      document.body.appendChild(this.stage);
    }
    Object.assign(this.stage.style,{width:W+"px",height:H+"px"});
    this.stage.appendChild(probe);
    try {
      const kt = Math.max(0,Math.min(duration,t));
      drawTemplateMotion(parent,probe,kt,H,{W,kt,tot:duration,sel:false,probe:true},definition,fonts,() => {});
      const box = definition?.kind === "scene" ? probe : probe._motionBox;
      if (mask) {
        const shape = box._morphBody || box.querySelector(":scope > div") || box;
        const body = getComputedStyle(shape), outer = getComputedStyle(box);
        Object.assign(mask, {width:parseFloat(outer.width), height:parseFloat(outer.height),
          radius:body.borderRadius, silhouette:shape === box ? "none" : body.clipPath, reveal:outer.clipPath,
          exit:probe._exitBox === box ? "none" : getComputedStyle(probe._exitBox).clipPath});
        // The stencil follows animated opacity, independently of the shape's fill and outline paints.
        mask.opacity = (parent.fillOpacity != null || parent.outlineOpacity != null || parent.fillTransparent || (parent.op ?? 1) === 1)
          ? Number(outer.opacity) : 1;
        for (const node of new Set([probe._exitBox, probe._keyframeBox])) {
          if (node !== box && (node === probe._exitBox && parent.out || node === probe._keyframeBox && parent.kf?.length)) mask.opacity *= Number(getComputedStyle(node).opacity);
        }
      }
      if (!box._stickAxes) {
        if (getComputedStyle(box).position === "static") box.style.position = "relative";
        box._stickAxes = [[0,0],[100,0],[0,100]].map(([x,y]) => {
          const point = document.createElement("i");
          point.style.cssText = `position:absolute;left:${x}%;top:${y}%;width:0;height:0;pointer-events:none`;
          box.appendChild(point); return point;
        });
      }
      // Scene redraws can replace the SVG and its siblings.
      for (const point of box._stickAxes) if (point.parentNode !== box) box.appendChild(point);
      const [o,x,y] = box._stickAxes.map(el => el.getBoundingClientRect()), stage = this.stage.getBoundingClientRect();
      return new DOMMatrix([(x.left-o.left)/W,(x.top-o.top)/H,(y.left-o.left)/W,(y.top-o.top)/H,
        (o.left-stage.left)/W,(o.top-stage.top)/H]);
    } finally { probe.remove(); }
  },
  incoming(child, chain, t, W, H, definition, fonts, mask) {
    const root = chain.length ? chain[chain.length-1].parent : child;
    let m = new DOMMatrix(root.stickBase);
    for (let i=chain.length-1;i>=0;i--) {
      const {parent,offset,duration,bind} = chain[i];
      m = m.multiply(this.frame(parent,t+offset,duration,W,H,definition(parent.anim),fonts,i === 0 ? mask : null)).multiply(new DOMMatrix(bind));
    }
    return m;
  },
  place(child, el, chain, t, W, H, definitions, fonts) {
    const link = chain[0];
    const masked = child.media && child.maskParent && link?.parent.shape;
    const mask = masked ? {} : null;
    if (chain.length || child.stickBase) {
      const m = this.incoming(child,chain,t,W,H,definitions,fonts,mask);
      this.apply(child,el,m,W,H,definitions(child.anim)?.kind === "scene");
    }
    if (!masked) {
      if (el._maskRig) { el.replaceChildren(el._content); el._maskRig = null; }
      return;
    }
    let rig = el._maskRig;
    if (!rig) {
      const holder = document.createElement("div"), reveal = document.createElement("div"),
        exit = document.createElement("div"), shape = document.createElement("div"), content = document.createElement("div");
      holder.style.position = "relative";
      reveal.style.cssText = content.style.cssText = "position:absolute;left:0;top:0;transform-origin:0 0";
      exit.style.cssText = shape.style.cssText = "position:absolute;inset:0;overflow:hidden";
      holder.append(reveal); reveal.append(exit); exit.append(shape); shape.append(content); content.append(el._content);
      el.replaceChildren(holder); rig = el._maskRig = {holder,reveal,exit,shape,content};
    }
    const w = parseFloat(el._motionBox.style.width), h = parseFloat(el._motionBox.style.height);
    Object.assign(rig.holder.style,{width:w+"px",height:h+"px"});
    const inside = t+link.offset >= 0 && t+link.offset < link.duration && !link.parent.off && mask.width > 0 && mask.height > 0;
    rig.reveal.style.display = inside ? "" : "none";
    if (!inside) return;
    // The attachment already supplies the parent's moving axes. Map its silhouette into the
    // child's local box, then cancel that mapping for the artwork so it can pan or scale inside.
    const shift = child.stickShift || [0,0];
    const stencil = new DOMMatrix().translate(w/2,h/2).scale(W,H)
      .translate(shift[0]-(child.x??.5),shift[1]-(child.y??.5))
      .multiply(new DOMMatrix(link.bind).inverse()).scale(1/mask.width,1/mask.height);
    Object.assign(rig.reveal.style,{width:mask.width+"px",height:mask.height+"px",
      transform:stencil.toString(),clipPath:mask.reveal,opacity:mask.opacity});
    rig.exit.style.clipPath = mask.exit;
    Object.assign(rig.shape.style,{borderRadius:mask.radius,clipPath:mask.silhouette});
    Object.assign(rig.content.style,{width:w+"px",height:h+"px",transform:stencil.inverse().toString()});
  },
  apply(child, el, m, W, H, isScene) {
    const dx=child.stickShift?.[0] || 0, dy=child.stickShift?.[1] || 0;
    const center = m.transformPoint({x:(child.x ?? .5)-dx,y:(child.y ?? .5)-dy});
    Object.assign(el.style,{left:(center.x+dx)*W+"px",top:(center.y+dy)*H+"px",transformOrigin:"50% 50%",
      transform:`translate(-50%,-50%) matrix(${m.a},${m.b*H/W},${m.c*W/H},${m.d},0,0)` + (isScene ? ` rotate(${child.rot || 0}deg)` : "")});
    el._stuck = true;
  }
};

// Template audio follows the owning transport. Pool keys are individual layer instances,
// so two placements of the same asset can overlap and seek independently.
class TemplateSoundPlayer {
  constructor() { this.voices = new Map(); }

  static gain(layer, elapsed, duration) {
    const a = Math.max(0,layer.fadeIn || 0), b = Math.max(0,layer.fadeOut || 0);
    const scale = duration / Math.max(duration, a+b);
    const ramp = Math.max(0, Math.min(1, a ? elapsed/(a*scale) : 1,
      b ? (duration-elapsed)/(b*scale) : 1));
    return (layer.vol ?? 1) * (.5 - .5*Math.cos(Math.PI*ramp));
  }

  sync(layers, time, playing, startKey, stopKey, volume = 1, rate = 1) {
    const active = new Set();
    if (playing && time >= 0) for (const layer of layers) {
      if (!layer.sound || layer.mute || layer.off || time < layer[startKey] || time >= layer[stopKey]) continue;
      const sourceTime = (layer.in ?? layer.sourceOffset ?? 0) + time - layer[startKey];
      if (sourceTime >= layer.sound.duration) continue;
      active.add(layer);
      let voice = this.voices.get(layer);
      if (!voice) {
        voice = new Audio("/api/ed/sfx-asset?id=" + encodeURIComponent(layer.sound.asset));
        this.voices.set(layer, voice);
      }
      voice.volume = Math.min(1, Math.max(0, volume * TemplateSoundPlayer.gain(layer, time-layer[startKey], layer[stopKey]-layer[startKey])));
      voice.playbackRate = rate;
      if (voice.paused || Math.abs(voice.currentTime - sourceTime) > .08) voice.currentTime = sourceTime;
      if (voice.paused) voice.play().catch(() => {});
    }
    for (const [layer, voice] of this.voices) if (!active.has(layer)) {
      voice.pause();
      this.voices.delete(layer);
    }
  }
}
