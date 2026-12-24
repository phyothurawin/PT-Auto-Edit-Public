// Clip Tool hosts the local editor. The configured agent starts the stdio server.
globalThis.TakeoverChat=(()=>{
  let out="",panel=null;
  function bind(project){
    out=project;
    const button=document.getElementById("ai-takeover");
    button.disabled=!project;
    button.title="Open AI editing options";
    button.onclick=open;
    document.getElementById("ai-connection").onclick=open;
  }
  function status(info){
    const clients=info?.clients||[];
    const online=clients.length>0;
    const badge=document.getElementById("ai-connection");
    const label=!info?"Editor unavailable":online?"MCP server running - "+clients.join(", "):"Waiting for an MCP agent";
    badge.dataset.state=!info?"offline":online?"online":"waiting";
    badge.title=label;
    badge.setAttribute("aria-label",label+". Open connection settings");
    if(!panel?.open)return;
    panel.querySelector("[data-editor]").textContent=info?"Running":"Unavailable";
    const server=panel.querySelector("[data-server]");
    server.textContent=!info?"Unknown":online?"Running - "+clients.join(", "):"Waiting for agent";
    server.dataset.state=badge.dataset.state;
    panel.querySelector("[data-help]").textContent=!info?"Reopen Clip Tool to restore the local service.":
      online?"Give your editing instructions in chat. Keep this project open.":
      "Open or reload your agent with pt-auto-edit enabled. The agent starts the MCP server automatically.";
    panel.querySelector("[data-activity]").textContent=info?
      (info.recent?"Project accessed within 90 seconds":"No recent project requests")+
      (info.pending?" - "+info.pending+" pending motion requests":""):"";
  }
  async function open(){
    if(panel?.open)return;
    const d=panel=document.createElement("dialog");
    d.className="mcp-control";
    d.innerHTML=`<header><strong>Let AI take over</strong><button data-close aria-label="Close">&times;</button></header>
    <div class="agent" data-browser-row><button class="go" data-browser>Browser AI</button><small>Open this timeline in your browser for AI editing.</small></div>
    <section aria-live="polite">
      <div>Clip Tool service <strong data-editor>Checking...</strong></div>
      <div>MCP server <strong data-server>Checking...</strong></div>
      <small data-activity></small>
    </section>
    <p data-help></p>
    <div class="agent"><button class="go" data-copy>Copy connection check</button><button data-refresh>Refresh status</button></div>
    <small>Paste the check in your agent's chat to confirm which project it can see. This won't start an edit.</small>
    <details data-setup><summary>Set up an agent</summary>
    <p>One-time setup. If your agent already has pt-auto-edit, skip this step.</p>
    <div class="agent"><select aria-label="AI agent"><option value="codex">Codex</option><option value="claude">Claude Code</option><option value="opencode">OpenCode</option><option value="cursor">Cursor</option><option value="other">Other MCP agent</option></select>
    <button data-register></button></div>
    <details data-guide><summary>Manual setup</summary>
    <p>Merge this entry into your agent's MCP settings. Enable pt-auto-edit and reload the agent.</p>
    <textarea readonly rows="6" aria-label="MCP configuration"></textarea>
    <button data-config>Copy configuration</button></details></details>
    <p role="status"></p>
    <footer><button data-brain>Shared Brain</button> <button data-last>Latest run</button></footer>`;
    const el=s=>d.querySelector(s),agent=el("select"),msg=el('[role=status]'),register=el("[data-register]");
    document.body.append(d);d.showModal();
    d.onkeydown=e=>e.stopPropagation();
    d.onclose=()=>{d.remove();if(panel===d)panel=null};
    el("[data-close]").onclick=()=>d.close();
    el("[data-browser-row]").hidden=!!D?.p?.batch;
    el("[data-browser]").onclick=async event=>{
      const button=event.currentTarget;
      button.disabled=true;
      try{
        await BrowserAI.launch();
        d.close();
      }catch(error){
        msg.textContent=error.message;
        button.disabled=false;
      }
    };
    el("[data-brain]").onclick=()=>EditorBrain.open();
    el("[data-last]").onclick=()=>{d.close();EditorExport.last()};
    const manual=()=>["cursor","other"].includes(agent.value);
    function update(){
      register.textContent=manual()?"Show configuration":"Register MCP in "+agent.selectedOptions[0].textContent;
      el("[data-guide]").open=manual();
    }
    agent.value=localStorage.getItem("pt-mcp-agent")||"codex";
    if(!agent.value)agent.selectedIndex=0;
    update();
    agent.onchange=()=>{localStorage.setItem("pt-mcp-agent",agent.value);update()};
    async function control(action){
      const project=out;
      try{
        const r=await fetch("/api/mcp-control",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action,agent:agent.value,out:project}),signal:AbortSignal.timeout(action==="connect"?50000:5000)});
        const info=await r.json();
        if(!r.ok||info.error)throw Error(info.error||"Connection unavailable");
        if(panel!==d||out!==project)return;
        status(info);
        el("textarea").value=JSON.stringify(info.config,null,2);
        if(action==="connect")msg.textContent="Registered. Reload your agent to start the MCP server.";
      }catch(e){
        if(panel!==d)return;
        if(action==="status")status(null);
        else el("[data-guide]").open=true;
        msg.textContent=e.message;
      }
    }
    register.onclick=async()=>{
      if(manual()){el("[data-guide]").open=true;return}
      register.disabled=agent.disabled=true;msg.textContent="Registering...";
      try{await control("connect")}finally{register.disabled=agent.disabled=false}
    };
    async function copy(text){
      if(!text)return;
      try{await navigator.clipboard.writeText(text);msg.textContent="Copied."}
      catch{window.prompt("Copy this text",text)}
    }
    el("[data-config]").onclick=()=>copy(el("textarea").value);
    el("[data-copy]").onclick=()=>copy("Use PT Auto Edit MCP current_project and tell me the open video, plan and clip count. Do not edit or export.");
    el("[data-refresh]").onclick=()=>{msg.textContent="";control("status")};
    await globalThis.PTChat?.announce(true);
    await control("status");
  }
  return {open,bind,status};
})();
globalThis.EditorBrain=(()=>{
  async function api(name,extra={}){
    const r=await fetch('/api/browser-ai',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({out:typeof OUT==='undefined'?'':OUT,action:'brain-'+name,...extra})});
    const data=await r.json();
    if(!r.ok||data.error)throw Error(data.error||'Editor Brain unavailable');
    return data;
  }
  async function connect(out){
    const r=await api('connect',{out});
    if(!r.status.includes('connected'))globalThis.say?.(r.status);
    return r;
  }
  async function open(){
    const d=document.createElement('dialog');
    d.setAttribute('aria-label','AI Editor Brain');
    d.innerHTML='<style>.ptBrain{background:#1c1e22;color:#eee;border:1px solid #50535a;border-radius:14px;width:min(690px,90vw);max-height:86vh;resize:both;overflow:auto;padding:22px;font:14px/1.5 system-ui}.ptBrain::backdrop{background:#0009}.ptBrain section{margin:14px 0;padding:14px;background:#25282e;border-radius:10px}.ptBrain button,.ptBrain select{cursor:pointer;color:#eee;background:#343840;border:1px solid #4b5059;border-radius:7px;padding:7px 11px;margin:4px 4px 4px 0}.ptBrain button.primary{background:#baef69;color:#132005}.ptBrain label{display:block;padding:7px 0}.ptBrain textarea{display:block;box-sizing:border-box;width:100%;min-height:72px;background:#141619;color:white;padding:9px}.ptBrain small,.ptBrain pre{white-space:pre-wrap;overflow-wrap:anywhere;color:#bfc5ce}.ptBrain summary{cursor:pointer}.ptBrain button:disabled{opacity:.45}</style>'+
      '<button data-close style="float:right">Close</button><h2>AI Editor Brain</h2><small data-path></small><div><button data-open>Open folder</button><button data-move>Change location</button><button data-pause></button></div>'+
      '<p role="status"></p><section><strong>Shared memories</strong><div data-list></div><small>Select a rule to edit it, or several to combine. Write the final rule below.</small><br><select aria-label="Rule scope"></select><textarea aria-label="Editing rule" maxlength="400" placeholder="When this happens, do this. Include exceptions."></textarea>'+
      '<button class="primary" data-save>Save rule</button><button data-archive>Archive selected</button><button data-undo>Undo</button></section>'+
      '<details><summary>Patterns in progress</summary><pre data-pending></pre></details><details><summary>Preferences sent to AI</summary><pre data-context></pre></details><p><small>Three matching corrections on different clips activate a preference. Manage the master guide in AI Editing Instructions. Folder copies of the guide are refreshed automatically.</small></p>';
    d.className='ptBrain';document.body.append(d);d.showModal();
    const get=k=>d.querySelector('[data-'+k+']'),box=d.querySelector('textarea'),scope=d.querySelector('select'),status=d.querySelector('[role=status]');
    d.onkeydown=e=>e.stopPropagation();d.onclose=()=>d.remove();get('close').onclick=()=>d.close();
    const ids=()=>Array.from(d.querySelectorAll('input:checked'),x=>x.value);
    async function run(name){
      if(d.hasAttribute('aria-busy'))return;
      d.setAttribute('aria-busy','true');
      try{
        const data=await api(name,{ids:ids(),scope:scope.value,text:box.value});
        get('path').textContent=data.folder;
        get('pause').textContent=data.paused?'Resume learning':'Pause learning';
        get('context').textContent=data.context;
        get('undo').disabled=!data.undo;get('undo').textContent=data.undo?'Undo · '+data.undo:'Undo';
        get('pending').textContent=data.pending.map(p=>p.count+'/3 · '+p.scope+' · '+p.text).join('\n')||'No pending patterns.';
        scope.replaceChildren(...data.scopes.map(s=>new Option(s,s)));
        box.value='';get('list').replaceChildren();
        for(const [id,r] of Object.entries(data.rules)){
          const l=document.createElement('label'),c=document.createElement('input');
          c.type='checkbox';c.value=id;
          c.onchange=()=>{const a=ids();if(a.length===1){scope.value=data.rules[a[0]].scope;box.value=data.rules[a[0]].text;}else box.value='';get('save').textContent=a.length>1?'Merge selected':'Save rule';};
          l.append(c,document.createTextNode(' '+r.scope+' · '+(r.count?r.count+' clips':'Edited')+' · '+r.text));get('list').append(l);
        }
        if(!get('list').children.length)get('list').textContent='No new memories yet.';
        get('save').textContent='Save rule';
        status.textContent=data.status||(data.paused?'Learning paused':'Learning on · changes apply on the next AI read');
      }catch(e){status.textContent=e.message;}finally{d.removeAttribute('aria-busy');}
    }
    for(const name of ['open','move','pause','save','archive','undo'])get(name).onclick=()=>run(name);
    await run('status');
  }
  return {open,connect};
})();

// PT_EDITOR_BRAIN_V1
