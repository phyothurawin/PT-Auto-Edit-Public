// The preview and encoder sample the same 33³ RGB cube. Cache tables, not frames of the original recording.
function createColorPreview(tableUrl, onPaint, onError){
  const tables=new Map(), pending=new Map(), fetching=new Set(), failures=new Map();
  let timer, repaint, identity;
  function schedulePaint() {
    if(!repaint)repaint=requestAnimationFrame(()=>{
      repaint=null;
      onPaint();
    });
  }
  function schedule() {
    if (!timer && pending.size && fetching.size<2) timer=setTimeout(fetchTables,32);
  }
  function fetchTables() {
    timer=null;
    for (const [slot,key] of pending) {
      if (fetching.size>=2) break;
      pending.delete(slot);
      if (tables.has(key) || fetching.has(key)) continue;
      fetching.add(key);
      fetch(tableUrl+"?"+new URLSearchParams({recipe:key})).then(async r=>{
        if(!r.ok)throw Error("Could not load the selected color look");
        const bytes=new Uint8Array(await r.arrayBuffer());if(bytes.length!==33**3*3)throw Error("Invalid color table");
        if(tables.size>=32)tables.delete(tables.keys().next().value);
        tables.set(key,bytes);
        failures.delete(key);schedulePaint();
      }).catch(e=>{
        if(failures.size>=32)failures.delete(failures.keys().next().value);
        failures.set(key,Date.now());onError(e.message);
      }).finally(()=>{fetching.delete(key);schedule();});
    }
  }
  function lookup(recipe,slot="clip") {
    // Spatial detail is applied after the cube and has no effect on its contents.
    const tone={...recipe}; delete tone.sharpen; delete tone.detail; delete tone.vignette;
    if(!tone.file || tone.mix===0){delete tone.file;delete tone.mix;}
    if(!active(tone)){
      pending.delete(slot);
      if(!identity){
        identity=new Uint8Array(33**3*3);
        for(let b=0,i=0;b<33;b++)for(let g=0;g<33;g++)for(let r=0;r<33;r++){
          identity[i++]=Math.round(r*255/32);identity[i++]=Math.round(g*255/32);identity[i++]=Math.round(b*255/32);
        }
      }
      return identity;
    }
    const key=JSON.stringify(tone,Object.keys(tone).sort());
    pending.delete(slot);
    if(tables.has(key))return tables.get(key);
    if(!fetching.has(key) && !(Date.now()-failures.get(key)<5000)){pending.set(slot,key);schedule();}
    return null;
  }
  function active(cfg){return cfg && Object.keys(cfg).some(k=>k==="file" ? cfg.file && cfg.mix!==0 : k!=="mix" && cfg[k]);}
  function mapPixel(tab,r,g,b,out,i){
    r*=32/255;g*=32/255;b*=32/255;
    const x=Math.min(31,r|0),y=Math.min(31,g|0),z=Math.min(31,b|0),start=3*(x+33*y+1089*z);
    r-=x;g-=y;b-=z;
    for(let c=0;c<3;c++){
      const n=start+c;
      const lo=(tab[n]*(1-r)+tab[n+3]*r)*(1-g)+(tab[n+99]*(1-r)+tab[n+102]*r)*g;
      const hi=(tab[n+3267]*(1-r)+tab[n+3270]*r)*(1-g)+(tab[n+3366]*(1-r)+tab[n+3369]*r)*g;
      out[i+c]=lo*(1-b)+hi*b;
    }
  }
  const gpuCanvas=document.createElement("canvas"), software=document.createElement("canvas");
  const shaded=document.createElement("canvas");
  let gpu, last=null, sourceGeneration=0, observedSource=null, unsupported=null;
  let playingLimit=480, luma=new Float32Array(0), temp=new Float32Array(0);
  function forgetSource(){sourceGeneration++;last=null;}
  gpuCanvas.addEventListener("webglcontextlost",event=>{event.preventDefault();gpu=null;last=null;schedulePaint();});
  gpuCanvas.addEventListener("webglcontextrestored",()=>{gpu=undefined;unsupported=null;last=null;schedulePaint();});
  function picture(src,cfg,id,time=src.currentTime){
    if(!active(cfg))return src;
    const tab=lookup(cfg,id), w0=src.videoWidth,h0=src.videoHeight;
    if(!tab || !w0 || !h0)return src;
    if(observedSource!==src){
      for(const ev of ["loadeddata","seeked","emptied"]){observedSource?.removeEventListener(ev,forgetSource);src.addEventListener(ev,forgetSource);}
      observedSource=src;forgetSource();
    }
    if(gpu===undefined){
      try{gpu=createGradeRenderer(gpuCanvas);}catch{gpu=null;}
    }
    const moving=!src.paused || src.seeking;
    const useGpu=gpu && !(unsupported?.src===src && unsupported.url===src.currentSrc && unsupported.w===w0 && unsupported.h===h0);
    const frame=sourceGeneration+"|"+time;
    const sameFrame=last && last.tab===tab && last.frame===frame && last.vignette===(cfg.vignette||0) && last.w0===w0 && last.h0===h0 &&
      last.sharpen===(cfg.sharpen||0) && last.detail===(cfg.detail||0);
    if(sameFrame && (useGpu || last.moving===moving))return last.output;
    const limit=useGpu || !moving ? 960 : playingLimit;
    const scale=Math.min(1,limit/Math.max(w0,h0));
    const w=Math.max(1,Math.round(w0*scale)),h=Math.max(1,Math.round(h0*scale));
    let output;
    if(useGpu){
      try{output=gpu(src,tab,cfg,w,h,frame);}catch{/* Fall back on unsupported video textures. */}
      if(!output){unsupported={src,url:src.currentSrc,w:w0,h:h0};last=null;return picture(src,cfg,id,time);}
    }else{
      const start=performance.now();
      output=softwarePicture(src,tab,cfg,w,h);
      const ms=performance.now()-start;
      if(moving && ms>20 && playingLimit>240)playingLimit=Math.max(240,Math.floor(playingLimit*.8));
    }
    if(cfg.vignette){
      if(shaded.width!==w||shaded.height!==h){shaded.width=w;shaded.height=h;}
      const ctx=shaded.getContext("2d"),radius=Math.hypot(w,h)/2;
      ctx.clearRect(0,0,w,h);ctx.drawImage(output,0,0);
      const ramp=ctx.createRadialGradient(w/2,h/2,0,w/2,h/2,radius);
      for(let i=0;i<=16;i++)ramp.addColorStop(i/16,"rgba(0,0,0,"+(1-Math.cos(cfg.vignette*.009*i/16)**4)+")");
      ctx.fillStyle=ramp;ctx.fillRect(0,0,w,h);output=shaded;
    }
    last={tab,frame,vignette:cfg.vignette||0,w0,h0,moving,sharpen:cfg.sharpen||0,detail:cfg.detail||0,output};
    return output;
  }
  function softwarePicture(src,tab,cfg,w,h){
    const cv=software;
    if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h;}
    const ctx=cv.getContext("2d",{willReadFrequently:true});ctx.clearRect(0,0,w,h);ctx.drawImage(src,0,0,w,h);
    const im=ctx.getImageData(0,0,w,h),a=im.data;
    for(let i=0;i<a.length;i+=4)mapPixel(tab,a[i],a[i+1],a[i+2],a,i);
    if(cfg.sharpen||cfg.detail){
      if(luma.length!==w*h){luma=new Float32Array(w*h);temp=new Float32Array(w*h);}
      for(const [radius,strength] of [[1,cfg.sharpen],[3,cfg.detail]]){
        if(!strength)continue;
        for(let i=0;i<luma.length;i++)luma[i]=.2126*a[i*4]+.7152*a[i*4+1]+.0722*a[i*4+2];
        const weights=radius===1?[1,2,1]:[1,6,15,20,15,6,1], total=radius===1?4:64;
        temp.fill(0);
        for(let y=0;y<h;y++)for(let x=0;x<w;x++)for(let k=-radius;k<=radius;k++)
          temp[y*w+x]+=weights[k+radius]*luma[y*w+Math.max(0,Math.min(w-1,x+k))]/total;
        for(let y=0;y<h;y++)for(let x=0;x<w;x++){
          let sum=0;for(let k=-radius;k<=radius;k++)sum+=weights[k+radius]*temp[Math.max(0,Math.min(h-1,y+k))*w+x]/total;
          const i=y*w+x,delta=(luma[i]-sum)*strength/100;
          for(let c=0;c<3;c++)a[i*4+c]+=delta;
        }
      }
    }
    ctx.putImageData(im,0,0);return cv;
  }
  return {active,picture,lookup,mapPixel};
}
