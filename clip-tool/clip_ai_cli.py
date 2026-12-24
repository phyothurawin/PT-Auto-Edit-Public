"""Single-response adapters for the local llama.cpp model and OpenCode CLI."""
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile

DEFAULT_GGUF = str(Path.home() / "Models" / "qwen2.5-coder-7b-instruct-q3_k_m.gguf")


def default_model():
    launcher = shutil.which("ai")
    if launcher and Path(launcher).suffix.lower() == ".bat":
        try:
            line = Path(launcher).read_text(encoding="utf-8-sig",errors="replace")
            match = re.search(r'^\s*@?(?:llama\s+cli|llama-cli)\s+.*?(?:--model|-m)\s+"([^"]+\.gguf)"',line,re.I|re.M)
            if match:return match[1]
        except OSError:
            pass
    return DEFAULT_GGUF


def options(data):
    model = str(data.get("gguf") or default_model()).strip().strip('"')
    return {"gguf":model,"reserve_gpu":data.get("reserve_gpu") is True}


def invoke(argv,folder,env,prompt,timeout):
    executable=Path(argv[0])
    if os.name=="nt" and executable.suffix.lower() in (".cmd",".bat"):
        # Shim arguments here are fixed switches and prompt.txt. All user data is in a file,
        # stdin or the environment, never in a cmd command string.
        argv=[os.environ.get("ComSpec","cmd.exe"),"/d","/v:off","/c",
              subprocess.list2cmdline([executable.stem,*argv[1:]])]
    own_group=os.name!="nt" and not os.environ.get("PT_REVIEW_PROCESS_GROUP")
    with subprocess.Popen(argv,cwd=folder,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE,start_new_session=bool(own_group),
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as proc:
        try:
            out,err=proc.communicate(prompt.encode("utf-8"),timeout=timeout)
        except subprocess.TimeoutExpired:
            if os.name=="nt":
                subprocess.run(["taskkill.exe","/PID",str(proc.pid),"/T","/F"],capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            elif own_group:
                try:os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
            proc.kill();proc.communicate()
            raise ValueError("The AI command timed out. Test it in AI settings or choose another provider.") from None
    if proc.returncode:
        detail=err.decode("utf-8","replace").strip().splitlines()
        raise ValueError("AI command failed"+(": "+detail[-1][:300] if detail else f" (exit {proc.returncode})."))
    return out.decode("utf-8","replace").strip()


LOCAL_REPLY_FORMAT = "\nEnd the answer with </pt_reply>. Start the answer with <pt_reply>."


def complete(kind,prompt,config,*,title=False,images=()):
    env=os.environ.copy()
    with tempfile.TemporaryDirectory(prefix="pt-clip-ai-") as folder:
        if kind=="opencode":
            exe=shutil.which("opencode")
            if not exe:raise ValueError("OpenCode was not found on PATH. Start the tool from a terminal where opencode runs.")
            settings={"permission":"deny"}
            if config.get("opencode_model"):
                settings["model"]=config["opencode_model"]
            env["OPENCODE_CONFIG_CONTENT"]=json.dumps(settings)
            Path(folder,"prompt.txt").write_text(prompt,encoding="utf-8")
            attachments=[]
            for idx,image in enumerate(images):
                name=f"frame-{idx}.jpg"
                Path(folder,name).write_bytes(image)
                attachments.extend(["--file",name])
            raw=invoke([exe,"run","Answer the attached request. Return only the answer.",
                        "--format","json","--file","prompt.txt",*attachments],folder,env,"",180)
            pieces=[]
            for line in raw.splitlines():
                try:event=json.loads(line)
                except ValueError:continue
                if not isinstance(event,dict):continue
                if event.get("type")=="error":raise ValueError("OpenCode reported an error. Check its provider login and model.")
                if event.get("type")=="text" and isinstance(event.get("part"),dict):
                    piece=event["part"].get("text")
                    if isinstance(piece,str):pieces.append(piece)
            if not pieces:raise ValueError("No text response from OpenCode. Check opencode run --help for JSON output support.")
            return "".join(pieces).strip()
        if kind!="local":raise ValueError("Choose Local AI or OpenCode.")
        model=Path(config["gguf"]).expanduser()
        if model.suffix.lower()!=".gguf" or not model.is_file():
            raise ValueError("Choose an existing GGUF model in AI settings.")
        exe=shutil.which("llama") or shutil.which("llama-cli")
        if not exe:raise ValueError("llama or llama-cli was not found on PATH. Reopen the tool from the terminal where ai runs.")
        args=[exe]
        if Path(exe).stem.lower()=="llama":args.append("cli")
        env["LLAMA_ARG_MODEL"]=str(model.resolve())
        args+=["-f","prompt.txt","--single-turn","--simple-io","--no-display-prompt","--no-show-timings",
               "-t","2","-tb","2","-c","8192","-n","128" if title else "768"]
        if config.get("reserve_gpu"):args+=["-ngl","0"]
        Path(folder,"prompt.txt").write_text(prompt+LOCAL_REPLY_FORMAT,encoding="utf-8")
        raw=invoke(args,folder,env,"",240)
        raw=re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]","",raw)
        matches=re.findall(r"<pt_reply>\s*((?:(?!<pt_reply>).)*?)\s*</pt_reply>",raw,flags=re.S)
        return (matches[-1] if matches else raw).strip()
