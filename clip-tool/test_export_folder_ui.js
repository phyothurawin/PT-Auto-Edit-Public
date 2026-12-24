const test=require("node:test"),assert=require("node:assert/strict"),vm=require("node:vm"),fs=require("node:fs"),path=require("node:path");
const source=fs.readFileSync(path.join(__dirname,"../pt_shared/export-settings.js"),"utf8");
function fixture(config,picked=""){
  const calls=[];const route={folder:"",reason:"No rule matched",config};
  const api=vm.runInNewContext(source+"\nExportSettings",{
    Map,document:{querySelector:()=>null},window:{addEventListener(){}},fetch:async(_,options)=>{
      const b=JSON.parse(options.body);calls.push(b);
      return {ok:true,json:async()=>{
        if(b.action==="choose"){if(picked)config.folder=picked;return {picked};}
        if(b.action==="check")return {usable:true};
        return {...route,folder:config.mode==="manual"?config.folder:route.folder};
      }};
    }});
  return {api,calls,route};
}
test("no folder and cancellation leave a render unstarted",async()=>{
  const {api,calls}=fixture({mode:"manual",folder:""});let jobs=0;
  if(await api.destination({tool:"Clip Tool"}))jobs++;
  assert.equal(jobs,0);assert.deepEqual(calls.map(x=>x.action),["preview","choose"]);
});
test("automation ignores a stored manual choice unless explicitly overridden",async()=>{
  const ctx={tool:"Edit Tool"},s=fixture({mode:"auto",folder:"D:/Manual"},"D:/Override");
  s.route.folder="D:/Automatic";assert.equal(await s.api.destination(ctx),"D:/Automatic");
  assert.equal(await s.api.choose(ctx),"D:/Override");assert.equal(await s.api.destination(ctx),"D:/Override");
  assert.equal(s.route.config.mode,"auto");
});
