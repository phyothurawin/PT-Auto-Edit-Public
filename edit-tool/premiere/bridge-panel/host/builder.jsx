// AutoEdit builder: turns an edit plan (see ../../PLAN_FORMAT.md) into a new Premiere sequence.
// Only adds things: a clone of the template sequence, imported media in "AutoEdit Media", and clips on it.
// Track use: V1 footage, V3 B-roll, V4 zoom adjustment layers, V7+ titles (template keeps its own look layers),
// A1 voice, A2/A3/A5 sound effects, A4 music.

AE.mediaBin = function () {
    return AE.findItem("AutoEdit Media") || app.project.rootItem.createBin("AutoEdit Media");
};

// Import a file once; returns its project item.
AE.importOnce = function (path) {
    var bin = AE.mediaBin();
    var norm = path.replace(/\//g, "\\").toLowerCase();
    for (var i = 0; i < bin.children.numItems; i++) {
        var c = bin.children[i];
        try { if (c.getMediaPath().toLowerCase() === norm) return c; } catch (e) {}
    }
    if (!app.project.importFiles([path.replace(/\//g, "\\")], true, bin, false)) throw new Error("import failed: " + path);
    for (var j = bin.children.numItems - 1; j >= 0; j--) {
        try { if (bin.children[j].getMediaPath().toLowerCase() === norm) return bin.children[j]; } catch (e) {}
    }
    throw new Error("imported item not found: " + path);
};

// Place item[in,out] on a track at time t (seconds). Returns the new track item.
AE.placeRange = function (track, item, srcIn, srcOut, t) {
    item.setInPoint(srcIn, 4);
    item.setOutPoint(srcOut, 4);
    track.overwriteClip(item, AE.time(t));
    item.clearInPoint(); item.clearOutPoint();
    return AE.clipAt(track, t);
};

AE.ensureTracks = function (seq, nVideo, nAudio) {
    app.enableQE();
    app.project.openSequence(seq.sequenceID);
    var q = qe.project.getActiveSequence();
    var addV = Math.max(0, nVideo - seq.videoTracks.numTracks);
    var addA = Math.max(0, nAudio - seq.audioTracks.numTracks);
    if (addV || addA) q.addTracks(addV, seq.videoTracks.numTracks, addA, 1, seq.audioTracks.numTracks);
};

// First audio track (from the list) that is free in [t, t+d).
AE.freeAudioTrack = function (seq, candidates, t, d) {
    for (var k = 0; k < candidates.length; k++) {
        var tr = seq.audioTracks[candidates[k]], busy = false;
        for (var i = 0; i < tr.clips.numItems; i++) {
            var c = tr.clips[i];
            if (c.start.seconds < t + d - 0.001 && c.end.seconds > t + 0.001) { busy = true; break; }
        }
        if (!busy) return tr;
    }
    return seq.audioTracks[candidates[candidates.length - 1]];
};

AE.removeAudioAt = function (seq, trackIndex, t) {
    var tr = seq.audioTracks[trackIndex];
    for (var i = tr.clips.numItems - 1; i >= 0; i--) if (Math.abs(tr.clips[i].start.seconds - t) < 0.02) tr.clips[i].remove(false, false);
};

AE.setScale = function (clip, pct) {
    var mo = AE.component(clip, "Motion");
    var u = AE.param(mo, "Uniform Scale"); if (u && !u.getValue()) u.setValue(true, true);
    AE.param(mo, "Scale").setValue(pct, true);
};

// Premiere's Volume "Level" stores a gain value; 0 dB reads as about 0.1778 (= 10^(-15/20)).
AE.setGainDb = function (clip, db) {
    var vol = AE.component(clip, "Volume");
    if (!vol) return false;
    var lv = AE.param(vol, "Level");
    if (!lv) return false;
    lv.setValue(Math.pow(10, (db - 15) / 20), true);
    return true;
};

AE.build = function (plan) {
    var p = app.project, log = [];
    if (AE.findSequence(plan.name)) throw new Error("a sequence named '" + plan.name + "' already exists");
    var tpl = AE.findSequence(plan.template);
    if (!tpl) throw new Error("template sequence not found: " + plan.template);

    // 1. clone the template
    var before = {};
    for (var i = 0; i < p.sequences.numSequences; i++) before[p.sequences[i].sequenceID] = 1;
    tpl.clone();
    var seq = null;
    for (var j = 0; j < p.sequences.numSequences; j++) if (!before[p.sequences[j].sequenceID]) seq = p.sequences[j];
    seq.name = plan.name;
    p.openSequence(seq.sequenceID);
    AE.ensureTracks(seq, 9, 5);

    // look layers (template adjustment layers) cover the whole edit
    var adjItem = null, total = 0;
    for (var s = 0; s < plan.segments.length; s++) total += plan.segments[s].out - plan.segments[s]["in"];
    for (var v = 0; v < seq.videoTracks.numTracks; v++) {
        var tr = seq.videoTracks[v];
        for (var c = 0; c < tr.clips.numItems; c++) {
            var it = tr.clips[c];
            if (it.projectItem && it.projectItem.isAdjustmentLayer()) { it.end = AE.time(total); adjItem = it.projectItem; }
        }
    }
    log.push("template cloned, look layers set to " + total.toFixed(2) + " s");

    // 2. footage segments back to back on V1/A1
    var src = AE.importOnce(plan.source);
    var fill = plan.source_size ? Math.max(seq.frameSizeHorizontal / plan.source_size[0], seq.frameSizeVertical / plan.source_size[1]) * 100 : 100;
    if (plan.footage_scale) fill = Math.max(fill, plan.footage_scale);   // he keeps the talking head at about 104 %
    var t = 0;
    for (var k = 0; k < plan.segments.length; k++) {
        var sg = plan.segments[k];
        var clip = AE.placeRange(seq.videoTracks[0], src, sg["in"], sg.out, t);
        if (clip && Math.abs(fill - 100) > 0.01) AE.setScale(clip, fill);
        if (plan.voice_db) { var vc = AE.clipAt(seq.audioTracks[0], t); if (vc) AE.setGainDb(vc, plan.voice_db); }
        t += sg.out - sg["in"];
    }
    log.push(plan.segments.length + " footage segments, scale " + fill.toFixed(2) + "%");

    // 3. B-roll on V3 (its audio removed)
    var nb = 0;
    for (var b = 0; b < (plan.broll || []).length; b++) {
        var br = plan.broll[b];
        var bi = AE.importOnce(br.path);
        var bc = AE.placeRange(seq.videoTracks[2], bi, br["in"] || 0, (br["in"] || 0) + br.dur, br.at);
        AE.removeAudioAt(seq, 2, br.at);
        if (bc && br.size) AE.setScale(bc, Math.max(seq.frameSizeHorizontal / br.size[0], seq.frameSizeVertical / br.size[1]) * 100);
        nb++;
    }
    log.push(nb + " B-roll clips");

    // 4. zooms: adjustment layer on V4 with Transform and a baked ease curve
    var fps = 1 / seq.getSettings().videoFrameRate.seconds, nz = 0;
    for (var z = 0; z < (plan.zooms || []).length; z++) {
        var zm = plan.zooms[z];
        if (!adjItem) { log.push("no adjustment layer in template: zooms skipped"); break; }
        seq.videoTracks[3].overwriteClip(adjItem, AE.time(zm.at));
        var a = AE.clipAt(seq.videoTracks[3], zm.at);
        a.end = AE.time(Math.max(zm.at + zm.dur, zm.until || 0) + 1 / fps);
        if (plan.adj_stretch) {
            var mo = AE.component(a, "Motion");
            AE.param(mo, "Uniform Scale").setValue(false, true);
            AE.param(mo, "Scale").setValue(plan.adj_stretch[1], true);
            AE.param(mo, "Scale Width").setValue(plan.adj_stretch[0], true);
        }
        var r = AE.addVideoEffect(seq, 3, zm.at, "Transform");
        var tf = r.comp;
        var sh = AE.param(tf, "Use Compositions Shutter Angle"); if (sh) sh.setValue(false, true);
        var sa = AE.param(tf, "Shutter Angle"); if (sa) sa.setValue(180, true);
        AE.bake(r.clip, AE.param(tf, "Scale Height"), 0, zm.dur, zm.from, zm.to, zm.out, zm["in"], fps);
        nz++;
    }
    log.push(nz + " zooms");

    // 5. titles (MOGRT) on V7 and up
    var nt = 0;
    for (var m = 0; m < (plan.titles || []).length; m++) {
        var ti = plan.titles[m];
        var trk = 6 + (ti.track || 0);
        var g = seq.importMGT(ti.mogrt, AE.ticks(ti.at), trk, 4);
        if (!g) { log.push("title failed: " + ti.mogrt); continue; }
        g.end = AE.time(ti.at + ti.dur);
        var comp = g.getMGTComponent();
        for (var key in ti.texts) {
            // a template can have a group heading and a text field with the same name: use the one holding text
            var done = false;
            for (var pi = 0; comp && pi < comp.properties.numItems && !done; pi++) {
                var prm = comp.properties[pi];
                if (prm.displayName !== key) continue;
                var o = null;
                try { o = JSON.parse(prm.getValue()); } catch (e) {}
                if (o && o.textEditValue !== undefined) {
                    o.textEditValue = ti.texts[key];
                    prm.setValue(JSON.stringify(o), true);
                    done = true;
                }
            }
            if (!done) log.push("no text field '" + key + "' in " + g.name);
        }
        nt++;
    }
    log.push(nt + " titles");

    // 6. sound effects on A2/A3/A5, music on A4
    var ns = 0;
    for (var f = 0; f < (plan.sfx || []).length; f++) {
        var fx = plan.sfx[f];
        var fi = AE.importOnce(fx.path);
        var at = AE.freeAudioTrack(seq, [1, 2, 4], fx.at, fx.dur);
        var fc = AE.placeRange(at, fi, fx["in"] || 0, (fx["in"] || 0) + fx.dur, fx.at);
        if (fc && fx.db) AE.setGainDb(fc, fx.db);
        ns++;
    }
    if (plan.music) {
        var mi = AE.importOnce(plan.music.path);
        var mc = AE.placeRange(seq.audioTracks[3], mi, plan.music["in"] || 0, (plan.music["in"] || 0) + total, 0);
        if (mc) AE.setGainDb(mc, plan.music.db || -18);
        log.push("music bed placed");
    }
    log.push(ns + " sound effects");

    // 7. captions from an SRT file
    if (plan.captions_srt) {
        try {
            var cap = AE.importOnce(plan.captions_srt);
            seq.createCaptionTrack(cap, 0, Sequence.CAPTION_FORMAT_SUBTITLE);
            log.push("caption track added");
        } catch (e) { log.push("captions failed: " + e); }
    }
    return { sequence: seq.name, length: total, log: log };
};
