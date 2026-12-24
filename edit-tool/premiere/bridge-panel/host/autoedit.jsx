// AutoEdit helpers loaded into Premiere's ExtendScript engine by the bridge panel.
var AE = AE || {};

// Small JSON writer (the ExtendScript engine may not have JSON).
AE.json = function (v) {
    var t = typeof v;
    if (v === null || v === undefined) return "null";
    if (t === "number") return isFinite(v) ? String(v) : "null";
    if (t === "boolean") return v ? "true" : "false";
    if (t === "string") {
        return '"' + v.replace(/[\\"\u0000-\u001f]/g, function (c) {
            var m = { '"': '\\"', "\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t" };
            return m[c] || "\\u" + ("0000" + c.charCodeAt(0).toString(16)).slice(-4);
        }) + '"';
    }
    if (v instanceof Array) {
        var a = [];
        for (var i = 0; i < v.length; i++) a.push(AE.json(v[i]));
        return "[" + a.join(",") + "]";
    }
    var parts = [];
    for (var k in v) if (v.hasOwnProperty(k) && typeof v[k] !== "function") parts.push(AE.json(k) + ":" + AE.json(v[k]));
    return "{" + parts.join(",") + "}";
};

AE.TPS = 254016000000;
AE.ticks = function (seconds) { return String(Math.round(seconds * AE.TPS)); };
AE.time = function (seconds) { var t = new Time(); t.seconds = seconds; return t; };

// Find a project item by name (depth-first). kind: optional ProjectItemType filter.
AE.findItem = function (name, bin) {
    bin = bin || app.project.rootItem;
    for (var i = 0; i < bin.children.numItems; i++) {
        var c = bin.children[i];
        if (c.name === name) return c;
        if (c.type === ProjectItemType.BIN) {
            var f = AE.findItem(name, c);
            if (f) return f;
        }
    }
    return null;
};

// Premiere/AE-style temporal ease between two keys: speed 0 at both ends,
// outInf = influence leaving the first key, inInf = influence arriving at the second (0..1).
// Returns progress 0..1 for normalized time x.
AE.ease = function (x, outInf, inInf) {
    var x1 = outInf, x2 = 1 - inInf;
    function bx(t) { var u = 1 - t; return 3 * u * u * t * x1 + 3 * u * t * t * x2 + t * t * t; }
    function by(t) { var u = 1 - t; return 3 * u * t * t + t * t * t; } // y control points 0,0,1,1
    var lo = 0, hi = 1, t = x;
    for (var i = 0; i < 40; i++) { t = (lo + hi) / 2; if (bx(t) < x) lo = t; else hi = t; }
    return by(t);
};

// QE track item that matches an ExtendScript track item (same start).
AE.qeItem = function (kind, trackIndex, start) {
    app.enableQE();
    var qs = qe.project.getActiveSequence();
    var tr = kind === "audio" ? qs.getAudioTrackAt(trackIndex) : qs.getVideoTrackAt(trackIndex);
    for (var i = 0; i < tr.numItems; i++) {
        var it = tr.getItemAt(i);
        if (it.type === "Empty") continue;
        var s = it.start.secs !== undefined ? it.start.secs : parseFloat(it.start.seconds);
        if (Math.abs(s - start) < 0.02) return it;
    }
    return null;
};

AE.component = function (clip, displayName) {
    for (var i = clip.components.numItems - 1; i >= 0; i--) {
        if (clip.components[i].displayName === displayName) return clip.components[i];
    }
    return null;
};

// Add a video effect by its Premiere display name to the clip at seq.videoTracks[trackIndex] starting at `start`.
// Returns {clip, comp}: the clip object is fetched again because the old one does not see the new effect.
AE.addVideoEffect = function (seq, trackIndex, start, effectName) {
    var q = AE.qeItem("video", trackIndex, start);
    if (!q) throw new Error("QE item not found at " + start);
    var fx = qe.project.getVideoEffectByName(effectName);
    if (!fx) throw new Error("effect not found: " + effectName);
    q.addVideoEffect(fx);
    var clip = AE.clipAt(seq.videoTracks[trackIndex], start);
    return { clip: clip, comp: AE.component(clip, effectName) };
};

