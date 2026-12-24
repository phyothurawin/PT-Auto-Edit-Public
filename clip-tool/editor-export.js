// A job belongs to its originating project even if the user changes tabs.
const EditorExport=(()=>{
  async function call(out,action,data={}){
    const response=await fetch("/api/editor-export",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({out,action,...data})});
    const result=await response.json();
    if(!response.ok || result.error)throw Error(result.error||"Editor AI request failed.");
    return result;
  }
  function toolbar(options){
    globalThis.PTChat?.project(options);
    TakeoverChat.bind(OUT,options);
  }
  const known=new Map();
  function hasRun(out){
    if(!known.has(out))known.set(out,call(out,"status").then(r=>!!r.id).catch(e=>{known.delete(out);throw e;}));
    return known.get(out);
  }
  const watchMarkup='<details data-watch><summary>Watch live</summary><div class="watch-body"><strong data-live-title></strong><small data-watch-note>Loading live activity…</small><div class="watch-media"><video data-source muted playsinline controls preload="metadata" aria-label="Kept sections of the source recording" hidden></video><img data-live-cover alt="Current Shorts cover" hidden></div><div data-live-cuts class="row"></div><p data-live-speech></p><ul data-live-events></ul><a data-finished target="_blank" rel="noopener" hidden></a></div></details>';
  function livePanel(d,project){
    const find=s=>d.querySelector(s),panel=find("[data-watch]"),video=find("[data-source]");
    const image=find("[data-live-cover]"),link=find("[data-finished]"),note=find("[data-watch-note]");
    let source="",cutKey="",coverKey="",eventKey="",lastClip="",cuts=[],index=0,shouldPlay=false;
    const url=(id,kind,key="")=>"/api/editor-watch-media?"+new URLSearchParams({out:project,id,kind,key});
    const clock=n=>Math.floor(n/60)+":"+String(Math.floor(n%60)).padStart(2,"0")+"."+Math.floor((n%1)*10);
    function release(){
      if(source){video.pause();video.removeAttribute("src");video.load();}
      source=cutKey=coverKey=eventKey=lastClip="";cuts=[];index=0;shouldPlay=false;
      image.removeAttribute("src");image.hidden=true;
    }
    function seek(i,play){
      index=i;
      if(!cuts[i] || !video.readyState)return;
      video.currentTime=cuts[i][0];
      if(play)video.play().catch(()=>{});
    }
    video.onloadedmetadata=()=>seek(index,shouldPlay);
    video.onerror=()=>{if(source)note.textContent="This recording format could not be played here. The cut times and activity are available below.";};
    video.onplay=()=>{if(cuts[index] && (video.currentTime>=cuts[index][1] || video.currentTime<cuts[index][0]-.1))seek(0,false);};
    function advance(){
      if(!cuts[index])return;
      if(index+1<cuts.length)seek(index+1,true);
      else {video.pause();shouldPlay=false;}
    }
    video.ontimeupdate=()=>{if(!video.paused && !video.seeking && cuts[index] && video.currentTime>=cuts[index][1])advance();};
    video.onended=()=>{if(index+1<cuts.length)advance();};
    function draw(state){
      if(!panel.open || !d.open)return;
      const live=state.live||{};
      const current=live.cuts||[], next=JSON.stringify([state.id,live.clip,current]);
      const hasSource=!!(live.clip && current.length);
      find("[data-live-title]").textContent=live.title||live.clip||"";
      find("[data-live-speech]").textContent=live.speech||"";
      video.hidden=!hasSource;
      if(next!==cutKey){
        const changedClip=lastClip!==live.clip;lastClip=live.clip;
        cutKey=next;cuts=current;index=0;
        note.textContent=hasSource?"Source preview · kept sections in playback order":state.live?
          (state.state==="running"?"Waiting for the first clip preview…":"No live preview was recorded for this run."):"Loading live activity…";
        find("[data-live-cuts]").replaceChildren(...cuts.map(([a,b],i)=>{
          const chip=document.createElement("button");chip.type="button";
          chip.textContent=clock(a)+" – "+clock(b);chip.title="Play this kept section";
          chip.onclick=()=>seek(i,true);return chip;
        }));
        if(hasSource){
          const path=url(state.id,"source");
          if(source!==path){source=path;shouldPlay=true;video.src=path;video.load();}
          else seek(0,changedClip || !video.paused);
        }else if(source){video.pause();video.removeAttribute("src");video.load();source="";}
      }
      const nextCover=live.cover?url(state.id,"cover",live.cover):"";
      if(nextCover!==coverKey){coverKey=nextCover;image.hidden=!coverKey;if(coverKey)image.src=coverKey;else image.removeAttribute("src");}
      const events=live.events||[],key=JSON.stringify(events);
      if(key!==eventKey){eventKey=key;
        find("[data-live-events]").replaceChildren(...events.slice(-7).reverse().map(([time,text])=>{
          const li=document.createElement("li");
          li.textContent=new Date(time*1000).toLocaleTimeString()+"  "+text;return li;
        }));
      }
      link.hidden=!live.finished;
      if(live.finished){link.href=url(state.id,"finished",live.finished.clip);link.textContent="Play finished video · "+live.finished.title;}
    }
    return {panel,draw,release};
  }
  async function show(live=false){
    if(document.querySelector("dialog.editor-export"))return;
    const project=OUT,d=document.createElement("dialog");
    d.className="editor-export cut-controls stock-picker";d.setAttribute("aria-label","Let AI take over");
    d.innerHTML='<header><h2>Let AI take over</h2><button data-close>Close</button></header><p role="status">Opening run…</p><progress style="width:100%" aria-label="Editor AI progress"></progress><p data-count></p><small data-dest style="overflow-wrap:anywhere"></small>'+watchMarkup+'<ul data-issues></ul><p data-error role="alert"></p><div class="row"><button data-stop hidden>Stop</button><button data-resume class="go" hidden>Resume</button><button data-open-run hidden>Open edited copy</button><button data-folder hidden>Open output folder</button><button data-settings>MCP settings</button></div>';
    document.body.append(d);d.showModal();
    const el=s=>d.querySelector(s);let timer=0,state={},busy=false;
    const watch=livePanel(d,project);
    d.onclose=()=>{clearTimeout(timer);watch.release();d.remove();};
    watch.panel.ontoggle=()=>{
      if(!watch.panel.open){watch.release();return;}
      if(!busy)update("status");
    };
    el("[data-close]").onclick=()=>d.close();
    el("[data-settings]").onclick=()=>TakeoverChat.open();
    function draw(){
      const active=state.state==="running",done=state.state==="done";
      el('[role=status]').textContent=state.message||"This project has no Editor AI run yet.";
      el("[data-count]").textContent=state.id?`${state.exported} exported · ${state.issues.length} ${state.issues.length===1?"needs":"need"} attention`+(state.skipped?` · ${state.skipped} locked or excluded`:""):"";
      watch.draw(state);
      el("[data-dest]").textContent=state.dest?"Output · "+state.dest:"";
      const bar=el("progress");bar.hidden=!active;bar.max=Math.max(1,state.total||1);
      if(active&&state.processed)bar.value=state.processed;else bar.removeAttribute("value");
      if(state.budget)el("[data-count]").textContent+=" · "+state.rounds+"/"+state.budget+" rounds · "+(state.cached||0)+" reused · "+(state.characters||0)+" input characters · "+(state.reply_chars||0)+" reply characters";
      el("[data-stop]").hidden=!active;el("[data-stop]").disabled=busy;
      const resume=el("[data-resume]");resume.hidden=!state.id||active||(done&&!state.issues.length);
      resume.textContent=done?"Retry unresolved clips":"Resume";resume.disabled=busy;
      el("[data-folder]").hidden=!state.exported;
      el("[data-open-run]").hidden=active||!state.editor_out||!state.processed;
      el("[data-issues]").replaceChildren(...(state.issues||[]).map(issue=>{
        const li=document.createElement("li"),name=document.createElement("strong");
        name.textContent=issue.clip;li.append(name,document.createTextNode(" — "+issue.reason+" "));
        if(!active && issue.openable!==false){
          const b=document.createElement("button");b.textContent="Open clip";
          b.onclick=async()=>{try{await call(project,"open",{id:state.id});
            sessionStorage.setItem("editor-issues|"+state.editor_out,JSON.stringify(state.issues.filter(i=>i.openable!==false).map(i=>i.clip)));
            location.href="/?"+new URLSearchParams({out:state.editor_out,editorClip:issue.clip});}catch(e){el("[data-error]").textContent=e.message;}};
          li.append(b);
        }return li;
      }));
    }
    function schedule(){
      clearTimeout(timer);
      if(d.open && state.state==="running")timer=setTimeout(()=>update("status"),950);
    }
    async function update(action,data={}){
      if(busy)return;
      busy=true;clearTimeout(timer);
      const requestedLive=action==="status" && watch.panel.open;
      try{
        const result=await call(project,action,requestedLive?{...data,watch:true}:data);
        if(action==="resume" && result.state==="running")window.ptExportProgress?.("director",project);
        state=result;known.set(project,Promise.resolve(!!state.id));
        const last=document.querySelector("[data-last-visible]");if(last)last.hidden=!state.id;
        el("[data-error]").textContent="";
      }catch(e){el("[data-error]").textContent=e.message;}
      finally{
        busy=false;draw();schedule();
        if(d.open && watch.panel.open && !requestedLive && state.id)update("status");
      }
    }
    el("[data-open-run]").onclick=async()=>{
      try{await call(project,"open",{id:state.id});location.href="/?"+new URLSearchParams({out:state.editor_out});}
      catch(e){el("[data-error]").textContent=e.message;}
    };
    el("[data-stop]").onclick=()=>update("cancel",{id:state.id});
    el("[data-resume]").onclick=()=>{
      const extend=!!state.budget && state.rounds>=state.budget;
      if(!extend||confirm("Authorize another block of MCP review rounds?"))update("resume",{id:state.id,extend});
    };
    el("[data-folder]").onclick=()=>api("/api/opendest",{path:state.dest}).catch(e=>el("[data-error]").textContent=e.message);
    if(live)watch.panel.open=true;
    await update("status");
  }
  return {toolbar,livePanel,watchMarkup,last:()=>show(),watch:()=>show(true),hasRun};
})();
