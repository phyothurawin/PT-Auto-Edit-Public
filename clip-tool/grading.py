"""One RGB lookup table for live preview and FFmpeg, plus spatial detail filters."""
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
import hashlib
import json
import math
import os

FIELDS = ("temperature", "tint", "exposure", "contrast", "blacks", "whites", "saturation", "vibrance", "sharpen", "detail", "vignette")
SIZE = 33
# Edit Tool's native controls, expressed as offsets from neutral.
EDITOR_LIMITS = {"ed_bright": (-.3,.3), "ed_contrast": (-.5,.8), "ed_sat": (-1,1), "ed_warm": (-1,1)}


def clean(raw):
    result = {}
    for key in FIELDS:
        value = float(raw.get(key, 0))
        if not math.isfinite(value) or not (0 if key in ("sharpen","vignette") else -100) <= value <= 100:
            raise ValueError(f"Invalid {key} adjustment.")
        if value:
            result[key] = round(value, 2)
    for key,(lo,hi) in EDITOR_LIMITS.items():
        value = round(float(raw.get(key,0)),6)
        if not lo <= value <= hi:raise ValueError("Invalid Edit Tool color adjustment.")
        if value:result[key] = value
    if raw.get("file"):
        path = Path(raw["file"])
        if not path.is_file() or path.suffix.lower() != ".cube":
            raise ValueError("The selected LUT is unavailable.")
        mix = float(raw.get("mix", 1))
        if not 0 <= mix <= 1:
            raise ValueError("Invalid LUT strength.")
        result.update(file=str(path), mix=mix)
    return result


def signature(recipe):
    path = recipe.get("file")
    return (json.dumps(recipe, sort_keys=True), Path(path).stat().st_mtime_ns if path and Path(path).is_file() else 0)


@lru_cache(maxsize=3)
def read_cube(path, stamp):
    import numpy as np
    n = 0
    low, high = np.zeros(3), np.ones(3)
    rows = []
    for line in Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines():
        fields = line.partition("#")[0].split()
        if not fields: continue
        token = fields[0]
        if token == "LUT_3D_SIZE": n = int(fields[1])
        elif token == "DOMAIN_MIN": low = np.array(fields[1:], float)
        elif token == "DOMAIN_MAX": high = np.array(fields[1:], float)
        elif token == "TITLE": continue
        else: rows.append([float(x) for x in fields])
    if (not 2 <= n <= 256 or len(rows) != n**3 or low.shape!=(3,) or high.shape!=(3,)
            or not np.isfinite([low,high]).all() or np.any(high <= low)):
        raise ValueError("Select a valid 3D .cube LUT.")
    cube = np.array(rows, dtype=float).reshape(n,n,n,3)
    if not np.isfinite(cube).all(): raise ValueError("Invalid LUT values.")
    return cube, low, high


def sample_cube(path, rgb):
    import numpy as np
    cube, low, high = read_cube(path, Path(path).stat().st_mtime_ns)
    n = len(cube)
    xyz = np.clip((rgb-low)/(high-low), 0, 1)*(n-1)
    base = np.minimum(xyz.astype(int), n-2)
    frac = xyz-base
    result = np.zeros_like(rgb)
    for r in (0,1):
        for g in (0,1):
            for b in (0,1):
                weight = np.prod(np.where([r,g,b], frac, 1-frac), axis=-1)
                result += weight[...,None]*cube[base[...,2]+b,base[...,1]+g,base[...,0]+r]
    return result