AE.clipAt = function (track, start) {
    for (var i = 0; i < track.clips.numItems; i++) if (Math.abs(track.clips[i].start.seconds - start) < 0.02) return track.clips[i];
    return null;
};

// Parameter by display name; also matches ignoring punctuation (Premiere uses a curly apostrophe in some names).
AE.param = function (comp, name) {
    var norm = function (s) { return String(s).toLowerCase().replace(/[^a-z0-9]/g, ""); };
    for (var i = 0; i < comp.properties.numItems; i++) {
        var d = comp.properties[i].displayName;
        if (d === name || norm(d) === norm(name)) return comp.properties[i];
    }
    return null;
};

// Bake an eased move into per-frame linear keys (exact curve, like his own baked keyframes).
// t0/t1 in seconds from the clip start; v0/v1 numbers; fps of the sequence.
AE.bake = function (clip, prop, t0, t1, v0, v1, outInf, inInf, fps) {
    var base = clip.inPoint.seconds;
    if (!prop.isTimeVarying()) prop.setTimeVarying(true);
    var n = Math.max(2, Math.round((t1 - t0) * fps));
    for (var i = 0; i <= n; i++) {
        var x = i / n;
        var v = v0 + (v1 - v0) * AE.ease(x, outInf, inInf);
        var t = AE.time(base + t0 + (t1 - t0) * x);
        prop.addKey(t);
        prop.setValueAtKey(t, v, i === n);
    }
    return n + 1;
};

// Export PNG stills of the active sequence (dir may use forward slashes). Returns the file paths (".png" added by Premiere).
AE.exportFrames = function (seq, times, dir, prefix) {
    app.enableQE();
    app.project.openSequence(seq.sequenceID);
    var qs = qe.project.getActiveSequence();
    var winDir = dir.replace(/\//g, "\\");
    if (winDir.charAt(winDir.length - 1) !== "\\") winDir += "\\";
    new Folder(winDir).create();
    var st = seq.getSettings(), out = [];
    for (var k = 0; k < times.length; k++) {
        var f = winDir + prefix + k;
        qs.exportFramePNG(AE.time(times[k]).getFormatted(st.videoFrameRate, st.videoDisplayFormat), f);
        out.push(f + ".png");
    }
    return out;
};

AE.findSequence = function (name) {
    for (var i = 0; i < app.project.sequences.numSequences; i++) {
        if (app.project.sequences[i].name === name) return app.project.sequences[i];
    }
    return null;
};

// Export sequences straight to one H.264 mp4 each, without Adobe Media Encoder.
// names: sequence names to export, or null for every sequence. Output: <project folder>\Export\<name>.mp4.
// Blocks until every render is done. Returns [{name, file, status}].
AE.exportMp4 = function (names) {
    var preset = new File(app.path + "/MediaIO/systempresets/3F3F3F3F_4D6F6F56/H264 Match Source - High bitrate.epr");
    if (!preset.exists) throw new Error("preset not found: " + preset.fsName);
    var outDir = new Folder(new File(app.project.path).parent.fsName + "\Export");
    outDir.create();
    var out = [];
    for (var i = 0; i < app.project.sequences.numSequences; i++) {
        var seq = app.project.sequences[i];
        if (names) {
            var hit = false;
            for (var k = 0; k < names.length; k++) if (names[k] === seq.name) hit = true;
            if (!hit) continue;
        }
        var file = outDir.fsName + "\\" + seq.name.replace(/[\\/:*?"<>|]/g, "_") + ".mp4";
        var status = seq.exportAsMediaDirect(file, preset.fsName, 0); // 0 = ENCODE_ENTIRE
        out.push({ name: seq.name, file: file, status: String(status) });
    }
    return out;
};

// Names of the sequences selected in the Project panel.
AE.selectedSequenceNames = function () {
    var sel = app.getCurrentProjectViewSelection(), names = [];
    for (var i = 0; sel && i < sel.length; i++) {
        if (sel[i].isSequence()) names.push(sel[i].name);
    }
    if (!names.length) throw new Error("select one or more sequences in the Project panel first");
    return names;
};
