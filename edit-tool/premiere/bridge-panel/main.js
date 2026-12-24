/* AutoEdit Bridge: runs ExtendScript jobs that local tools drop into a folder.
 * Local only: no network. Jobs are JSON files in %APPDATA%\AutoEditBridge\inbox:
 *   {"id": "...", "script": "<ExtendScript>"}
 * The result goes to %APPDATA%\AutoEditBridge\outbox\<id>.json as {"id","ok","result"}.
 * Anything that can write to that folder can drive Premiere, which is the same trust as the user account.
 */
(function () {
    var stateEl = document.getElementById("state");
    var logEl = document.getElementById("log");
    window.onerror = function (msg, src, line) {
        stateEl.textContent = "error: " + msg + " (line " + line + ")";
        stateEl.className = "err";
    };
    if (typeof require !== "function") {
        stateEl.textContent = "error: Node.js is not enabled for this panel";
        stateEl.className = "err";
        return;
    }
    var fs = require("fs");
    var path = require("path");
    var root = path.join(process.env.APPDATA, "AutoEditBridge");
    var inbox = path.join(root, "inbox");
    var outbox = path.join(root, "outbox");
    // Extension folder as reported by CEP (a file: URL); __dirname is not reliable in CEP.
    var extDir = decodeURIComponent(String(window.__adobe_cep__.getSystemPath("extension")).replace(/^file:\/{2,3}/, ""));
    var libPath = (extDir + "/host/autoedit.jsx").replace(/\\/g, "/");
    [root, inbox, outbox].forEach(function (d) { if (!fs.existsSync(d)) fs.mkdirSync(d, { recursive: true }); });
    var busy = false;

    function state(text, cls) { stateEl.textContent = text; stateEl.className = cls || ""; }
    function log(text) {
        var line = new Date().toLocaleTimeString() + "  " + text;
        logEl.textContent = (line + "\n" + logEl.textContent).slice(0, 3000);
    }
    function evalScript(script, done) {
        window.__adobe_cep__.evalScript(script, done);
    }

    // Load the helper library once into the ExtendScript engine.
    evalScript('$.evalFile("' + libPath + '"); "loaded"', function (r) {
        log("helpers: " + r);
    });

    function heartbeat() {
        try {
            fs.writeFileSync(path.join(root, "heartbeat.json"), JSON.stringify({ at: Date.now(), busy: busy, pid: process.pid }));
        } catch (e) {}
    }

    function runNext() {
        if (busy) return;
        var files;
        try { files = fs.readdirSync(inbox).filter(function (f) { return /\.json$/.test(f); }).sort(); } catch (e) { return; }
        if (!files.length) return;
        var file = path.join(inbox, files[0]);
        var job;
        try { job = JSON.parse(fs.readFileSync(file, "utf8")); } catch (e) { return; } // still being written
        try { fs.unlinkSync(file); } catch (e) {}
        if (!job || !job.id || typeof job.script !== "string") return;
        busy = true;
        state("running " + job.id, "busy");
        var wrapped =
            "(function(){try{var __r=(function(){" + job.script + "\n})();" +
            "return AE.json({ok:true,result:__r});}catch(e){return AE.json({ok:false,result:String(e)+(e.line?' (line '+e.line+')':'')});}})()";
        var started = Date.now();
        evalScript(wrapped, function (raw) {
            var out;
            try { out = JSON.parse(raw); } catch (e) { out = { ok: false, result: "bad reply: " + String(raw).slice(0, 500) }; }
            out.id = job.id;
            out.ms = Date.now() - started;
            try { fs.writeFileSync(path.join(outbox, job.id + ".json"), JSON.stringify(out)); } catch (e) {}
            log(job.id + (out.ok ? " ok" : " FAILED") + " (" + out.ms + " ms)");
            busy = false;
            state("ready", "ok");
            heartbeat();
        });
    }

    // One-click export: sequences selected in the Project panel to <project folder>\Export\<name>.mp4, no Media Encoder.
    var exportBtn = document.getElementById("export");
    exportBtn.onclick = function () {
        if (busy) return;
        busy = true;
        exportBtn.disabled = true;
        state("exporting...", "busy");
        evalScript("(function(){try{return AE.json({ok:true,result:AE.exportMp4(AE.selectedSequenceNames())});}catch(e){return AE.json({ok:false,result:String(e)});}})()", function (raw) {
            var out;
            try { out = JSON.parse(raw); } catch (e) { out = { ok: false, result: String(raw).slice(0, 300) }; }
            log(out.ok ? "exported " + out.result.length + " file(s)\n" + out.result.map(function (r) { return r.name + ": " + r.status; }).join("\n") : "export FAILED: " + out.result);
            busy = false;
            exportBtn.disabled = false;
            state("ready", "ok");
        });
    };

    state("ready", "ok");
    setInterval(runNext, 250);
    setInterval(heartbeat, 2000);
    heartbeat();
})();
