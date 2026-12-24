"""Register the installed local PT bridge in the user's chat client."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile

NAME="pt-auto-edit"
PYTHON=Path(sys.executable)
if os.name=="nt" and PYTHON.name.lower()=="pythonw.exe":PYTHON=PYTHON.with_name("python.exe")
COMMAND=[str(PYTHON),str(Path(__file__).resolve().with_name("pt_mcp.py"))]
# Retain comments and formatting in existing OpenCode 1.x JSONC configurations.
JSONC=re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/|[^\s]',re.S)


def v1_config(text,command=None):
    tokens=[m for m in JSONC.finditer(text) if not m[0].startswith(("//","/*"))]
    # Validate the document after removing only comment tokens and trailing commas.
    clean="".join(m[0] for i,m in enumerate(tokens) if not (m[0]=="," and i+1<len(tokens) and tokens[i+1][0] in ("}","]")))
    root=json.loads(clean)
    entry={"type":"local","command":command or COMMAND,"enabled":True,"timeout":60000}
    if not isinstance(root,dict) or not isinstance(root.get("mcp",{}),dict):raise ValueError("OpenCode's mcp setting must be an object.")
    def member(start,key):
        depth=0
        for i in range(start+1,len(tokens)-1):
            t=tokens[i][0]
            if depth==0 and t.startswith('"') and tokens[i+1][0]==":" and json.loads(t)==key:return i+2
            if t in ("{","["):depth+=1
            if t in ("}","]"):
                if depth==0:break
                depth-=1
        return None
    pos=member(0,"mcp")
    previous=root.get("mcp",{}).get(NAME)
    if previous==entry:return text
    if previous is not None:
        if not isinstance(previous,dict) or not isinstance(previous.get("command"),list) or not any(str(arg).endswith("pt_mcp.py") for arg in previous["command"]):
            raise ValueError("OpenCode already has a different server named pt-auto-edit. Rename it before connecting.")
        start=member(pos,NAME);depth=0
        for i in range(start,len(tokens)):
            t=tokens[i][0]
            if t in ("{","["):depth+=1
            if t in ("}","]"):depth-=1
            if depth==0:return text[:tokens[start].start()]+json.dumps(entry)+text[tokens[i].end():]
    parent=pos if pos is not None else 0
    key,value=(NAME,entry) if pos is not None else ("mcp",{NAME:entry})
    insert="\n  "+json.dumps(key)+": "+json.dumps(value)+("," if tokens[parent+1][0]!="}" else "")+"\n"
    return text[:tokens[parent].end()]+insert+text[tokens[parent].end():]


def opencode_v1(command):
    root=Path(os.getenv("XDG_CONFIG_HOME") or Path.home()/".config")/"opencode"
    override=os.getenv("OPENCODE_CONFIG")
    path=Path(override).expanduser() if override else next((p for p in (root/"opencode.jsonc",root/"opencode.json") if p.exists()),root/"opencode.json")
    original=path.read_bytes() if path.is_file() else b'{}\n'
    text=original.decode("utf-8-sig")
    updated=v1_config(text,command)
    if updated==text:return
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile(dir=path.parent,delete=False) as temp:
        temp.write(updated.encode("utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"))
    try:
        if path.exists() and path.read_bytes()!=original:raise ValueError("OpenCode settings changed. Run Connect AI Chat again.")
        os.replace(temp.name,path)
    finally:Path(temp.name).unlink(missing_ok=True)


def register(client,port=8765):
    command=COMMAND+([] if port==8765 else ["--port",str(port)])
    program=shutil.which(client)
    if not program:raise ValueError(f"{client} was not found. Install it or add it to PATH, then run this again.")
    if client=="opencode":
        version=subprocess.check_output([program,"--version"],text=True,timeout=15,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if re.search(r"\b1\.\d+",version):
            opencode_v1(command)
            return
    cmd=[program,"mcp","add"]
    if client=="claude":cmd.extend(["--scope","user"])
    cmd.append(NAME)
    if client=="opencode":cmd.append("--global")
    subprocess.run([*cmd,"--",*command],check=True,capture_output=True,timeout=30,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("client",nargs="?",choices=["codex","opencode"])
    args=parser.parse_args()
    print("Connect PT Auto Edit to a local chat")
    try:
        client=args.client or {"1":"codex","2":"opencode"}.get(input("1. Codex\n2. OpenCode\nChoose 1 or 2: ").strip())
        if not client:raise ValueError("Choose Codex or OpenCode.")
        register(client)
        print("Connected. Open a new "+client+" chat and open your livestream in Clip Tool.")
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
