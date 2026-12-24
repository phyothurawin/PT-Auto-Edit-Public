// The timecode ruler shares the clip tracks' source-time range. Drawing it never seeks or selects.
const TimelineTimecode = (() => {
  let ruler, canvas, pointer, previousPaint = "";
  function draw() {
    if (!ruler || !D || !CUR) return;
    const {a,b,w,T} = tlRange(), width = ruler.clientWidth, height = ruler.clientHeight;
    if (width < 1 || height < 1 || w <= 0) return;
    const fps = Math.max(1, Math.round(D.p.fps || 25));
    const ranges = names().filter(inc).flatMap(c => kept(c))
      .filter(s => s.e > a && s.s < b).map(s => [Math.max(a,s.s), Math.min(b,s.e)]);
    const ratio = window.devicePixelRatio || 1, style = getComputedStyle(ruler);
    const ink = style.color, tick = style.getPropertyValue("--dim").trim();
    const key = JSON.stringify([a,b,T,width,height,ratio,fps,ink,tick,ranges]);
    if (key === previousPaint) return;
    previousPaint = key;
    ruler.setAttribute("aria-valuemin",a);ruler.setAttribute("aria-valuemax",b);
    canvas.width = Math.round(width*ratio);canvas.height = Math.round(height*ratio);
    const ctx = canvas.getContext("2d");
    ctx.scale(canvas.width/width,canvas.height/height);
    const x = t => (t-a)/w*width;
    ctx.font = "11px system-ui, sans-serif";
    ctx.textBaseline = "top";
    const labelWidth = Math.ceil(ctx.measureText("00:00:00:00").width);
    const minimum = (labelWidth+28)*w/width;
    const frames = [1,2,5,10,15].filter(n => n < fps).map(n => n/fps);
    const steps = [...frames,1,2,5,10,15,30,60,120,300,600,900,1800,3600,7200,14400,43200,86400];
    const major = steps.find(v => v >= minimum) || Math.ceil(minimum/86400)*86400;
    const divisions = major < 1 ? Math.round(major*fps) : [10,5,2,1].find(n => major/n*width/w >= 7) || 1;
    const minor = major/divisions, base = height-3;
    let labelEnd = -Infinity;
    for (let i=Math.ceil(a/minor-1e-8); i<=Math.floor(b/minor+1e-8); i++) {
      const t = i*minor, px = Math.min(width-1,Math.max(0,Math.round(x(t))));
      const large = i%divisions === 0, h = large ? 9 : 5;
      ctx.fillStyle = large ? ink : tick;
      ctx.fillRect(px,base-h,1,h);
      if (large) {
        const left = Math.max(1,Math.min(px-labelWidth/2,width-labelWidth-1));
        if (left > labelEnd+4) {
          ctx.fillText(tcf(t+1e-8),left,1);
          labelEnd = left+labelWidth;
        }
      }
    }
    ctx.fillStyle = "#ddbb48";
    for (const [s,e] of ranges) ctx.fillRect(x(s),height-2,Math.max(1,x(e)-x(s)),2);
    position(V().currentTime);
  }
  function position(t) {
    if (!pointer || !D || !Number.isFinite(t)) return;
    const {a,b,w} = tlRange();
    pointer.hidden = w <= 0 || t < a || t > b;
    if (!pointer.hidden) pointer.style.left = "min("+((t-a)/w*100)+"%, calc(100% - 1px))";
    ruler.setAttribute("aria-valuenow",Number(t.toFixed(3)));
    ruler.setAttribute("aria-valuetext",tcf(t));
  }
  function install() {
    ruler = $("#ticks");canvas = ruler.querySelector("canvas");pointer = ruler.querySelector("i");
    new ResizeObserver(draw).observe(ruler);
    ruler.addEventListener("keydown",e => {
      if (!D || !CUR || !["Home","End"].includes(e.key) || e.ctrlKey || e.altKey || e.metaKey) return;
      e.preventDefault();e.stopPropagation();
      const {a,b}=tlRange(),t=e.key === "Home" ? a : b;
      if(TimelinePlayback.resumeOnSeek())TimelinePlayback.resumeAt(t);else parkAt(t);
    });
  }
  return {draw,position,install};
})();