@lru_cache(maxsize=24)
def table(key, stamp):
    import numpy as np
    cfg = json.loads(key)
    b,g,r = np.mgrid[0:SIZE,0:SIZE,0:SIZE]
    rgb = np.stack((r,g,b),axis=-1)/(SIZE-1)
    val = lambda name: cfg.get(name,0)/100
    if any(key in cfg for key in EDITOR_LIMITS):
        gray = (rgb @ [.2126,.7152,.0722])[...,None]
        rgb = gray + (rgb-gray)*(1+cfg.get("ed_sat",0))
        warmth = cfg.get("ed_warm",0)*.1
        factors = (1+cfg.get("ed_contrast",0))*np.array([1+warmth,1,1-warmth])
        rgb = (rgb-.5)*factors + .5 + cfg.get("ed_bright",0)
    rgb *= np.exp2(2*val("exposure"))
    rgb *= np.exp2([.45*val("temperature")+.15*val("tint"), -.3*val("tint"), -.45*val("temperature")+.15*val("tint")])
    rgb = (rgb-.5)*np.exp2(val("contrast"))+.5
    light = np.clip(rgb,0,1)
    rgb += .32*(val("blacks")*(1-light)**2 + val("whites")*light**2)
    luma = rgb @ [.2126,.7152,.0722]
    sat = np.clip(np.ptp(rgb,axis=-1),0,1)
    rgb = luma[...,None]+(rgb-luma[...,None])*((1+val("saturation"))*(1+val("vibrance")*(1-sat)))[...,None]
    rgb = np.clip(rgb,0,1)
    if cfg.get("file") and cfg["mix"]:
        rgb += cfg["mix"]*(sample_cube(cfg["file"],rgb)-rgb)
    return np.uint8(np.rint(np.clip(rgb,0,1)*255))


def chain(raw, directory, *, during=""):
    cfg = clean(raw)
    if not any(k in cfg for k in (*FIELDS,*EDITOR_LIMITS)) and not cfg.get("mix"): return ""
    vignette = cfg.pop("vignette", 0)
    shade = f"vignette=angle={vignette * .009:.5f}:dither=0" if vignette else ""
    gate = f":enable='{during}'" if during else ""
    if not cfg: return shade + gate if shade else ""
    key = signature(cfg)
    name = hashlib.sha256(repr(key).encode()).hexdigest()
    directory.mkdir(parents=True,exist_ok=True)
    path = directory/(name+".cube")
    if not path.exists():
        import numpy as np
        rgb = table(*key)
        with NamedTemporaryFile("w", dir=directory,delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(f"LUT_3D_SIZE {SIZE}\n")
                np.savetxt(f,rgb.reshape(-1,3)/255,fmt="%.7f")
            except BaseException:
                f.close(); tmp.unlink(missing_ok=True); raise
        try: os.replace(tmp,path)
        finally: tmp.unlink(missing_ok=True)
    escaped = path.resolve().as_posix().replace(":","\\:").replace("'","'\\''")
    filters = [f"lut3d=file='{escaped}':interp=trilinear"]
    for field, size in (("sharpen",3),("detail",7)):
        if cfg.get(field): filters.append(f"unsharp={size}:{size}:{cfg[field]/100:.4f}")
    if shade: filters.append(shade)
    return ",".join(effect + gate for effect in filters)


def transparent_layer(graph, source, filters, label):
    """Color and spatial filters may discard alpha. Reattach the original coverage."""
    if not filters:
        return graph, source
    graph += (f";[{source}]format=rgba,split[{label}_picture][{label}_alpha]"
              f";[{label}_alpha]alphaextract[{label}_coverage]"
              f";[{label}_picture]{filters},format=rgb24[{label}_rgb]"
              f";[{label}_rgb][{label}_coverage]alphamerge[{label}]")
    return graph, label

def import_lut(source, directory):
    """Keep a validated local LUT available for other projects and saved presets."""
    source = Path(source).resolve()
    clean({"file":str(source)})
    directory.mkdir(parents=True,exist_ok=True)
    if source.parent == directory.resolve():
        read_cube(str(source),source.stat().st_mtime_ns)
        return source
    data=source.read_bytes()
    target=directory/(source.stem+"-"+hashlib.sha256(data).hexdigest()[:10]+".cube")
    if not target.exists():
        with NamedTemporaryFile(dir=directory,delete=False,suffix=".cube") as f:
            scratch=Path(f.name)
        try:
            scratch.write_bytes(data)
            read_cube(str(scratch),scratch.stat().st_mtime_ns)
            os.replace(scratch,target)
        finally:
            scratch.unlink(missing_ok=True)
    return target
