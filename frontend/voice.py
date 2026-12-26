import json
import streamlit.components.v1 as components

SPEAK_JS = r"""
(function () {
  var P = window.parent;
  P.__hgOrb = P.__hgOrb || { state: "idle", mic: 0, pulse: 0 };
  P.__hgCancelSpeech = function () {
    try { P.speechSynthesis.cancel(); } catch (e) {}
    P.__hgSpeaking = false;
  };
  P.__hgSpeak = function (text, cb) {
    var finished = false, timer = null;
    clearTimeout(P.__hgWait);
    P.__hgAwaitReply = 0;
    function done() {
      if (finished) return;
      finished = true;
      if (timer) clearTimeout(timer);
      P.__hgSpeaking = false;
      P.__hgLastSpoke = Date.now();
      P.__hgWindowUntil = Date.now() + 8000;      // follow-up window: no wake word needed
      P.__hgOrb.state = "idle";
      if (cb) { try { cb(); } catch (e) {} }
    }
    try {
      var S = P.speechSynthesis;
      if (!S) { done(); return; }
      var t = String(text)
        .replace(/https?:\/\/\S+/g, " link ")
        .replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/gu, " ")
        .replace(/[`*_#>|]/g, " ")
        .replace(/\s+/g, " ").trim();
      if (t.length > 200) {
        var cut = t.slice(0, 200);
        var i = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("; "));
        t = i > 60 ? cut.slice(0, i + 1) : cut;
      }
      if (!t) { done(); return; }
      P.__hgLastSaid = { t: t.toLowerCase(), at: Date.now() };
      var u = new P.SpeechSynthesisUtterance(t);
      P.__hgUtter = u;                              // keep a reference, or Chrome may never fire onend
      var all = S.getVoices();
      var local = all.filter(function (v) { return v.localService; });
      var pool = local.length ? local : all;
      var pick = pool.find(function (v) { return /en-GB/.test(v.lang) && /(male|george|ryan|daniel)/i.test(v.name); })
              || pool.find(function (v) { return /en-(GB|IN)/.test(v.lang); })
              || pool.find(function (v) { return /^en/.test(v.lang); });
      if (pick) u.voice = pick;
      u.rate = 1.05; u.pitch = 0.85;
      u.onstart = function () { P.__hgSpeaking = true; P.__hgOrb.state = "speaking"; };
      u.onboundary = function () { P.__hgOrb.pulse = 1; };
      u.onend = u.onerror = done;
      timer = setTimeout(done, 2500 + t.length * 85);   // safety net if onend never fires
      var go = function () { try { S.resume(); } catch (e) {} S.speak(u); };
      if (S.speaking || S.pending) { S.cancel(); setTimeout(go, 70); } else go();
    } catch (e) { done(); }
  };
})();
"""

