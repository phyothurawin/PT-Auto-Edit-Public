export function scene(stage){
  const layer=stage.domLayer;
  layer.innerHTML=`<style>
    #space{position:absolute;inset:0;perspective:1700px;color:white;font:600 48px "Segoe UI",sans-serif;
      background:radial-gradient(ellipse at 18% 40%,#363799,transparent 50%),radial-gradient(ellipse at 94% 66%,#651daa,transparent 46%),#0b0720}
    #deck{position:absolute;left:50%;top:50%;width:830px;height:995px;transform-style:preserve-3d}
    #deck section,#deck article{position:absolute;box-sizing:border-box;border:2px solid #ffffff65;border-radius:48px;
      background:linear-gradient(130deg,#ffffff29,#ffffff08 55%,#9781ff44),#151038dc;box-shadow:inset 1px 2px 6px #fff4,0 30px 70px #08052066}
    #deck section{inset:0;padding:65px 55px}
    #deck header{display:flex;align-items:center;height:165px;font-size:76px;line-height:1.1;overflow-wrap:anywhere}
    #meter{background:linear-gradient(115deg,#6548de,#956dfa);padding:35px;border-radius:32px;margin-top:25px}
    #meter div{background:#37268977;height:20px;border-radius:12px;margin-top:20px}
    #meter i{display:block;height:100%;border-radius:12px;background:#90ffe4;box-shadow:0 0 20px #68ffe8aa}
    #deck article{display:flex;align-items:center;width:720px;height:139px;left:55px;padding:18px 32px;border-radius:29px;background:linear-gradient(110deg,#423e72,#29244a)}
    #deck b{width:62px;flex:none;color:#a0f9df;margin-right:18px}
    #deck span{display:block;width:100%;line-height:1.12;overflow-wrap:anywhere}
    #deck aside{position:absolute;top:-175px;width:100%;color:#afffe9;text-align:center;font:600 51px/1.14 Consolas,monospace;height:132px;overflow-wrap:anywhere}
  </style><div id="space"><div id="deck"><section><header></header><div id="meter"><strong></strong><div><i></i></div></div></section></div></div>`;
  const deck=layer.querySelector("#deck"),heading=deck.querySelector("header");
  const input=document.createElement("aside");deck.append(input);
  const rows=[];
  function fit(el,str){
    el.textContent=str;el.style.fontSize="";
    let px=parseFloat(getComputedStyle(el).fontSize);
    const limit=el.tagName==="SPAN"?109:el.clientHeight;
    while(px>18 && (el.scrollHeight>limit+1 || el.scrollWidth>el.clientWidth+1))el.style.fontSize=(px-=2)+"px";
  }
  return ({source,title,items,times},t,changed)=>{
    if(changed){
      for(const r of rows)r.remove();
      rows.length=0;fit(heading,title);fit(input,source);
      items.forEach((label,i)=>{
        const row=document.createElement("article");
        row.innerHTML="<b></b><span></span>";
        row.style.top=(465+i*159)+"px";deck.append(row);
        row.lastChild.style.maxHeight="109px";fit(row.lastChild,label);
        rows.push(row);
      });
    }
    const ease=(a,b)=>{const x=Math.max(0,Math.min(1,(t-a)/(b-a)));return x*x*(3-2*x)};
    const turn=ease(0,.94),rise=ease(0,.32);
    deck.style.transform=`translate(-50%,-42%) scale(${(stage.isPortrait?1:.72)*(.92+.08*rise)}) rotateY(${-17+22*turn}deg) rotateX(${9-13*turn}deg)`;
    let progress=0;
    rows.forEach((row,i)=>{
      const at=Math.min(.62,times?.[i]??(.08+i*.6/items.length)),a=ease(at,at+.17),tick=ease(at+.15,at+.31);
      progress+=tick;
      row.style.opacity=a;
      row.style.transform=`translate3d(${(i%2?-1:1)*310*(1-a)}px,0,${20+88*(a-tick)}px)`;
      row.firstChild.textContent=tick>.45?"✓":"○";
      row.style.borderColor="rgba(144,255,228,"+(.22+.78*(a-tick))+")";
    });
    deck.querySelector("strong").textContent=Math.round(progress)+" / "+items.length;
    deck.querySelector("i").style.width=100*progress/items.length+"%";
  };
}
