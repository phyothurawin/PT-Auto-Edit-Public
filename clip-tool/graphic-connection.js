const GraphicConnection=(()=>{
  const names={codex:"Codex",opencode:"OpenCode",api:"API",local:"Local GGUF"};
  const titles={card:"Design Card",explainer:"Explainer"};
  const cache={},pending={};
  const request=(feature,operation,options={})=>AIStudio.request({action:"graphic-connection",feature,operation,...options});
  function summary(data){
    const model=data.model||data.default;
    const checked=data.check;
    const state=checked?(checked.ok?"Connected":"Last request failed")+" · "+new Date(checked.time*1000).toLocaleTimeString():"Not tested";
    const provider=data.provider==="api"?(data.slot==="main"?"Main API":"Card API"):names[data.provider];
    return [provider,data.provider==="local"?model.split(/[\\/]/).pop():model,state].join(" · ");
  }
  function show(data){
    cache[data.feature]=data;
    const line=document.getElementById(data.feature+"-connection");
    line.textContent=summary(data);
    line.title="Configured model and last request in this server session. Use ⚙ to test again.";
  }
  async function reload(feature){
    if(pending[feature])return pending[feature];
    pending[feature]=request(feature,"status").then(show).catch(e=>{
      delete cache[feature];
      document.getElementById(feature+"-connection").textContent=e.message;
    }).finally(()=>delete pending[feature]);
    return pending[feature];
  }
  function load(){
    for(const feature of Object.keys(titles))if(!cache[feature])reload(feature);
  }
  function current(feature){
    if(!cache[feature])throw Error("Open settings to check your AI connection.");
    return cache[feature].connection;
  }
  async function open(feature){
    await reload(feature);
    if(!cache[feature])return;
    const d=document.createElement("dialog");
    d.className="ptai-dialog";d.style.width="min(480px,94vw)";
    d.setAttribute("aria-label",titles[feature]+" settings");
    d.innerHTML=`<header><strong></strong><button aria-label="Close settings">×</button></header>
      <main style="display:grid;gap:10px">
        <label>Provider <select></select></label>
        <label style="display:grid;gap:5px">Model override (optional)<input autocomplete="off" spellcheck="false"></label>
        <small data-hint></small>
        <button data-api>API connection settings…</button>
        <div data-state role="status" style="overflow-wrap:anywhere"></div>
        <p>Test sends a small JSON request. It can use credits. Switching models may change the result. No automatic fallback.</p>
        <div data-card><hr><button data-writer>Prompt writer…</button> <button data-rules>Design instructions…</button>
        <p>The optional prompt writer uses its own connection.</p></div>
      </main>
      <footer><button data-test>Test Connection</button><button class="primary" data-save>Save settings</button></footer>`;
    const el=s=>d.querySelector(s),provider=el("select"),model=el("input"),state=el("[data-state]");
    const original=cache[feature],drafts={[original.provider]:original.model};
    el("strong").textContent=titles[feature]+" settings";
    el("header button").onclick=()=>d.close();
    el("[data-card]").hidden=feature!=="card";
    el("[data-writer]").onclick=()=>AIStudio.writerSettings();
    el("[data-rules]").onclick=()=>AIStudio.instructions("graphic");
    for(const [id,label] of Object.entries(names))provider.add(new Option(label,id));
    provider.value=original.provider;
    let revision=0,previous=original.connection;
    const values=()=>({provider:provider.value,model:model.value.trim()});
    function display(data){
      state.textContent=summary(data);
      model.placeholder=data.default;
      el("[data-hint]").textContent=({
        api:(data.slot==="main"?"Shared main API":"Dedicated card API")+" · "+data.base,
        codex:"Blank uses the Codex CLI configuration.",
        opencode:"Use provider/model or leave blank for the CLI default.",
        local:"Enter a local .gguf file path or leave blank for the default."
      })[data.provider];
      el("[data-api]").hidden=data.provider!=="api";
    }
    async function run(operation){
      const id=++revision;
      const controls=d.querySelectorAll("main button,footer button,select,input");
      controls.forEach(c=>c.disabled=true);
      state.textContent=operation==="test"?"Testing connection…":"Checking settings…";
      try{
        const data=await request(feature,operation,{...values(),previous});
        if(id!==revision)return;
        display(data);
        if(operation==="save"){show(data);d.close()}
        else if(data.connection===cache[feature]?.connection)show(data);
      }catch(e){
        state.textContent=(operation==="test"?"Test failed · ":"")+e.message;
        if(operation==="test")await reload(feature);
      }finally{controls.forEach(c=>c.disabled=false)}
    }
    provider.onchange=()=>{model.value=drafts[provider.value]||"";run("inspect")};
    model.oninput=()=>{drafts[provider.value]=model.value;state.textContent="Unsaved model · Test before saving."};
    el("[data-api]").onclick=()=>AIStudio.settings(feature==="card"?"card":"main",async()=>{
        await Promise.all(Object.keys(titles).map(reload));
        if(cache[feature]?.provider===original.provider && cache[feature].model===original.model)
          previous=cache[feature].connection;
        run("inspect");
    });
    el("[data-test]").onclick=()=>run("test");
    el("[data-save]").onclick=()=>run("save");
    model.value=original.model;display(original);
    document.body.append(d);d.onclose=()=>d.remove();d.showModal();
  }
  return {open,load,current,reload};
})();
