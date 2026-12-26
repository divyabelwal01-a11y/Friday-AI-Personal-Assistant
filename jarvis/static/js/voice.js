
window.Voice = (function () {
  'use strict';
  var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  var AC = window.AudioContext || window.webkitAudioContext;
  var OPENAI_VOICES = ['alloy', 'ash', 'ballad', 'coral', 'echo', 'fable', 'nova', 'onyx', 'sage', 'shimmer'];
  var V = { supported: !!SR, listening: false, speaking: false, busy: false, transcribing: false, cfg: {}, info: { voice: {} },
            api: null, onText: null, onError: null, onChange: null, OPENAI_VOICES: OPENAI_VOICES };
  var want = false, stream = null, actx = null, analyser = null, buf = null, srcNode = null, proc = null;
  var rec = null, restartTimer = null, awakeUntil = 0, resumeAt = 0, lastText = '', lastAt = 0, lastSpoken = '', lastSpokenAt = 0;
  var gen = 0, audioEl = null, txQueue = Promise.resolve();

  function token() { return document.querySelector('meta[name=csrf-token]').content; }
  function emit() {
    if (V.onChange) V.onChange();
    if (window.JarvisOrb) JarvisOrb.setState(V.speaking ? 'speaking' : (V.listening && !V.transcribing) ? 'listening' : (V.busy || V.transcribing) ? 'thinking' : 'idle');
  }
  V.setBusy = function (b) { V.busy = b; emit(); };
  V.configure = function (cfg, info) { V.cfg = cfg || {}; if (info) V.info = info; };
  function sttEngine() {
    var e = V.cfg.voice_engine, v = V.info.voice || {};
    if (e === 'openai' && v.openai) return 'openai';
    if (e === 'python' && v.python_stt) return 'python';
    return 'browser';
  }
  function ttsEngine() {
    var e = V.cfg.voice_engine, v = V.info.voice || {};
    if (e === 'openai' && v.openai) return 'openai';
    if (e === 'python' && v.python_tts) return 'python';
    return 'browser';
  }
  V.engines = function () { return { stt: sttEngine(), tts: ttsEngine() }; };

  /* ------------------------------------------------------------ microphone stream (shared with the waveform) */
  function ensureStream() {
    if (stream) return Promise.resolve(stream);
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return Promise.reject(new Error('This browser cannot access the microphone (it needs https or localhost).'));
    return navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } }).then(function (s) {
      stream = s; actx = new AC(); analyser = actx.createAnalyser(); analyser.fftSize = 128;
      srcNode = actx.createMediaStreamSource(s); srcNode.connect(analyser); buf = new Uint8Array(analyser.frequencyBinCount);
      return s;
    });
  }
  function closeStream() {
    detachCapture();
    if (stream) stream.getTracks().forEach(function (t) { t.stop(); });
    if (actx) actx.close().catch(function () { /* already closed */ });
    stream = actx = analyser = buf = srcNode = null;
  }

  /* ------------------------------------------------------------ OpenAI engine: voice activity detection + WAV upload */
  function encodeWav(chunks, rate) {
    var n = 0, o = 0, i, j;
    chunks.forEach(function (c) { n += c.length; });
    var all = new Float32Array(n);
    chunks.forEach(function (c) { all.set(c, o); o += c.length; });
    var ratio = rate / 16000, len = Math.floor(n / ratio), pcm = new Int16Array(len);
    for (i = 0; i < len; i++) {
      var a = Math.floor(i * ratio), b = Math.min(n, Math.floor((i + 1) * ratio)), s = 0, k = 0;
      for (j = a; j < b; j++) { s += all[j]; k++; }
      var v = k ? s / k : 0; v = Math.max(-1, Math.min(1, v)); pcm[i] = v < 0 ? v * 0x8000 : v * 0x7FFF;
    }
    var ab = new ArrayBuffer(44 + len * 2), dv = new DataView(ab);
    function w(off, str) { for (var x = 0; x < str.length; x++) dv.setUint8(off + x, str.charCodeAt(x)); }
    w(0, 'RIFF'); dv.setUint32(4, 36 + len * 2, true); w(8, 'WAVEfmt '); dv.setUint32(16, 16, true); dv.setUint16(20, 1, true);
    dv.setUint16(22, 1, true); dv.setUint32(24, 16000, true); dv.setUint32(28, 32000, true); dv.setUint16(32, 2, true); dv.setUint16(34, 16, true);
    w(36, 'data'); dv.setUint32(40, len * 2, true);
    for (i = 0; i < len; i++) dv.setInt16(44 + i * 2, pcm[i], true);
    return new Blob([ab], { type: 'audio/wav' });
  }
  function upload(blob) {
    var fd = new FormData(); fd.append('audio', blob, 'speech.wav');
    V.transcribing = true; emit();
    txQueue = txQueue.then(function () {
      return V.api('/api/voice/transcribe', { method: 'POST', form: fd }).then(function (r) { return handleHeard(r.text || ''); })
        .catch(function (e) { V.onError && V.onError(e.message); });
    }).then(function () { V.transcribing = false; emit(); });
  }
  function attachCapture() {
    if (proc || !actx) return;
    var rate = actx.sampleRate, pre = [], seg = [], inSpeech = false, speechMs = 0, silMs = 0, noise = 0.004, chunkMs = 4096 / rate * 1000;
    proc = actx.createScriptProcessor(4096, 1, 1);
    proc.onaudioprocess = function (e) {
      var c = new Float32Array(e.inputBuffer.getChannelData(0)), sum = 0, i;
      for (i = 0; i < c.length; i++) sum += c[i] * c[i];
      var rms = Math.sqrt(sum / c.length);
      if (V.speaking || Date.now() < resumeAt) { pre = []; seg = []; inSpeech = false; silMs = 0; return; }
      var startThr = Math.max(0.018, noise * 3.2), endThr = Math.max(0.011, noise * 2);
      if (!inSpeech) {
        noise = noise * 0.96 + rms * 0.04; pre.push(c); if (pre.length > 6) pre.shift();
        if (rms > startThr) { inSpeech = true; seg = pre.slice(); speechMs = chunkMs; silMs = 0; }
      } else {
        seg.push(c);
        if (rms > endThr) { silMs = 0; speechMs += chunkMs; } else silMs += chunkMs;
        if (silMs > 1000 || seg.length * chunkMs > 25000) {
          var s2 = seg, sp = speechMs; seg = []; pre = []; inSpeech = false; silMs = 0;
          if (sp > 380) { upload(encodeWav(s2, rate)); if (!V.cfg.continuous) setTimeout(V.stop, 0); }
        }
      }
    };
    srcNode.connect(proc); proc.connect(actx.destination);
  }
  function detachCapture() {
    if (!proc) return;
    try { srcNode && srcNode.disconnect(proc); proc.disconnect(); } catch (e) { /* ignore */ }
    proc.onaudioprocess = null; proc = null;
  }

  /* ------------------------------------------------------------ what was heard */
  function esc(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
  function wakeRegex() {
    var w = (V.cfg.wake_word || '').trim().toLowerCase();
    if (!w) return null;
    var aliases = [w];
    if (w === 'friday') aliases = aliases.concat(['फ्राइडे']);
    return new RegExp('^(?:hey |ok |okay |hello |हे |अरे |ओके )?(?:' + aliases.map(esc).join('|') + ')[\\s,.:!\\-]*', 'i');
  }
  function handleHeard(text) {
    text = (text || '').replace(/\s+/g, ' ').trim();
    if (!text) return Promise.resolve();
    var norm = text.toLowerCase().replace(/[^\w\u0900-\u097F ]/g, '').trim(), now = Date.now();
    if (norm === lastText && now - lastAt < 4000) return Promise.resolve();   // duplicate utterance
    var rx = wakeRegex(), hit = rx ? text.match(rx) : null;
    if (V.cfg.continuous && rx && !hit && now > awakeUntil) return Promise.resolve();   // not addressed to Jarvis
    if (hit) text = text.slice(hit[0].length).trim();
    lastText = norm; lastAt = now;
    if (!text) return V.speak((V.cfg.language || '').indexOf('hi') === 0 ? 'जी?' : 'Yes?');
    return V.onText ? Promise.resolve(V.onText(text)) : Promise.resolve();
  }

  /* ------------------------------------------------------------ browser Web Speech engine (singleton) */
  function startSR() {
    if (!SR) { want = false; V.onError && V.onError('This browser has no speech recognition. Use Chrome or Edge, or choose the OpenAI voice engine in Settings.'); return; }
    if (rec) return;
    var r = new SR();
    r.lang = V.cfg.language || 'en-US'; r.interimResults = false; r.continuous = !!V.cfg.continuous; r.maxAlternatives = 1;
    r.onstart = function () { V.listening = true; emit(); };
    r.onresult = function (e) {
      for (var i = e.resultIndex; i < e.results.length; i++) {
        if (e.results[i].isFinal && !V.speaking && Date.now() >= resumeAt) { handleHeard(e.results[i][0].transcript); if (!V.cfg.continuous) want = false; }
      }
    };
    r.onerror = function (e) {
      if (e.error === 'no-speech' || e.error === 'aborted') return;
      want = false; V.onError && V.onError(e.error === 'not-allowed' ? 'Microphone access was blocked. Allow it in the browser address bar.' : 'Speech recognition error: ' + e.error);
    };
    r.onend = function () { if (rec === r) rec = null; V.listening = false; emit(); if (want) scheduleSR(250); else if (!V.speaking) closeStream(); };
    rec = r;
    try { r.start(); } catch (err) { rec = null; }
  }
  function scheduleSR(ms) {
    clearTimeout(restartTimer);
    restartTimer = setTimeout(function () { if (want && !V.speaking && !rec && sttEngine() === 'browser') startSR(); }, ms);
  }

  /* ------------------------------------------------------------ Python (server microphone) engine */
  function serverLoop() {
    if (!want) return;
    V.listening = true; emit();
    V.api('/api/voice/listen', { method: 'POST' }).then(function (r) { V.listening = false; emit(); return handleHeard(r.text); })
      .catch(function (e) { V.listening = false; emit(); if (!/hear|understand/i.test(e.message)) { want = false; V.onError && V.onError(e.message); } })
      .then(function () { if (want && V.cfg.continuous) setTimeout(serverLoop, 300); else { want = false; emit(); } });
  }

  /* ------------------------------------------------------------ start / stop */
  V.start = function () {
    if (want) return;
    want = true; V.cancel();
    var m = sttEngine();
    ensureStream().then(function () {
      if (!want) return;
      if (m === 'openai') { attachCapture(); V.listening = true; emit(); }
      else if (m === 'python') serverLoop();
      else startSR();
    }).catch(function (e) {
      if (m === 'python') { serverLoop(); return; }
      if (m === 'browser' && SR) { startSR(); return; }   // waveform unavailable, recognition may still work
      want = false; V.onError && V.onError(e.message || 'Microphone unavailable.');
    });
  };
  V.stop = function () {
    want = false; clearTimeout(restartTimer);
    if (rec) { try { rec.abort(); } catch (e) { /* ignore */ } rec = null; }
    V.listening = false; closeStream(); emit();
  };
  V.toggle = function () {
    if (V.speaking) { V.cancel(); if (!want) return; }
    want ? V.stop() : V.start();
  };
  V.isWanted = function () { return want; };

  /* ------------------------------------------------------------ text to speech */
  function speakable(t) {
    return (t || '').replace(/```[\s\S]*?```/g, ' ').replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, '$1').replace(/https?:\/\/\S+/g, '')
      .replace(/[*_`#>]/g, '').replace(/^\s*[-•]\s+/gm, '').replace(/\s+/g, ' ').trim().slice(0, 900);
  }
  V.voices = function () {
    return new Promise(function (res) {
      if (!window.speechSynthesis) return res([]);
      var v = speechSynthesis.getVoices();
      if (v.length) return res(v);
      speechSynthesis.onvoiceschanged = function () { res(speechSynthesis.getVoices()); };
      setTimeout(function () { res(speechSynthesis.getVoices()); }, 800);
    });
  };
  function pickVoice(lang) {
    var vs = speechSynthesis.getVoices(), pref = (lang || V.cfg.language || 'en-US').toLowerCase(), base = pref.split('-')[0];
    var norm = function (v) { return v.lang.toLowerCase().replace('_', '-'); };
    var cands = vs.filter(function (v) { return norm(v).indexOf(base) === 0; });
    var exact = cands.filter(function (v) { return norm(v) === pref; }), pool = exact.length ? exact : cands;
    if (!pool.length) return null;
    var mine = pool.filter(function (v) { return v.name === V.cfg.voice_name; })[0];
    var nat = pool.filter(function (v) { return /natural|neural|online/i.test(v.name); })[0];
    return mine || nat || pool[0];
  }
  function chunks(text) {
    var out = [], cur = '';
    text.split(/(?<=[.!?।])\s+/).forEach(function (s) {
      if ((cur + ' ' + s).length > 200 && cur) { out.push(cur); cur = s; } else cur = cur ? cur + ' ' + s : s;
    });
    if (cur) out.push(cur);
    return out;
  }
  function speakBrowser(text, lang, my) {
    if (!window.speechSynthesis) return Promise.resolve();
    var voice = pickVoice(lang), parts = chunks(text), p = Promise.resolve();
    parts.forEach(function (part) {
      p = p.then(function () {
        if (my !== gen) return;
        return new Promise(function (res) {
          var u = new SpeechSynthesisUtterance(part);
          u.rate = V.cfg.voice_rate || 1; u.pitch = V.cfg.voice_pitch || 1; u.volume = V.cfg.voice_volume == null ? 1 : V.cfg.voice_volume;
          u.lang = (voice && voice.lang) || lang || V.cfg.language || 'en-US'; if (voice) u.voice = voice;
          u.onend = u.onerror = function () { res(); };
          speechSynthesis.speak(u);
        });
      });
    });
    return p;
  }
  function speakOpenAI(text, my) {
    var name = OPENAI_VOICES.indexOf(V.cfg.voice_name) >= 0 ? V.cfg.voice_name : 'alloy';
    return fetch('/api/voice/tts', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token() }, body: JSON.stringify({ text: text, voice: name }) })
      .then(function (r) { if (!r.ok) throw new Error('tts'); return r.blob(); })
      .then(function (blob) {
        if (my !== gen) return;
        var a = new Audio(URL.createObjectURL(blob)); audioEl = a; a.volume = V.cfg.voice_volume == null ? 1 : V.cfg.voice_volume;
        return new Promise(function (res, rej) { a.onended = res; a.onerror = rej; a.play().catch(rej); });
      });
  }
  function speakPython(text) {
    V.api('/api/voice/speak', { method: 'POST', body: { text: text } }).catch(function (e) { V.onError && V.onError(e.message); });
    return new Promise(function (res) { setTimeout(res, Math.min(30000, 600 + text.length * 70 / (V.cfg.voice_rate || 1))); });
  }
  V.speak = function (text, lang) {
    text = speakable(text);
    if (!text) return Promise.resolve();
    var key = text.slice(0, 80), now = Date.now();
    if (key === lastSpoken && now - lastSpokenAt < 2500) return Promise.resolve();   // never say the same thing twice in a row
    lastSpoken = key; lastSpokenAt = now;
    V.cancel();
    var my = ++gen;
    V.speaking = true;
    if (rec) { try { rec.abort(); } catch (e) { /* ignore */ } }
    emit();
    var done = function () {
      if (my !== gen) return;
      V.speaking = false; resumeAt = Date.now() + 700; awakeUntil = Date.now() + 25000; emit();
      if (want && sttEngine() === 'browser') scheduleSR(500);
    };
    var eng = ttsEngine(), p;
    if (eng === 'openai') p = speakOpenAI(text, my).catch(function () { return speakBrowser(text, lang, my); });
    else if (eng === 'python') p = speakPython(text);
    else p = speakBrowser(text, lang, my);
    return p.then(done, done);
  };
  V.cancel = function () {
    gen++;
    if (audioEl) { try { audioEl.pause(); } catch (e) { /* ignore */ } audioEl = null; }
    if (window.speechSynthesis) speechSynthesis.cancel();
    if (V.speaking) { V.speaking = false; emit(); }
  };

  /* ------------------------------------------------------------ waveform */
  V.drawWave = function (canvas) {
    var ctx = canvas.getContext('2d');
    function tick(t) {
      var w = canvas.width, h = canvas.height, n = 48, bw = w / n, lvl = 0, cs = getComputedStyle(document.documentElement);
      ctx.clearRect(0, 0, w, h);
      var grad = ctx.createLinearGradient(0, 0, w, 0);
      grad.addColorStop(0, cs.getPropertyValue('--accent2').trim() || '#3b82f6'); grad.addColorStop(1, cs.getPropertyValue('--accent').trim() || '#22d3ee');
      ctx.fillStyle = grad;
      var live = V.listening && analyser && buf;
      if (live) analyser.getByteFrequencyData(buf);
      for (var i = 0; i < n; i++) {
        var v = live ? buf[Math.floor(i * buf.length / n)] / 255 : V.speaking ? 0.25 + 0.2 * Math.sin(t / 120 + i * 0.5) * Math.sin(t / 310 + i) : 0.04;
        lvl += v; var bh = Math.max(2, v * h * 0.95);
        ctx.fillRect(i * bw + 1, (h - bh) / 2, bw - 2, bh);
      }
      if (window.JarvisOrb) JarvisOrb.setLevel(Math.min(1, lvl / n * 2.2));
      canvas.classList.toggle('on', V.listening || V.speaking);
      requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  };
  return V;
})();
