"""A temporary, isolated browser for recording silent website footage on this computer."""
import atexit
import base64
from concurrent.futures import Future
from datetime import datetime
from functools import lru_cache
from importlib import invalidate_caches
from importlib.metadata import PackageNotFoundError, version
import ipaddress
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import site
import socket
import subprocess
import sys
from threading import Event, Lock, Thread
import time
import tempfile
from urllib.parse import urlsplit
from uuid import uuid4

import broll
import clip

REGISTRY = Lock()
SESSIONS = {}
TAKES = {}
INSTALL = Lock()
WINDOW_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FPS = 24
SIZES = {"mobile": (720,1280), "desktop": (1280,720)}


def folder():
    try:
        return Path(json.loads((clip.APPDATA/"web-recorder.json").read_text(encoding="utf-8"))["folder"])
    except (OSError, ValueError, KeyError):
        return broll.FOLDER


def executable():
    for name in ("msedge", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    for root in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        for name in ("Microsoft/Edge/Application/msedge.exe","Google/Chrome/Application/chrome.exe"):
            if os.environ.get(root):
                file = Path(os.environ[root])/name
                if file.is_file():
                    return str(file)
    return None


def controller_ready():
    try:
        major,minor = version("playwright").split(".")[:2]
        return int(major) == 1 and int(minor) >= 50
    except (PackageNotFoundError, ValueError):
        return False


def setup():
    if not INSTALL.acquire(blocking=False):
        raise ValueError("Recorder setup is already running.")
    try:
        steps = []
        if not controller_ready():
            steps.append(["pip", "install", "playwright>=1.50,<2"])
        if not executable():
            steps.append(["playwright", "install", "chromium"])
        for args in steps:
            proc = subprocess.run([sys.executable,"-m",*args], capture_output=True, timeout=480, creationflags=WINDOW_FLAGS)
            if proc.returncode:
                raise ValueError("Recorder setup could not finish. "+(proc.stderr or proc.stdout).decode(errors="replace")[-350:])
        if site.ENABLE_USER_SITE and Path(site.getusersitepackages()).is_dir():
            site.addsitedir(site.getusersitepackages())
        invalidate_caches()
        if not controller_ready():
            raise ValueError("The browser controller was installed. Restart Clip Tool to load it.")
    finally:
        INSTALL.release()


@lru_cache(maxsize=512)
def public_host(host, minute):
    try:
        addresses = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(host,None)]
        return bool(addresses) and all(ip.is_global and not ip.is_multicast and not ip.is_reserved for ip in addresses)
    except (OSError, ValueError):
        return False


