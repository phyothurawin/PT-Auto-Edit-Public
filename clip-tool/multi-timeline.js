const MultiTimeline=multiMode && (()=>{
  document.body.classList.add("multi");
  document.title="Multi-Video Timeline · Clip Tool";
  $("header h1").textContent="Clip Tool · Multi-Video";
  $("#drop h2").textContent="Multi-Video Timeline";
  $("#homePick span").textContent="Drop videos in playback order or click to choose files.";
  $("#recentLabel").textContent="Recent timelines";
  $("#new").textContent="Timelines";
  $("#recent").setAttribute("aria-label","Recent timelines");
  const home=document.createElement("button");
  home.textContent="Back to Clip Tool";
  home.onclick=()=>guard(async()=>{location.href="/"});
  $("header").prepend(home);
  const dock=document.createElement("section");
  dock.id="sequence";
  dock.hidden=true;
  $("header").after(dock);
  dock.innerHTML=`<div class="tools">
    <button id="seqPlay">▶ Play timeline</button><output id="seqTime"></output>
    <button data-op="split">Split</button><button data-op="join">Join next</button>
    <button data-op="separate">Separate</button><button data-op="remove">Remove</button>
    <button data-op="undo">Undo</button><button data-op="redo">Redo</button>
    <label class="push">Export <select id="seqMode"><option value="together">Together</option><option value="separate">Separately</option></select></label>
    <button class="primary" data-op="export">Export…</button><button id="seqFolder">Open folder</button>
    </div><details><summary>Arrange videos</summary><div id="rail" aria-label="Timeline clips"></div></details><div role="status"></div>`;
  const rail=$("#rail"), status=dock.querySelector("[role=status]");
  let group=0, piece=0, current=0, playing=false, pending=null, dragging=null, signature="", track=[], total=0;
  let readyOut="";
  const ready=()=>readyOut===loadedOut && !!$("#editor").contentWindow?.batchEditorReady;
  const video=()=>ready()?$("#editor").contentWindow.multiVideo?.():null;
  const stamp=t=>Math.floor(t/60)+":"+String(Math.floor(t%60)).padStart(2,"0")+"."+Math.floor(t*10%10);
  function pause(){
    playing=false;
    video()?.pause();
    $("#seqPlay").textContent="▶ Play timeline";
  }
  function controls(){
    const state=batch.multi;
    for(const button of dock.querySelectorAll("[data-op]")){
      const action=button.dataset.op;
      button.disabled=busy||batch.busy.includes("export")||({
        join:group>=state.groups.length-1,separate:state.groups[group]?.length<2,
        remove:state.groups.length<2,undo:!state.undo,redo:!state.redo
      })[action]===true;
    }
    $("#seqFolder").hidden=!state.folder;
    status.textContent=state.status+(state.status?" · ":"")+"Drag clips to reorder or edges to trim. Adjustments apply to every piece of the selected source.";
  }
  function updateHead(){
    const part=track[current], v=video();
    if(!part || !v || pending)return;
    const t=Math.min(part.e,Math.max(part.s,v.currentTime));
    const elapsed=part.from+t-part.s;
    $("#seqTime").textContent=stamp(elapsed)+" / "+stamp(total);
    const el=rail.children[group];
    if(el)el.querySelector(".needle").style.left=(elapsed-part.base)/part.length*100+"%";
  }
  function activate(n,t){
    const part=track[n];
    if(!part){pause();return}
    current=n;group=part.group;piece=part.piece;
    [...rail.children].forEach((el,i)=>{
      el.classList.toggle("active",i===group);
      el.querySelector(".needle").hidden=i!==group;
    });
    rail.children[group]?.scrollIntoView({block:"nearest",inline:"nearest"});
    pending={item:part.item,t:t??part.s};
    if(index!==part.item){
      index=part.item;
      view();
    }else if(video())seek();
    controls();
  }
  function seek(){
    const v=video();
    if(!v || pending?.item!==index)return;
    if(!v.readyState){v.addEventListener("loadedmetadata",seek,{once:true});return}
    v.currentTime=pending.t;pending=null;
    if(playing)v.play().catch(err=>{pause();msg(err.message)});
    updateHead();
  }
  window.multiReady=out=>{
    if(out!==loadedOut)return;
    readyOut=out;
    const frame=$("#editor").contentWindow;
    frame.document.getElementById("batchNav").hidden=true;
    for(const event of ["dragover","drop"])frame.document.addEventListener(event,e=>{
      if(!e.dataTransfer.types.includes("Files"))return;
      e.preventDefault();e.stopImmediatePropagation();
      if(event==="drop")document.dispatchEvent(new DragEvent("drop",{dataTransfer:e.dataTransfer}));
    },true);
    if(pending)seek();
    controls();
  };
  function tick(){
    const v=video(), part=track[current];
    if(v && part && !pending && index===part.item){
      if(playing && !v.seeking && (v.ended||v.currentTime>=part.e)){
        v.pause();
        if(current+1<track.length)activate(current+1);
        else pause();
      }
      updateHead();
    }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
  $("#seqPlay").onclick=()=>guard(async()=>{
    if(playing){pause();return}
    const part=track[current],t=video()?.currentTime;
    playing=true;$("#seqPlay").textContent="Ⅱ Pause";
    if(t>=part.e-.02 && current===track.length-1)activate(0);
    else activate(current,t>=part.s && t<part.e?t:part.s);
  });
  $("#seqFolder").onclick=()=>guard(()=>send("open-destination"));
  function apply(action,extra={}){
    const revision=batch.multi.revision, selected=group;
    pause();
    return guard(async()=>{
      const options={action,revision,group:selected,...extra};
      if(action==="split"){
        const clipTime=video()?.currentTime;
        options.piece=piece;options.at=clipTime;
        const part=track[current];
        if(!(clipTime>=part.s && clipTime<=part.e))throw Error("Click inside the clip at the split point.");
      }
      if(action==="export"){
        options.mode=$("#seqMode").value;
        const result=await send("destination");
        if(!result.folder)return;
        options.dest=result.folder;
      }
      try{
        await send("compose",{options});
        group=options.to??(action==="split"?selected+1:options.group);
        msg("");
      }finally{batch=await state()}
    });
  }
  for(const button of dock.querySelectorAll("[data-op]"))button.onclick=()=>apply(button.dataset.op);
  async function waveform(canvas,part){
    const q=new URLSearchParams({out:batch.items[part.item].out,t0:part.s,t1:part.e,n:240});
    try{
      const values=await read(await fetch("/api/wave?"+q));
      if(!Array.isArray(values))return;
      const ctx=canvas.getContext("2d");ctx.fillStyle="#84c7c7";
      values.forEach((v,i)=>ctx.fillRect(i,12-11*v,1,Math.max(1,22*v)));
    }catch{/* The source may have no audio. */}
  }
  function edge(el,i,side){
    const handle=document.createElement("i");
    handle.title=side==="s"?"Trim start":"Trim end";
    el.append(handle);
    handle.onpointerdown=e=>{
      if(busy)return;
      pause();e.stopPropagation();e.preventDefault();
      const pieces=batch.multi.groups[i],part=side==="s"?pieces[0]:pieces.at(-1);
      const duration=batch.multi.sources[part.item].duration;
      const scale=Number(el.dataset.duration)/el.clientWidth;
      const origin=e.clientX;
      el.draggable=false;handle.setPointerCapture(e.pointerId);
      const value=x=>Math.max(0,Math.min(duration,part[side]+(x-origin)*scale));
      handle.onpointermove=move=>{status.textContent=handle.title+" · "+stamp(value(move.clientX))};
      handle.onpointercancel=()=>{el.draggable=true;handle.onpointermove=null;controls()};
      handle.onpointerup=up=>{
        handle.onpointercancel();
        if(Math.abs(up.clientX-origin)>1)apply("trim",{group:i,[side]:value(up.clientX)});
      };
    };
    handle.onclick=e=>e.stopPropagation();
  }
  function draw(){
    dock.hidden=!batch?.multi?.groups.length;
    if(dock.hidden){signature="";track=[];pending=null;pause();readyOut="";return}
    controls();
    const state=batch.multi;
    const key=batch.id+JSON.stringify([state.groups,state.sources.map(s=>s.cuts)]);
    if(key===signature)return;
    const fresh=!signature.startsWith(batch.id);
    signature=key;pause();track=[];total=0;rail.replaceChildren();
    if(fresh)group=0;
    group=Math.min(group,state.groups.length-1);
    state.groups.forEach((parts,i)=>{
      const el=document.createElement("article"),base=total,first=track.length;
      el.draggable=true;el.tabIndex=0;
      parts.forEach((slice,j)=>{
        const source=state.sources[slice.item];
        for(const [a,b] of source.cuts){
          const s=Math.max(a,slice.s),e=Math.min(b,slice.e);
          if(e<=s)continue;
          const part={item:slice.item,s,e,group:i,piece:j,from:total,base};
          track.push(part);total+=e-s;
          const block=document.createElement("span");
          block.className="slice";block.style.flex=String(e-s)+" 1 0";
          block.textContent=batch.items[slice.item].name;
          block.title=block.textContent+" · "+stamp(s)+" – "+stamp(e);
          const canvas=document.createElement("canvas");
          canvas.width=240;canvas.height=24;
          const duration=document.createElement("small");
          duration.textContent=stamp(e-s);
          block.append(duration,canvas);el.append(block);
          waveform(canvas,part);
        }
      });
      const length=total-base;
      for(let k=first;k<track.length;k++)track[k].length=length;
      el.dataset.duration=length;
      el.style.width=Math.min(900,Math.max(156,length*10))+"px";
      if(!length)el.textContent="Empty · restore source trim";
      const needle=document.createElement("span");needle.className="needle";el.append(needle);
      edge(el,i,"s");edge(el,i,"e");
      el.onclick=e=>{
        const t=base+length*Math.max(0,Math.min(.99999,(e.clientX-el.getBoundingClientRect().left)/el.offsetWidth));
        const n=track.findIndex(p=>p.group===i && t<p.from+p.e-p.s);
        pause();
        if(n<0){group=i;controls();return}
        guard(async()=>activate(n,track[n].s+t-track[n].from));
      };
      el.onkeydown=e=>{if(e.key==="Enter" && length)guard(async()=>activate(first))};
      el.ondragstart=e=>{pause();dragging=i;e.dataTransfer.setData("text/plain",String(i))};
      el.ondragover=e=>{if(dragging!==null){e.preventDefault();e.stopPropagation();el.classList.add("over")}};
      el.ondragleave=()=>el.classList.remove("over");
      el.ondragend=()=>{dragging=null};
      el.ondrop=e=>{
        if(dragging===null)return;
        e.preventDefault();e.stopPropagation();el.classList.remove("over");
        if(dragging!==i)apply("move",{group:dragging,to:i});
        dragging=null;
      };
      rail.append(el);
    });
    controls();
    const n=track.findIndex(p=>p.group===group);
    if(n>=0)activate(n);
  }
  function selectSource(i){
    const n=track.findIndex(p=>p.item===i);
    if(n<0){msg("This video is outside the timeline. Undo its removal to restore it.");return}
    pause();activate(n);
  }
  return {draw,selectSource,ready};
})();
