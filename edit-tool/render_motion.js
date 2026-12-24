// Renders moving-text layers to transparent PNG frames with headless Chrome (Puppeteer). Used by editor.py when exporting.
// usage: node render_motion.js job.json   (job: {W, H, fps, fontsDir, vendor, items: [{out, layer, code, fixed, d}]})
const fs = require("fs"), path = require("path"), {pathToFileURL} = require("url");
async function openRenderer(){
  const options={headless:true,args:["--no-sandbox"]};
  if(process.env.PT_RENDER_BROWSER)options.executablePath=process.env.PT_RENDER_BROWSER;
  let first;
  try{
    const puppeteer=require("puppeteer");
    try{return await puppeteer.launch(options);}catch(e){
      if(process.platform!=="win32" || options.executablePath)throw e;
      return await puppeteer.launch({...options,executablePath:path.join(process.env.ProgramFiles||"C:/Program Files","Google/Chrome/Application/chrome.exe")});
    }
  }catch(e){first=e;}
  try{return await require("playwright").chromium.launch(options);}catch(e){
    throw Error("A local Chromium motion renderer is unavailable. "+first.message);
  }
}
async function viewport(page, width, height){
  if(page.setViewport)return page.setViewport({width,height,deviceScaleFactor:1});
  return page.setViewportSize({width,height});
}
const fontFaces = (dir, files, aliases = false) => [...new Set(files.filter(Boolean))].map(file => {
  const name = path.basename(file), target = path.join(dir, name);
  if (!fs.existsSync(target)) return "";
  const css = family => `@font-face{font-family:${JSON.stringify(family)};src:url(${JSON.stringify(pathToFileURL(target).href)})}`;
  return css(aliases ? name.replace(/\.\w+$/, "") : "f:" + file);
}).join("");
function cropBounds(bounds, W, H, pad) {
  const x = Math.min(W - 1, Math.max(0, Math.floor(bounds[0] - pad)));
  const y = Math.min(H - 1, Math.max(0, Math.floor(bounds[1] - pad)));
  const width = Math.max(1, Math.min(W, Math.ceil(bounds[2] + pad)) - x);
  const height = Math.max(1, Math.min(H, Math.ceil(bounds[3] + pad)) - y);
  return {x, y, width, height};
}
// Render a positioned layer in the full canvas, then crop its visible frames for FFmpeg.
async function renderPositioned(browser, job, item, vendorURL) {
  const {W,H,fps} = job, layer = item.layer, page = await browser.newPage();
  try {
    await viewport(page,W,H);
    const files = fs.existsSync(job.fontsDir) ? fs.readdirSync(job.fontsDir).filter(f => /\.(ttf|otf)$/i.test(f)) : [];
    const scripts = ["gsap.min.js","CustomEase.min.js","ui-kit.js","ffx-presets.js","motion-core.js","scene-core.js","motion-player.js"];
    const html = path.join(item.out,"page.html");
    fs.writeFileSync(html,`<!doctype html><meta charset="utf-8"><style>
      ${fontFaces(job.fontsDir, files)}${fontFaces(job.fontsDir, files,true)}
      html,body{margin:0;overflow:hidden;background:transparent}#stage{position:relative;width:100vw;height:100vh}
      #motion{position:absolute;transform:translate(-50%,-50%)}</style><div id="stage"><div id="motion"></div></div>
      ${scripts.map(f=>`<script src="${vendorURL(f)}"></script>`).join("")}`);
    await page.goto(pathToFileURL(html).href);
    const asset = layer.media?.asset;
    const mediaFiles = asset ? {[asset]:pathToFileURL(path.join(job.mediaDir,asset)).href} : {};
    await page.evaluate(async ([L,W,H,total,files]) => {
      window.PT_MEDIA_FILES = files;
      await Promise.all([...document.fonts].map(font => font.load().catch(()=>{})));
      const el = document.querySelector("#motion"), def = id => L.stickDefinitions?.[id], own = def(L.anim);
      if (L.clipTransform) placeClipMotion(el.parentElement,L.clipTransform.anchor,L.clipTransform.placement,W,H);
      const fail = msg => { throw new Error(msg); };
      window.drawAt = t => {
        drawTemplateMotion(L,el,t,H,{W,kt:t,tot:total,sel:false},own,()=>{},fail);
        STICK.place(L,el,L.stickChain || [],t,W,H,def,()=>{});
      };
      window.waitForAsset = async () => {
        const node = el._motionBox?._asset;
        if (!node) return;
        if (node.tagName === "IMG") { await node.decode(); return; }
        // Screenshots must wait for the requested decoded frame, even on backward seeks.
        await new Promise((resolve,reject) => {
          const finish = error => {
            clearTimeout(timer);
            for (const ev of ["loadeddata","seeked","error"]) node.removeEventListener(ev,check);
            if (error) reject(error); else resolve();
          };
          const check = () => {
            if (node.error) return finish(new Error("Cannot decode " + L.media.name));
            node._sync();
            if (!node.seeking && node.readyState >= 2 && Math.abs(node.currentTime-node._target)<.001) finish();
          };
          const timer = setTimeout(() => finish(new Error("Timed out seeking " + L.media.name)),15000);
          for (const ev of ["loadeddata","seeked","error"]) node.addEventListener(ev,check);
          check();
        });
      };
    }, [layer,W,H,item.total,mediaFiles]);
    const n = Math.max(1,Math.ceil(item.total*fps-1e-6)+1);
    const bounds = await page.evaluate(([n,fps]) => {
      let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
      for (let i=0;i<n;i++) {
        drawAt(i/fps);
        for (const node of document.querySelectorAll("#motion,#motion *")) {
          const r=node.getBoundingClientRect();
          if (r.width<1 || r.height<1) continue;
          left=Math.min(left,r.left); top=Math.min(top,r.top); right=Math.max(right,r.right); bottom=Math.max(bottom,r.bottom);
        }
      }
      return right < left ? [0,0,1,1] : [left,top,right,bottom];
    }, [n,fps]);
    const shadow = Math.max(Math.abs(layer.shadowX ?? .35), Math.abs(layer.shadowY ?? .55)) + 3*(layer.shadowBlur ?? .45);
    const placement=layer.clipTransform?.placement;
    const scale=(placement?.scale??1)*Math.max(placement?.stretchX??1,placement?.stretchY??1);
    const clip = cropBounds(bounds,W,H,Math.ceil(Math.max(.08*H,layer.shadowOn ? shadow*H*(layer.placeScale ?? 1)/100 : 0)*scale));
    for (let i=0;i<n;i++) {
      await page.evaluate(async t=>{ drawAt(t); await waitForAsset(); },i/fps);
      await page.screenshot({path:path.join(item.out,String(i+1).padStart(4,"0")+".png"),clip,omitBackground:true});
    }
    fs.writeFileSync(path.join(item.out,"meta.json"),JSON.stringify({dx:clip.x-(layer.x??.5)*W,dy:clip.y-(layer.y??.5)*H,w:clip.width,h:clip.height,frames:n,fps}));
  } finally { await page.close(); }
}