MIC_JS = r"""
(function () {
  var P = window.parent;
  var SR = P.SpeechRecognition || P.webkitSpeechRecognition;
  var $ = function (id) { return document.getElementById(id); };
  var btn = $("btn"), cal = $("cal"), st = $("st"), heard = $("heard"), bar = $("bar"), mark = $("mark");
  function status(t) { st.textContent = t; }
  if (!SR) { status("Voice input needs Chrome or Edge"); btn.disabled = true; cal.disabled = true; return; }

  var gen = P.__hgGen = (P.__hgGen || 0) + 1;     // a newer copy of this widget retires older ones
  function live() { return gen === P.__hgGen; }

  // Add spellings here if Chrome mishears the name (watch the grey line in the panel)
  var ALIASES = "aegis|egis|ages|aeges|agis|ajis|ejis|eejis|aigis|ayjis|edgis|a jis|ae jis|e jis|a gis";
  var WAKE = new RegExp("^\\W*(?:hey |ok |okay |hi )?(?:" + ALIASES + ")\\b[\\s,.:;!-]*", "i");
  var CMD_START = /^(pause|stop|resume|approve|confirm|cancel|send|type|write|tell|reply|read|open|show|view|go|select|download|scroll|refresh|summari[sz]e|status|how many|what|which|list|yes|help|dictate|manual|take|quiet|clear|discard|back|ask)\b/i;
  var ORDW = { first: 1, second: 2, third: 3, fourth: 4, fifth: 5, sixth: 6, seventh: 7, eighth: 8, ninth: 9, tenth: 10,
               one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12 };

  P.__hgOrb = P.__hgOrb || { state: "idle", mic: 0, pulse: 0 };
  var thr = parseFloat(P.localStorage.getItem("hg_snap_thr") || "0.03");
  var fracMin = parseFloat(P.localStorage.getItem("hg_snap_frac") || "0.3");
  var calib = null, loop = null, watch = null, restartTimes = [];
  P.__hgLastCmd = P.__hgLastCmd || Date.now();
  if (P.__hgAwake === undefined) P.__hgAwake = false;

  function label() {
    btn.textContent = P.__hgPaused ? "Resume listening" : "Pause listening";
    var d = P.__hgDictate;
    if (P.__hgPaused) status("Paused. Microphone is off.");
    else if (d) status("Dictating to conversation " + d.cid + ". Say 'send it' or 'cancel'.");
    else if (P.__hgAwake) status("Awake. Say 'Aegis, ...'");
    else status("Asleep. Snap your fingers or say 'Aegis'.");
  }

  function say(text, cb) {
    var called = false;
    function go() { if (called) return; called = true; if (cb) cb(); }
    if (P.__hgSpeak) P.__hgSpeak(text, go); else go();
    setTimeout(go, 4000);
  }

  function chime(kind) {
    try {
      var ctx = P.__hgCtx;
      if (!ctx || ctx.state !== "running") return;
      var seq = kind === "wake" ? [660, 990] : kind === "tick" ? [1320] : [880];
      var t0 = ctx.currentTime;
      seq.forEach(function (f, i) {
        var o = ctx.createOscillator(), g = ctx.createGain(), s = t0 + i * 0.09;
        o.type = "sine"; o.frequency.value = f;
        g.gain.setValueAtTime(0.0001, s);
        g.gain.exponentialRampToValueAtTime(0.07, s + 0.01);
        g.gain.exponentialRampToValueAtTime(0.0001, s + 0.08);
        o.connect(g); g.connect(ctx.destination);
        o.start(s); o.stop(s + 0.09);
      });
    } catch (e) {}
  }

  function isEcho(text) {
    var s = P.__hgLastSaid;
    if (!s || Date.now() - s.at > 20000) return false;
    var a = text.toLowerCase().split(/\W+/).filter(Boolean);
    if (a.length < 3) return false;
    var set = {};
    s.t.split(/\W+/).forEach(function (w) { set[w] = 1; });
    return a.filter(function (w) { return set[w]; }).length / a.length > 0.6;
  }

  function setVal(el, v) {
    var setter = Object.getOwnPropertyDescriptor(P.HTMLInputElement.prototype, "value").set;
    setter.call(el, v);
    el.dispatchEvent(new P.Event("input", { bubbles: true }));
  }

  // ---------- sending text to the chat box (queued, retried once if swallowed) ----------
  var q = [], pumping = false;
  function inject(text) { q.push(text); pump(); }
  function pump() {
    if (pumping || !q.length) return;
    var text = q.shift(), doc = P.document;
    var ta = doc.querySelector('textarea[data-testid="stChatInputTextArea"]')
          || doc.querySelector('[data-testid="stChatInput"] textarea');
    if (!ta) { status("Chat box not found"); return; }
    pumping = true;
    var setter = Object.getOwnPropertyDescriptor(P.HTMLTextAreaElement.prototype, "value").set;
    setter.call(ta, text);
    ta.dispatchEvent(new P.Event("input", { bubbles: true }));
    function fire() {
      var b = doc.querySelector('[data-testid="stChatInputSubmitButton"]');
      if (b && !b.disabled) b.click();
      else ta.dispatchEvent(new P.KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true }));
    }
    setTimeout(fire, 120);
    setTimeout(function () { if (ta.value === text) fire(); }, 1100);
    setTimeout(function () { pumping = false; pump(); }, 1400);
  }
  function submit(cmd) {
    P.__hgAwaitReply = Date.now();
    clearTimeout(P.__hgWait);
    P.__hgWait = setTimeout(function () { if (P.__hgAwaitReply && !P.__hgSpeaking) say("One moment."); }, 2800);
    inject(cmd);
  }

  // ---------- page helpers ----------
  function scrollMain(pos, rel) {
    var d = P.document;
    var el = d.querySelector('[data-testid="stMain"]') || d.querySelector("section.main") || d.scrollingElement;
    if (rel) el.scrollBy({ top: pos, behavior: "smooth" }); else el.scrollTo({ top: pos, behavior: "smooth" });
  }
  var lastDl = 0;
  var SYN = [["pdf", "pdf"], ["report", "report"], ["excel", "xlsx"], ["spreadsheet", "xlsx"], ["xlsx", "xlsx"],
             ["identifier", "identifiers"], ["message", "messages"], ["web", "web interaction"],
             ["interaction", "web interaction"], ["csv", "csv"]];
  function doDownload(l) {
    if (Date.now() - lastDl < 5000) return;
    var btns = Array.prototype.slice.call(P.document.querySelectorAll('[data-testid="stDownloadButton"] button'));
    if (!btns.length) { say("There are no download buttons on this page. Open the reports page and generate a package first."); return; }
    var want = SYN.filter(function (s) { return l.indexOf(s[0]) >= 0; }).map(function (s) { return s[1]; });
    var scored = btns.map(function (b) {
      var t = b.textContent.toLowerCase();
      return { b: b, t: t, n: want.filter(function (w) { return t.indexOf(w) >= 0; }).length };
    });
    var best = Math.max.apply(null, scored.map(function (x) { return x.n; }));
    var top = scored.filter(function (x) { return x.n === best; });
    if (!want.length || best === 0) { say("Which file? Say PDF report, Excel, identifiers, messages or web interactions."); return; }
    if (top.length > 1) { say("That matches " + top.length + " files. Please be more specific."); return; }
    lastDl = Date.now();
    top[0].b.click();
    say("Downloading " + top[0].t.replace("download", "").replace(/[^\w\s()]/g, "").trim() + ".");
  }

  // ---------- manual-reply dictation ----------
  function findManual(cid) {
    var els = Array.prototype.slice.call(P.document.querySelectorAll('input[aria-label^="Manual reply"]'));
    if (cid) {
      var hit = els.filter(function (e) { return (e.getAttribute("aria-label") || "").indexOf("#" + cid + " ") >= 0; });
      return hit.length ? { el: hit[0], cid: cid } : null;
    }
    if (els.length === 1) {
      var m = (els[0].getAttribute("aria-label") || "").match(/#(\d+)/);
      return { el: els[0], cid: m ? parseInt(m[1], 10) : null };
    }
    return null;
  }
  function dictEl(d) {
    if (d.el && P.document.contains(d.el)) return d.el;
    var f = findManual(d.cid);
    if (f) d.el = f.el;
    return d.el;
  }
  function startDictation(c) {
    var m = c.toLowerCase().match(/(?:conversation|chat|number|#)\s*#?\s*(\d{1,4}|first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b/);
    var cid = m ? (/^\d/.test(m[1]) ? parseInt(m[1], 10) : ORDW[m[1]]) : null;
    var f = findManual(cid);
    if (!f || !f.cid) { say("Open a conversation first. For example, say: open conversation 3."); return; }
    P.__hgDictate = { cid: f.cid, el: f.el, text: "", at: Date.now() };
    try { f.el.scrollIntoView({ block: "center" }); f.el.focus(); } catch (e) {}
    label();
    say("Okay, tell me.");
  }
  function findSendBtn(cid) {
    var f = findManual(cid);
    if (!f) return null;
    var card = f.el.closest('[data-testid="stVerticalBlockBorderWrapper"]') || P.document;
    var btns = Array.prototype.slice.call(card.querySelectorAll("button"));
    return btns.filter(function (b) { return /send as investigator/i.test(b.textContent); })[0] || null;
  }
  function finishDictation(send) {
    var d = P.__hgDictate;
    if (!d) return;
    var el = dictEl(d);
    if (!send) { P.__hgDictate = null; if (el) setVal(el, ""); label(); say("Dictation cancelled."); return; }
    var msg = d.text.trim().replace(/\s+/g, " ");
    if (!msg) { say("There is nothing to send yet. Keep speaking, or say cancel."); return; }
    if (!el) { say("I lost the manual reply box. Open the conversation and try again."); return; }
    P.__hgDictate = null;
    label();
    // make the page accept the text (Enter and blur), then press the real "Send as investigator" button
    setVal(el, msg);
    try { el.focus(); } catch (e) {}
    ["keydown", "keypress", "keyup"].forEach(function (type) {
      el.dispatchEvent(new P.KeyboardEvent(type, { key: "Enter", code: "Enter", keyCode: 13, which: 13, charCode: 13, bubbles: true }));
    });
    try { el.blur(); } catch (e) {}
    var tries = 0;
    var tmr = setInterval(function () {
      tries++;
      var b = findSendBtn(d.cid);
      if (b && tries >= 3) { clearInterval(tmr); b.click(); return; }     // about 0.6 s after the text was accepted
      if (tries > 14) { clearInterval(tmr); say("I could not find the send button. Please press Send as investigator."); }
    }, 200);
  }
  function dictateInput(t) {
    var d = P.__hgDictate;
    t = (t || "").trim();
    if (!t) return;
    var low = t.toLowerCase().replace(/[.!?,]+$/, "").trim();
    d.at = Date.now();
    if (/^(send|send it|send that|send message|send it now|yes send|please send)$/.test(low)) { finishDictation(true); return; }
    if (/^(cancel|discard|never ?mind|stop dictating|cancel it|forget it)$/.test(low)) { finishDictation(false); return; }
    if (/^(clear|clear it|start over|delete it)$/.test(low)) { d.text = ""; var e1 = dictEl(d); if (e1) setVal(e1, ""); say("Cleared."); return; }
    if (/^(read it back|read that back|read it)$/.test(low)) { say(d.text || "The box is empty."); return; }
    d.text = (d.text + " " + t).trim();
    d.text = d.text.charAt(0).toUpperCase() + d.text.slice(1);
    var el = dictEl(d);
    if (el) setVal(el, d.text);
    chime("tick");
  }
  function dictPreview(interim) {
    var d = P.__hgDictate;
    if (!d) return;
    var el = dictEl(d);
    if (el) setVal(el, (d.text + " " + interim).trim());
  }

  // ---------- commands handled in the browser ----------
  function localCmd(c) {
    var l = c.toLowerCase();
    if (/\b(manual|dictate|dictation|reply manually|take over|type (?:it |this |the reply )?(?:by|with|using) (?:my )?(?:voice|speech|audio)|speak the (?:reply|message)|audio for)\b/.test(l)) { startDictation(c); return true; }
    if (/^(quiet|be quiet|silence|enough|stop talking)\b/.test(l)) { if (P.__hgCancelSpeech) P.__hgCancelSpeech(); return true; }
    if (/\b(go to the top|scroll to the top|top of the (page|screen)|take me to the top)\b/.test(l)) { scrollMain(0); say("Top of the page."); return true; }
    if (/\b(scroll to the bottom|go to the bottom|bottom of the (page|screen))\b/.test(l)) { scrollMain(1e6); say("Bottom of the page."); return true; }
    if (/\bscroll up\b/.test(l)) { scrollMain(-500, true); return true; }
    if (/\bscroll down\b/.test(l)) { scrollMain(500, true); return true; }
    if (/\b(who are you|what are you|your name|introduce yourself)\b/.test(l)) {
      say("I am Aegis, the voice assistant for HoneyGuard. I watch the conversations, flag fraud, and prepare approvals, but you always make the final call.");
      return true;
    }
    if (/\b(refresh|reload)\b/.test(l)) { say("Refreshing."); setTimeout(function () { P.location.reload(); }, 900); return true; }
    if (/\bdownload\b/.test(l)) { doDownload(l); return true; }
    if (/\b(go to sleep|stop listening|stand ?by|goodbye|that's all|thats all)\b/.test(l)) { goSleep(true); return true; }
    return false;
  }

  function goSleep(speak) {
    var fin = function () { P.__hgAwake = false; P.__hgDictate = null; label(); };
    if (speak) say("Going to sleep. Snap your fingers or say Aegis to wake me.", fin); else fin();
  }
  function wakeUp() {
    var now = Date.now();
    if (P.__hgAwake && now - (P.__hgWokeAt || 0) < 2500) return;   // the other trigger already woke it
    var was = P.__hgAwake;
    P.__hgWokeAt = now; P.__hgLastCmd = now; P.__hgAwake = true;
    label(); chime("wake");
    say(was ? "Yes?" : "Yes, investigator?");
  }

  // ---------- speech recognition: always on while not paused, so the name can wake it ----------
  function stopRec() {
    var r = P.__hgRec;
    if (r) { r.onend = null; r.onresult = null; try { r.stop(); } catch (e) {} P.__hgRec = null; }
  }
  function startRec() {
    stopRec();
    if (P.__hgPaused || !live()) return;
    var r = new SR();
    r.lang = "en-IN"; r.continuous = true; r.interimResults = true;
    r.onstart = function () { P.__hgRecAlive = Date.now(); };
    r.onresult = function (ev) {
      if (!live()) return;
      P.__hgRecAlive = Date.now();
      var fin = "", interim = "";
      for (var i = ev.resultIndex; i < ev.results.length; i++) {
        if (ev.results[i].isFinal) fin += ev.results[i][0].transcript;
        else interim += ev.results[i][0].transcript;
      }
      if (interim) {
        P.__hgLastSpeech = Date.now();
        if (!P.__hgSpeaking) { heard.textContent = interim; dictPreview(interim); }
      }
      if (fin) handle(fin.trim(), !!P.__hgSpeaking);
    };
    r.onerror = function (e) {
      if (e.error === "not-allowed" || e.error === "service-not-allowed") status("Microphone blocked. Allow it from the address bar.");
      else if (e.error === "network") status("Speech service needs an internet connection.");
      else if (e.error === "audio-capture") status("No microphone found.");
    };
    r.onend = function () {
      if (!live() || P.__hgRec !== r || P.__hgPaused) return;
      var now = Date.now();
      restartTimes = restartTimes.filter(function (t) { return now - t < 10000; });
      restartTimes.push(now);
      setTimeout(function () { if (live() && !P.__hgPaused && P.__hgRec === r) startRec(); }, restartTimes.length > 6 ? 3000 : 250);
    };
    P.__hgRec = r;
    try { r.start(); } catch (e) {}
  }

  function handle(text, speaking) {
    var t = text.trim();
    if (!t) return;
    var m = t.match(WAKE);
    var cmd = m ? t.slice(m[0].length).trim() : null;
    if (speaking) {            // while Aegis is talking, only "Aegis, quiet" is accepted
      if (m && /^(stop|quiet|silence|enough|cancel|shut up|be quiet|stop talking)\b/i.test(cmd || "") && !isEcho(t)) {
        if (P.__hgCancelSpeech) P.__hgCancelSpeech();
      }
      return;
    }
    if (isEcho(t)) return;
    if (P.__hgDictate) { dictateInput(m ? cmd : t); return; }
    if (!m) {
      if (P.__hgAwake && Date.now() < (P.__hgWindowUntil || 0) && CMD_START.test(t)) cmd = t;
      else { heard.textContent = "ignored: " + t; return; }
    }
    if (!cmd) { wakeUp(); return; }
    if (!P.__hgAwake) { P.__hgAwake = true; P.__hgWokeAt = Date.now(); label(); }   // "Aegis, <command>" works from sleep
    P.__hgLastCmd = Date.now();
    heard.textContent = t;
    status("Command: " + cmd);
    chime("ok");
    if (!localCmd(cmd)) submit(cmd);
  }

  // ---------- snap detector: only while asleep ----------
  async function arm() {
    if (loop) { clearInterval(loop); loop = null; }
    if (P.__hgPaused) { label(); return; }
    try {
      if (!P.__hgStream) {
        P.__hgStream = await P.navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false }
        });
      }
      var AC = P.AudioContext || P.webkitAudioContext;
      if (!P.__hgCtx || P.__hgCtx.state === "closed") P.__hgCtx = new AC();
      var ctx = P.__hgCtx;
      if (ctx.state === "suspended") { try { await ctx.resume(); } catch (e) {} }
      if (P.__hgSrc) { try { P.__hgSrc.disconnect(); } catch (e) {} }
      var src = ctx.createMediaStreamSource(P.__hgStream);
      P.__hgSrc = src;
      var hp = ctx.createBiquadFilter(); hp.type = "highpass"; hp.frequency.value = 2500;
      var anH = ctx.createAnalyser(); anH.fftSize = 512; anH.smoothingTimeConstant = 0;
      var anA = ctx.createAnalyser(); anA.fftSize = 512; anA.smoothingTimeConstant = 0;
      src.connect(hp); hp.connect(anH); src.connect(anA);
      var bH = new Float32Array(512), bA = new Float32Array(512);
      function rms(an, b) {
        an.getFloatTimeDomainData(b);
        var s = 0; for (var i = 0; i < b.length; i++) s += b[i] * b[i];
        return Math.sqrt(s / b.length);
      }
      var noise = 0.002, cand = null, lastTrig = 0;
      loop = setInterval(function () {
        if (!live()) { clearInterval(loop); return; }
        var now = Date.now(), h = rms(anH, bH), a = rms(anA, bA);
        P.__hgOrb.mic = a;
        P.__hgOrb.state = P.__hgSpeaking ? "speaking" : (P.__hgAwake && now < (P.__hgWindowUntil || 0) ? "listening" : "idle");
        bar.style.width = Math.min(100, h / 0.25 * 100) + "%";
        mark.style.left = Math.min(100, thr / 0.25 * 100) + "%";
        if (P.__hgAwake && !P.__hgSpeaking && !P.__hgDictate && now - P.__hgLastCmd > 600000) goSleep(false);   // auto-sleep after 10 min
        var asleep = !P.__hgAwake;
        if ((!asleep && !calib) || P.__hgSpeaking || now - (P.__hgLastSpoke || 0) < 700 || now - (P.__hgLastSpeech || 0) < 900) { cand = null; return; }
        if (!cand) noise = Math.max(0.0004, noise * 0.99 + h * 0.01);
        var gate = calib ? Math.max(noise * 4, 0.004) : Math.max(thr, noise * 6);
        if (!cand) {
          if (h > gate && now - lastTrig > 1200) cand = { t: now, peak: h, peakA: a, afterH: 0, afterA: 0, frac: h / (a + 1e-6) };
        } else {
          if (now - cand.t < 40 && h > cand.peak) { cand.peak = h; cand.peakA = a; cand.frac = h / (a + 1e-6); }
          if (now - cand.t > 50) { cand.afterH = Math.max(cand.afterH, h); cand.afterA = Math.max(cand.afterA, a); }
          if (now - cand.t >= 150) {
            var ok = cand.afterH < cand.peak * 0.45 && cand.afterA < cand.peakA * 0.5 && cand.frac > fracMin;
            heard.textContent = (ok ? "Snap" : "Ignored") + " (peak " + cand.peak.toFixed(3) + ", bright " + cand.frac.toFixed(2) + ")";
            if (calib) {
              if (ok) {
                calib.push({ p: cand.peak, f: cand.frac });
                status("Calibrating: " + calib.length + " of 3");
                if (calib.length >= 3) {
                  thr = Math.max(0.006, Math.min(0.3, Math.min.apply(null, calib.map(function (x) { return x.p; })) * 0.5));
                  fracMin = Math.max(0.15, Math.min(0.5, Math.min.apply(null, calib.map(function (x) { return x.f; })) * 0.6));
                  P.localStorage.setItem("hg_snap_thr", String(thr));
                  P.localStorage.setItem("hg_snap_frac", String(fracMin));
                  calib = null; label(); say("Calibrated.");
                }
              }
            } else if (ok) { lastTrig = now; wakeUp(); }
            cand = null;
          }
        }
      }, 8);
      label();
    } catch (e) {
      status("Microphone blocked. Allow it from the address bar.");
    }
  }

  // Browsers need one click or key press per page load before audio and speech run.
  P.__hgUnlock = function () {
    var c = P.__hgCtx;
    if (c && c.state === "suspended") { c.resume().then(function () { try { label(); } catch (e) {} }); }
    try { var u = new P.SpeechSynthesisUtterance(" "); u.volume = 0; P.speechSynthesis.speak(u); } catch (e) {}
  };
  if (!P.__hgUnlockSet) {
    P.__hgUnlockSet = true;
    ["pointerdown", "keydown"].forEach(function (ev) {
      P.document.addEventListener(ev, function () { if (P.__hgUnlock) P.__hgUnlock(); }, true);
    });
  }

  cal.onclick = function () { calib = []; status("Calibrating: snap 3 times, about a second apart"); };
  btn.onclick = function () {
    P.__hgPaused = !P.__hgPaused;
    if (P.__hgPaused) {
      stopRec();
      if (loop) { clearInterval(loop); loop = null; }
      if (P.__hgStream) { P.__hgStream.getTracks().forEach(function (t) { t.stop(); }); P.__hgStream = null; }
      label();
    } else {
      arm().then(function () { startRec(); label(); });
    }
  };

  // watchdog: restarts a stalled recognizer, cancels a forgotten dictation
  if (watch) clearInterval(watch);
  watch = setInterval(function () {
    if (!live()) { clearInterval(watch); return; }
    if (P.__hgPaused) return;
    if (!P.__hgRec || Date.now() - (P.__hgRecAlive || 0) > 90000) { P.__hgRecAlive = Date.now(); startRec(); }
    var d = P.__hgDictate;
    if (d && Date.now() - d.at > 180000) finishDictation(false);
  }, 4000);

  if (!P.__hgPaused) arm().then(function () { startRec(); label(); }); else label();
})();
"""

