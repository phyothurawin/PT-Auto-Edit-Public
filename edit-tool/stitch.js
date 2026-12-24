(()=>{
  'use strict';
  const $=id=>document.getElementById(id),endpoint='/api/ed/auto/stitch/';
  const panel=$('stitch'),list=$('st-list'),drop=$('st-drop'),status=$('st-status'),scan=$('st-scan'),bar=$('st-bar');
  let queue=[],plan=null,busy=false,drag=null,job='',dest='',routeTicket=0;
  const ids=()=>queue.map(x=>x.id);
  const mode=()=>panel.querySelector('input[name="st-mode"]:checked').value;
  const context=()=>({tool:'Auto Edit',stitchSource:queue[0]?.id});
  const display=(el,text,style='')=>{el.className=style;el.textContent=text;};
  function time(seconds){
    const t=Math.round(seconds),n=v=>String(v).padStart(2,'0');
    return (t>=3600?Math.floor(t/3600)+':':'')+n(Math.floor(t/60)%60)+':'+n(t%60);
  }
  async function api(action,payload={},file=null){
    const reply=await fetch(endpoint+action,{method:'POST',headers:file?{'X-PT-Stitch':'1'}:{'Content-Type':'application/json'},body:file||JSON.stringify(payload)});
    const data=await reply.json();
    if(!reply.ok||data.error)throw Error(data.error||'Could not complete the request.');
    return data;
  }
  function controls(){
    for(const el of panel.querySelectorAll('button,input,fieldset')){
      if(el.id!=='st-stop')el.disabled=busy||el.dataset.fixed==='true';
    }
    $('st-go').disabled=busy||!plan||!!plan.blocked||queue.length<2||!$('st-name').value.trim();
    $('st-clear').hidden=!queue.length;
    $('st-add').disabled=busy||queue.length>=100;
  }
  function task(fn){
    return async(...args)=>{
      if(busy)return;
      busy=true;controls();
      try{await fn(...args);}
      catch(e){display(status,e.message,'bad');}
      finally{busy=false;controls();}
    };
  }
  async function route(){
    const ticket=++routeTicket;
    try{
      const r=await ExportSettings.preview(context());
      if(ticket===routeTicket)ExportSettings.report($('st-route'),r);
    }catch(e){if(ticket===routeTicket)$('st-route').textContent=e.message;}
  }
  function changeMode(stitch){
    $('head-mode').hidden=stitch;panel.hidden=!stitch;
    $('show-head').setAttribute('aria-pressed',String(!stitch));
    $('show-stitch').setAttribute('aria-pressed',String(stitch));
    if(stitch){for(const media of $('head-mode').querySelectorAll('video,audio'))media.pause();route();}
  }
  $('show-stitch').onclick=()=>changeMode(true);
  $('show-head').onclick=()=>changeMode(false);
  $('st-folder').onclick=task(async()=>{await ExportSettings.choose(context());await route();});
  $('st-settings').onclick=task(async()=>{
    await ExportSettings.open(context());
    document.querySelector('dialog.pt-export-settings[open]')?.addEventListener('close',route,{once:true});
  });
  window.addEventListener('focus',()=>{if(!panel.hidden)route();});
  function element(tag,text,cls){
    const node=document.createElement(tag);
    if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node;
  }
  function paint(){
    list.replaceChildren();
    $('st-count').textContent=queue.length?queue.length+' videos · '+time(queue.reduce((s,x)=>s+x.duration,0)):'';
    queue.forEach((x,i)=>{
      const li=element('li'),desc=element('div',undefined,'desc');desc.title=x.location;
      li.dataset.index=String(i);li.draggable=true;
      desc.append(element('b',x.name),element('small',x.detail));
      const row=plan?.rows[i];
      if(row?.issues.length)desc.append(element('em','Check '+row.issues.join(', ')));
      li.append(element('span',String(i+1).padStart(2,'0'),'num'),desc,element('span',time(x.duration),'st-time'));
      function btn(icon,label,cb,disabled=false){
        const b=element('button',icon);b.title=label;b.setAttribute('aria-label',label+' · '+x.name);
        b.dataset.fixed=String(disabled);b.disabled=disabled||busy;b.onclick=cb;li.append(b);
      }
      btn('↑','Move up',()=>move(i,i-1),i===0);
      btn('↓','Move down',()=>move(i,i+1),i===queue.length-1);
      btn('×','Remove',()=>remove([x.id]));
      li.ondragstart=e=>{if(busy){e.preventDefault();return;}drag=i;e.dataTransfer.setData('text/plain',String(i));e.dataTransfer.effectAllowed='move';};
      li.ondragover=e=>{if(drag!==null){e.preventDefault();li.classList.add('over');}};
      li.ondragleave=()=>li.classList.remove('over');
      li.ondrop=e=>{if(drag!==null){e.preventDefault();li.classList.remove('over');const from=drag;drag=null;move(from,i);}};
      li.ondragend=()=>{drag=null;list.querySelectorAll('.over').forEach(n=>n.classList.remove('over'));};
      list.append(li);
    });
    let msg='Add at least two videos. The first sets the output format.',style='';
    if(queue.length>=2 && plan){
      const missing=queue.some(x=>x.detail.endsWith('Silent'))&&plan.has;
      if(plan.blocked){msg=plan.blocked;style=mode()==='lossless'&&!plan.compatible?'warm':'bad';}
      else if(!plan.encodeV&&!plan.encodeA){msg='✓ Ready for lossless stitching';style='ok';}
      else{
        msg=plan.encodeV?'Render H.264 at '+queue[0].detail.split(' · ').slice(0,2).join(' · ')+'. Fit with padding.':'Keep the original video stream.';
        if(plan.encodeA)msg+=' AAC stereo at 48 kHz.'+(missing?' Silent clips get silence.':'');
        style='warm';
      }
    }
    display($('st-report'),msg,style);
    $('st-summary').textContent=plan&&!plan.blocked?plan.summary:'';
    controls();
  }
  async function refresh(){
    plan=null;display(status,'');$('st-open').hidden=true;bar.hidden=true;paint();
    if(queue.length){plan=await api('inspect',{ids:ids(),mode:mode()});paint();}
    await route();
  }
  const move=task(async(i,j)=>{
    if(i===j||j<0||j>=queue.length)return;
    queue.splice(j,0,queue.splice(i,1)[0]);await refresh();
    list.children[j]?.scrollIntoView({block:'nearest'});
  });
  const remove=task(async keys=>{
    await api('release',{ids:keys});queue=queue.filter(x=>!keys.includes(x.id));display(scan,'');await refresh();
  });
  $('st-clear').onclick=()=>remove(ids());
  $('st-options').onchange=task(refresh);
  $('st-name').oninput=controls;
  async function add(files){
    const errors=[];
    if(files.length+queue.length>100)throw Error('Use up to 100 videos per export.');
    for(const [i,f] of files.entries()){
      display(scan,'Copying locally and checking '+(i+1)+' of '+files.length+' · '+f.name);
      try{queue.push(await api('upload?'+new URLSearchParams({name:f.name}),{},f));}
      catch(e){errors.push(f.name+' · '+e.message);}
    }
    display(scan,errors.join('\n'),'bad');await refresh();
  }
  $('st-add').onclick=task(async()=>{
    display(scan,'Choose videos…');
    let r;
    try{r=await api('pick');}
    catch(e){$('st-browse').hidden=false;display(scan,'Native picker unavailable. Use Browse to copy or drop files.','warm');return;}
    if(queue.length+r.files.length>100){
      await api('release',{ids:r.files.map(x=>x.id)});display(scan,'Use up to 100 videos per export.','bad');return;
    }
    display(scan,r.errors.join('\n'),'bad');if(r.files.length){queue.push(...r.files);await refresh();}
  });
  const importFiles=task(add);
  $('st-browse').onclick=()=>$('st-files').click();
  $('st-files').onchange=e=>{const files=Array.from(e.target.files);e.target.value='';importFiles(files);};
  for(const event of ['dragover','drop'])window.addEventListener(event,e=>{
    if(!panel.hidden&&Array.from(e.dataTransfer?.types||[]).includes('Files'))e.preventDefault();
  });
  drop.ondragover=e=>{e.preventDefault();if(!busy&&drag===null)drop.classList.add('over');};
  drop.ondragleave=()=>drop.classList.remove('over');
  drop.ondrop=e=>{e.preventDefault();drop.classList.remove('over');if(e.dataTransfer.files.length)importFiles(Array.from(e.dataTransfer.files));};
  $('st-stop').onclick=async()=>{if(job)try{await api('cancel',{job});}catch(e){display(status,e.message,'bad');}};
  $('st-open').onclick=task(async()=>{
    const r=await fetch('/api/opendest',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path:dest})});
    if(!r.ok)throw Error((await r.json()).error);
  });
  $('st-go').onclick=task(async()=>{
    if(!plan||plan.blocked)return;
    const target=await ExportSettings.destination(context());if(!target)return;
    dest=target;await route();$('st-open').hidden=true;bar.hidden=true;
    display(status,'Starting export…');
    let r=await api('start',{ids:ids(),mode:mode(),dest,name:$('st-name').value});
    job=r.id;window.ptExportProgress?.('edit','stitch-'+job);bar.hidden=false;$('st-stop').hidden=false;
    try{
      for(;;){
        bar.value=r.pct;
        display(status,r.message+(r.state==='running'?' · '+r.pct+'%':'')+(r.path?'\n'+r.path:'')+(r.note?'\n'+r.note:''),r.state==='error'?'bad':r.note?'warm':r.state==='done'?'ok':'');
        if(r.state!=='running')break;
        await new Promise(resolve=>setTimeout(resolve,550));r=await api('status',{job});
      }
      $('st-open').hidden=r.state!=='done';
    }finally{job='';$('st-stop').hidden=true;}
  });
  window.addEventListener('beforeunload',e=>{if(job){e.preventDefault();e.returnValue='';}});
  panel.querySelector('input[value="lossless"]').checked=true;
  paint();
})();
