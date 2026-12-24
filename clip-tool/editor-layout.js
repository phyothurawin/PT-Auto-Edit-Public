const EditorLayout = (() => {
  const storage = "pt-editor-panel-layout-v1";
  const groups = {
    details:{captions:"Captions",motions:"Text animations",look:"Look",music:"Music",title:"Title",broll:"B-Roll",aicard:"Motions",cover:"Shorts Cover"},
    appearance:{views:"Camera & Screen",frame:"Desktop Control",blur:"Blur Private Details",zoom:"Zoom",footage:"Add Footage",links:"Link Detection"}
  };
  function read(){
    try { return JSON.parse(localStorage.getItem(storage)) || {}; } catch { return {}; }
  }
  let prefs=read();
  function order(group){
    const keys=Object.keys(groups[group]), saved=prefs[group];
    return [...new Set([...(Array.isArray(saved)?saved.filter(k=>keys.includes(k)):[]),...keys])];
  }
  const visible=k=>!Array.isArray(prefs.hidden) || !prefs.hidden.includes(k);
  function arrange(){
    for(const [group,id,attr] of [["details","features","feature"],["appearance","appearance","section"]]){
      const list=document.getElementById(id);
      if(!list)continue;
      for(const key of order(group)){
        const child=list.querySelector('[data-'+attr+'="'+key+'"]');
        if(child)list.append(child);
      }
    }
  }
  function refresh(){
    arrange();
    if(!D?.p || !CUR)return;
    if(!visible("look") && Styles.bypassed())Styles.clearComparison();
    dTab(DTAB);
    drawFeature();
  }
  function settings(host){
    function save(next,focus){
      try{localStorage.setItem(storage,JSON.stringify(next));}
      catch{say("Could not save the editor layout.");return;}
      prefs=next;refresh();render();
      if(focus)host.querySelector(focus)?.focus({preventScroll:true});
    }
    function button(label,action){
      const el=document.createElement("button");el.type="button";el.textContent=label;el.onclick=action;return el;
    }
    function render(){
      host.replaceChildren();
      for(const group of Object.keys(groups)){
        const list=document.createElement("fieldset"),legend=document.createElement("legend");
        legend.textContent=group==="details"?"Details cards":"Appearance sections";list.append(legend);
        const keys=order(group);
        for(const [i,k] of keys.entries()){
          const row=document.createElement("div"),label=document.createElement("label"),check=document.createElement("input");
          check.type="checkbox";check.checked=visible(k);check.dataset.layoutKey=k;
          check.onchange=()=>{
            const hidden=new Set(Object.keys({...groups.details,...groups.appearance}).filter(x=>!visible(x)));
            if(check.checked)hidden.delete(k);else hidden.add(k);
            save({...prefs,hidden:[...hidden]},'[data-layout-key="'+k+'"]');
          };
          label.append(check," "+groups[group][k]);row.append(label);
          for(const [offset,arrow,direction] of [[-1,"▲","up"],[1,"▼","down"]]){
            const next=i+offset,id=k+"-"+direction;
            const b=button(arrow,()=>{const moved=[...keys];[moved[i],moved[next]]=[moved[next],moved[i]];
              save({...prefs,[group]:moved},next===0||next===keys.length-1?'[data-layout-key="'+k+'"]':'[data-move="'+id+'"]');});
            b.disabled=next<0 || next>=keys.length;b.dataset.move=id;
            b.title="Move "+groups[group][k]+" "+direction;b.setAttribute("aria-label",b.title);row.append(b);
          }
          list.append(row);
        }
        host.append(list);
      }
      host.append(button("Restore default layout",()=>save({})));
    }
    render();
  }
  window.addEventListener("storage",e=>{if(e.key===storage || e.key===null){prefs=read();refresh();}});
  return {visible,order,arrange,settings};
})();
