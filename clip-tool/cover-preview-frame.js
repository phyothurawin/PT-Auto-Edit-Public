// Freeze the editor's picture at the playhead. Only local, rasterized picture pixels
// leave this browser. The live preview and its editor overlays are never modified.
const CoverPreviewFrame = (() => {
  const omit = "#cardlay,#cover-ink,#cover-fade,#caption-overlay,#opening-hook-graphic,#motion-placement-grip,#view-handle,#blurlay,button";
  const SVG = "http://www.w3.org/2000/svg";
  class OriginalRequired extends Error {}
  const original = reason => { throw new OriginalRequired(reason); };

  function canvas(w,h) {
    const node = document.createElement("canvas");
    node.width = Math.max(1,Math.round(w)); node.height = Math.max(1,Math.round(h));
    return node;
  }
  function raster(element) {
    const w = element.videoWidth || element.naturalWidth || element.width;
    const h = element.videoHeight || element.naturalHeight || element.height;
    if (!w || !h || element instanceof HTMLVideoElement && (element.seeking || element.readyState < 2))
      original("A picture is still loading.");
    const scale = Math.min(1,1280/Math.max(w,h));
    const frame = canvas(w*scale,h*scale);
    frame.getContext("2d").drawImage(element,0,0,frame.width,frame.height);
    return frame.toDataURL(element instanceof HTMLVideoElement ? "image/jpeg" : "image/png",.93);
  }

  // Computed styles include parent transforms, clips, grades and current animation
  // values. Copy layout properties as resolved by the live browser, including z-order.
  function freeze(node, fonts) {
    if (node.nodeType === Node.TEXT_NODE) return node.cloneNode();
    if (!(node instanceof Element) || node.matches(omit)) return null;
    const style = getComputedStyle(node);
    if (style.display === "none" || style.visibility === "hidden" || Number(style.opacity) === 0) return null;
    if (style.backdropFilter && style.backdropFilter !== "none") original("This effect uses a backdrop filter.");
    if (node.closest("#motion-overlay")) {
      // Generated decorations and external SVG resources cannot be read back as
      // independent pixels. Preserve their appearance with the source renderer.
      if (["::before","::after"].some(p=>!["none","normal"].includes(getComputedStyle(node,p).content)))
        original("This motion uses generated artwork.");
      if (node instanceof SVGElement && node.hasAttribute("href") && !/^(#|data:)/.test(node.getAttribute("href")))
        original("This motion uses an external graphic.");
    }
    if (node.closest("#motion-overlay") && node.textContent.trim()) {
      const used = style.fontFamily.toLowerCase().split(",").map(name=>name.trim().replace(/["']/g,""));
      for (const file of motionFonts.keys()) {
        for (const family of ["f:"+file,file.replace(/\.\w+$/,"")]) {
          if (used.includes(family.toLowerCase())) fonts.set(family,file);
        }
      }
    }
    const media = node.matches("video,canvas,img");
    const copy = media ? document.createElement("img") : node.cloneNode(false);
    for (const attr of [...copy.attributes]) {
      if (/^on|^(style|class|src|srcset|poster|autoplay|loading)$/i.test(attr.name)) copy.removeAttribute(attr.name);
    }
    for (const prop of style) {
      if (prop.startsWith("--") || /^(animation|transition|cursor|pointer-events|outline|scroll|view-transition)/.test(prop)) continue;
      let value = style.getPropertyValue(prop);
      if (node.id === "privacy-picture" && prop === "filter") value = "none"; // composited below
      if (/url\(/i.test(value) && !/^url\(["']?data:/i.test(value)) original("This effect needs its original asset.");
      copy.style.setProperty(prop,value);
    }
    if (media) {
      copy.src = raster(node);
    } else {
      for (const child of node.childNodes) {
        const frozen = freeze(child,fonts);
        if (frozen) copy.append(frozen);
      }
    }
    return copy;
  }
  async function image(url) {
    const img = new Image(); img.src = url; await img.decode(); return img;
  }
  async function waitForPicture(video) {
    if (!video.seeking && video.readyState >= 2) return;
    await new Promise((resolve,reject) => {
      const finish = error => {
        clearTimeout(timer);
        for (const event of ["seeked","loadeddata","error"]) video.removeEventListener(event,check);
        error ? reject(error) : resolve();
      };
      const check = () => {
        if (video.error) finish(Error("The preview could not decode this frame."));
        else if (!video.seeking && video.readyState >= 2) finish();
      };
      const timer = setTimeout(() => finish(Error("The frame is still loading. Pause on the picture and try again.")),4500);
      for (const event of ["seeked","loadeddata","error"]) video.addEventListener(event,check);
      check();
    });
  }
  function privacyMasks() {
    const plane = document.querySelector("#privacy-picture");
    if (getComputedStyle(plane).filter === "none") return [];
    if (!plane.style.filter.includes("output-blur-filter")) original("This picture uses a different privacy filter.");
    const filter = document.querySelector("#output-blur-filter");
    const masks = [...filter.querySelectorAll("feImage")].map(el => ({
      src: el.getAttribute("href"), rect:["x","y","width","height"].map(k=>Number(el.getAttribute(k))),
      sigma:Number(el.previousElementSibling?.getAttribute("stdDeviation"))
    }));
    if (!masks.length || masks.some(m=>!m.src?.startsWith("data:image/png") || !m.rect.every(Number.isFinite) || !(m.sigma>0)))
      original("This privacy mask needs the original renderer.");
    return masks;
  }
  async function maskPicture(surface, masks) {
    const ctx = surface.getContext("2d");
    for (const mask of masks) {
      const patch = canvas(surface.width,surface.height), p = patch.getContext("2d");
      if (!("filter" in p)) original("This browser needs the original renderer for privacy blur.");
      p.filter = "blur("+mask.sigma+"px)";
      p.drawImage(surface,0,0);
      p.filter = "none"; p.globalCompositeOperation = "destination-in";
      p.drawImage(await image(mask.src),...mask.rect);
      ctx.drawImage(patch,0,0);
    }
  }

  async function embeddedFonts(fonts) {
    const rules = [];
    const data = new Map();
    for (const [family,file] of fonts) {
      if (!data.has(file)) {
        const res = await fetch("/api/motionfont?"+new URLSearchParams({font:file}));
        if (!res.ok) original("This motion font needs the original renderer.");
        const blob = await res.blob();
        data.set(file,await new Promise((resolve,reject)=>{
          const reader=new FileReader();
          reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(reader.error);
          reader.readAsDataURL(blob);
        }));
      }
      rules.push("@font-face{font-family:"+CSS.escape(family)+";src:url("+JSON.stringify(data.get(file))+")}");
    }
    return rules.join("\n");
  }
  function layersReady() {
    const matte = document.querySelector("#desk-matte"), bl = document.querySelector("#blay");
    if (!Footage.captureReady() || !matte.hidden && (!matte.naturalWidth || matte.dataset.pending)) return false;
    if (!bl.getClientRects().length) return true;
    const item = [...bl.querySelectorAll("video,img")].find(el=>getComputedStyle(el).display!=="none");
    return !item || (item instanceof HTMLVideoElement ? !item.seeking && item.readyState>=2 : item.complete && item.naturalWidth);
  }
  async function picture(isCurrent=()=>true) {
    const stage = document.querySelector(".stage");
    if (!document.querySelector("#view-source").hidden || SourceViews.isMask() || ScreenEdit.isPicking())
      throw Error("Finish placing the camera, screen or mask before capturing the cover.");
    const raw = SourceRuler.inspecting();
    if (raw && (BLW.length || dec(CUR).link_covers?.length))
      throw Error("Return to the edited preview to capture the picture with its privacy masks.");
    if (!raw) {
      const deadline=performance.now()+1800;
      while (!layersReady()) {
        if (performance.now()>=deadline) original("An overlay is still decoding.");
        await new Promise(resolve=>setTimeout(resolve,32));
        Footage.paint();SourceViews.paint();brollTick();
      }
    }
    // After this synchronous snapshot all encoding is independent of navigation.
    if(!isCurrent())return null;
    const [ow,oh] = D.screen_output;
    const w = stage.clientWidth, h = stage.clientHeight;
    if (!w || !h) throw Error("Open the video preview before capturing.");
    const blur = document.querySelector("#blurlay");
    if (blur.getClientRects().length && getComputedStyle(blur).visibility !== "hidden" && blur.querySelector(".bf"))
      original("This source blur uses the original renderer.");
    const masks = privacyMasks();
    const stageRect = stage.getBoundingClientRect();
    const boxes = [...stage.querySelectorAll("#visible-link-covers i")].filter(el=>el.getClientRects().length).map(el=>{
      const r=el.getBoundingClientRect();
      return [r.left-stageRect.left,r.top-stageRect.top,r.width,r.height];
    });
    const fonts = new Map();
    const root = freeze(document.querySelector("#privacy-picture"),fonts);
    if (!root) original("The preview picture is unavailable.");
    const svg = document.createElementNS(SVG,"svg");
    svg.setAttribute("width",w);svg.setAttribute("height",h);
    const view = document.createElementNS(SVG,"foreignObject");
    view.setAttribute("width",w);view.setAttribute("height",h);
    Object.assign(root.style,{position:"relative",inset:"auto",width:w+"px",height:h+"px"});
    if (fonts.size) {
      const style = document.createElementNS(SVG,"style");
      style.textContent = await embeddedFonts(fonts);
      svg.append(style);
    }
    view.append(root);svg.append(view);
    const markup = new XMLSerializer().serializeToString(svg);
    const surface = canvas(w,h), ctx = surface.getContext("2d");
    ctx.fillStyle="black";ctx.fillRect(0,0,w,h);
    ctx.drawImage(await image("data:image/svg+xml;charset=utf-8,"+encodeURIComponent(markup)),0,0);
    await maskPicture(surface,masks);
    ctx.fillStyle = "black";
    for (const rect of boxes) ctx.fillRect(...rect);
    const k = Math.min(w/ow,h/oh), sw=ow*k, sh=oh*k;
    const size = Math.min(1,960/sh,540/sw), out=canvas(sw*size,sh*size);
    out.getContext("2d").drawImage(surface,(w-sw)/2,(h-sh)/2,sw,sh,0,0,out.width,out.height);
    return new Promise((resolve,reject)=>out.toBlob(blob=>blob?resolve(blob):reject(Error("Could not encode the preview.")),"image/png"));
  }
  return {waitForPicture,picture,OriginalRequired};
})();