// The ruler navigates source time. It has no clip, segment or layer selection handlers.
const SourceRuler=(()=>{
  let ruler,marks,head,label,revision="",gesture=null,queued=null;
  let parked=null;
  const inspecting=()=>parked!==null;
  function leave(restore=false){
    if(!parked)return;
    const old=parked;parked=null;
    label.textContent="Source time";
    if(queued!==null){cancelAnimationFrame(queued);queued=null;}
    if(gesture){
      const id=gesture.id;gesture=null;
      if(ruler.hasPointerCapture(id))ruler.releasePointerCapture(id);
    }
    $(".stage").classList.remove("source-inspection");
    $("#ruler-return").hidden=true;
    if(restore && CUR===old.clip && OUT===old.project)parkAt(old.time);
    if(OUT===old.project && D?.p?.resolved?.[CUR]){layFrame();layCard();invalidatePreviewFrame();}
  }
  const clamp=(v,lo,hi)=>Math.min(hi,Math.max(lo,v));
  function elapsed(seconds,decimals=0){
    const units=10**decimals, n=Math.round(Math.max(0,seconds)*units),s=Math.floor(n/units);
    const two=v=>String(v).padStart(2,"0"),h=Math.floor(s/3600),m=Math.floor(s/60)%60;
    return (h?h+":"+two(m):m)+":"+two(s%60)+(decimals?"."+String(n%units).padStart(decimals,"0"):"");
  }
  function draw(){
    if(!D || !CUR || !ruler)return;
    const {a,b,w,T}=tlRange(),width=ruler.clientWidth;
    if(!width || !(w>0))return;
    const key=[a,b,width,T].join("|");
    if(key!==revision){
      revision=key;
      const minStep=(T>=3600?82:65)*w/width;
      const steps=[.01,.02,.05,.1,.2,.5,1,2,5,10,15,30,60,120,300,600,900,1800,3600,7200,14400,21600,43200,86400];
      const major=steps.find(s=>s>=minStep) || Math.ceil(minStep/86400)*86400;
      const splits=major/5*width/w>=7?5:2, minor=major/splits;
      const nodes=document.createDocumentFragment();
      for(let n=Math.ceil(a/minor-1e-8);n<=Math.floor(b/minor+1e-8);n++){
        const t=n*minor, tick=document.createElement("i");
        tick.style.left=clamp((t-a)/w*100,0,100)+"%";
        if(n%splits===0){
          tick.className="major";
          const number=document.createElement("span");number.textContent=elapsed(t,major<.1?2:major<1?1:0);
          // Keep edge labels inside the same coordinates as the waveform.
          const x=(t-a)/w*width;
          if(x<24)number.className="first";else if(width-x<24)number.className="last";
          tick.append(number);
        }
        nodes.append(tick);
      }
      marks.replaceChildren(nodes);
      ruler.setAttribute("aria-valuemax",String(T));
    }
    position(V().currentTime);
  }
  function position(t){
    if(!ruler || !D || !Number.isFinite(t))return;
    const {a,b,w}=tlRange();
    head.hidden=w<=0 || t<a || t>b;
    if(!head.hidden)head.style.left=clamp((t-a)/w*100,0,100)+"%";
    ruler.setAttribute("aria-valuenow",String(+t.toFixed(3)));
    ruler.setAttribute("aria-valuetext",elapsed(t,2));
  }
  function at(x){
    const box=ruler.getBoundingClientRect(),{a,w}=tlRange();
    return a+w*clamp((x-box.left)/box.width,0,1);
  }
  function enter(){
    if(!parked){
      parked={time:V().currentTime,clip:CUR,project:OUT};
      $(".stage").classList.add("source-inspection");
      $("#ruler-return").hidden=false;
      musicPlayer.pause();LocalMusic.pause();paintMotions();
      for(const media of document.querySelectorAll("#brollv,.footage-decoder"))media.pause();
    }
  }
  function seek(t){
    enter();
    parkAt(t,true);
    position(t);
  }
  function finish(e){
    if(!gesture || e.pointerId!==gesture.id)return;
    const current=gesture;gesture=null;
    if(queued!==null){cancelAnimationFrame(queued);queued=null;}
    if(e.type==="pointerup" && current.clip===CUR && current.project===OUT){
      const t=at(e.clientX);
      if(current.resume)TimelinePlayback.resumeAt(t);
      else if(Math.abs(V().currentTime-t)>.00001)seek(t);
    }
    if(ruler.hasPointerCapture(current.id))ruler.releasePointerCapture(current.id);
    if(e.type!=="pointerup")label.textContent="Source time";
  }
  function install(){
    ruler=$("#source-ruler");marks=ruler.querySelector(".ruler-marks");head=ruler.querySelector(".ruler-head");label=$("#source-ruler-label");
    ruler.addEventListener("pointerdown",e=>{
      if(!e.isPrimary || e.button!==0 || !D || !CUR || gesture)return;
      e.preventDefault();ruler.focus({preventScroll:true});
      label.textContent="Source time";
      const start=at(e.clientX);
      gesture={id:e.pointerId,clip:CUR,project:OUT,start,last:start,resume:TimelinePlayback.resumeOnSeek()};
      ruler.setPointerCapture(e.pointerId);seek(start);
    });
    ruler.addEventListener("pointermove",e=>{
      if(!gesture || gesture.id!==e.pointerId || gesture.clip!==CUR || gesture.project!==OUT)return;
      gesture.last=at(e.clientX);
      label.textContent="Δ "+elapsed(Math.abs(gesture.last-gesture.start),2);
      if(queued===null)queued=requestAnimationFrame(()=>{
        queued=null;if(gesture?.clip===CUR && gesture.project===OUT)seek(gesture.last);
      });
    });
    for(const event of ["pointerup","pointercancel","lostpointercapture"])ruler.addEventListener(event,finish);
    ruler.addEventListener("keydown",e=>{
      if(!D || !CUR || e.altKey || e.ctrlKey || e.metaKey)return;
      if(e.key==="ArrowLeft" || e.key==="ArrowRight"){
        e.preventDefault();e.stopPropagation();enter();label.textContent="Source time";
        stepSourceFrame(e.key==="ArrowLeft"?-1:1,e.shiftKey);return;
      }
      const {a,b}=tlRange();
      if(e.key!=="Home" && e.key!=="End")return;
      e.preventDefault();e.stopPropagation();label.textContent="Source time";
      const t=e.key==="Home"?a:b;
      if(TimelinePlayback.resumeOnSeek())TimelinePlayback.resumeAt(t);else seek(t);
    });
    // Editing a layer resumes its normal preview at the inspected time. The explicit
    // return control also restores the editor position saved before the first scrub.
    document.addEventListener("pointerdown",e=>{
      if(parked && !e.target.closest("#source-ruler,#ruler-return,.stage,.xport,.timeline-transport,#TLP .tlh,#ticks"))leave();
    },true);
    document.addEventListener("keydown",e=>{
      if(parked && e.key==="Escape" && !document.querySelector("dialog[open]")){
        e.preventDefault();e.stopImmediatePropagation();leave(true);
      }
    },true);
    for(const event of ["pointerdown","mousedown","click"])$(".stage").addEventListener(event,e=>{
      if(!parked || e.target.closest("button"))return;
      e.stopImmediatePropagation();
      if(event==="click"){e.preventDefault();togglePlay();}
    },true);
    new ResizeObserver(draw).observe(ruler);
  }
  return {install,draw,position,inspecting,leave};
})();
