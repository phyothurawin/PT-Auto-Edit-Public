// Project-scoped local review. Nothing runs until the editor opens this dialog.
globalThis.AudioReview=(()=>{
  const html=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const fmt=s=>Math.floor(s/60)+":"+String((s%60).toFixed(2)).padStart(5,"0");
  const button=()=>'<button type="button" class="ar-trigger" title="Scan ticked clips and download one local MP4 for AI review" onclick="AudioReview.open()">Audio Review</button>';
  const edgeName=(row,i)=>i===0?"Opening":i===row.checks.length-1?"Ending":
    "Join "+Math.floor((i+1)/2)+(i%2?" · outgoing":" · incoming");
  function open(readOnly=false){
    if(!CUR||!OUT||!D?.p?.resolved?.[CUR]||D.p.batch)return;
    const project=OUT,clip=CUR;
    V().pause();
    const d=document.createElement("dialog");
    d.className="ar-dialog";
    d.setAttribute("aria-label","Audio Review");
    d.innerHTML=`<header><div><small>LOCAL ONLY &nbsp; / &nbsp; ONE FILE FOR AI</small><h2>Audio Review</h2></div>
      <button data-close aria-label="Close audio review">×</button></header>
      <section class="ar-tools"><label>Scan <select data-scope aria-label="Review scope">
      <option value="selected">Ticked clips</option><option value="current">Current clip</option></select></label>
      <button data-scan class="ar-primary">Scan cuts</button>
      <label><input type="checkbox" data-filter> Flagged only</label>
      <button data-stop hidden>Stop</button><progress max="100" hidden></progress>
      <span class="ar-muted" role="status" aria-live="polite"></span></section>
      <div class="ar-body"><aside aria-label="Scanned clips"></aside><main></main></div>
      <footer><div data-reel aria-live="polite"></div><div data-media></div><div class="ar-muted" data-note></div></footer>`;
    document.body.append(d);
    const get=s=>d.querySelector(s),el=s=>get("[data-"+s+"]");
    let report,row,byNumber=new Map(),busy=false,job="",closed=false,stopped=false;
    const status=(s,error=false)=>{get("[role=status]").textContent=s;get("[role=status]").classList.toggle("ar-bad",error);};
    const resetMedia=()=>{get("audio,video")?.pause();el("media").replaceChildren();};
    async function request(action,extra={}){
      const r=await fetch("/api/audio-review",{method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({out:project,action,...extra})});
      const data=await r.json();
      if(!r.ok||data.error)throw Error(data.error||"Local review failed.");
      if(OUT!==project)throw Error("Project changed. Reopen Audio Review.");
      return data;
    }
    const note=()=>{el("note").textContent=readOnly?
      "Preview only while in Browser AI. Finish the session and open Audio Review from Segments to apply changes.":
      "Source audio only. No music, overlays or volume effects. Verify context by listening. Apply changes one clip at a time. Use the editor’s Undo to revert.";};
    function running(value){
      busy=value;
      d.setAttribute("aria-busy",String(value));
      for(const e of d.querySelectorAll("button:not([data-close],[data-stop]), select, input"))e.disabled=value;
      el("stop").hidden=!value;
      get("progress").hidden=!value;
      if(value)get("progress").value=0;
    }
    async function task(action,extra){
      stopped=false;
      const start=await request(action,extra);
      job=start.id;
      while(!closed&&!stopped){
        const data=await request("status",{id:job});
        if(closed||stopped)break;
        if(data.state==="ready"){job="";return data.result;}
        if(data.state!=="running")throw Error(data.message||"Review stopped.");
        status(data.label);
        get("progress").value=data.percent;
        await new Promise(resolve=>setTimeout(resolve,350));
      }
      if(job)await request("stop",{id:job});
      throw Error("Review stopped.");
    }
    function list(){
      const shown=report.clips.filter(c=>!el("filter").checked||c.flagged||!c.flow.length);
      if(!shown.includes(row))row=shown[0];
      get("aside").innerHTML=shown.map(c=>`<button data-item="${c.number}" aria-pressed="${c===row}">
        <small>${c.number} · ${c.duration.toFixed(1)}s ${c.protected?" · "+html(c.protected):""}</small>
        <b>${html(c.title)}</b>${byNumber.has(c.number)?'<small>MP4 · '+html(byNumber.get(c.number).start)+'</small>':""}<small class="${c.flagged?"ar-warn":""}">${c.flow.length?(c.flagged?c.flagged+" flagged":"No timing flags"):"Empty clip"}</small></button>`).join("");
      detail();
    }
    function detail(){
      resetMedia();note();
      if(!row||!row.flow.length){
        get("main").innerHTML=row?"<p>This clip has no kept material.</p>":"<p>No matching clips. Clear Flagged only or change the scan scope.</p>";
        return;
      }
      const segmentMap=byNumber.get(row.number)?.parts;
      const canApply=!row.protected&&!readOnly;
      const canCompare=row.moves>0;
      get("main").innerHTML=`<div class="ar-heading"><h3>${row.number}. ${html(row.title)}</h3>
      <div class="ar-actions"><button data-play="full">Play full cut</button>
      ${canCompare?'<button data-play="full" data-alt>Hear proposed cut</button>':""}
      <button data-play="video">Preview this clip as MP4</button>
      <button data-json>Save report</button></div>
      <div class="ar-muted">${row.protected?html(row.protected)+" · read only. ":""}${report.words?"Word timing + local audio":"No transcript. Audio flags only. Prepare Transcript to enable suggestions."}
      ${report.pitch?" · Pitch available":""} · ${row.checks.length} edges · ${row.flagged} flagged</div>
      ${segmentMap?'<details class="ar-mapping"><summary>Review MP4 times → original timeline</summary>'+segmentMap.map(p=>'<div>'+html(p.reel)+' → '+html(p.source)+' to '+html(p.until)+'</div>').join('')+'</details>':""}
      ${canCompare?'<div class="ar-muted">Flagged edges with all suggestions · '+row.flagged+' → '+row.preview_flags+' of '+row.checks.length+'. Listen to confirm.</div>':""}
      ${canCompare&&canApply?'<button class="ar-primary" data-apply="all">Apply '+row.moves+' timing suggestion'+(row.moves===1?"":"s")+'</button>':""}</div>
      ${row.checks.map((x,i)=>{
        if(el("filter").checked&&!x.issues.length)return "";
        const proposed=x.suggested!=null;
        const delta=proposed?Math.round((x.suggested-x.at)*1000):0;
        return `<section class="ar-edge ${x.issues.length?"ar-alert":""}" data-index="${i}">
        <div class="ar-line"><b>${edgeName(row,i)}</b><code>${fmt(x.at)}</code>
        <small>${x.gap?x.gap+" ms quiet":"No clear pause"}</small></div>
        ${x.issues.length?'<div class="ar-warn">'+html(x.issues.join(" · "))+'</div>':""}
        ${x.word!=null?`<p><span class="${x.side==="start"?"ar-muted":""}">${html(x.before)}</span> <strong aria-label="Cut">│</strong> <span class="${x.side==="end"?"ar-muted":""}">${html(x.after)}</span></p>`:""}
        <div class="ar-actions"><button data-play="source">Source ±5s</button><button data-play="join">As cut</button>
        ${proposed?'<button data-play="join" data-alt>Proposed</button>':""}
        ${proposed&&canApply?`<button data-apply="${i}">Apply ${delta>0?"+":""}${delta} ms → ${fmt(x.suggested)}</button>`:""}</div></section>`;
      }).join("")}`;
      get("main").scrollTop=0;
    }
    async function scan(keep=clip,download=true){
      resetMedia();
      byNumber.clear();
      el("reel").replaceChildren();
      report=row=null;
      get("aside").replaceChildren();
      get("main").textContent="Checking speech boundaries, then combining the kept audio into one MP4. Keep this window open. No files are uploaded.";
      status("Scanning cuts…");
      try{
        report=(await task("scan",{scope:el("scope").value,clip})).report;
      }catch(e){
        get("main").textContent="Choose Current clip to review just this cut, or tick clips in the editor and reopen Audio Review.";
        throw e;
      }
      row=report.clips.find(c=>c.key===keep);
      list();
      running(true);
      const flags=report.clips.filter(c=>c.flagged).length+" of "+report.clips.length+" clips flagged";
      status("Preparing one MP4 for AI…");
      const reel=await task("reel",{review:report.id});
      if(closed||stopped||OUT!==project)return;
      byNumber=new Map(reel.clips.map(c=>[c.number,c]));
      list();
      const a=document.createElement("a");
      a.href="/api/audio-review-file?"+new URLSearchParams({out:project,file:reel.file});
      a.download="Audio-Review-"+reel.file.slice(0,8)+".mp4";
      a.textContent=a.download;
      const skipped=report.clips.length-reel.clips.length;
      const line=document.createElement("div");
      line.textContent=reel.clips.length+(reel.clips.length===1?" clip · ":" clips · ")+(reel.size/1000000).toFixed(2)+" MB"+
        (skipped?" · "+skipped+" empty skipped":"")+
        (download?" · Attach this one file to chat. Click the filename if the download didn’t start.":" · Cuts changed. Download the updated file before sharing.");
      el("reel").append(a,line);
      status(flags+" · MP4 ready");
      if(download)a.click();
    }
    async function play(btn,index){
      resetMedia();
      const kind=btn.dataset.play,proposed=btn.hasAttribute("data-alt");
      const media=await task("preview",{review:report.id,clip:row.key,kind,index,proposed});
      const url="/api/audio-review-file?"+new URLSearchParams({out:project,file:media.file});
      const player=document.createElement(kind==="video"?"video":"audio");
      player.controls=true;player.src=url;player.preload="auto";
      const a=document.createElement("a");
      a.href=url;a.download="Clip-"+row.number+"-"+kind+(proposed?"-proposed":"")+(kind==="video"?".mp4":".wav");
      a.textContent=kind==="video"?"Download MP4":"Download WAV";
      const desc=document.createElement("span");
      desc.textContent=(proposed?"Proposed · ":"")+btn.textContent+(media.marker==null?"":" · cut at "+media.marker.toFixed(2)+"s");
      el("media").append(desc,player,a);
      status("Ready · "+media.seconds.toFixed(1)+"s");
      if(kind!=="video")player.play().catch(()=>status("Press Play to listen."));
    }
    async function execute(fn){
      if(busy)return;
      running(true);
      try{await fn();}catch(e){status(e.message,true);}
      finally{running(false);job="";}
    }
    d.onkeydown=e=>e.stopPropagation();
    d.addEventListener("close",()=>{closed=true;resetMedia();d.remove();});
    d.onclick=e=>{
      const btn=e.target.closest("button");
      if(!btn)return;
      if(btn===el("close"))return d.close();
      if(btn===el("stop")){stopped=true;status("Stopping…");return;}
      if(busy)return;
      if(btn===el("scan"))return execute(()=>scan());
      if(btn.dataset.item){row=report.clips.find(c=>c.number===+btn.dataset.item);list();return;}
      if(btn.dataset.play)return execute(()=>play(btn,Number(btn.closest("[data-index]")?.dataset.index||0)));
      if(btn===el("json")){
        const a=document.createElement("a");
        a.href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:"application/json"}));
        a.download="Audio-Review.json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000);return;
      }
      if(btn.hasAttribute("data-apply")&&!readOnly&&!row.protected)return execute(async()=>{
        if(OUT!==project||CUR!==clip)throw Error("Selection changed. Reopen Audio Review.");
        const indices=btn.dataset.apply==="all"?row.checks.flatMap((x,i)=>x.suggested==null?[]:[i]):[Number(btn.dataset.apply)];
        resetMedia();el("stop").hidden=true;
        await decide("audio-review",{clip:row.key,review:report.id,edges:indices});
        el("stop").hidden=false;
        await scan(row.key,false);
        status("Timing saved. Use Undo in the editor to restore.");
      });
    };
    el("filter").onchange=()=>{if(report)list();};
    el("scope").onchange=()=>execute(()=>scan());
    note();d.showModal();execute(()=>scan());
  }
  return {open,button};
})();
