function paintSharedEffect(L,e,on,H,t,context){
  const {TIMED,keptOver,stage,toClip,sourceHeight,FXC,SCENE,order}=context;
  e.style.display = on ? "" : "none"; if (!on) return;
  const s = L.strength, z = L.size; e.style.background = e.style.backdropFilter = e.style.webkitMaskImage = e.style.maskImage = e.style.opacity = e.style.mixBlendMode = "";
  if (TIMED[L.kind]) {  // the same maths as fx_timed in editor.py, measured in kept (exported) time
    const D = Math.max(.05, keptOver(L.t0, L.t1)), el = keptOver(L.t0, t), p = Math.min(1, Math.max(0, el / D)), k = Math.max(.05, s), W = stage.clientWidth, te = toClip(t) || 0;
    if (L.kind == "flash") { e.style.background = "#fff"; e.style.opacity = k * (p < .15 ? p / .15 : 1 - (p - .15) / .85); }
    else if (L.kind == "lensblur") { const x = Math.min(1, Math.max(0, (p - .5) * 2)), al = Math.min(1, 2 * p) * (1 - x) * (1 - x), sg = Math.max(2, s * .03 * sourceHeight) * H / sourceHeight * al; e.style.backdropFilter = sg > .1 ? `blur(${sg.toFixed(1)}px)` : ""; }
    else if (L.kind == "burn") {
      const env = Math.max(0, Math.min(1, el < .35 * D ? el / (.35 * D) : el < .4 * D ? 1 : 1 - (el - .4 * D) / (.6 * D)));
      e.style.background = "linear-gradient(135deg,#ff2200,#ff9a1a 35%,#ffe38a 60%,#1a0000 85%,#ff2200)"; e.style.backgroundSize = "300% 300%"; e.style.backgroundPosition = `${(p * 100).toFixed(0)}% ${(100 - p * 80).toFixed(0)}%`; e.style.mixBlendMode = "screen"; e.style.opacity = env * (.5 + .5 * s);
    }
    else if (L.kind == "shake") { const x = Math.min(1, Math.max(0, (p - .5) * 2)), am = .03 * k * (1 - x) * (1 - x); FXC.push({i: order, s: 1 + 4 * am, dx: am * W * (Math.sin(47 * te) + .6 * Math.sin(91 * te + 1)), dy: am * W * (Math.cos(53 * te) + .5 * Math.sin(83 * te + 2))}); }
    else { const m = .35 * k, ease = p * p * (3 - 2 * p); FXC.push({i: order, s: L.kind == "zoomin" ? 1 + m * ease : 1 + m * (1 - ease), dx: 0, dy: 0}); }
    return;
  }
  if (L.kind == "chroma") SCENE.chroma = Math.max(SCENE.chroma, s * .012 * stage.clientWidth * (.5 + z));  // approximation: even colour split (the export splits more toward the edges)
  else if (L.kind == "distort") FXC.push({i: order, s: 1 + .04 * s, dx: 0, dy: 0});  // rough stand-in: the export bends the edges, this only pushes in a little
  else if (L.kind == "vignette") e.style.background = `radial-gradient(ellipse farthest-corner at 50% 50%, rgba(0,0,0,0) ${Math.round(75 - 55 * s)}%, rgba(0,0,0,${(.35 + .6 * s).toFixed(2)}) 100%)`;
  else if (L.kind == "blur") { e.style.backdropFilter = `blur(${(s * .02 * H * .6).toFixed(1)}px)`; e.style.maskImage = e.style.webkitMaskImage = `radial-gradient(ellipse farthest-corner at 50% 50%, transparent ${Math.round((1 - z) * 100)}%, #000 100%)`; }
}
