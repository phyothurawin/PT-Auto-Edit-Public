// A single setup screen. Reading the recording or a plan never starts a worker.
const ClipIntake=(()=>{
  let listing=null,preview=null,job={},choice="",mode="",request=0,timer=0,busy=false;
  let proxy=true,words=false,warning="";
  const url=(path,params={})=>path+"?"+new URLSearchParams({out:OUT,...params});
  const seconds=n=>{
    const ms=Math.round(n*1000),s=Math.floor(ms/1000);
    const fraction=ms%1000?("."+String(ms%1000).padStart(3,"0").replace(/0+$/,"")):"";
    return (s>=3600?Math.floor(s/3600)+":"+String(Math.floor(s/60)%60).padStart(2,"0"):Math.floor(s/60))+":"+String(s%60).padStart(2,"0")+fraction;
  };
  async function post(body){
    const r=await fetch("/api/intake-action",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({out:OUT,...body})});
    const data=await r.json();if(!r.ok || data.error)throw Error(data.error||"Setup request failed.");return data;
  }
  function openEditor(){location.href="/?out="+encodeURIComponent(job.editor_out || OUT);}
  async function open(){
    clearTimeout(timer);const id=++request;
    EditorExport.toolbar(null,"Reading the livestream’s clip plans…");
    $("#C").classList.add("setup","nr");
    $("#setup").innerHTML='<h2>Clip Tool</h2><p role="status">Reading plan files…</p>';
    try{
      const next=await api(url("/api/intake"));
      if(id!==request)return;
      listing=next;job=next.job||{};preview=null;warning="";
      choice=job.choice||"";mode=job.mode||"";
      proxy=job.proxy??SET.proxy??true;
      words=job.state==="running" && job.words===true;
      if(choice)await select(choice,mode,true);
      if(job.state==="running"){draw();poll();return;}
      draw();
    }catch(e){if(id===request)$("#setup").innerHTML='<p role="alert">'+esc(e.message)+'</p><button onclick="ClipIntake.open()">Retry</button>';}
  }
  async function select(value,format="",keepJob=false){
    if(!keepJob && value!==choice)words=false;
    const id=++request;choice=value;mode=format;preview=null;warning="";
    if(!keepJob)job={};
    draw();if(!choice)return;
    try{
      const result=await api(url("/api/intake-preview",{choice,...(format?{mode:format}:{})}));
      if(id===request){preview=result;mode=result.mode;}
    }catch(e){if(id===request)warning=e.message;}
    if(id===request)draw();
  }
  async function poll(){
    clearTimeout(timer);
    try{job=await api(url("/api/intake-status"));warning="";}catch(e){warning=e.message;}
    if(job.state==="done" && job.cut && job.editor_out){
      if(job.warnings?.length)sessionStorage.setItem("cut-report|"+job.editor_out,JSON.stringify([job.message,...job.warnings]));
      openEditor();return;
    }
    if(job.state==="done" && !job.cut){
      listing=await api(url("/api/intake"));
    }
    draw();
    if(job.state==="running")timer=setTimeout(poll,700);
  }
  async function start(cut,improve=false){
    if(busy || (cut && !preview))return;
    if(cut && listing.existing && choice==="@project" && !confirm("Rebuild these cuts from the saved plan? Your current edit will be backed up."))return;
    busy=true;warning="";draw();
    try{
      const data=await post({action:improve?"improve":cut?"cut":"transcript",choice,mode,version:preview?.version,proxy,words});
      if(data.out!==OUT){location.href="/?"+new URLSearchParams({out:data.out,setup:"1"});return;}
      job=data.job;
    }catch(e){warning=e.message;}
    finally{busy=false;draw();}
    if(job.state==="running")poll();
  }
  async function cancel(restart=false){
    if(busy)return;
    busy=true;clearTimeout(timer);warning="";draw();
    try{job=await post({action:"cancel",id:job.id});}
    catch(e){warning=e.message;}finally{busy=false;draw();}
    if(restart && job.state==="cancelled")await start(job.cut,job.improve);
    else if(job.state==="running")poll();
  }
  function draw(){
    if(!listing)return;
    const running=job.state==="running",locked=busy || running;
    EditorExport.toolbar(preview && !locked?{choice,mode,version:preview.version}:null,
      locked?"Wait for the current setup task to finish.":"Choose a clip plan to enable Let AI take over.");
    const controls=preview?`<div class="intake-count"><b>${preview.rows.length} ${preview.rows.length===1?"clip":"clips"}</b> · ${seconds(preview.seconds)} total
      <label>Format <select data-format ${locked?"disabled":""}><option value="vertical" ${mode==="vertical"?"selected":""}>Shorts</option><option value="landscape" ${mode==="landscape"?"selected":""}>Long clips</option></select></label></div>
      <p class="mu">Job folder <strong>${esc(preview.job_folder)}</strong></p>
      <ol class="intake-titles">${preview.rows.map(r=>`<li><span>${esc(r.title)}</span><time>${seconds(r.seconds)}</time></li>`).join("")}</ol>
      ${(preview.warnings||[]).map(v=>'<p class="mu">'+esc(v)+'</p>').join("")}
      <fieldset ${locked?"disabled":""}><legend>Prepare with this cut</legend>
      <label data-hint="Build a lighter video copy for smoother playback and scrubbing."><input type="checkbox" data-proxy ${proxy?"checked":""}> Playback proxy</label>
      <label data-hint="Transcribe the recording for word captions, text editing and AI cut review."><input type="checkbox" data-words ${words?"checked":""}> Prepare transcript and word timings <small data-transcript-note ${words?"":"hidden"}>(takes longer to transcribe)</small></label></fieldset>`:"";
    const hasPlans=listing.options.some(o=>!o.error);
    const prior=job.state && job.state!=="running";
    const progress=job.state?`<div role="status"><b>${esc(job.message||"Preparing")}</b><progress aria-label="Setup progress" max="100" value="${Number(job.percent)||0}"></progress>
      ${(job.warnings||[]).map(s=>'<p class="mu">'+esc(s)+'</p>').join("")}</div>`:"";
    $("#setup").innerHTML=`<div class="clip-intake"><header class="cut-heading"><h2>Clip Tool</h2><button type="button" data-cut-rules aria-label="AI cut instructions" title="Read and edit the instructions sent to the cut reviewer">⚙</button></header><p class="mu" style="overflow-wrap:anywhere">${esc(listing.source)}</p>${typeof LiveSync==="undefined"?"":LiveSync.summary(listing)}
      <div class="row"><button data-change>Choose another recording…</button>
      <button class="go intake-start" ${hasPlans?"disabled":"data-manual"}>Start</button></div>
      ${hasPlans?`<div class="row" aria-label="Available plans">${["landscape","vertical"].map(kind=>{
        const plans=listing.options.filter(o=>!o.error&&o.mode===kind);
        if(!plans.length)return "";
        const active=plans.some(o=>o.id===choice);
        return '<button data-plan-kind="'+kind+'" aria-pressed="'+active+'">'+(kind==="vertical"?"Shorts":"Clips")+'</button>';
      }).join("")}</div>`:""}
      ${choice&&listing.options.filter(o=>!o.error&&o.mode===listing.options.find(x=>x.id===choice)?.mode).length>1?`<label>Plan file<select data-choice>${listing.options.filter(o=>!o.error&&o.mode===listing.options.find(x=>x.id===choice)?.mode).map(o=>`<option value="${esc(o.id)}" ${choice===o.id?"selected":""}>${esc(o.label)}</option>`).join("")}</select></label>`:""}
      ${listing.options.filter(o=>o.error).map(o=>'<p class="mu">'+esc(o.label+": "+o.error)+'</p>').join("")}
      ${!hasPlans?'<p>Start with the full video on the timeline.</p>':''}
      ${controls}${progress}${warning?'<p role="alert">'+esc(warning)+'</p>':""}
      <div class="row">${running?`<button data-cancel ${busy?"disabled":""}>Cancel</button><button data-rerun ${busy?"disabled":""}>Restart</button>`:
        `${preview?'<button class="go intake-start" data-cut data-hint="Use the plan timestamps. Shorts skip marked link sections.">Start</button><button data-improve data-hint="Review the selected plan against speech and context.">Adjust with AI</button><button data-review-settings>AI cut settings</button>':""}
         ${prior && (preview || !job.cut)?'<button data-restart>Restart</button>':""}
         ${(listing.existing || job.editor_out || (job.state==="done" && job.cut))?'<button class="go" data-editor>Open editor</button>':""}`}</div>
      ${listing.options.some(o=>!o.error)?'<button data-manual>Edit full video manually</button>':""}
      <button data-last-visible hidden>Last Editor AI run</button><details><summary>Transcript and plan files</summary><p class="mu">${esc(listing.srt||"Prepare the transcript to get an SRT for ChatGPT.")}</p>
      <div class="row"><button data-transcript>Prepare transcript</button><button data-refresh>Refresh file list</button>
      <button data-import>Import JSON…</button><button data-paste>Paste JSON…</button><button data-prompt>Copy ChatGPT instructions</button></div></details></div>`;
    const root=$("#setup");
    const on=(selector,event,fn)=>{const b=root.querySelector(selector);if(b)b[event]=fn;};
    on("[data-change]","onclick",()=>{location.href="/";});
    on("[data-manual]","onclick",async()=>{if(busy)return;busy=true;draw();try{
      const result=await post({action:"manual"});location.href="/?"+new URLSearchParams({out:result.out});
    }catch(e){busy=false;warning=e.message;draw();}});
    for(const btn of root.querySelectorAll("[data-plan-kind]"))btn.onclick=()=>select(listing.options.find(o=>!o.error&&o.mode===btn.dataset.planKind).id);
    on("[data-cut-rules]","onclick",()=>CutControls.rules(job.editor_out||OUT));
    on("[data-choice]","onchange",e=>select(e.target.value));
    on("[data-format]","onchange",e=>select(choice,e.target.value));
    on("[data-proxy]","onchange",e=>proxy=e.target.checked);
    on("[data-words]","onchange",e=>{
      words=e.target.checked;
      root.querySelector("[data-transcript-note]").hidden=!words;
    });
    const last=root.querySelector("[data-last-visible]");
    EditorExport.hasRun(OUT).then(exists=>{if(last.isConnected)last.hidden=!exists;}).catch(()=>{});
    last.onclick=()=>EditorExport.last();
    on("[data-improve]","onclick",()=>start(true,true));on("[data-review-settings]","onclick",()=>CutControls.settings());
    on("[data-cut]","onclick",()=>start(true));on("[data-restart]","onclick",()=>start(job.cut,job.improve));
    on("[data-transcript]","onclick",()=>start(false));on("[data-refresh]","onclick",open);
    on("[data-cancel]","onclick",()=>cancel());on("[data-rerun]","onclick",()=>cancel(true));on("[data-editor]","onclick",openEditor);
    on("[data-import]","onclick",choosePlanFile);on("[data-paste]","onclick",()=>pastePlan());on("[data-prompt]","onclick",copyChatGPT);
    if(locked)for(const btn of root.querySelectorAll("button:not([data-cancel]):not([data-rerun]):not([data-cut-rules])"))btn.disabled=true;
  }
  window.addEventListener("pageshow",event=>{
    if(event.persisted && document.querySelector("#setup .clip-intake"))open();
  });
  return {open};
})();


// PT_LIVE_SYNC_V1
