"""Provider credentials for the local editor. Only configuration status goes to the UI."""
import os
import credential_env as env
import threading
from pathlib import Path

PROVIDERS = env.VARIABLES
WINDOWS = os.name == "nt"
LOCK = threading.RLock()


def _path(name):
    return Path(os.environ["LOCALAPPDATA"]) / "PT-Auto-Edit" / "credentials" / (name + ".bin")


def _dpapi(data, encrypt):
    # Import Win32 bindings only when a saved key is actually needed.
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("data", ctypes.c_void_p)]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.c_void_p))
    result = Blob()
    crypto = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = crypto.CryptProtectData if encrypt else crypto.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob),
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ValueError("Windows could not access this key. Open API settings and save it again.")
    try:
        return ctypes.string_at(result.data, result.length)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(result.data)


def saved(name, entries=None):
    with LOCK:
        entries=env.values() if entries is None else entries
        record=env.read_record(name,entries)
        if record:return record
        if WINDOWS and _path(name).is_file():
            old=_path(name)
            try:data=old.read_bytes()
            except FileNotFoundError:return env.read_record(name,env.values())
            record=_dpapi(data,False).decode()
            env.write(name,record,only_missing=True)
            stored=env.read_record(name,env.values())
            if stored:
                old.unlink(missing_ok=True)
                return stored
        return None


def status():
    entries=env.values()
    with LOCK:
        sources={name:("Saved on this PC" if saved(name,entries) else
                       "Set in environment" if os.environ.get(var) else "No key configured")
                 for name,var in PROVIDERS.items()}
    return {"sources":sources,"persistent":True,"keyFile":str(env.location())}


def configure(name,value=None,*,remove=False):
    if name not in PROVIDERS:raise ValueError("Choose a supported provider.")
    if not remove and (not isinstance(value,str) or not value.strip() or len(value)>4096 or not value.strip().isprintable()):
        raise ValueError("Enter an API key on one line.")
    with LOCK:
        env.write(name,None if remove else value.strip())
        if WINDOWS:_path(name).unlink(missing_ok=True)
        return status()


def resolve(name):
    return saved(name) or os.environ.get(PROVIDERS[name])
