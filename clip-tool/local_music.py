"""Offline, seeded instrumental loops and clip-length auditions. Versioned IDs can rebuild the audio."""
import math
import os
from pathlib import Path
import random
import re
import secrets
import subprocess
from tempfile import NamedTemporaryFile
import threading
import wave

SAMPLE_RATE = 24000
STYLES = {"focus": (78, 88), "pulse": (100, 114), "ambient": (65, 74)}
LOCKS = [threading.Lock() for _ in range(8)]


def new_track(style):
    if style not in STYLES:
        raise ValueError("Choose an available music style.")
    return f"v1-{style}-{secrets.token_hex(6)}"


def parts(track):
    match = re.fullmatch(r"v1-(focus|pulse|ambient)-([0-9a-f]{12})", str(track))
    if not match:
        raise ValueError("Choose a generated instrumental.")
    return match[1], int(match[2], 16)


def source(folder, track):
    parts(track)
    return folder / ".cache" / "local-music" / (track + ".wav")


def frame_count(seconds):
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("This clip has no kept audio to score.")
    return max(1, round(seconds * SAMPLE_RATE))


def audition_path(folder, track, frames):
    if not isinstance(frames, int) or frames < 1:
        raise ValueError("Choose a valid clip duration.")
    return source(folder, track).with_name(f"{track}-{frames}.m4a")


def compose(path, track):
    import numpy as np

    style, seed = parts(track)
    rng = random.Random(seed)
    noise = np.random.default_rng(seed)
    beat = 60 / rng.randint(*STYLES[style])
    root = rng.choice([48, 50, 52, 53, 55])
    # Relative to the tonic, each chord carries a bass root and an upper seventh voicing.
    chords = [(0, (4, 7, 11, 14)), (9, (0, 4, 7, 11)),
              (5, (0, 4, 9, 12)), (7, (2, 5, 9, 14))]
    progression = rng.choice([(0, 1, 2, 3), (2, 0, 1, 3), (1, 2, 0, 3)])
    motif = rng.sample(range(4), 3)
    bars = 16
    total = frame_count(bars * 4 * beat)
    mix = np.zeros((total, 2), dtype=np.float32)

    def place(start, signal, pan=0):
        offset = round(start * SAMPLE_RATE) % total
        stereo = signal[:, None] * np.array([math.sqrt((1-pan)/2), math.sqrt((1+pan)/2)])
        count = min(len(signal), total-offset)
        mix[offset:offset+count] += stereo[:count]
        if count < len(signal):
            mix[:len(signal)-count] += stereo[count:]

    def note(start, midi, length, voice, gain, pan=0):
        t = np.arange(frame_count(length)) / SAMPLE_RATE
        phase = 2 * np.pi * 440 * 2**((midi-69)/12) * t
        if voice == "pad":
            tone = .50*np.sin(phase) + .33*np.sin(phase*1.0025) + .17*np.sin(2*phase)
            envelope = np.minimum(1, t/.16) * np.minimum(1, (length-t)/.24)
        else:
            tone = np.sin(phase) + .23*np.sin(2*phase) + .10*np.sin(3*phase)
            decay = 2.1 if voice == "bass" else 4.4
            envelope = np.minimum(1, t/.009) * np.exp(-decay*t/length) * np.minimum(1, (length-t)/.04)
        place(start, gain*tone*envelope, pan)

    def drum(start, kind, gain, pan=0):
        length = {"kick": .25, "rim": .11, "hat": .09}[kind]
        t = np.arange(frame_count(length)) / SAMPLE_RATE
        if kind == "kick":
            phase = 2*np.pi*(48*t + 53*.028*(1-np.exp(-t/.028)))
            tone = np.sin(phase)*np.exp(-t/.060)
        else:
            white = noise.standard_normal(len(t))
            tone = .35*np.diff(white, prepend=white[0])*np.exp(-t/.014)
            if kind == "rim":
                tone += .55*np.sin(2*np.pi*345*t)*np.exp(-t/.024)
        place(start, gain*tone*np.minimum(1,t/.002)*np.minimum(1,(length-t)/.01), pan)

    for bar in range(bars):
        start = bar * 4 * beat
        bass, voicing = chords[progression[bar % 4]]
        for i, pitch in enumerate(voicing):
            note(start + .012*i, root+pitch, 4*beat+.12, "pad",
                 .092 if style == "ambient" else .054, (-.56, .30, -.23, .56)[i])
        note(start, root+bass-12, 2.65*beat, "bass", .19)
        if style != "ambient":
            note(start+3*beat, root+bass-12, .68*beat, "bass", .13)
            for tick in ([0,2,3.5] if style == "pulse" else [0,2.5]):
                drum(start+tick*beat, "kick", .28 if tick == 0 else .19)
            for tick in (1,3):
                drum(start+tick*beat+.014, "rim", .09, -.19)
            for tick in range(8):
                if style == "pulse" or tick%2:
                    drum(start+tick*.5*beat+rng.uniform(.002,.014), "hat", rng.uniform(.027,.060), .32)
        hits = {"ambient": (.75,), "focus": (.5, 2.25), "pulse": (.5, 1.75, 2.5)}[style]
        for i, tick in enumerate(hits):
            degree = motif[(i + bar//4) % len(motif)]
            pitch = root+12+voicing[degree]
            note(start+tick*beat, pitch, 1.25*beat, "keys", .093, -.28)
            note(start+(tick+.75)*beat, pitch, .8*beat, "keys", .024, .51)
    # Normalize a whole musical phrase, so quieter notes keep their dynamics.
    mix *= .78 / max(.01, float(np.abs(mix).max()))
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 2, SAMPLE_RATE, 0, "NONE", ""))
        out.writeframes((mix * 32767).astype("<i2").tobytes())


def ensure_source(folder, track):
    target = source(folder, track)
    if target.is_file():
        return target
    with LOCKS[parts(track)[1] % len(LOCKS)]:
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=target.parent, suffix=".wav", delete=False) as f:
                temp = Path(f.name)
            try:
                compose(temp, track)
                os.replace(temp, target)
            finally:
                temp.unlink(missing_ok=True)
    return target


def audition(folder, track, frames):
    target = audition_path(folder, track, frames)
    if target.is_file():
        return target
    loop = ensure_source(folder, track)
    # Browser tabs can request the same clip-length audition concurrently.
    with LOCKS[parts(track)[1] % len(LOCKS)]:
        if not target.is_file():
            render_audition(loop, target, frames)
    return target


def render_audition(loop, target, frames):
    duration = frames / SAMPLE_RATE
    fade = min(.32, duration/2)
    filters = f"atrim=end_sample={frames},afade=t=in:d={min(.08,fade)},afade=t=out:st={duration-fade}:d={fade}"
    with NamedTemporaryFile(dir=target.parent, suffix=".m4a", delete=False) as f:
        temp = Path(f.name)
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-stream_loop", "-1", "-i", str(loop),
                        "-af", filters, "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(temp)],
                       check=True)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
