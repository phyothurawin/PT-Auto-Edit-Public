const Explainer = (() => {
  let style, loading=false, busy=false, result;
  const status = text => $("#ex-status").textContent=text;
  function words(){
    if(!SEL || !D.words?.length) return status("Drag across words in the transcript first.");
    const first=D.words[Math.min(SEL.a,SEL.b)], last=D.words[Math.max(SEL.a,SEL.b)];
    if(!first || !last) return status("Select words in this clip.");
    mark({start:first[1],end:last[2]});
    if(!featureIsOpen("aicard"))setFeature("aicard",true);
    $("#explainer").open=true;
    drawAiCards();
  }
  const ranges=()=>dec(CUR).motion_ranges||[];
  const matches=(r,s)=>r.start===s.start && r.end===s.end;
  function select(range){
    aiMarks.set(JSON.stringify([OUT,CUR]),range);
    drawAiCards();
    Footage.strip(...(VIEW||[0,D.p.duration]));
  }
  async function mark(range,id){
    const key=JSON.stringify([OUT,CUR]);
    if(range.start==null || range.end==null)return select(range);
    const start=+range.start.toFixed(4),end=+range.end.toFixed(4);
    const existing=ranges().find(r=>matches(r,{start,end}));
    if(existing && !id)return select(existing);
    try{
      await decide("motionrange",{start,end,id});
      if(key!==JSON.stringify([OUT,CUR]))return;
      if(!ranges().some(r=>matches(r,{start,end})))return say("Restart the Clip Tool to enable motion placeholders.");
      select({start,end});
      $("#explainer-track").scrollIntoView({block:"nearest"});
    }catch(e){say(e.message);}
  }
  async function remove(){
    const item=ranges().find(r=>matches(r,aiRange()));
    if(!item)return;
    const key=JSON.stringify([OUT,CUR]);
    await decide("motionrangeremove",{id:item.id});
    if(key===JSON.stringify([OUT,CUR])){
      if(ranges().some(r=>r.id===item.id))return say("Restart the Clip Tool to edit motion placeholders.");
      select({});
    }
  }
  function bindDraft(btn,lane,item,cuts,a,b,start,end){
    const ready=result?.out===OUT && result.clip===CUR && matches(result,item);
    btn.dataset.draft="";
    if(ready)btn.dataset.ready="";
    btn.setAttribute("aria-pressed",String(matches(item,aiRange())));
    btn.title=btn.textContent=ready?"Preview ready":"Planned";
    btn.title+=" "+mt(item.start)+" - "+mt(item.end);
    btn.setAttribute("aria-label",btn.title);
    LayerTiming.bind(btn,lane,[a,b],{...item,min:Math.min(...cuts.map(c=>c.s)),max:Math.max(...cuts.map(c=>c.e)),
      minimum:.1,startEdge:start<=item.start,endEdge:end>=item.end},
      (start,end)=>mark({start,end},item.id),()=>{
        parkAt(start);
        setFeature("aicard",true);
        $("#explainer").open=true;
        select(item);
      });
  }
  function selection(){
    const {start,end}=aiRange();
    if(!(end>start)) return {error:"Mark start and end, or use selected words."};
    if(end-start<.1 || end-start>120)return {error:"Select 0.1–120 seconds of narration."};
    const cuts=flow(CUR);
    if(!cuts.some(x=>x.s<=start && start<x.e) || !cuts.some(x=>x.s<end && end<=x.e))
      return {error:"Place both marks inside kept footage."};
    const timed=D.words?.length;
    const lines=[];
    (timed?D.words:D.cues || []).forEach((row,i)=>{
      const [s,e,text]=timed?[row[1],row[2],D.p.caption_edits?.[i]??row[0]]:row;
      if(s>=end || e<=start || !text?.trim())return;
      const mid=(s+e)/2;
      if(timed && (mid<start || mid>=end))return;
      if(!cuts.some(c=>timed?mid>=c.s && mid<c.e:Math.max(start,c.s,s)<Math.min(end,c.e,e)))return;
      lines.push([Math.max(0,Number((s-start).toFixed(4))),text.trim()]);
    });
    if(!lines.length)return {error:"No narration here. Select speech or transcribe the clip first."};
    return {out:OUT,clip:CUR,start,end,style,lines,cues:!timed};
  }
  async function styles(){
    loading=true;
    try{
      const list=await api("/api/explainer");
      for(const [id,name] of Object.entries(list)){
        const button=document.createElement("button"),video=document.createElement("video");
        button.type="button";button.dataset.style=id;
        button.style.cssText="height:auto;white-space:normal;padding:6px";
        video.src="/api/explainer?sample="+encodeURIComponent(id);
        video.loop=video.muted=video.playsInline=true;
        video.style.cssText="display:block;width:100%;height:116px;margin-bottom:5px;object-fit:contain";
        button.append(video,name);button.onclick=()=>{style=id;refresh();};
        $("#ex-styles").append(button);
        style??=id;
      }
    }catch(e){status(e.message)}
    finally{loading=false;if(style)refresh()}
  }
  function refresh(){
    $("#motion-remove").hidden=!CUR || !ranges().some(r=>matches(r,aiRange()));
    const open=$("#explainer").open && D && CUR && featureIsOpen("aicard");
    for(const button of $("#ex-styles").children){
      const selected=style===button.dataset.style,video=button.firstChild;
      button.setAttribute("aria-pressed",String(selected));
      button.style.outline=selected?"2px solid #59bfac":"";
      button.disabled=busy;
      if(open && !matchMedia("(prefers-reduced-motion: reduce)").matches)video.play().catch(()=>{});
      else video.pause();
    }
    if(!open){$("#ex-result video").pause();return}
    if(!style && !loading)styles();
    const s=selection();
    $("#ex-speech").textContent=s.error || (s.cues?"Overlapping subtitle cues · ":"")+(s.end-s.start).toFixed(2)+"s · "+s.lines.map(x=>x[1]).join(" ");
    $("#ex-make").disabled=busy || !!s.error || !style;
    $("#ex-result").hidden=!result || result.key!==JSON.stringify(s);
    $("#ex-result button").disabled=busy;
    if($("#ex-result").hidden)$("#ex-result video").pause();
  }
  async function make(){
    const s=selection(), key=JSON.stringify(s);
    if(busy || s.error || !style)return;
    busy=true;refresh();status("Waiting for MCP · ask your agent to process motion_requests.");
    try{

      const response=await fetch("/api/explainer",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(s)});
      const data=await response.json();
      if(!response.ok || data.error)throw Error(data.error||"Render failed.");
      result={...data,key,out:s.out,clip:s.clip,start:s.start,end:s.end};
      drawStrip();
      $("#ex-result video").src="/api/explainer?"+new URLSearchParams({out:s.out,id:data.id});
      status(key===JSON.stringify(selection())?"Preview ready.":"Selection changed. Return to the original range to preview.");
    }catch(e){status(e.message)}
    finally{busy=false;refresh()}
  }
  async function insert(){
    if(busy || !result)return;
    const s=selection();
    if(result.key!==JSON.stringify(s))return refresh();
    busy=true;refresh();
    try{
      const d=await decide("footageadd",{value:{target:"canvas",start:s.start,end:s.end,file:result.file,fullFrame:true,explainer:true}});
      result=null;status("Added to Footage.");
      drawStrip();
      if(OUT===s.out && CUR===s.clip){Footage.select(d.p.decisions[CUR].footage.at(-1).id,s.start);Footage.paint();}
    }catch(e){status(e.message)}
    finally{busy=false;refresh()}
  }
  return {refresh,words,make,insert,mark,remove,bindDraft};
})();