MIC_HTML = (
    '<html><body style="margin:0;font-family:Segoe UI,Arial,sans-serif;background:transparent;color:#cfe8ff">'
    '<div style="border:1px solid #12324a;border-radius:10px;padding:10px;background:#0a1220">'
    '<button id="btn" style="width:100%;padding:8px;background:#0a1a2e;color:#4fd8ff;border:1px solid #4fd8ff;'
    'border-radius:8px;cursor:pointer">Pause listening</button>'
    '<button id="cal" style="width:100%;margin-top:6px;padding:6px;background:#0a1a2e;color:#3dffa0;'
    'border:1px solid #3dffa0;border-radius:8px;cursor:pointer;font-size:12px">Calibrate snap (3 snaps)</button>'
    '<div style="position:relative;height:8px;background:#12324a;border-radius:4px;margin-top:10px">'
    '<div id="bar" style="height:8px;width:0;background:#4fd8ff;border-radius:4px"></div>'
    '<div id="mark" style="position:absolute;top:-3px;width:2px;height:14px;background:#3dffa0;left:0"></div></div>'
    '<div id="st" style="margin-top:8px;font-size:12px;color:#8fb3cf">Starting...</div>'
    '<div id="heard" style="margin-top:4px;font-size:11px;min-height:16px;color:#e6f6ff"></div>'
    "</div><script>" + SPEAK_JS + MIC_JS + "</script></body></html>"
)


def mic_widget():
    components.html(MIC_HTML, height=215)


def speak(text, nonce=0):
    """nonce must change for every new reply, so Streamlit re-runs the script even for identical text."""
    safe = json.dumps(text).replace("</", "<\\/")
    components.html("<script>/*n" + str(nonce) + "*/" + SPEAK_JS + "window.parent.__hgSpeak(" + safe + ");</script>", height=0)