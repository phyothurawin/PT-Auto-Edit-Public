const WorkspaceControls=(()=>{
  let still=null, imageUrl="";
  function rendering(dialog, active){
    dialog.querySelector("progress").hidden=!active;
    dialog.setAttribute("aria-busy",String(active));
  }
  function closeStill(){
    const dialog=document.querySelector("#still-dialog");
    const job=still;still=null;
    if(job){
      if(job.running)api("/api/still-cancel",{out:job.out,id:job.id}).catch(()=>{});
      job.abort.abort();
    }
    if(imageUrl){URL.revokeObjectURL(imageUrl);imageUrl="";}
    dialog.querySelector("img").removeAttribute("src");dialog.querySelector("img").hidden=true;
    rendering(dialog,false);
    if(dialog.open)dialog.close();
    document.querySelector("#still-button").setAttribute("aria-pressed","false");
  }
  async function showStill(){
    if(!D || !CUR || still)return;
    const video=V(), source=video.currentTime, near=brollPreviewTime(flow(CUR),source);
    if(!flow(CUR).some(s=>s.s<=source && source<s.e))return say("Place the playhead inside a kept part of this clip.");
    video.pause();
    const dialog=$("#still-dialog"), img=dialog.querySelector("img"), status=dialog.querySelector("p");
    const job={id:crypto.randomUUID(),out:OUT,clip:CUR,abort:new AbortController(),running:false};still=job;
    dialog.classList.remove("original-size");dialog.querySelector('[data-size]').disabled=true;
    dialog.querySelector('[data-size]').textContent="100%";status.textContent="Rendering this frame from the original…";
    $("#still-button").setAttribute("aria-pressed","true");rendering(dialog,true);dialog.showModal();
    try{
      await window.prepareToolSwitch();
      if(still!==job)return;
      job.running=true;
      const response=await fetch("/api/full-quality-still",{method:"POST",headers:{"Content-Type":"application/json"},signal:job.abort.signal,
        body:JSON.stringify({out:job.out,clip:job.clip,id:job.id,source,near})});
      job.running=false;
      if(!response.ok){const data=await response.json();throw Error(data.error||"Frame unavailable.");}
      const blob=await response.blob();if(still!==job)return;
      imageUrl=URL.createObjectURL(blob);img.src=imageUrl;await img.decode();if(still!==job)return;
      img.hidden=false;status.textContent=tcf(source)+" · "+img.naturalWidth+" × "+img.naturalHeight;
      dialog.querySelector('[data-size]').disabled=false;
    }catch(e){if(still===job)status.textContent=e.message;}
    finally{if(still===job)rendering(dialog,false);}
  }
  function init(){
    const dialog=$("#still-dialog");
    dialog.addEventListener("close",()=>{if(!dialog.open)closeStill();});
    dialog.querySelector("[data-size]").onclick=e=>{const expanded=dialog.classList.toggle("original-size");e.currentTarget.textContent=expanded?"Fit":"100%";};
    let drag=null, saved={};
    try{saved=JSON.parse(localStorage.getItem("ptPaneSizes")||"{}")||{};}catch{}
    const bars=[...document.querySelectorAll(".pane-split")], body=document.body;
    const mode=()=>body.classList.contains("batch-editor")?"batch":body.classList.contains("portrait")?"shorts":"clips";
    const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
    const store=()=>{try{localStorage.setItem("ptPaneSizes",JSON.stringify(saved));}catch{}};
    function apply(){
      const s=saved[mode()]||{}, w=body.clientWidth, h=body.clientHeight;
      const center=Math.min(230,w*.29), leftMin=Math.min(150,w*.2), rightMin=Math.min(215,w*.25);
      body.classList.toggle("custom-panes",Number.isFinite(s.left)&&Number.isFinite(s.right));
      if(body.classList.contains("custom-panes")){
        const left=clamp(s.left*w,leftMin,w-rightMin-center-32),right=clamp(s.right*w,rightMin,w-left-center-32);
        body.style.setProperty("--pane-left",left+"px");body.style.setProperty("--pane-right",right+"px");
      }
      for(const k of ["--tl-h","--tl-h2"]){
        if(Number.isFinite(s.timeline))body.style.setProperty(k,"max("+clamp(s.timeline*h,110,Math.max(110,h-200))+"px,calc(var(--wave-h,26px) + 98px))");
        else body.style.removeProperty(k);
      }
      for(const bar of bars){
        const target=$("#"+bar.getAttribute("aria-controls")), horizontal=bar.dataset.split==="timeline";
        const size=horizontal?target.offsetHeight:target.offsetWidth;
        bar.setAttribute("aria-valuenow",String(Math.round(100*size/(horizontal?h:w))));
      }
    }
    function sizes(){return {left:$("#L").offsetWidth,right:$("#D").offsetWidth,timeline:$("#TLP").offsetHeight};}
    function move(kind,initial,dx,dy){
      const w=body.clientWidth,h=body.clientHeight, s=saved[mode()]||={};
      if(kind==="timeline")s.timeline=(initial.timeline-dy)/h;
      else{const center=Math.min(230,w*.29),free=w-32-center;
        s.left=clamp(initial.left+(kind==="left"?dx:0),Math.min(150,w*.2),free-(kind==="left"?initial.right:Math.min(215,w*.25)))/w;
        s.right=clamp(initial.right-(kind==="right"?dx:0),Math.min(215,w*.25),free-s.left*w)/w;}
      apply();
    }
    for(const bar of bars){
      const kind=bar.dataset.split;
      bar.onpointerdown=e=>{if(e.button!==0)return;e.preventDefault();bar.setPointerCapture(e.pointerId);drag={bar,x:e.clientX,y:e.clientY,initial:sizes()};bar.classList.add("dragging");};
      bar.onpointermove=e=>{if(drag?.bar===bar)move(kind,drag.initial,e.clientX-drag.x,e.clientY-drag.y);};
      bar.onlostpointercapture=()=>{if(drag?.bar===bar){drag=null;bar.classList.remove("dragging");store();}};
      bar.onkeydown=e=>{if(!["ArrowUp","ArrowDown","ArrowLeft","ArrowRight"].includes(e.key))return;e.preventDefault();e.stopPropagation();
        move(kind,sizes(),e.key==="ArrowRight"?12:e.key==="ArrowLeft"?-12:0,e.key==="ArrowDown"?12:e.key==="ArrowUp"?-12:0);store();};
      bar.ondblclick=()=>{const s=saved[mode()]||{};if(kind==="timeline")delete s.timeline;else{delete s.left;delete s.right;}store();apply();};
    }
    new ResizeObserver(apply).observe(body);
    let previous=mode();new MutationObserver(()=>{if(mode()!==previous){previous=mode();apply();}}).observe(body,{attributes:true,attributeFilter:["class"]});
    apply();
  }
  return {init,showStill,closeStill};
})();
