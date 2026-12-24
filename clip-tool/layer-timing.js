// New timed overlays share a pointer gesture; the main source keeps its trim handles.
const LayerTiming=(()=>{
  let drag=null;
  function bind(el,lane,range,model,save,onClick){
    el.title+=" · Drag to move; drag an edge to trim";
    for(const edge of ["start","end"]){
      if(!model[edge+"Edge"])continue;
      const grip=document.createElement("i");grip.dataset.timeEdge=edge;el.append(grip);
    }
    el.onclick=e=>{if(!e.detail)onClick();};
    el.onpointerdown=e=>{
      if(e.button!==0||drag)return;
      const owner=JSON.stringify([OUT,CUR]),edge=e.target.dataset.timeEdge,box=lane.getBoundingClientRect(),origin=e.clientX;
      if(!box.width)return;
      e.preventDefault();e.stopPropagation();V().pause();
      const fps=D.p.fps||30,frame=1/fps;
      const timeAt=x=>{const source=range[0]+(x-box.left)*(range[1]-range[0])/box.width;
        return model.toTime?model.toTime(source):source;};
      const initial=timeAt(origin),length=model.end-model.start,abort=new AbortController(),opts={signal:abort.signal};
      let start=model.start,end=model.end,moved=false,ghost=null;
      const snap=v=>Math.round(v*fps)/fps, bound=(v,lo,hi)=>Math.max(lo,Math.min(hi,v));
      drag=el;lane.setPointerCapture(e.pointerId);
      function update(ev){
        if(ev.pointerId!==e.pointerId||(!moved&&Math.abs(ev.clientX-origin)<3))return;
        moved=true;
        const delta=snap(timeAt(ev.clientX)-initial),minimum=Math.min(model.minimum??frame,length);
        if(edge==="start")start=bound(model.start+delta,model.min,end-minimum);
        else if(edge==="end")end=bound(model.end+delta,start+minimum,model.max);
        else{
          start=bound(model.start+delta,model.min,model.openEnd?model.max-minimum:model.max-length);
          end=model.openEnd?model.max:start+length;
        }
        if(!ghost){ghost=document.createElement("span");ghost.className="time-drag-readout";lane.append(ghost);}
        ghost.textContent=mt(start)+" – "+mt(end);
        ghost.style.left=Math.max(0,Math.min(72,100*(ev.clientX-box.left)/box.width))+"%";
        el.style.transform=edge?"":`translateX(${(start-model.start)/(range[1]-range[0])*box.width}px)`;
      }
      function finish(ev){
        if(ev.pointerId!==e.pointerId)return;
        if(ev.type==="pointerup")update(ev);
        abort.abort();drag=null;ghost?.remove();el.style.transform="";
        if(lane.hasPointerCapture(e.pointerId))lane.releasePointerCapture(e.pointerId);
        if(owner!==JSON.stringify([OUT,CUR])||ev.type!=="pointerup")return;
        if(!moved){onClick();return;}
        if(start!==model.start||end!==model.end)Promise.resolve(save(start,end,edge)).catch(err=>say(err.message));
      }
      lane.addEventListener("pointermove",update,opts);
      for(const ev of ["pointerup","pointercancel","lostpointercapture"])lane.addEventListener(ev,finish,opts);
    };
  }
  function block(lane,text,start,end,a,b,row=0){
    const s=Math.max(a,start),e=Math.min(b,end);if(e<=s)return null;
    const el=document.createElement("button");el.type="button";el.textContent=text;el.title=text;
    Object.assign(el.style,{left:100*(s-a)/(b-a)+"%",width:100*(e-s)/(b-a)+"%",top:row*18+"px"});
    lane.append(el);return el;
  }
  function textTrack(kind,a,b){
    const isTitle=kind==="title",lane=$(isTitle?"#tstrip":"#caption-track");
    lane.replaceChildren();
    const clips=isTitle?names().filter(c=>D.p.mode==="vertical"&&inc(c)&&(dec(c).card??false)):
      CUR&&captionStyle().enabled?[CUR]:[];
    if(!isTitle)lane.hidden=lane.previousElementSibling.hidden=!clips.length;
    for(const c of clips){
      const d=dec(c),parts=flow(c),total=len(c),openEnd=isTitle?!d.cardsec:!d.caption_span;
      const start=isTitle?(d.cardstart||0):(d.caption_span?.[0]||0);
      const end=isTitle?Math.min(total,start+(d.cardsec||total)):Math.min(total,d.caption_span?.[1]??total);
      let visible=[[start,end]];
      for(const [left,right] of d[kind+"_gaps"]||[]){
        visible=visible.flatMap(([s,e])=>[[s,Math.min(e,left)],[Math.max(s,right),e]].filter(([s,e])=>s<e));
      }
      let clock=0;
      for(const part of parts){
        const next=clock+part.e-part.s;
        for(const [left,right] of visible){
          const lo=Math.max(clock,left),hi=Math.min(next,right);if(hi<=lo)continue;
          const s=part.s+lo-clock,e=part.s+hi-clock,el=block(lane,isTitle?nm(c):"Captions",s,e,a,b);
          if(!el)continue;
          if(isTitle)el.style.background=color(c);
          el.dataset.transformRef=c===CUR?Adjustment.ref(kind):"";
          const select=()=>{if(CUR!==c)selectFromTimeline(c);Adjustment.pick(kind);};
          bind(el,lane,[a,b],{start,end,min:0,max:total,openEnd,startEdge:s>=a&&lo===start,endEdge:e<=b&&hi===end,
            toTime:src=>editedAt(parts,src,lo,true)},async(from,to,edge)=>{
              if(CUR!==c)selectFromTimeline(c);
              await decide("layeredit",{targets:[[kind,""]],op:"range",clock:"edited",time:from,other:to});
              Adjustment.pick(kind);
            },select);
        }
        clock=next;
      }
    }
  }
  function callouts(a,b){
    const lane=$("#callout-track"),rows=dec(CUR).screen_callouts||[],parts=flow(CUR);
    lane.replaceChildren();lane.hidden=lane.previousElementSibling.hidden=!rows.length;
    lane.style.height=18*rows.length+"px";
    rows.forEach((row,i)=>{for(const part of parts){
      const s=Math.max(row.start,part.s),e=Math.min(row.end,part.e);
      const el=block(lane,row.label||"Arrow",s,e,a,b,i);if(!el)continue;
      el.dataset.transformRef=Adjustment.ref("callout",row.id);
      bind(el,lane,[a,b],{...row,min:Math.min(...parts.map(s=>s.s)),max:Math.max(...parts.map(s=>s.e)),minimum:.12,
        startEdge:row.start>=a&&s===row.start,endEdge:row.end<=b&&e===row.end},
        async(start,end)=>{await decide("screencallout",{value:{...row,start,end}});ScreenEdit.selectCall(row.id);},
        ()=>ScreenEdit.selectCall(row.id,true));
    }});
  }
  return {bind,textTrack,callouts};
})();