(async () => {
  const b=await openRenderer();
  if(process.argv[2]==="--probe"){await b.close();return;}
  const job = JSON.parse(fs.readFileSync(process.argv[2], "utf8")), {W, H, fps} = job, V = f => pathToFileURL(path.join(job.vendor, f)).href;
  try {
    for (const it of job.items) {
      const L = {...it.layer, x: .5, y: .5}, fixed = !!it.fixed, d = it.d || 1;
      const shadowPad = L.shadowOn ? (Math.max(Math.abs(L.shadowX ?? .35), Math.abs(L.shadowY ?? .55)) + 3 * (L.shadowBlur ?? .45)) * H * (L.placeScale ?? 1) / 100 : 0;
      fs.mkdirSync(it.out, {recursive: true}); for (const f of fs.readdirSync(it.out)) fs.unlinkSync(path.join(it.out, f));
      if (it.layer.media || it.layer.stickChain?.length || it.layer.stickBase || it.layer.clipTransform) { await renderPositioned(b,job,it,V); continue; }
      if (it.scene) {
        const files = fs.existsSync(job.fontsDir) ? fs.readdirSync(job.fontsDir).filter(f => /\.(ttf|otf)$/i.test(f)) : [];
        const faces = fontFaces(job.fontsDir, files, true) + fontFaces(job.fontsDir, [L.allWordStyle?.font, ...(L.wordStyles || []).map(style => style?.font)]);
        const sh = path.join(it.out, "page.html");
        fs.writeFileSync(sh, `<!doctype html><html><head><meta charset="utf-8"><style>${faces}html,body{margin:0;background:transparent;overflow:hidden}#ov{position:relative;width:${W}px;height:${H}px}#e{position:absolute;left:0;top:0;width:${W}px;height:${H}px}</style></head><body><div id="ov"><div id="e"></div></div><script src="${V("gsap.min.js")}"></script><script src="${V("CustomEase.min.js")}"></script><script src="${V("ui-kit.js")}"></script><script src="${V("scene-core.js")}"></script><script src="${V("motion-core.js")}"></script></body></html>`);
        const pg = await b.newPage(); await viewport(pg,W,H); await pg.goto(pathToFileURL(sh).href);
        const len = await pg.evaluate(async ([code, layer, W, H]) => {
          await Promise.all([...document.fonts].map(f => f.load().catch(() => {}))); await document.fonts.ready;
          const host = document.getElementById("e");
          host.style.rotate = layer.rot ? layer.rot + "deg" : "";
          host.style.filter = MOCORE.shadow(layer, H);
          window.TL = SCENE_CORE.build(code, layer.words, host, W, H, MOCORE.sceneWordStyles(layer), {colors: layer.colors, scale: layer.sc, allWordStyle: layer.allWordStyle, layer}); await document.fonts.ready; return TL.duration();
        }, [ it.code, L, W, H]);
        const rate = L.templateRate || 1;
        const n = Math.max(1, Math.ceil(len / rate * fps - 1e-6) + 1);
        const seek = t => pg.evaluate(t => { TL.time(Math.min(TL.duration(), t)); }, t * rate);
        const u = await pg.evaluate(([n, fps, rate]) => {
          let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
          for (let i = 0; i < n; i++) {
            TL.time(Math.min(TL.duration(), i * rate / fps));
            for (const el of document.querySelectorAll("#e svg *")) { const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) continue; const cs = getComputedStyle(el); if (cs.opacity == "0" || cs.visibility == "hidden") continue; x0 = Math.min(x0, r.left); y0 = Math.min(y0, r.top); x1 = Math.max(x1, r.right); y1 = Math.max(y1, r.bottom); }
          }
          return x1 < x0 ? [0, 0, innerWidth, innerHeight] : [x0, y0, x1, y1];
        }, [ n, fps, rate]);
        const clip = cropBounds(u, W, H, Math.ceil(Math.max(.03 * H, shadowPad)));
        for (let i = 0; i < n; i++) { await seek(i / fps); await pg.screenshot({path: path.join(it.out, String(i + 1).padStart(4, "0") + ".png"), clip, omitBackground: true}); }
        await pg.close();
        fs.writeFileSync(path.join(it.out, "meta.json"), JSON.stringify({dx: clip.x - W / 2, dy: clip.y - H / 2, w: clip.width, h: clip.height, frames: n, fps}));
        continue;
      }
      const faces = fontFaces(job.fontsDir, [L.font, L.allWordStyle?.font, ...(L.accent || []).map(a => a.font), ...(L.wordStyles || []).map(a => a?.font)]);
      const html = path.join(it.out, "page.html");
      fs.writeFileSync(html, `<!doctype html><html><head><meta charset="utf-8"><style>${faces}html,body{margin:0;background:transparent;overflow:hidden}#ov{position:relative;width:${W}px;height:${H}px}#e{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%)}</style></head><body><div id="ov"><div id="e"></div></div><script src="${V("gsap.min.js")}"></script><script src="${V("ffx-presets.js")}"></script><script src="${V("motion-core.js")}"></script></body></html>`);
      const page = await b.newPage(); await viewport(page,W,H);
      await page.goto(pathToFileURL(html).href);
      // it.total (seconds on screen) is only set when the layer has an exit or keyframes: then the frames run to the layer's end (entrance, hold, exit), else they stop after the entrance and the last one is held.
      const len = await page.evaluate(async ([L, W, H, code, fixed, d, total, fps]) => {
        await Promise.all([...document.fonts].map(f => f.load().catch(() => {})));
        const e = document.getElementById("e"), {box, chars, words} = MOCORE.build(MOCORE.appearance(L, L.stackPreset), W, H, fixed), wr = MOCORE.wraps(box, L); e.appendChild(wr.top);
        e.style.filter = MOCORE.shadow(L, H);
        box.style.rotate = L.rot ? L.rot + "deg" : "";
        const tl = gsap.timeline({paused: true}); MOCORE.entrance(code, tl, {el: box, chars, words, d: fixed ? 1 : d, ease: MOCORE.easeFor(L)}, L);
        const out = gsap.timeline({paused: true}), hasOut = total && MOCORE.outro(out, wr.out, L), outAt = total - MOCORE.outLen(L);
        const kf = gsap.timeline({paused: true}), hasKf = total && MOCORE.keyframes(kf, wr.kf, L, W, H, box);
        const seek = t => { const du = tl.duration(); tl.time(du ? Math.min(du, fixed ? t * (L.templateRate || 1) : t * du / d) : 0); if (hasOut) out.time(Math.max(0, t - outAt)); if (hasKf) kf.time(t); };
        window.SEEK = t => { seek(t); if (wr.mb) MOCORE.blurAt(wr.mb, box, seek, t, 1 / fps, L.mb); };  // motion blur from how far it moved since the last frame
        await document.fonts.ready;
        return total || (fixed ? tl.duration() / (L.templateRate || 1) : d);
      }, [ L, W, H, it.code, fixed, d, it.total || 0, fps]);
      const n = Math.max(1, Math.ceil(len * fps - 1e-6) + 1);
      const u = await page.evaluate(([n, fps]) => {
        let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9; const e = document.getElementById("e");
        for (let i = 0; i < n; i++) {
          SEEK(i / fps);
          for (const el of [e, ...e.querySelectorAll("*")]) { const r = el.getBoundingClientRect(); if (r.width < 1 || r.height < 1) continue; x0 = Math.min(x0, r.left); y0 = Math.min(y0, r.top); x1 = Math.max(x1, r.right); y1 = Math.max(y1, r.bottom); }
        }
        return x1 < x0 ? [0, 0, innerWidth, innerHeight] : [x0, y0, x1, y1];
      }, [ n, fps]);
      const clip = cropBounds(u, W, H, Math.ceil(Math.max(.08 * H, shadowPad)));
      for (let i = 0; i < n; i++) {
        await page.evaluate(t => SEEK(t), i / fps);
        await page.screenshot({path: path.join(it.out, String(i + 1).padStart(4, "0") + ".png"), clip, omitBackground: true});
      }
      await page.close();
      fs.writeFileSync(path.join(it.out, "meta.json"), JSON.stringify({dx: clip.x - W / 2, dy: clip.y - H / 2, w: clip.width, h: clip.height, frames: n, fps}));
    }
  } finally { await b.close(); }
})().catch(e => { console.error(e && e.stack || e); process.exit(1); });
