"""Facts from Premiere FCP-XML exports: audio gain per file, text layers (font, text), transitions, footage scale.
Read-only.   python xmlfacts.py file.xml [file2.xml ...]
"""
import base64, re, statistics as st, sys, urllib.parse
import xml.etree.ElementTree as ET
from collections import defaultdict


def strings(b64):
    try:
        raw = base64.b64decode(b64)
    except Exception:
        return []
    return [s.decode("utf-8", "ignore") for s in re.findall(rb"[\x20-\x7e]{3,}", raw)]


def walk_sequence(seq, offset, rate, out, depth=0):
    tb = int(seq.findtext("rate/timebase") or rate)
    for kind in ("video", "audio"):
        for ti, tr in enumerate(seq.findall(f"media/{kind}/track")):
            for it in list(tr):
                if it.tag not in ("clipitem", "generatoritem", "transitionitem"):
                    continue
                st_, en = int(it.findtext("start") or -1), int(it.findtext("end") or -1)
                t0, t1 = offset + st_ / tb, offset + en / tb
                name = it.findtext("name") or ""
                if it.tag == "transitionitem":
                    out["transitions"].append((round(offset + st_ / tb, 2), kind, ti + 1, it.findtext("effect/name"), depth))
                    continue
                f = it.find("file")
                path = urllib.parse.unquote(f.findtext("pathurl") or "").replace("file://localhost/", "") if f is not None else ""
                nested = it.find("sequence")
                if nested is not None and nested.find("media") is not None:
                    walk_sequence(nested, t0 - int(it.findtext("in") or 0) / tb, tb, out, depth + 1)
                for flt in it.findall("filter"):
                    eff = flt.find("effect")
                    if eff is None:
                        continue
                    en_ = eff.findtext("name") or ""
                    if en_ == "Gain" and kind == "audio":
                        out["gain"][name or path].append((round(t0, 2), float(eff.findtext("parameter/value")), round(t1 - t0, 2), path))
                    elif eff.findtext("effectid") == "GraphicAndType":
                        for p in eff.findall("parameter"):
                            if p.findtext("name") == "Source Text":
                                ss = strings(p.findtext("value") or "")
                                out["text"].append((round(t0, 2), round(t1 - t0, 2), ti + 1, depth, ss))
                    elif en_ == "Basic Motion" and kind == "video" and depth == 0 and ti == 0:
                        for p in eff.findall("parameter"):
                            if p.findtext("parameterid") == "scale":
                                out["footage_scale"].append(float(p.findtext("value")))


def main():
    for f in sys.argv[1:]:
        root = ET.parse(f).getroot()
        seq = root.find("sequence")
        out = {"gain": defaultdict(list), "text": [], "transitions": [], "footage_scale": []}
        walk_sequence(seq, 0.0, 30, out)
        print(f"\n######## {seq.findtext('name')}")
        print("V1 footage scale:", sorted(set(out["footage_scale"])))
        print("-- audio gain (dB) per file: uses, median dB, range")
        for k, v in sorted(out["gain"].items(), key=lambda kv: -len(kv[1])):
            dbs = [x[1] for x in v]
            print(f"  {len(v):3}  {st.median(dbs):+6.1f}  [{min(dbs):+.1f}..{max(dbs):+.1f}]  len~{st.median([x[2] for x in v]):.2f}s  {k[:70]}")
        print("-- text layers (start, dur, track, nest depth, font + text)")
        for t in out["text"]:
            fonts = [s for s in t[4] if re.search(r"(Regular|Bold|Black|Medium|Light|Italic|Semi)", s) and " " not in s]
            words = [s for s in t[4] if s not in fonts and not re.match(r"^[A-Z][a-z]?\W*$", s) and len(s) > 1][:3]
            print(f"  {t[0]:6.2f} {t[1]:5.2f}s V{t[2]} d{t[3]} {fonts[:2]} {words}")
        print("-- transitions:", [(t[0], t[3]) for t in out["transitions"]])


if __name__ == "__main__":
    main()
