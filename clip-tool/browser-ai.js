// All actions for a browser extension are visible, keyboard-accessible editor controls.
globalThis.BrowserAI=(()=>{
  let panel,timer,active=false,session="",pendingRefresh=false;
  const inTab=()=>new URLSearchParams(location.search).get("browserAI")==="1";
  const inEditor=()=>!!(OUT && D?.p && !D.p.batch && CUR && D.p.resolved[CUR]);
  async function call(action,extra={}){
    const project=OUT;
    const r=await fetch("/api/browser-ai",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({out:project,action,...extra})});
    const data=await r.json();
    if(!r.ok||data.error)throw Error(data.error||"Clip Tool is unavailable.");
    if(OUT!==project)throw Error("The open project changed.");
    return data;
  }
  function workspace(loadDraft){
    const d=document.createElement("dialog");
    d.className="pt-ai-dialog ba-guide ba-space";d.setAttribute("aria-label","AI Project Workspace");
    d.innerHTML=`<header><h2>AI Project Workspace</h2><button data-close aria-label="Close workspace">×</button></header>
      <p data-project></p>
      <div class="ba-row"><button data-choose>Choose folder…</button><span data-base></span></div>
      <small>A separate folder is created for each connected project. Only share files you want your AI extension to read. Keep credentials outside.</small>
      <div class="ba-row"><button data-connect class="primary" hidden>Connect this project</button><button data-reset hidden>Disconnect</button></div>
      <div data-connected hidden>
        <div class="ba-row"><button data-refresh class="primary">Refresh files</button><button data-open>Open folder</button><button data-share>Open Shared folder</button></div>
        <div data-path></div><p data-counts></p>
        <div class="ws-layout"><nav aria-label="Workspace files"></nav>
        <section><strong data-heading></strong>
        <div data-tools hidden><div class="ba-row"><input type="search" placeholder="Search in file" aria-label="Search in file"><button data-find>Find</button><button data-next>Find next</button></div>
        <div class="ba-row"><button data-back>Previous page</button><span data-page></span><button data-forward>Next page</button><button data-copy>Copy page</button></div></div>
        <pre tabindex="0"></pre><img hidden alt="Workspace preview">
        <button class="primary" data-import hidden>Load as draft</button>
        </section></div>
        <details><summary>How files work</summary>
        Put UTF-8 TXT, MD, CSV, SRT, VTT, JSON or JPG, PNG and WebP images directly in Shared. Previews support up to 16 MB per file. Subfolders and linked files are skipped. Generated files are refreshed from this project. Proposals stores successful Check cuts results. Selecting a saved cover copies its thumbnail into Covers.
        <p>In Browser AI, load a JSON draft of up to five decisions, then Check cuts before applying. Each decision uses a title, ranges of inclusive word IDs, a payoff and an existing clip number. Omit numbers for new clips.</p></details>
      </div><div role="status" aria-live="polite"></div>`;
    const q=s=>d.querySelector(s),el=k=>q("[data-"+k+"]"),msg=q("[role=status]"),nav=q("nav"),pre=q("pre"),img=q("img");
    let busy=false,file="",page=null,query="",state;
    function run(fn){
      return async()=>{
        if(busy)return;
        busy=true;d.setAttribute("aria-busy","true");msg.textContent="Working…";
        try{await fn();if(msg.textContent==="Working…")msg.textContent="";}
        catch(e){msg.textContent=e.message;}
        finally{busy=false;d.removeAttribute("aria-busy");}
      };
    }
    const request=(name,extra={})=>call("workspace-"+name,extra);
    function clear(){
      file="";page=null;query="";img.hidden=true;img.removeAttribute("src");pre.hidden=false;pre.textContent="";
      el("import").hidden=el("tools").hidden=true;q("input").value="";
      el("heading").textContent="Select a file";
    }
    async function view(name,offset=0,find=""){
      const r=await request("read",{file:name,offset,find});
      if(!r.image&&r.text===undefined)throw Error("Workspace disconnected. Refresh files.");
      if(file!==name)clear();
      file=name;page=r;el("heading").textContent=file;
      for(const x of nav.querySelectorAll("button"))x.setAttribute("aria-pressed",String(x.dataset.name===name));
      el("tools").hidden=pre.hidden=!!r.image;img.hidden=!r.image;
      if(r.image){img.src="data:image/png;base64,"+r.image;img.alt=name;return;}
      pre.textContent=r.text;pre.scrollTop=0;
      el("back").disabled=!r.offset;el("forward").disabled=r.offset+r.page>=r.total;
      el("page").textContent=(r.total?r.offset+1:0)+"–"+(r.offset+r.text.length)+" of "+r.total;
      el("import").hidden=!loadDraft||!/^(Shared|Proposals)\/.+\.json$/i.test(file);
    }
    function show(s){
      state=s;clear();nav.replaceChildren();
      el("base").textContent=s.base?"Default folder · "+s.base:"No default folder selected";
      el("project").textContent=s.project||"Choose a default folder. Open a Clip Tool project to connect it.";
      el("connected").hidden=!s.connected;el("reset").hidden=!s.connected&&!s.missing;
      el("connect").hidden=!s.project||!s.base||!!s.atDefault;
      el("connect").textContent=s.connected?"Connect to chosen folder":"Connect this project";
      if(s.missing)msg.textContent="The previous folder is unavailable. Reconnect or choose another folder.";
      if(!s.connected)return;
      el("path").textContent="Connected · "+s.path;
      const i=s.info;
      el("counts").textContent=i?[i.clips+" clips",i.words?i.words+" timed words":i.transcript?"SRT only":"No transcript",i.audio?"Pause data ready":"No audio analysis",i.plan?"Plan found":"No plan",new Date(i.updated).toLocaleTimeString()].join(" · "):"";
      pre.textContent="Use Open Shared folder to add your own files, then Refresh files. Select a file here to see its contents.";
      const entry=(label,fn,name)=>{
        const b=document.createElement("button");b.type="button";b.textContent=label;b.title=label;b.onclick=run(fn);b.dataset.name=name;nav.append(b);
      };
      for(const group of ["Shared","Generated","Proposals","Covers"]){
        const h=document.createElement("strong");h.textContent=group;nav.append(h);
        const list=s.files.filter(f=>f.name.startsWith(group+"/"));
        if(!list.length&&!(group==="Covers"&&s.covers.length)){
          const note=document.createElement("small");note.textContent="No files yet";nav.append(note);
        }
        for(const f of list)entry(f.name.split("/")[1],()=>view(f.name),f.name);
        if(group==="Covers")for(const c of s.covers)entry("Preview "+c.number+" · "+c.title,async()=>{
          const r=await request("cover",{number:c.number});await refresh();await view(r.file);
        },"preview-"+c.number);
      }
    }
    async function refresh(){show(await request("sync"));}
    el("choose").onclick=run(async()=>{await request("choose");await refresh();});
    el("connect").onclick=run(async()=>show(await request("connect",{base:state.base})));
    el("reset").onclick=run(async()=>{
      if(confirm("Disconnect this project? Existing files will stay on disk."))show(await request("disconnect"));
    });
    el("open").onclick=run(()=>request("open"));el("share").onclick=run(()=>request("open",{shared:true}));
    el("refresh").onclick=run(refresh);
    el("back").onclick=run(()=>view(file,Math.max(0,page.offset-page.page)));
    el("forward").onclick=run(()=>view(file,page.offset+page.page));
    function search(next){
      const term=q("input").value;
      if(!term)return view(file);
      const start=next&&term===query?page.offset+1:0;
      if(start>=page.total)throw Error("End of file. Click Find to restart.");
      query=term;return view(file,start,term);
    }
    el("find").onclick=run(()=>search(false));el("next").onclick=run(()=>search(true));
    q("input").onkeydown=e=>{if(e.key==="Enter")el("find").click();};
    el("copy").onclick=run(async()=>{await navigator.clipboard.writeText(pre.textContent);msg.textContent="Page copied.";});
    el("import").onclick=run(async()=>{await loadDraft(await request("import",{file}));d.close();});
    el("close").onclick=()=>d.close();d.onclose=()=>d.remove();d.onkeydown=e=>e.stopPropagation();
    document.body.append(d);d.showModal();run(refresh)();
  }
  function coverSetting(host,enableForAI=false){
    host.innerHTML='<label class="ba-auto"><input type="checkbox" disabled> Auto Generate cover image</label>'+
      '<small>Starts on for new AI sessions. Uses the first trimmed frame and keeps manual covers.</small><small role="status"></small>';
    const input=host.querySelector("input"),note=host.querySelector("[role=status]");
    const read=async()=>{
      input.disabled=true;
      try{
        const saved=enableForAI ? await call("save-cover-setting",{enabled:true}) : await call("cover-setting");
        input.checked=saved.enabled;
        input.disabled=false;
        if(enableForAI)for(const other of document.querySelectorAll("[data-cover-pref] input"))other.checked=input.checked;
      }
      catch(e){note.textContent=e.message;}
    };
    input.onchange=async()=>{
      input.disabled=true;
      try{
        await call("save-cover-setting",{enabled:input.checked});
        note.textContent=input.checked?"Saved · On":"Saved · Off";
        for(const other of document.querySelectorAll("[data-cover-pref] input"))other.checked=input.checked;
      }catch(e){input.checked=!input.checked;note.textContent=e.message;}
      finally{input.disabled=false;}
    };
    return read();
  }
  function settings(){
    const d=document.createElement("dialog");
    d.className="pt-ai-dialog ba-guide";
    d.setAttribute("aria-label","AI Editing Instructions");
    d.innerHTML='<header class="ba-head"><h2>AI Editing Instructions</h2><button data-close aria-label="Close instructions">×</button></header>'+
      '<p class="ba-sub">Saved on this computer for future projects. Browser AI uses these rules. Editor AI also receives the editing sections alongside its director rules.</p>'+
      '<div class="ba-row"><select data-sections aria-label="Instruction section"></select><button data-new>+ Custom style</button></div>'+
      '<textarea data-edit aria-label="Editing rules" rows="12" spellcheck="true"></textarea>'+
      '<div class="ba-row"><button data-default>Restore defaults</button><button data-import>Import Markdown</button><button data-download>Export Markdown</button><input type="file" accept=".md,.txt" hidden></div>'+
      '<div role="status" class="ba-error">Loading instructions…</div><footer><button data-cancel>Cancel</button><button class="primary" data-save>Save instructions</button></footer>';
    d.onkeydown=e=>e.stopPropagation();
    document.body.append(d);d.showModal();
    const find=k=>d.querySelector(k),el=k=>find("[data-"+k+"]"),status=find("[role=status]");
    let dirty=false;
    const cancel=()=>{if(!dirty||confirm("Discard unsaved instruction changes?"))d.close();};
    d.oncancel=e=>{e.preventDefault();cancel();};d.onclose=()=>d.remove();
    el("close").onclick=el("cancel").onclick=cancel;
    const area=el("edit"),menu=el("sections");
    const ready=ready=>d.querySelectorAll("button:not([data-close],[data-cancel]),textarea,select").forEach(b=>b.disabled=!ready);
    ready(false);
    call("guide").then(g=>{
      let parts,idx;
      function show(i){idx=i;menu.value=String(i);area.value=parts[i].body;area.scrollTop=0;}
      function parse(s){
        parts=s.replace(/\r/g,"").trim().split(/\n(?=## )/).map((section,i)=>{
          const lines=section.split("\n");
          return {name:i?lines.shift().slice(3):"Overview",body:lines.join("\n").trim()};
        });
        menu.replaceChildren(...parts.map((p,i)=>new Option(p.name,String(i))));
        show(Math.min(1,parts.length-1));
      }
      function markdown(){return parts.map((p,i)=>(i?"## "+p.name+"\n\n":"")+p.body.trim()).join("\n\n")+"\n";}
      parse(g.text);ready(true);status.textContent="";
      menu.onchange=()=>show(+menu.value);
      area.oninput=()=>{parts[idx].body=area.value;dirty=true;};
      el("default").onclick=()=>{if(confirm("Replace your draft with the original guide? Save to make this permanent.")){parse(g.default);dirty=true;}};
      el("new").onclick=()=>{
        const name=prompt("Name this editing style")?.trim();
        if(!name)return;
        if(/[\r\n]/.test(name)||parts.some(p=>p.name==="Style · "+name)){status.textContent="Enter a unique, one-line name.";return;}
        const target=parts.findIndex(p=>p.name==="Titles");
        parts.splice(target,0,{name:"Style · "+name,body:"Choose the opening, the payoff and an ending check for this style."});
        parse(markdown());show(target);dirty=true;area.focus();area.select();
      };
      el("import").onclick=()=>find("input").click();
      find("input").onchange=async e=>{
        const f=e.target.files[0];if(!f)return;
        if(f.size>80000){status.textContent="Import a guide under 20,000 characters.";return;}
        parse(await f.text());dirty=true;status.textContent="Imported as a draft. Review, then save.";
      };
      el("download").onclick=()=>{
        const a=document.createElement("a");a.download="Cutting_Decision.md";
        a.href=URL.createObjectURL(new Blob([markdown()],{type:"text/markdown"}));a.click();
        setTimeout(()=>URL.revokeObjectURL(a.href),3000);
      };
      el("save").onclick=async()=>{
        ready(false);
        try{
          await call("save-guide",{text:markdown(),revision:g.revision});
          dirty=false;d.close();panel?.resetRead?.("Instructions saved. Read the clips again.");panel?.refreshStatus?.();say("Editing instructions saved.");
        }catch(e){status.textContent=e.message;ready(true);}
      };
    }).catch(e=>status.textContent=e.message);
  }
  async function syncEditor(project=OUT){
    const next=await api("/api/project?out="+encodeURIComponent(project));
    if(project===OUT){document.activeElement?.blur();load(next);}
  }
  function announce(){
    try{localStorage.setItem("pt-browser-change",JSON.stringify({project:OUT,nonce:crypto.randomUUID()}));}catch{}
  }
  async function launch(){
    if(!inEditor())throw Error("Open your clips on the timeline first. Use Cut the clip if your plan is still in setup.");
    if(inTab()){open();return;}
    const r=await call("open",{clip:CUR});
    if(r.path){
      const other=window.open(r.path,"_blank");
      if(!other){location.assign(r.path);return;}
      other.opener=null;
    }
    say("Open your AI extension in the browser tab.");
  }
  function syncWorkspace(){
    if(inEditor())call("workspace-auto").then(s=>{if(s.missing)say("Workspace folder unavailable. Check Settings.");}).catch(e=>say("Workspace refresh failed. "+e.message));
  }
  function init(){
    if(!inEditor())return;
    syncWorkspace();
    window.addEventListener("pt-words-updated",preparationChanged);
    if(inTab()){
      const button=document.createElement("button");button.id="ba-return";button.textContent="Browser AI";
      button.onclick=()=>open();document.getElementById("ai-connection").after(button);
      open();
    }else refreshPreparation();
    window.addEventListener("storage",e=>{
      if(e.key==="pt-prep-change"&&e.newValue){
        try{if(JSON.parse(e.newValue).project===OUT)refreshPreparation();}catch{}
      }
      if(e.key==="pt-browser-change"&&e.newValue){
        try{if(JSON.parse(e.newValue).project===OUT){pendingRefresh=true;refreshOther();}}catch{}
      }
    });
    window.addEventListener("focus",()=>{refreshOther();if(DTAB==="txt"||panel?.open)refreshPreparation();});
    document.addEventListener("visibilitychange",refreshOther);
  }
  function refreshOther(){
    if(!pendingRefresh||document.hidden||!inEditor())return;
    if(document.querySelector("dialog[open]:not(.ba-work)")||document.activeElement?.matches("input,textarea")){
      say("Browser AI updated this project. Finish editing and refresh to see it.");return;
    }
    pendingRefresh=false;
    panel?.resetRead?.("Project updated in another window. Read the clips again.");
    syncEditor().catch(e=>say(e.message));
  }
  let ringing=false;
  async function ringBell(button,status){
    if(ringing)return;
    ringing=true;button.disabled=true;status.textContent="Ringing…";
    let audio;
    try{
      let played=false;
      try{played=(await call("ring-bell")).played;}catch{}
      if(!played){
        audio=new AudioContext();
        if(audio.state!=="running"){
          await Promise.race([audio.resume(),new Promise(resolve=>setTimeout(resolve,900))]);
          if(audio.state!=="running")throw Error("Playback blocked");
        }
        const start=audio.currentTime+.02;
        // Same three beeps and envelope as Microwave.wav, without a network fetch.
        const rate=32000,buffer=audio.createBuffer(1,Math.round(1.08*rate),rate);
        const samples=buffer.getChannelData(0);
        for(let i=0;i<samples.length;i++){
          const age=(i%11520)/rate,u=2*Math.PI*1920*age;
          const env=Math.min(1,age/.003)*(.8+.2*Math.exp(-age/.028))*Math.exp(-Math.max(age-.19,0)*180);
          samples[i]=.29*env*(Math.sin(u)+.12*Math.sin(2*u)+.055*Math.sin(3*u)+.025*Math.sin(.5*u));
        }
        const tone=audio.createBufferSource();
        tone.buffer=buffer;tone.connect(audio.destination);
        tone.start(start);
        await new Promise(resolve=>setTimeout(resolve,1180));
      }
      status.textContent="Last rang · "+new Date().toLocaleTimeString();
    }catch{
      status.textContent="Sound unavailable. Allow audio and click to retry.";
    }finally{
      if(audio)audio.close().catch(()=>{});
      button.disabled=false;ringing=false;
    }
  }
  function bindMp3(d,el){
    const project=OUT,btn=el("mp3"),note=el("mp3-note");
    let next="mp3-extract",pending=false,timeout,queued;
    const live=()=>d.open&&project===OUT;
    const labels={"mp3-extract":"Extract MP3 file","mp3-open":"Open folder"};
    const hint="Save the full recording as a speech MP3 in the MP3 folder beside the video.";
    async function check(action="mp3-status"){
      if(pending||!live())return;
      pending=true;clearTimeout(timeout);
      if(action!=="mp3-status"){
        btn.disabled=true;
        btn.textContent=action==="mp3-extract"?"Extracting…":"Opening…";
      }
      try{
        const result=await call(action);
        if(!live())return;
        const working=result.state==="running",ready=result.state==="ready";
        next=ready?"mp3-open":"mp3-extract";
        btn.disabled=working;
        btn.setAttribute("aria-busy",String(working));
        btn.textContent=working?"Extracting "+(Number(result.percent)||0)+"%":labels[next];
        btn.title=ready?"Show the MP3 in its folder · "+result.path:hint;
        note.textContent=ready?result.name:result.message||"";
        note.title=ready?result.path:"";
        note.hidden=!note.textContent;
        note.classList.toggle("ba-error",result.state==="failed");
        if(working)timeout=setTimeout(()=>check(),650);
      }catch(error){
        if(!live())return;
        btn.textContent=labels[next];btn.disabled=false;
        btn.setAttribute("aria-busy","false");
        note.hidden=false;note.title="";note.textContent=error.message;
        note.classList.add("ba-error");
      }finally{
        pending=false;
        if(queued&&live()){
          const requested=queued;queued=null;
          if(!btn.disabled)check(requested);
        }
      }
    }
    const refresh=()=>check();
    btn.onclick=()=>{if(pending)queued=next;else check(next);};
    window.addEventListener("focus",refresh);
    d.addEventListener("close",()=>{
      clearTimeout(timeout);
      window.removeEventListener("focus",refresh);
    },{once:true});
    check();
  }
  function controls(){
    return '<header class="ba-head"><h2>Browser AI</h2><button data-settings class="ba-text">AI Editing Instructions</button><button data-brain class="ba-text">Editor Brain</button><button data-min aria-label="Minimize Browser AI">−</button><button data-close aria-label="Close Browser AI">×</button></header>'+
      '<div><p data-intro>Open your AI extension and ask it to edit the clips you choose. After all requested groups are saved and all final checks are matched or flagged, click Ring the bell once. Do not ring between groups, while waiting for input, or after a stop or failure.</p>'+
      '<section data-cover-pref></section>'+
      '<div class="ba-row"><button type="button" data-workspace>AI Project Workspace</button><span style="display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap"><button type="button" data-bell title="Play three microwave beeps" aria-label="Ring the bell"><span aria-hidden="true">🔔</span> Ring the bell</button><button type="button" data-mp3 disabled>Extract MP3 file</button></span><small data-bell-status role="status" class="ba-sub"></small><small data-mp3-note role="status" class="ba-sub" style="overflow-wrap:anywhere;flex-basis:100%" hidden></small></div>'+
      '<section class="ba-tile"><div class="ba-kicker">Local preparation</div>'+
      '<div class="ba-row ba-stat"><button data-words class="ba-green" disabled>Transcript</button><span data-word-state>Checking…</span></div>'+
      '<div class="ba-row ba-stat"><button data-audio class="ba-green" disabled>Audio Analysis</button><span data-audio-state>Checking…</span><button data-cancel hidden>Cancel scan</button></div>'+
      '<div class="ba-row"><button data-listen>Audio Review</button><small>Local boundary checks and review MP4</small></div>'+
      '<progress max="100" hidden></progress><div class="ba-sub" data-permission>AI must ask before starting a missing job. Wait for the user to click it or give explicit permission.</div></section>'+
      '<div data-work><div class="ba-row"><label>Clips <input data-scope placeholder="1-3" aria-label="Clip numbers"></label><label class="ba-grow">Editing style<select data-style><option>Auto</option></select></label><button data-read disabled>Read clips</button></div>'+
      '<div class="ba-row"><button data-create disabled>＋ Create new clips</button><span class="ba-sub">Find unused speech across the recording</span></div>'+
      '<div data-total class="ba-sub"></div><div data-status role="status"></div>'+
      '<div data-review hidden><details data-guide><summary>Active editing rules</summary><pre data-rules></pre></details>'+
      '<details><summary>All clip titles and locks</summary><pre data-list></pre></details><div data-clips></div><details data-source><summary>Search full transcript and word IDs</summary>'+
      '<div class="ba-row"><input data-query class="ba-grow" aria-label="Search full transcript" placeholder="Word, phrase or #123"><button data-search>Search</button></div><pre data-results></pre></details>'+
      '<details data-decisions><summary>Batch decisions</summary>'+
      '<p class="ba-sub">Extension instructions: Read the active rules and kept speech. Check every join and the next phrase. Search for missing answers. Use inclusive source word IDs in playback order. Fill one JSON array for the requested clips only. Click Check cuts, reread the result and repair issues before Apply. After Apply, open Final checks. Compare each title and actual cover with the final speech. Repair mismatches, check again and record the result for every clip. Stop before export.</p>'+
      '<textarea rows="6" data-json aria-label="Batch decisions JSON" spellcheck="false"></textarea>'+
      '<div class="ba-row"><button data-check>Check cuts</button><button data-apply disabled class="primary">Apply checked cuts</button></div>'+
      '<pre id="ba-results" aria-live="polite"></pre></details></div></div>'+
      '<details data-final hidden><summary data-summary>Final checks</summary>'+
      '<p class="ba-sub">Browser AI · Read the final speech and inspect the image. Check that the title, headline, icons and picture fit the answer. Flag images that need manual adjustment. Save clearer headlines and recheck. Explain the match or flag problems. Protect manual covers. Check every group before finishing.</p>'+
      '<div data-cards></div></details>'+
      '<div data-alert role="alert" class="ba-error"></div><div class="ba-row"><button data-stop>Stop editing</button><button data-restart hidden>New session</button><button data-undo hidden>Undo AI session</button></div><div data-log class="ba-sub"></div></div>';
  }
  function move(d){
    const h=d.querySelector("header");
    h.onpointerdown=e=>{
      if(e.button!==0||e.target.closest("button"))return;
      const r=d.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;
      h.setPointerCapture(e.pointerId);
      h.onpointermove=e=>{
        d.style.inset=Math.max(0,Math.min(innerHeight-62,e.clientY-y))+"px auto auto "+Math.max(0,Math.min(innerWidth-d.offsetWidth,e.clientX-x))+"px";
      };
      h.onlostpointercapture=()=>h.onpointermove=null;
    };
  }
  function scopeNumbers(value){
    const numbers=new Set();
    for(const s of value.split(",")){
      const m=s.trim().match(/^(\d+)(?:\s*-\s*(\d+))?$/);
      if(!m||+m[1]<1||+(m[2]||m[1])>names().length||+(m[2]||m[1])<+m[1]||+(m[2]||m[1])-m[1]>=5)throw Error("Enter clip numbers such as 1-3 or 1,3. Review up to five at a time.");
      for(let n=+m[1];n<=+(m[2]||m[1]);n++)numbers.add(n);
    }
    if(numbers.size>5)throw Error("Read up to five clips at a time.");
    return [...numbers];
  }
  function summary(row){
    return row.seconds+" s"+(row.room==null?"":" · "+row.room+" s to 60")+"\n"+row.speech+"\n\n"+row.parts.map(p=>{
      if(p.issue)return p.issue;
      return "Words "+p.ids.join("–")+" · "+p.source.join("–")+" s\nBefore: "+p.before+"\nAfter: "+p.after+"\n"+
        (p.pause?"Pause "+p.pause.gap_ms+" ms · "+(p.in_gap?"inside gap":"edge outside gap")+(p.pause.rising?" · pitch rising":""):"No confirmed pause")+
        "\nNearby endings (word ID, word, gap ms): "+p.options.map(a=>a.join(" ")).join(" · ");
    }).join("\n\n")+"\n"+[row.why,...(Array.isArray(row.notes)?row.notes:[row.notes])].filter(Boolean).join("\n");
  }
  let audio={state:"unknown"},sequence=0,actionPending=false;
  function audioState(){return audio;}
  function notifyPreparation(){
    try{localStorage.setItem("pt-prep-change",JSON.stringify({project:OUT,nonce:crypto.randomUUID()}));}catch{}
  }
  function preparationChanged(){
    if(!inEditor())return;
    notifyPreparation();
    refreshPreparation();
  }
  async function refreshPreparation(action="status"){
    if(!inEditor()||D.p.editor_ai_copy||actionPending)return;
    const seq=++sequence;
    clearTimeout(timer);
    if(action!=="status"){
      actionPending=true;
      audio={state:"running",stopping:action==="cancel"};
      updatePrepButtons();
    }
    try{
      const r=await call(action);
      if(seq!==sequence)return;
      const wasScanning=audio.state==="running";
      audio=r.audio;
      updatePrepButtons();
      if(panel?.open)panel.showState(r);
      if(action!=="status"||(wasScanning&&audio.state!=="running"))notifyPreparation();
      if(r.running&&!D.words?.length&&captionJob?.project!==OUT){
        prepareCaptionWords(false,true).catch(e=>say(e.message));
      }
      if(audio.state==="running"||(r.running&&panel?.open)){
        timer=setTimeout(()=>refreshPreparation(),1200);
      }
    }catch(e){
      if(seq!==sequence)return;
      audio={state:"missing",message:e.message};
      updatePrepButtons();
      if(panel?.open)panel.prepError(e.message);
    }finally{
      if(seq===sequence)actionPending=false;
    }
  }
  function open(){
    if(panel?.open){panel.classList.remove("ba-min");panel.focus();return panel;}
    const d=document.createElement("dialog");panel=d;
    d.className="pt-ai-dialog ba-work";d.setAttribute("aria-label","Browser AI");d.innerHTML=controls();
    document.body.append(d);d.show();move(d);
    d.querySelector("[data-brain]").onclick=()=>EditorBrain.open();
    EditorBrain.connect(OUT).catch(e=>say(e.message));
    const el=name=>d.querySelector("[data-"+name+"]"),out=d.querySelector("#ba-results");
    el("listen").onclick=()=>AudioReview.open(true);
    el("bell").onclick=()=>ringBell(el("bell"),el("bell-status"));
    bindMp3(d,el);
    const scope=el("scope"),style=el("style"),box=el("json"),status=el("status"),alert=el("alert");
    let revision="",checked="",readScope=[],epoch=0,busy=false,ready=false,applied=false,wasRunning=false;
    const id="pt-browser-session|"+OUT;
    const fresh=()=>{clearChecks();session=crypto.randomUUID();applied=false;sessionStorage.removeItem(id);el("undo").hidden=true;coverReady=coverSetting(el("cover-pref"),true);};
    session=sessionStorage.getItem(id)||crypto.randomUUID();
    applied=!!sessionStorage.getItem(id);el("undo").hidden=!applied;
    let coverReady=coverSetting(el("cover-pref"),!applied);
    active=true;
    scope.value=String(names().indexOf(CUR)+1);
    el("total").textContent=names().length+" clips · Choose up to 5 at a time, e.g. 1-3";
    const invalid=()=>{checked="";el("apply").disabled=true;out.textContent="";};
    let creating=false;
    function reset(msg=""){
      creating=false;el("apply").textContent="Apply checked cuts";
      el("decisions").querySelector("summary").textContent="Batch decisions";
      epoch++;revision="";invalid();el("review").hidden=true;status.textContent=msg;alert.textContent="";
    }
    d.resetRead=reset;
    function buttons(){
      el("create").disabled=el("read").disabled=busy||!ready||!active;el("apply").disabled=busy||!checked||!active;
      el("check").disabled=busy||!active;el("undo").disabled=busy;
      el("stop").hidden=!active;el("restart").hidden=active&&!applied;el("restart").disabled=busy;
      for(const k of ["json","scope","style"])el(k).disabled=busy||!active;
    }
    function run(fn){
      return async()=>{
        if(busy)return;
        busy=true;alert.textContent="";buttons();
        try{await fn();}catch(e){alert.textContent=e.message;}
        finally{busy=false;buttons();}
      };
    }
    let checkTimer,checkID=0,lastVersion="";
    const cards=new Map();
    function clearChecks(){
      clearTimeout(checkTimer);checkID++;cards.clear();el("cards").replaceChildren();el("final").hidden=true;
    }
    function showChecks(result){
      const list=result.rows,queued=list.filter(r=>r.state==="queued").length;
      const done=list.filter(r=>r.state==="matched").length,flags=list.filter(r=>r.state==="flagged").length;
      el("summary").textContent="Final checks · "+done+"/"+list.length+" matched"+(queued?" · "+queued+" preparing":"")+(flags?" · "+flags+" flagged":"");
      el("final").hidden=!list.length;
      for(const r of list){
        const prev=cards.get(r.number),key=[r.token,r.state,result.auto].join("-");
        if(prev?.key===key)continue;
        const item=document.createElement("details");item.className="ba-tile ba-final-card";
        item.open=r.state!=="matched" && r.state!=="flagged" && (prev?.item.open??true);
        const add=(tag,content,where=item)=>{const n=document.createElement(tag);n.textContent=content;where.append(n);return n;};
        const state={queued:"Preparing cover…",review:"Check topic",issue:"Needs attention",flagged:"Flagged",matched:"Matched"}[r.state];
        add("summary",r.number+". "+r.title+" · "+state);
        if(prev)prev.item.replaceWith(item);else el("cards").append(item);
        cards.set(r.number,{key,item});
        if(r.state==="queued")continue;
        const row=add("div","");row.className="ba-preview";
        let image;
        if(r.has){
          image=add("img","",row);image.alt="Cover for clip "+r.number;image.loading="lazy";
          image.src="/api/cover-thumb?"+new URLSearchParams({out:OUT,clip:r.clip,v:r.version});
        }
        const info=add("div","",row);
        if(r.has){
          add("strong",r.manual?"Manual cover · protected":"Cover headline",info);
          add("p",r.headline,info);
          if(r.eyes)add("small",({"First frame":"First trimmed frame",open:"Eyes likely open",uncertain:"Check eyes visually","no face":"No face detected · check demo"})[r.eyes]+(r.blinks?" · "+r.blinks+" blinks skipped":""),info);
        }else add("small",result.auto?"No usable cover":"Title only · no cover",info);
        add("p","Payoff · "+r.payoff,info);
        add("pre",r.speech);
        if(r.note)add("p",r.note).className=r.state==="issue"?"ba-error":"ba-sub";
        const headline=result.auto&&r.has&&!r.manual;
        const title=add("input","");title.value=headline?r.headline:r.title;title.setAttribute("aria-label",(headline?"Cover text ":"Final title ")+r.number);
        const actions=add("div","");actions.className="ba-row";
        const note=add("textarea","");note.rows=2;note.placeholder="Why it matches or what needs attention";note.setAttribute("aria-label","Topic check "+r.number);
        const verdict=add("div","");verdict.className="ba-row";
        function button(label,choice,parent){
          const btn=add("button",label,parent);btn.setAttribute("aria-label",label+" for clip "+r.number);
          btn.onclick=run(async()=>{
            if(!active)throw Error("Editing stopped.");
            if(choice==="match" && image && !image.naturalWidth)throw Error("Inspect the loaded cover first.");
            const data=await call("final-check",{session,number:r.number,token:r.token,choice,title:title.value,note:note.value});
            if(choice==="title"||choice==="cover_text"){reset("Saved. Check the revised cover.");await refresh();}
            checkID++;showChecks(data);
          });
        }
        button(headline?"Save cover text":"Save title",headline?"cover_text":"title",actions);
        if(r.state!=="issue" && (!result.auto||r.has))button(r.has?"Title and cover match":"Title matches","match",verdict);
        button("Flag for review","flag",verdict);
      }
      clearTimeout(checkTimer);
      if(queued && d.open)checkTimer=setTimeout(pollChecks,1200);
      const version=list[0]?.version;
      if(version && version!==lastVersion && list.some(r=>r.eyes)){
        announce();
        if(!document.activeElement?.matches("textarea,input") && !document.querySelector("dialog[open]:not(.ba-work)"))
          syncEditor().catch(e=>alert.textContent=e.message);
      }
      lastVersion=version;
    }
    async function pollChecks(){
      const token=++checkID;
      try{
        const result=await call("final-checks",{session});
        if(token===checkID && d.open)showChecks(result);
      }catch(e){if(token===checkID && d.open)alert.textContent=e.message;}
    }
    function setStyles(styles){
      const old=style.value;
      style.replaceChildren(...["Auto",...styles].map(s=>new Option(s,s)));
      style.value=styles.includes(old)?old:"Auto";
    }
    function showState(r){
      if(r.styles&&!revision)setStyles(r.styles);
      const a=r.audio,work=a.state==="running",audioReady=a.state==="ready";
      const hasWords=r.words>0&&!r.running;
      el("word-state").textContent=r.running?"Transcribing…":hasWords?r.words+" timed words":"Needed · local transcription";
      el("audio-state").textContent=work?(a.stopping?"Stopping…":"Analyzing · "+a.percent+"%"):audioReady?"Ready · "+a.count+" pauses":a.message||"Needed · scan for pauses";
      el("words").disabled=r.running||hasWords;el("audio").disabled=work||audioReady;
      el("cancel").hidden=!work;el("cancel").disabled=!!a.stopping;
      d.querySelector("progress").hidden=!work;d.querySelector("progress").value=a.percent||0;
      el("audio").textContent=audioReady?"Audio Analysis ✓":"Audio Analysis";
      el("words").textContent=hasWords?"Transcript ✓":"Transcript";
      ready=hasWords&&audioReady;buttons();
      const missing=[!hasWords&&!r.running?"Transcript":"",!audioReady&&!work?"Audio Analysis":""].filter(Boolean).join(" or ");
      el("permission").textContent=ready?"Ready to review. Timing and pitch are estimates. Verify the spoken meaning.":missing?
        "AI must ask before starting "+missing+". Wait for the user to click or give explicit permission.":"Local preparation is running. Wait until both jobs are ready.";
      if(work||r.running){wasRunning=true;}
      else if(wasRunning){wasRunning=false;if(hasWords&&!D.words?.length)syncEditor().catch(e=>alert.textContent=e.message);}
    }
    d.showState=showState;
    d.refreshStatus=refreshPreparation;
    d.prepError=message=>{alert.textContent=message;el("audio").disabled=false;};
    el("audio").onclick=()=>{el("audio").disabled=true;analyze();};
    el("cancel").onclick=()=>refreshPreparation("cancel");
    el("words").onclick=async()=>{
      el("words").disabled=true;el("word-state").textContent="Transcribing…";
      try{
        if(!D.words?.length&&D.words_ready)throw Error("Word timings are empty. Check the source audio.");
        await prepareCaptionWords(true);
      }
      catch(e){alert.textContent=e.message;}
      finally{if(d.open)refreshPreparation();}
    };
    el("close").onclick=()=>d.close();
    el("min").onclick=()=>{const m=d.classList.toggle("ba-min");el("min").textContent=m?"+":"−";el("min").setAttribute("aria-label",m?"Restore Browser AI":"Minimize Browser AI");};
    el("settings").onclick=settings;
    el("workspace").onclick=()=>workspace(async draft=>{
      if(!active||busy||!ready)throw Error("Start an editing session and prepare Transcript and Audio Analysis first.");
      if(!draft.rows)throw Error("Refresh the workspace.");
      const ids=draft.rows.map(r=>r.number);
      const fresh=ids.every(n=>n===undefined);
      if(!fresh&&(!ids.every(n=>Number.isInteger(n)&&n>0&&n<=names().length)||new Set(ids).size!==ids.length))
        throw Error("Use distinct existing clip numbers or omit all numbers to add new clips.");
      const token=epoch;
      const data=await call(fresh?"discover":"read",fresh?{}:{scope:ids});
      if(token!==epoch||!active||!d.open)throw Error("Session changed. Reopen Browser AI.");
      if(draft.revision&&draft.revision!==data.revision)throw Error("This proposal predates a project or guide change. Read the clips and prepare a fresh draft.");
      if(box.value.trim()&&!confirm("Replace the decision draft? Timeline edits stay unchanged."))throw Error("Current draft kept.");
      reset();creating=fresh;revision=data.revision;readScope=fresh?[]:ids;
      setStyles(data.styles);style.value=data.styles.includes(draft.style)?draft.style:"Auto";
      if(fresh){
        el("apply").textContent="Add checked clips";
        el("decisions").querySelector("summary").textContent="New clips · up to five";
        el("rules").textContent=data.rules;el("list").textContent=data.list.join("\n");
        el("clips").textContent="New clip draft. Check source words and compare with existing topics.";
      }else{scope.value=ids.join(",");showClips(data);}
      box.value=JSON.stringify(draft.rows,null,2);
      el("review").hidden=false;el("decisions").open=true;
      status.textContent="Workspace draft loaded. Review it and click Check cuts.";
      buttons();
    });
    d.onclose=()=>{epoch++;clearChecks();d.remove();if(panel===d)panel=null;};
    d.onkeydown=e=>{e.stopPropagation();if(e.key==="Escape")d.close();};
    scope.oninput=()=>reset();style.onchange=()=>reset("Read the clips with this style.");box.oninput=invalid;
    function showClips(data){
      el("rules").textContent="Chosen style: "+style.value+"\n"+data.rules;
      el("clips").replaceChildren();
      el("list").textContent=data.list.join("\n");
      for(const r of data.rows){
        const part=document.createElement("section");part.className="ba-tile";
        const label=document.createElement("strong");label.textContent=r.number+". "+r.title+(r.state?" · "+r.state:"");
        const sub=document.createElement("p");sub.className="ba-sub";sub.textContent=(style.value==="Auto"?"Suggested · "+r.suggestion:style.value);
        const details=document.createElement("pre");details.textContent=summary(r);
        const preview=document.createElement("button");preview.textContent="Preview clip "+r.number;
        preview.onclick=()=>{preview.blur();selectClip(names()[r.number-1]);};
        const read=document.createElement("button");read.textContent="Word IDs · "+r.number;
        const row=document.createElement("div");row.className="ba-row";row.append(preview,read);
        const words=document.createElement("pre");words.hidden=true;
        read.onclick=run(async()=>{
          if(words.textContent){words.hidden=!words.hidden;return;}
          const r2=await call("words",{revision,scope:[r.number]});words.textContent=r2.results;words.hidden=false;
        });
        part.append(label,sub,details,row,words);el("clips").append(part);
      }
      box.value=JSON.stringify(data.rows.filter(r=>!r.state).map(r=>({number:r.number,title:r.title,
        ranges:r.parts.filter(p=>p.ids).map(p=>p.ids),payoff:""})),null,1);
    }
    el("create").onclick=run(async()=>{
      reset("Finding unused speech…");const token=epoch;
      const r=await call("discover");
      if(!active||token!==epoch)return;
      creating=true;revision=r.revision;readScope=[];setStyles(r.styles);
      el("apply").textContent="Add checked clips";
      el("rules").textContent=r.rules;
      el("list").textContent=r.list.join("\n");el("results").textContent="";
      el("review").hidden=false;el("decisions").open=true;
      el("decisions").querySelector("summary").textContent="New clips · up to five";
      const list=el("clips");list.replaceChildren();
      const hint=document.createElement("p");
      hint.textContent="Review every passage against the existing titles. Find distinct lessons with complete answers. Combine related passages using inclusive word IDs. Search #ID for nearby context. Add only new clips, without clip numbers. Check cuts, resolve warnings, then Add checked clips and complete Final checks.";
      list.append(hint);
      for(const g of r.gaps){
        const card=document.createElement("details"),label=document.createElement("summary"),speech=document.createElement("pre");
        label.textContent=g.start.toFixed(1)+"–"+g.end.toFixed(1)+" s · #"+g.first+"–"+g.last+" · "+g.speech.slice(0,64);
        speech.textContent=g.speech;
        const ids=document.createElement("button");ids.textContent="Show words from #"+g.first;
        const details=document.createElement("pre");details.hidden=true;
        ids.onclick=run(async()=>{
          if(details.textContent){details.hidden=!details.hidden;return;}
          const data=await call("gap-words",{revision,first:g.first,last:g.last});
          details.textContent=data.results;details.hidden=false;
        });
        card.append(label,speech,ids,details);list.append(card);
      }
      box.value=JSON.stringify([{title:"",ranges:[],payoff:""}],null,2);
      status.textContent=(r.mode==="vertical"?"Shorts · over 15 and under 60 seconds":"Long clips · over 180 seconds")+" · "+r.gaps.length+" unused passages. Existing clips stay in place.";
    });
    el("read").onclick=run(async()=>{
      readScope=scopeNumbers(scope.value);
      reset("Reading kept speech…");const token=epoch;
      const r=await call("read",{scope:readScope});
      if(!active||token!==epoch)return;
      revision=r.revision;syncWorkspace();
      setStyles(r.styles);
      status.textContent=(r.mode==="vertical"?"Shorts · 15 < length < 60 s":"Long clips · over 180 s")+" · "+r.words+" words\n"+(style.value==="Auto"?"Recording suggests "+r.suggested+". Check each topic.":"Using "+style.value);
      el("results").textContent="";showClips(r);el("review").hidden=false;
    });
    el("search").onclick=run(async()=>{
      const r=await call("search",{revision,query:el("query").value});el("results").textContent=r.results;
    });
    el("query").onkeydown=e=>{if(e.key==="Enter")el("search").click();};
    const rows=()=>{try{return JSON.parse(box.value);}catch{throw Error("Enter valid JSON without a code fence.");}};
    function report(r){
      out.textContent=r.reports.map(v=>v.number+". "+v.title+" · "+v.seconds+" s\n"+v.speech+"\n"+
        v.parts.map(p=>"Words "+p.ids.join("–")+" · "+p.seconds.join("–")+" s · "+(p.pause?p.pause.gap_ms+" ms quiet, "+p.pause.db+" dB, pitch "+(p.pause.pitch_semitones??"unknown"):"tight join")+"\nBefore: "+p.before+"\nAfter: "+p.after).join("\n")+
        "\n"+v.warnings.join("\n")).join("\n\n");
    }
    const proposal=()=>({scope:readScope,style:style.value,rows:rows(),revision});
    el("check").onclick=run(async()=>{
      invalid();const token=epoch;
      await coverReady;if(!active||token!==epoch)return;
      const r=await call(creating?"check-new":"check",proposal());
      if(!active||token!==epoch)return;
      checked=r.check;report(r);
      status.textContent="Timing checked. Review the full speech and the next phrase before applying. "+(r.workspace||"");
    });
    async function refresh(){
      announce();await syncEditor();syncWorkspace();
    }
    el("apply").onclick=run(async()=>{
      if(!active||!checked)return;
      const r=await call(creating?"apply-new":"apply",{...proposal(),session,check:checked});
      sessionStorage.setItem(id,session);applied=true;el("undo").hidden=false;
      const msg="Saved clips "+r.reports.map(x=>x.number).join(", ")+". Review in Selected Parts.";
      reset(msg);el("log").textContent=msg+" "+el("log").textContent;await refresh();
      el("total").textContent=names().length+" clips · Choose up to 5 at a time";
      const first=names()[r.reports[0].number-1];if(first)selectClip(first);
      el("final").open=true;await pollChecks();
      status.textContent=msg+" Check titles and covers below. You can work on the next group while covers load.";
    });
    el("stop").onclick=()=>{active=false;reset("Stopped. Saved groups are still on the timeline.");buttons();
      if(applied)call("stop-covers",{session}).then(showChecks).catch(e=>alert.textContent=e.message);};
    el("restart").onclick=async()=>{if(applied&&!confirm("Start a new undo group? Earlier edits stay saved. Pending covers will stop."))return;
      if(applied)await call("stop-covers",{session}).catch(()=>{});fresh();active=true;reset("Select clips for this session.");buttons();};
    el("undo").onclick=run(async()=>{
      if(!confirm("Undo this AI session, including new clips, cuts, titles and covers?"))return;
      await call("undo",{session});fresh();reset("Session undone.");el("log").textContent="";await refresh();
    });
    buttons();refreshPreparation();if(applied)pollChecks();return d;
  }
  function analyze(){
    if(audio.state!=="ready" && audio.state!=="running")return refreshPreparation("analyze");
  }
  return {workspace,init,launch,settings,coverSetting,inTab,analyze,announce,audioState,refreshPreparation,preparationChanged};
})();


// PT_EDITOR_BRAIN_V1


// PT_BROWSER_MP3_V1


// PT_BROWSER_COVER_PREF_V1
