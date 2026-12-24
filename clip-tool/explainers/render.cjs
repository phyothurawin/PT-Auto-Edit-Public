// The Doorless checkout is a sibling of PT-Auto-Edit. No package installs at render time.
const fs=require("node:fs"), path=require("node:path"), os=require("node:os");
const {spawn}=require("node:child_process"), {once}=require("node:events");
const root=process.env.EXPLAINER_ROOT || path.resolve(__dirname,"../../../Doorless-Explainer");
const {chromium}=require(path.join(root,"node_modules/playwright-core"));
const job=JSON.parse(fs.readFileSync(0,"utf8"));
const dest=process.argv[2];
if(!Object.hasOwn(require("./styles.json"),job.style))throw Error("Unknown explainer style");
function browserPath(){
  if(process.env.HYPERFRAMES_BROWSER_PATH)return process.env.HYPERFRAMES_BROWSER_PATH;
  const cache=path.join(os.homedir(),".cache/hyperframes/chrome/chrome-headless-shell");
  if(fs.existsSync(cache)){
    for(const v of fs.readdirSync(cache).sort((a,b)=>b.localeCompare(a,undefined,{numeric:true}))){
      const exe=path.join(cache,v,"chrome-headless-shell-win64/chrome-headless-shell.exe");
      if(fs.existsSync(exe))return exe;
    }
  }
  for(const base of [process.env.ProgramFiles,process.env["ProgramFiles(x86)"],process.env.LOCALAPPDATA]){
    if(!base)continue;
    const chrome=path.join(base,"Google/Chrome/Application/chrome.exe");
    if(fs.existsSync(chrome))return chrome;
  }
  throw Error("Set HYPERFRAMES_BROWSER_PATH to an installed Chrome executable.");
}
async function run(){
  const browser=await chromium.launch({executablePath:browserPath()});
  let ff;
  try{
    const page=await browser.newPage({viewport:job.portrait?{width:1080,height:1920}:{width:1920,height:1080}});
    // Serve only the installed stage and trusted local style module, without a listening port.
    await page.route("**/*",route=>{
      const url=new URL(route.request().url());
      if(url.origin!=="http://explainer.local")return route.abort();
      if(url.pathname==="/")return route.fulfill({contentType:"text/html",body:"<!doctype html><meta charset=utf-8><body></body>"});
      if(url.pathname==="/style.js")return route.fulfill({path:path.join(__dirname,job.style+".js")});
      if(/^\/[\w-]+\.js$/.test(url.pathname))return route.fulfill({path:path.join(root,"core/runtime",url.pathname.slice(1))});
      return route.abort();
    });
    await page.goto("http://explainer.local/?capture=1&hud=0");
    await page.evaluate(async job=>{
      const {ExplainerStage}=await import("/stage.js");
      const {scene}=await import("/style.js");
      const stage=new ExplainerStage({aspect:job.portrait?"9:16":"16:9",duration:job.duration,fps:30});
      const draw=scene(stage);
      let last=-1;
      stage.start(t=>{
        const i=job.beats.findLastIndex(b=>b.at<=t), b=job.beats[i];
        const end=job.beats[i+1]?.at??job.duration;
        draw(b,(t-b.at)/(end-b.at),i!==last);
        last=i;
      });
      await document.fonts.ready;
    },job);
    ff=spawn("ffmpeg",["-v","error","-n","-f","image2pipe","-framerate","30","-i","-","-an",
      "-c:v","libx264","-preset","veryfast","-crf","16","-pix_fmt","yuv420p","-movflags","+faststart",dest],
      {stdio:["pipe","ignore","inherit"],windowsHide:true});
    const done=once(ff,"close");
    ff.stdin.on("error",()=>{});
    for(let i=0;i<Math.ceil(job.duration*30);i++){
      await page.evaluate(t=>window.seekTo(t),i/30);
      const frame=await page.screenshot({type:"jpeg",quality:96});
      await new Promise((resolve,reject)=>ff.stdin.write(frame,err=>err?reject(err):resolve()));
    }
    ff.stdin.end();
    if((await done)[0])throw Error("FFmpeg could not encode the explainer.");
  }finally{
    if(ff && ff.exitCode===null)ff.kill();
    await browser.close();
  }
}
run().catch(e=>{console.error(e.message);process.exitCode=1});
