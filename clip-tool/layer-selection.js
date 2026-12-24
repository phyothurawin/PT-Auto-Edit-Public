// Selection belongs to one clip. Range edits use one server request and one undo entry.
const LayerSelection=(()=>{
  let owner="",selected=new Set(),syncing=false,busy=false,mark=null,gesture=null;
  const key=(kind,id="")=>JSON.stringify([kind,String(id)]);
  const context=()=>JSON.stringify([OUT,CUR]);
  function clear(){owner=context();selected.clear();mark=null;}
  function observe(kind,id){
    if(owner!==context())clear();
    if(syncing)return;
    selected=kind==="main"?new Set():new Set([key(kind,id)]);
    mark=null;
  }
  function reconcile(items){
    if(owner!==context()||busy)return;
    const available=new Set(items.map(item=>key(item.type,item.id)));
    for(const value of selected){
      if(!available.has(value) && !(JSON.parse(value)[0]==="broll" && !currentBroll()))selected.delete(value);
    }
  }
  function has(value){return owner===context()&&selected.has(value);}
  function count(){return owner===context()?selected.size:0;}
  function show(){
    syncing=true;
    try{
      const last=Array.from(selected).at(-1);
      if(last){const [kind,id]=JSON.parse(last);Adjustment.pick(kind,id);}
      else Adjustment.pick();
    }finally{syncing=false;}
  }
  async function edit(op,time=V().currentTime,other=time){
    if(busy||!count())return;
    const ctx=context(),targets=Array.from(selected,value=>JSON.parse(value));
    V().pause();busy=true;
    try{
      const result=await decide("layeredit",{targets:SourceViews.linkedTargets(targets),op,time,other});
      if(ctx!==context())return;
      selected=new Set(SourceViews.singleTargets(result.undone||[]).map(([k,id])=>key(k,id)));mark=null;show();
      say(op==="remove"?"Selected layers removed":targets.length+" layer"+(targets.length===1?"":"s")+" updated");
    }catch(e){say(e.message);}
    finally{busy=false;}
  }
  function action(id){
    if(!count())return false;
    const op=({setstart:"start",setend:"end",removeseg:"remove",snapstart:"snapstart",snapend:"snapend"})[id];
    if(op){edit(op);return true;}
    if(id==="markcut"||id==="markadd"){
      if(mark?.id===id){const t=mark.t;mark=null;edit(id==="markcut"?"cut":"range",t,V().currentTime);}
      else{mark={id,t:V().currentTime};say("Move the playhead and press the same shortcut to finish the layer range.");}
      return true;
    }
    return false;
  }
  function install(){
    const host=$("#timeline-tracks");
    host.addEventListener("click",e=>{
      if(e.target.closest("[data-transform-ref]") && (e.ctrlKey||e.metaKey||e.shiftKey||gesture==="click")){
        e.preventDefault();e.stopImmediatePropagation();gesture=null;
      }
    },true);
    host.addEventListener("pointerdown",e=>{
      if(e.button!==0||!D)return;
      gesture=null;
      const block=e.target.closest("[data-transform-ref]"),value=block?.dataset.transformRef;
      if(!value)return;
      const [kind]=JSON.parse(value);
      if(kind==="main")return;
      const modifier=e.ctrlKey||e.metaKey||e.shiftKey;
      if(!modifier&&(!has(value)||count()<2||e.target.closest("[data-edge],[data-time-edge]")))return;
      e.preventDefault();e.stopImmediatePropagation();V().pause();
      if(modifier){
        if(owner!==context())clear();
        if(has(value))selected.delete(value);else selected.add(value);
        mark=null;gesture="click";show();return;
      }
      const lane=block.parentElement,range=VIEW||[0,D.p.duration],box=lane.getBoundingClientRect();
      const source=x=>Math.max(0,Math.min(D.p.duration,range[0]+(x-box.left)*(range[1]-range[0])/box.width));
      const origin=e.clientX,pid=e.pointerId,ctx=context(),abort=new AbortController(),opts={signal:abort.signal};
      lane.setPointerCapture(pid);
      const ghost=document.createElement("span");ghost.className="time-drag-readout";
      const move=ev=>{if(ev.pointerId!==pid||Math.abs(ev.clientX-origin)<3)return;
        ghost.textContent=count()+" layers · "+mt(source(ev.clientX));lane.append(ghost);
        ghost.style.left=Math.max(0,Math.min(72,100*(ev.clientX-box.left)/box.width))+"%";};
      const finish=ev=>{if(ev.pointerId!==pid)return;
        abort.abort();ghost.remove();gesture="click";if(lane.hasPointerCapture(pid))lane.releasePointerCapture(pid);
        if(ctx!==context()||ev.type!=="pointerup")return;
        if(Math.abs(ev.clientX-origin)>=3)edit("move",source(origin),source(ev.clientX));
        else{selected=new Set([value]);show();}
      };
      lane.addEventListener("pointermove",move,opts);
      for(const ev of ["pointerup","pointercancel","lostpointercapture"])lane.addEventListener(ev,finish,opts);
    },true);
  }
  return {has,count,observe,reconcile,clear,show,action,edit,install};
})();


// PT_LINKED_VIEWS_V1