def permitted(value):
    try:
        url = urlsplit(value)
        return (url.scheme in ("http","https") and url.hostname and not url.username and not url.password
                and public_host(url.hostname,int(time.monotonic()//60)))
    except ValueError:
        return False


def address(value):
    value = str(value).strip()
    if "://" not in value:
        value = "https://" + value
    if not permitted(value):
        raise ValueError("Enter a public website address that this computer can reach.")
    return value


def protect(context):
    def route(r):
        if permitted(r.request.url):
            r.continue_()
        else:
            r.abort()
    context.route("**/*", route)
    def websocket(ws):
        if permitted(re.sub(r"^ws", "http", ws.url)):
            ws.connect_to_server()
        else:
            ws.close()
    context.route_web_socket("**/*", websocket)


class Capture:
    def __init__(self, session, site):
        directory = folder()
        directory.mkdir(parents=True, exist_ok=True)
        label = re.sub(r"[^a-zA-Z0-9.-]+","-",site or "website")[:70]
        self.key = uuid4().hex
        self.path = directory/(label+"-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+self.key[:6]+".mp4")
        self.temp = directory/("."+self.key+".part.mp4")
        w,h = SIZES[session.mode]
        self.proc = subprocess.Popen(["ffmpeg","-hide_banner","-loglevel","error","-nostdin","-y","-f","image2pipe",
                       "-framerate",str(FPS),"-vcodec","mjpeg","-i","pipe:0","-an","-vf",f"scale={w}:{h}:flags=bicubic,setsar=1",
                       "-c:v","libx264","-preset","veryfast","-threads","2","-pix_fmt","yuv420p",
                       "-movflags","+faststart",str(self.temp)],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,creationflags=WINDOW_FLAGS)
        self.stop = Event()
        self.started = time.monotonic()
        self.failed = None
        self.thread = Thread(target=self.write,args=(session,),daemon=True)
        self.thread.start()

    def write(self, session):
        count = 0
        try:
            while not self.stop.is_set() or count < round((self.ended-self.started)*FPS):
                self.proc.stdin.write(session.frame)
                count += 1
                delay = self.started + count/FPS-time.monotonic()
                if delay > 0:
                    self.stop.wait(delay)
        except (BrokenPipeError,OSError) as exc:
            self.failed = exc
        finally:
            try:
                self.proc.stdin.close()
            except OSError:
                pass

    def finish(self):
        self.ended = time.monotonic()
        self.stop.set()
        try:
            self.thread.join(15)
            if self.thread.is_alive():
                raise ValueError("Recording took too long to save. Check the destination drive.")
            if self.proc.wait(timeout=20) or self.failed:
                raise ValueError("FFmpeg could not save the recording. Check the recording folder and available disk space.")
            os.replace(self.temp,self.path)
            with REGISTRY:
                TAKES[self.key] = self.path
            return {"file":str(self.path),"take":self.key}
        finally:
            if self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait()
            self.temp.unlink(missing_ok=True)


def save_tab(reader, length):
    """Publish a silent, seekable MP4 from the user's browser in the recording folder."""
    if not 0 < length <= 192*1024*1024:
        raise ValueError("The recording is empty or too large. Record a shorter take.")
    directory = folder()
    directory.mkdir(parents=True, exist_ok=True)
    key = uuid4().hex
    target = directory/("Browser-tab-"+datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+key[:6]+".mp4")
    with tempfile.TemporaryDirectory(dir=directory, prefix=".tab-recording-") as work:
        source = Path(work)/"capture"
        with source.open("wb") as f:
            remaining = length
            while remaining:
                chunk = reader.read(min(1024*1024,remaining))
                if not chunk:
                    raise ValueError("Upload interrupted. Click Retry save.")
                f.write(chunk)
                remaining -= len(chunk)
        output = Path(work)/"take.mp4"
        result = subprocess.run(["ffmpeg","-hide_banner","-v","error","-nostdin","-protocol_whitelist","file",
            "-format_whitelist","matroska,webm,mov,mp4,m4a,3gp,3g2,mj2","-i",str(source),"-map","0:v:0",
            "-an","-t","300","-vf","pad=ceil(iw/2)*2:ceil(ih/2)*2,setsar=1","-c:v","libx264",
            "-threads","2","-preset","veryfast","-crf","18","-pix_fmt","yuv420p","-movflags","+faststart",
            str(output)],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=600,creationflags=WINDOW_FLAGS)
        if result.returncode or not output.is_file() or not output.stat().st_size:
            raise ValueError("FFmpeg could not convert this browser recording. Check the recording folder and disk space.")
        os.replace(output,target)
    with REGISTRY:
        TAKES[key] = target
    return {"file":str(target),"take":key}


class Session:
    def __init__(self):
        self.id = uuid4().hex
        self.jobs = Queue(maxsize=80)
        self.frame = b""
        self.revision = 0
        self.dirty = False
        self.last = time.monotonic()
        self.closing = Event()
        self.capture = None
        self.speed = 0
        self.mode = self.url = ""
        self.context = None
        self.failure = ""

    def call(self, action, data):
        self.last = time.monotonic()
        if self.failure or self.closing.is_set():
            raise ValueError(self.failure or "Reopen the recorder to start another session.")
        future = Future()
        self.jobs.put((action,data,future),timeout=2)
        return future.result(timeout=55)

    def navigate(self, url, mode):
        if mode not in SIZES:
            raise ValueError("Choose Mobile or Desktop.")
        if self.capture and mode != self.mode:
            raise ValueError("Stop the recording before switching its dimensions.")
        if self.mode != mode:
            if self.context:
                self.context.close()
            mobile = mode == "mobile"
            opts = dict(viewport={"width":360 if mobile else 1280,"height":640 if mobile else 720},
                        device_scale_factor=2 if mobile else 1,is_mobile=mobile,has_touch=mobile,
                        accept_downloads=False,service_workers="block")
            if mobile:
                opts["user_agent"] = self.pw.devices["Pixel 7"]["user_agent"]
            self.context = self.browser.new_context(**opts)
            protect(self.context)
            self.page = self.context.new_page()
            self.page.set_default_timeout(6000)
            # Keep a single visible destination for links that request another tab.
            self.context.add_init_script("""window.addEventListener('click', e => {
                const a=e.target.closest?.('a[target="_blank"]'); if(a)a.target='_self';
            }, true);""")
            self.mode = mode
            self.dev = self.context.new_cdp_session(self.page)
            dev = self.dev
            def frame(event):
                if mobile:
                    self.dirty = True
                else:
                    self.frame = base64.b64decode(event["data"])
                    self.revision += 1
                dev.send("Page.screencastFrameAck",{"sessionId":event["sessionId"]})
            self.dev.on("Page.screencastFrame", frame)
            self.dev.send("Page.startScreencast",{"format":"jpeg","quality":35 if mobile else 86,"everyNthFrame":1})
        try:
            self.page.goto(url, wait_until="commit", timeout=15000)
        except Exception as exc:
            raise ValueError("The website could not be opened. Check the address and your connection.") from exc
        self.frame = self.page.screenshot(type="jpeg",quality=86,timeout=8000,animations="allow")
        self.revision += 1
        self.url = self.page.url
        return {"url":self.url,"id":self.id}

    def handle(self, action, d):
        if action == "go":
            return self.navigate(address(d["url"]),d["mode"])
        if action == "close":
            self.closing.set()
            return {}
        if action == "frame":
            image = "" if self.revision == d.get("revision") else base64.b64encode(self.frame).decode("ascii")
            return {"image":image,"revision":self.revision,"url":self.page.url,
                    "seconds":time.monotonic()-self.capture.started if self.capture else 0}
        if action == "start":
            if not self.frame or not self.url or self.capture:
                raise ValueError("Open a website and wait for its picture before recording.")
            self.capture = Capture(self,urlsplit(self.page.url).hostname)
        elif action == "stop":
            if not self.capture:
                raise ValueError("There is no recording to save.")
            capture,self.capture = self.capture,None
            self.speed = 0
            return capture.finish()
        elif action == "auto":
            self.speed = max(-1600,min(1600,int(d.get("speed",0))))
        elif action in ("click","wheel"):
            size = self.page.viewport_size
            x,y = (max(0,min(1,float(d.get(axis,.5))))*size[dim] for axis,dim in (("x","width"),("y","height")))
            self.page.mouse.move(x,y)
            if action == "click":
                self.page.mouse.click(x,y)
            else:
                self.page.mouse.wheel(0,max(-1600,min(1600,int(d["delta"]))))
        elif action == "key":
            key = str(d["key"])
            if key in ("Enter","Backspace","Tab","ArrowLeft","ArrowRight","ArrowUp","ArrowDown","Escape","Delete","Home","End","PageDown","PageUp"):
                self.page.keyboard.press(key)
            elif len(key) == 1:
                self.page.keyboard.insert_text(key)
        elif action == "text":
            self.page.keyboard.insert_text(str(d["text"])[:2000])
        else:
            raise ValueError("Unknown recorder action.")
        return {}

    def run(self):
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                self.pw = pw
                self.browser = pw.chromium.launch(executable_path=executable(), headless=True,
                                     chromium_sandbox=(os.name=="nt"),args=["--disable-background-networking","--mute-audio"])
                try:
                    prev = time.monotonic()
                    sampled = 0
                    while not self.closing.is_set() and time.monotonic()-self.last < 90:
                        try:
                            action,data,future = self.jobs.get(timeout=.025)
                        except Empty:
                            pass
                        else:
                            try:
                                future.set_result(self.handle(action,data))
                            except Exception as exc:
                                future.set_exception(ValueError(str(exc)))
                        now = time.monotonic()
                        if self.context:
                            if self.speed and now-prev >= .04:
                                self.page.mouse.wheel(0,self.speed*min(now-prev,.15))
                                prev = now
                            elif not self.speed:
                                prev = now
                            # Chromium screencasts mobile pages at CSS resolution. Capture changed
                            # mobile frames at device resolution so small text stays legible.
                            if self.mode=="mobile" and self.dirty and now-sampled >= (1/FPS if self.capture else .12):
                                self.dirty = False
                                self.frame = self.page.screenshot(type="jpeg",quality=88,timeout=5000,scale="device")
                                self.revision += 1
                                sampled = now
                            self.page.wait_for_timeout(8)
                finally:
                    if self.capture:
                        self.capture.finish()
                    self.browser.close()
        except Exception as exc:
            self.failure = ("Could not start the recorder browser. Use Set up recorder and try again. "
                            +str(exc).splitlines()[0][:200])
        finally:
            self.closing.set()
            with REGISTRY:
                SESSIONS.pop(self.id,None)
            while not self.jobs.empty():
                _,_,future = self.jobs.get_nowait()
                future.set_exception(ValueError(self.failure or "Recorder closed."))


def request(d, picker):
    action = d["action"]
    if action == "settings":
        return {"folder":str(folder()),"installed":controller_ready()}
    if action == "setup":
        setup()
        return {"installed":True}
    if action == "folder":
        chosen = picker(start=str(folder()))["folder"]
        if chosen:
            import batch_styles
            batch_styles.write_json(clip.APPDATA/"web-recorder.json",{"folder":str(Path(chosen).resolve())})
        return {"folder":str(folder())}
    with REGISTRY:
        s = SESSIONS.get(d.get("id"))
        if not s and action=="go" and not d.get("id"):
            if not controller_ready():
                raise ValueError("Click Set up recorder once to install the browser controller.")
            if len(SESSIONS)>=2:
                raise ValueError("Close another Web Recorder session and try again.")
            s = Session()
            SESSIONS[s.id]=s
            Thread(target=s.run,daemon=True).start()
            created=True
        else:
            created=False
    if not s:
        raise ValueError("Recorder session expired. Open the website again.")
    try:
        return s.call(action,d)
    except Exception:
        if created:
            s.closing.set()
        raise


def has_work():
    with REGISTRY:
        return bool(SESSIONS) or INSTALL.locked()


def take(key):
    with REGISTRY:
        file=TAKES.get(key)
    if not file or not file.is_file():
        raise ValueError("This recorded take is unavailable.")
    return file


@atexit.register
def close_all():
    with REGISTRY:
        for session in SESSIONS.values():
            session.closing.set()
