"""Prepare source media that needs a seekable animation or a fixed replacement frame."""
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps


def run(args):
    result = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                             *map(str, args)], capture_output=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ValueError("Could not prepare footage. " + result.stderr.decode(errors="replace")[-450:])


@lru_cache(maxsize=512)
def image_info(path, revision):
    with Image.open(path) as im:
        return im.width, im.height, getattr(im, "is_animated", False)


def frame_image(im, size, mode):
    im = im.convert("RGBA")
    if im.size == size:
        return im
    if mode == "fill":
        return ImageOps.fit(im, size, method=Image.Resampling.LANCZOS)
    fitted = ImageOps.contain(im, size, method=Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", size)
    canvas.paste(fitted, ((size[0]-fitted.width)//2, (size[1]-fitted.height)//2))
    return canvas


def prepare(file, cache, slot=None, mode="fit"):
    import broll
    from footage import IMAGES, VIDEOS
    path = Path(file).resolve()
    if mode not in ("fit", "fill") or path.suffix.lower() not in IMAGES | VIDEOS or not path.is_file():
        raise ValueError("Choose available image or video footage and Fit or Fill.")
    info = path.stat()
    still = path.suffix.lower() in IMAGES
    animated = False
    if still:
        w, h, animated = image_info(str(path), info.st_mtime_ns)
        still = not animated
    else:
        w, h = broll.shape(str(path))
    length = None if still or animated else broll.seconds(str(path))
    if length is not None and (not math.isfinite(length) or length <= 0):
        raise ValueError("This video has no usable duration.")
    size = tuple(slot or (w, h))
    changed = size[0]*h != size[1]*w
    result = dict(file=str(path), originalFile=str(path), name=path.name, still=still,
                  width=w, height=h, duration=length, fitMode=mode)
    if not animated and not changed:
        return result
    if cache is None:
        import clip
        cache = clip.APPDATA / "insert-media"
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(json.dumps([str(path), info.st_mtime_ns, info.st_size, size, mode, 1]).encode()).hexdigest()
    suffix = ".png" if still else ".pt-alpha.webm"
    target = cache / (key + suffix)
    if not target.is_file():
        with TemporaryDirectory(dir=cache) as temp:
            tmp = Path(temp)
            output = tmp / ("prepared" + suffix)
            if still:
                with Image.open(path) as im:
                    frame_image(im, size, mode).save(output)
            else:
                if animated:
                    items = ["ffconcat version 1.0"]
                    with Image.open(path) as im:
                        elapsed = 0
                        for i in range(im.n_frames):
                            im.seek(i)
                            frame_image(im, size, mode).save(tmp / f"{i}.png")
                            ms = max(1, int(im.info.get("duration", 100)))
                            elapsed += ms
                            if i == im.n_frames-1 and ms > 1:
                                items += [f"file '{i}.png'", "option framerate 1000", f"duration {(ms-1)/1000:.3f}"]
                            else:
                                items += [f"file '{i}.png'", "option framerate 1000", f"duration {ms/1000:.3f}"]
                        if ms > 1:
                            items += [f"file '{i}.png'", "option framerate 1000"]
                    listing = tmp / "frames.txt"
                    listing.write_text("\n".join(items)+"\n", encoding="ascii")
                    args = ["-f", "concat", "-safe", "0", "-i", listing, "-fps_mode", "vfr"]
                else:
                    ow, oh = size
                    filt = (f"scale={ow}:{oh}:force_original_aspect_ratio=increase,crop={ow}:{oh}"
                            if mode == "fill" else f"scale={ow}:{oh}:force_original_aspect_ratio=decrease,"
                            f"format=rgba,pad={ow}:{oh}:(ow-iw)/2:(oh-ih)/2:color=black@0")
                    args = ["-i", path, "-map", "0:v:0", "-vf", filt+",setsar=1", "-fps_mode", "vfr"]
                run(["-filter_threads", "1", *args, "-an", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p",
                     "-auto-alt-ref", "0", "-crf", "18", "-b:v", "0", "-deadline", "realtime",
                     "-cpu-used", "5", "-threads", "2", output])
            os.replace(output, target)
    result.update(file=str(target), width=size[0], height=size[1])
    if animated:
        result["duration"] = broll.seconds(str(target))
        if not result["duration"]:
            raise ValueError("Could not read animated WebP timing.")
    return result
