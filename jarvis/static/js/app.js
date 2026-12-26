
(function () {
  'use strict';
  var $ = function (s, e) { return (e || document).querySelector(s); };
  var $$ = function (s, e) { return Array.prototype.slice.call((e || document).querySelectorAll(s)); };
  var S = { settings: {}, bot: 'Friday', conv: null, view: 'dashboard', taskFilter: 'open', cal: new Date(), calSel: new Date(), editNote: null, info: {}, busy: false, alarm: null, queue: [] };
  var TITLES = { dashboard: 'Dashboard', chat: 'Chat', tasks: 'Tasks', notes: 'Notes', calendar: 'Calendar', reminders: 'Reminders', documents: 'Documents', history: 'History', settings: 'Settings' };

  /* ------------------------------------------------------------ helpers */
  function token() { return $('meta[name=csrf-token]').content; }
  function api(path, o) {
    o = o || {};
    var init = { method: o.method || 'GET', headers: { 'X-CSRFToken': token() }, credentials: 'same-origin' };
    if (o.form) init.body = o.form;
    else if (o.body !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(o.body); }
    return fetch(path, init).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) { if (r.status === 401) location.href = '/login'; throw new Error(d.error || 'Request failed (' + r.status + ')'); }
        return d;
      });
    });
  }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function md(t) {
    var h = esc(t), blocks = [];
    h = h.replace(/```(\w+)?\n?([\s\S]*?)```/g, function (m, l, c) { blocks.push('<pre><code>' + c.trim() + '</code></pre>'); return '\u0000' + (blocks.length - 1) + '\u0000'; });
    h = h.replace(/`([^`\n]+)`/g, '<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
    var out = [], inList = false;
    h.split('\n').forEach(function (ln) {
      var m = ln.match(/^\s*(?:[-•]|\d+\.)\s+(.*)$/);
      if (m) { if (!inList) { out.push('<ul>'); inList = true; } out.push('<li>' + m[1] + '</li>'); }
      else { if (inList) { out.push('</ul>'); inList = false; } out.push(ln === '' ? '<br>' : ln + '<br>'); }
    });
    if (inList) out.push('</ul>');
    return out.join('').replace(/(<br>)+$/, '').replace(/\u0000(\d+)\u0000/g, function (m, i) { return blocks[i]; });
  }
  function toast(msg, type) {
    var t = document.createElement('div'); t.className = 'toast ' + (type || ''); t.textContent = msg; $('#toasts').appendChild(t);
    setTimeout(function () { t.remove(); }, 4500);
  }
  function fmt(iso) { if (!iso) return ''; var d = new Date(iso); return d.toLocaleString([], { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }); }
  function fail(e) { toast(e.message || 'Something went wrong.', 'error'); }
  function el(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
  function dtLocal(d) { var p = function (n) { return String(n).padStart(2, '0'); }; return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + 'T' + p(d.getHours()) + ':' + p(d.getMinutes()); }
  function ymd(d) { return dtLocal(d).slice(0, 10); }
  function emptyLi(list, text) { list.appendChild(el('li', 'muted', esc(text))); }

  /* ------------------------------------------------------------ navigation */
  function showView(name) {
    S.view = name;
    $$('.view').forEach(function (v) { v.classList.toggle('active', v.id === 'view-' + name); });
    $$('.nav button').forEach(function (b) { b.classList.toggle('active', b.dataset.view === name); });
    $('#viewTitle').textContent = TITLES[name];
    $('#fab').style.display = name === 'chat' ? 'none' : '';
    if (name === 'chat') { $('#mini').hidden = true; setTimeout(function () { $('#chatInput').focus(); }, 50); }
    closeSidebar();
    var loader = { dashboard: loadDashboard, tasks: loadTasks, notes: loadNotes, calendar: loadCalendar, reminders: loadReminders, documents: loadDocs, history: loadHistory, settings: loadSettings }[name];
    if (loader) loader();
  }
  function closeSidebar() { $('#sidebar').classList.remove('open'); $('#scrim').classList.remove('show'); }

  /* ------------------------------------------------------------ chat */
  function cardEl(c) {
    if (!c) return null;
    var d = el('div', 'card');
    if (c.type === 'weather') {
      d.innerHTML = '<div class="weather-main"><span class="temp">' + esc(Math.round(c.temp)) + '°C</span><span>' + esc(c.desc) + '</span></div><div class="muted small">' + esc(c.city) + ' - feels ' + esc(Math.round(c.feels)) + '°C, humidity ' + esc(c.humidity) + '%, wind ' + esc(c.wind) + ' km/h</div><div class="forecast">' +
        c.forecast.map(function (f) { return '<div><strong>' + esc(new Date(f.date + 'T00:00').toLocaleDateString([], { weekday: 'short' })) + '</strong><br>' + esc(Math.round(f.max)) + '° / ' + esc(Math.round(f.min)) + '°<br>' + esc(f.rain) + '% rain</div>'; }).join('') + '</div>';
    } else if (c.type === 'wiki') {
      d.innerHTML = (c.thumbnail ? '<img src="' + esc(c.thumbnail) + '" alt="">' : '') + '<strong>' + esc(c.title) + '</strong>' + (c.url ? '<div><a href="' + esc(c.url) + '" target="_blank" rel="noopener noreferrer">Read on Wikipedia</a></div>' : '');
    } else if (c.type === 'reminder') {
      d.innerHTML = '<strong>' + esc(c.title) + '</strong><div class="muted small">' + esc(fmt(c.remind_at)) + '</div>';
    } else if (c.type === 'confirm') {
      d.innerHTML = '<strong>Confirmation needed</strong><div class="muted small">' + esc(c.label) + '</div><div class="row"><button class="btn primary small" data-ok="1">Confirm</button><button class="btn small" data-ok="0">Cancel</button></div>';
      $$('button', d).forEach(function (b) {
        b.addEventListener('click', function () {
          $$('button', d).forEach(function (x) { x.disabled = true; });
          api('/api/confirm', { method: 'POST', body: { token: c.token, approve: b.dataset.ok === '1', conversation_id: S.conv } })
            .then(function (r) {
              d.innerHTML = '<span class="muted small">' + (b.dataset.ok === '1' ? 'Confirmed.' : 'Cancelled.') + '</span>';
              S.conv = r.conversation_id; addMsg(Object.assign({ role: 'assistant' }, r.reply)); runActions(r.reply.actions); setChips([]);
              if (S.settings.auto_speak) Voice.speak(r.reply.content, r.reply.speech_lang);
            })
            .catch(function (e) { d.innerHTML = '<span class="muted small">' + esc(e.message) + '</span>'; });
        });
      });
    } else return null;
    return d;
  }
  function msgEl(m, mini) {
    var bot = m.role !== 'user', d = el('div', 'msg ' + (bot ? 'bot' : 'user'));
    d.appendChild(el('div', 'bubble', md(m.content != null ? m.content : m.text)));
    var c = cardEl(m.card); if (c) d.appendChild(c);
    if (bot && !mini && m.intent && m.intent !== 'confirmation') {
      var meta = el('div', 'meta'), parts = [m.intent.replace(/_/g, ' ')];
      if (m.source === 'ml' && m.confidence != null) parts.push(Math.round(m.confidence * 100) + '% confident');
      else if (m.source && m.source !== 'local') parts.push(m.source);
      meta.textContent = parts.join(' - '); d.appendChild(meta);
    }
    return d;
  }
  function addMsg(m) {
    [['#messages', false], ['#miniMessages', true]].forEach(function (p) {
      var box = $(p[0]); box.appendChild(msgEl(m, p[1])); box.scrollTop = box.scrollHeight;
    });
  }
  function showTyping() {
    return [$('#messages'), $('#miniMessages')].map(function (box) {
      var d = el('div', 'msg bot', '<div class="bubble"><span class="typing"><i></i><i></i><i></i></span></div>'); box.appendChild(d); box.scrollTop = box.scrollHeight; return d;
    });
  }
  function setChips(list) {
    var box = $('#chatChips'); box.innerHTML = '';
    (list || []).forEach(function (t) { var b = el('button', 'chip'); b.type = 'button'; b.textContent = t; b.addEventListener('click', function () { send(t); }); box.appendChild(b); });
  }
  function runActions(actions) {
    (actions || []).forEach(function (a) {
      if (a.type === 'open_url' && /^https?:\/\//.test(a.url)) { var w = window.open(a.url, '_blank', 'noopener'); if (!w) toast('Your browser blocked the new tab. Use the link in the message.'); }
      if (a.type === 'navigate' && TITLES[a.view]) showView(a.view);
    });
  }
  function uid() { return (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : Date.now() + '-' + Math.random().toString(16).slice(2); }
  function send(text, o) {
    text = (text || '').trim(); o = o || {};
    if (!text) return Promise.resolve();
    if (S.busy) { S.queue.push([text, o]); return Promise.resolve(); }   // never drop or double-send a message
    if (S.view === 'dashboard' || S.view === 'history') showView('chat');
    S.busy = true; Voice.setBusy(true); Voice.cancel(); addMsg({ role: 'user', content: text });
    var typing = showTyping();
    return api('/api/chat', { method: 'POST', body: { message: text, conversation_id: S.conv, client_msg_id: uid() } }).then(function (r) {
      S.conv = r.conversation_id; typing.forEach(function (x) { x.remove(); });
      if (!r.duplicate) { addMsg(Object.assign({ role: 'assistant' }, r.reply)); runActions(r.reply.actions); setChips(r.reply.suggestions); }
      S.busy = false; Voice.setBusy(false);
      return (o.voice || S.settings.auto_speak) ? Voice.speak(r.reply.content, r.reply.speech_lang) : null;
    }).catch(function (e) {
      typing.forEach(function (x) { x.remove(); }); addMsg({ role: 'assistant', content: e.message }); S.busy = false; Voice.setBusy(false);
    }).then(function () { var n = S.queue.shift(); if (n) return send(n[0], n[1]); });
  }
  function welcome() {
    $('#messages').innerHTML = ''; $('#miniMessages').innerHTML = '';
    addMsg({ role: 'assistant', content: 'Hello, I\'m ' + S.bot + '. Ask a question, give a command, or press the microphone and talk to me.' });
    setChips(['What can you do?', 'What\'s the weather?', 'Remind me to stretch in 30 minutes', 'Tell me a joke']);
  }
  function newChat() { S.conv = null; welcome(); showView('chat'); }
  function openConversation(id) {
    api('/api/conversations/' + id + '/messages').then(function (r) {
      S.conv = id; $('#messages').innerHTML = ''; $('#miniMessages').innerHTML = '';
      r.items.forEach(function (m) { addMsg(m); }); setChips([]); showView('chat');
    }).catch(fail);
  }
  function wireMic(btn) { btn.addEventListener('click', function () { Voice.toggle(); }); }
  function refreshVoiceUI() {
    var on = Voice.listening;
    ['#micBtn', '#miniMic', '#topMic'].forEach(function (s) { $(s).classList.toggle('listening', on); });
    $('#chatState').textContent = Voice.speaking ? 'Speaking...' : on ? 'Listening...' : S.busy ? 'Thinking...' : 'Ready';
  }

  /* ------------------------------------------------------------ dashboard */
  function loadDashboard() {
    api('/api/dashboard').then(function (d) {
      var h = new Date().getHours();
      $('#heroGreeting').textContent = (h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening') + ', ' + d.name;
      $('#heroSub').textContent = d.counts.open_tasks ? 'You have ' + d.counts.open_tasks + ' open task' + (d.counts.open_tasks === 1 ? '' : 's') + ' and ' + d.counts.events_today + ' event' + (d.counts.events_today === 1 ? '' : 's') + ' today.' : 'Your task list is clear. Ask me anything.';
      var labels = [['open_tasks', 'Open tasks'], ['events_today', 'Events today'], ['reminders', 'Pending reminders'], ['notes', 'Notes'], ['documents', 'Documents'], ['conversations', 'Conversations']];
      $('#stats').innerHTML = labels.map(function (l) { return '<div class="stat panel"><div class="num">' + d.counts[l[0]] + '</div><div class="muted">' + l[1] + '</div></div>'; }).join('');
      var tl = $('#dashTasks'); tl.innerHTML = ''; d.tasks.length ? d.tasks.forEach(function (t) { tl.appendChild(el('li', '', '<span>' + esc(t.title) + '</span><span class="tag ' + esc(t.priority) + '">' + esc(t.priority) + '</span>')); }) : emptyLi(tl, 'No open tasks.');
      var el2 = $('#dashEvents'); el2.innerHTML = '';
      var items = d.events.map(function (e) { return [e.start, e.title, 'event']; }).concat(d.reminders.map(function (r) { return [r.remind_at, r.title, r.kind]; })).sort();
      items.length ? items.slice(0, 6).forEach(function (i) { el2.appendChild(el('li', '', '<span>' + esc(i[1]) + '</span><span class="muted small">' + esc(fmt(i[0])) + '</span>')); }) : emptyLi(el2, 'Nothing scheduled.');
      api('/api/weather?city=' + encodeURIComponent(d.city)).then(function (w) {
        $('#weatherCard').innerHTML = '<h3>Weather</h3>';
        $('#weatherCard').appendChild(cardEl(Object.assign({ type: 'weather' }, w)));
      }).catch(function (e) { $('#weatherCard').innerHTML = '<h3>Weather</h3><p class="muted">' + esc(e.message) + '</p>'; });
    }).catch(fail);
    api('/api/news').then(function (n) {
      $('#newsList').innerHTML = n.items.map(function (i) { return '<li><a href="' + esc(i.link) + '" target="_blank" rel="noopener noreferrer">' + esc(i.title) + '</a></li>'; }).join('');
    }).catch(function (e) { $('#newsList').innerHTML = '<li class="muted">' + esc(e.message) + '</li>'; });
  }

  /* ------------------------------------------------------------ tasks */
  function loadTasks() {
    api('/api/tasks' + (S.taskFilter ? '?status=' + S.taskFilter : '')).then(function (r) {
      var ul = $('#taskList'); ul.innerHTML = '';
      if (!r.items.length) return emptyLi(ul, S.taskFilter === 'done' ? 'Nothing completed yet.' : 'No tasks here. Add one above or say "add task ..." to Friday.');
      r.items.forEach(function (t) {
        var li = el('li', '', '<label class="check"><input type="checkbox" ' + (t.status === 'done' ? 'checked' : '') + '><span class="' + (t.status === 'done' ? 'done-title' : '') + '">' + esc(t.title) + '</span></label><span class="row"><span class="tag ' + esc(t.priority) + '">' + esc(t.priority) + '</span>' + (t.due_date ? '<span class="muted small">' + esc(fmt(t.due_date)) + '</span>' : '') + '<button class="icon-btn" aria-label="Delete task"><svg class="ico"><use href="#i-trash"/></svg></button></span>');
        $('input', li).addEventListener('change', function (e) { api('/api/tasks/' + t.id, { method: 'PATCH', body: { status: e.target.checked ? 'done' : 'open' } }).then(loadTasks).catch(fail); });
        $('button', li).addEventListener('click', function () { api('/api/tasks/' + t.id, { method: 'DELETE' }).then(loadTasks).catch(fail); });
        ul.appendChild(li);
      });
    }).catch(fail);
  }

  /* ------------------------------------------------------------ notes */
  function loadNotes() {
    api('/api/notes').then(function (r) {
      var g = $('#noteGrid'); g.innerHTML = '';
      if (!r.items.length) return g.appendChild(el('p', 'muted', 'No notes yet. Write one above or say "take a note ..." to Friday.'));
      r.items.forEach(function (n) {
        var d = el('div', 'note' + (n.pinned ? ' pinned' : ''), (n.title ? '<strong>' + esc(n.title) + '</strong>' : '') + '<p>' + esc(n.content) + '</p><div class="row"><button class="btn small" data-a="edit">Edit</button><button class="btn small" data-a="pin">' + (n.pinned ? 'Unpin' : 'Pin') + '</button><button class="btn small danger" data-a="del">Delete</button></div>');
        $('[data-a=edit]', d).addEventListener('click', function () {
          S.editNote = n.id; var f = $('#noteForm'); f.title.value = n.title; f.content.value = n.content; $('#noteSave').textContent = 'Update note'; $('#noteCancel').hidden = false; f.content.focus(); window.scrollTo(0, 0);
        });
        $('[data-a=pin]', d).addEventListener('click', function () { api('/api/notes/' + n.id, { method: 'PATCH', body: { pinned: !n.pinned } }).then(loadNotes).catch(fail); });
        $('[data-a=del]', d).addEventListener('click', function () { api('/api/notes/' + n.id, { method: 'DELETE' }).then(loadNotes).catch(fail); });
        g.appendChild(d);
      });
    }).catch(fail);
  }
  function resetNoteForm() { S.editNote = null; $('#noteForm').reset(); $('#noteSave').textContent = 'Save note'; $('#noteCancel').hidden = true; }

  /* ------------------------------------------------------------ calendar */
  function loadCalendar() {
    var y = S.cal.getFullYear(), m = S.cal.getMonth(), first = new Date(y, m, 1), next = new Date(y, m + 1, 1);
    $('#calTitle').textContent = first.toLocaleDateString([], { month: 'long', year: 'numeric' });
    api('/api/events?start=' + ymd(first) + 'T00:00&end=' + ymd(next) + 'T00:00').then(function (r) {
      var byDay = {}; r.items.forEach(function (e) { (byDay[e.start.slice(0, 10)] = byDay[e.start.slice(0, 10)] || []).push(e); });
      var g = $('#calGrid'); g.innerHTML = '';
      ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].forEach(function (d) { g.appendChild(el('div', 'dow', d)); });
      var lead = (first.getDay() + 6) % 7; for (var i = 0; i < lead; i++) g.appendChild(el('button', 'blank'));
      var days = new Date(y, m + 1, 0).getDate(), today = ymd(new Date());
      for (var d = 1; d <= days; d++) {
        (function (day) {
          var dt = new Date(y, m, day), key = ymd(dt), b = el('button', (key === today ? 'today ' : '') + (key === ymd(S.calSel) ? 'sel ' : '') + (byDay[key] ? 'has' : ''), String(day));
          b.type = 'button'; b.addEventListener('click', function () { S.calSel = dt; loadCalendar(); }); g.appendChild(b);
        })(d);
      }
      var key = ymd(S.calSel), ul = $('#dayEvents'); ul.innerHTML = '';
      $('#dayTitle').textContent = S.calSel.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' });
      var evs = byDay[key] || [];
      if (!evs.length) emptyLi(ul, 'No events on this day.');
      evs.forEach(function (e) {
        var li = el('li', '', '<span><strong>' + esc(e.title) + '</strong><br><span class="muted small">' + esc(new Date(e.start).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })) + (e.location ? ' at ' + esc(e.location) : '') + '</span></span><button class="icon-btn" aria-label="Delete event"><svg class="ico"><use href="#i-trash"/></svg></button>');
        $('button', li).addEventListener('click', function () { api('/api/events/' + e.id, { method: 'DELETE' }).then(loadCalendar).catch(fail); });
        ul.appendChild(li);
      });
      var f = $('#eventForm'); if (!f.start.value) { var s = new Date(S.calSel); s.setHours(9, 0, 0, 0); f.start.value = dtLocal(s); }
    }).catch(fail);
  }

  /* ------------------------------------------------------------ reminders */
  function loadReminders() {
    api('/api/reminders').then(function (r) {
      var ul = $('#reminderList'); ul.innerHTML = '';
      if (!r.items.length) return emptyLi(ul, 'No reminders or alarms. Say "remind me to ... in 10 minutes".');
      r.items.forEach(function (x) {
        var li = el('li', '', '<span><strong>' + esc(x.title) + '</strong><br><span class="muted small">' + esc(fmt(x.remind_at)) + '</span></span><span class="row"><span class="tag">' + esc(x.kind) + '</span><span class="tag">' + esc(x.status) + '</span><button class="icon-btn" aria-label="Delete"><svg class="ico"><use href="#i-trash"/></svg></button></span>');
        $('button', li).addEventListener('click', function () { api('/api/reminders/' + x.id, { method: 'DELETE' }).then(loadReminders).catch(fail); });
        ul.appendChild(li);
      });
    }).catch(fail);
  }
  function beep() {
    try {
      var ac = new (window.AudioContext || window.webkitAudioContext)(), t = ac.currentTime;
      [0, 0.25, 0.5].forEach(function (o) { var osc = ac.createOscillator(), g = ac.createGain(); osc.frequency.value = 880; g.gain.setValueAtTime(0.2, t + o); g.gain.exponentialRampToValueAtTime(0.001, t + o + 0.2); osc.connect(g); g.connect(ac.destination); osc.start(t + o); osc.stop(t + o + 0.22); });
    } catch (e) { /* audio blocked */ }
  }
  function pollDue() {
    api('/api/reminders/due').then(function (r) {
      r.items.forEach(function (x) {
        beep(); toast((x.kind === 'alarm' ? 'Alarm: ' : 'Reminder: ') + x.title);
        if ('Notification' in window && Notification.permission === 'granted') new Notification(S.bot, { body: x.title });
        Voice.speak((x.kind === 'alarm' ? 'Alarm. ' : 'Reminder. ') + x.title);
        if (x.kind === 'alarm') { S.alarm = x; $('#alarmTitle').textContent = 'Alarm'; $('#alarmText').textContent = x.title; $('#alarmModal').hidden = false; }
        if (S.view === 'reminders') loadReminders();
      });
    }).catch(function () { /* offline: try again next tick */ });
  }

  /* ------------------------------------------------------------ documents + vision */
  function resultBox(box, html) { box.hidden = false; box.innerHTML = html; }
  function loadDocs() {
    api('/api/documents').then(function (r) {
      var ul = $('#docList'); ul.innerHTML = '';
      if (!r.items.length) return emptyLi(ul, 'No documents yet.');
      r.items.forEach(function (d) {
        var li = el('li', '', '<span><strong>' + esc(d.filename) + '</strong><br><span class="muted small">' + d.chars.toLocaleString() + ' characters</span></span><span class="row"><button class="btn small" data-a="sum">Summarize</button><button class="btn small" data-a="ask">Ask</button><button class="icon-btn" data-a="del" aria-label="Delete document"><svg class="ico"><use href="#i-trash"/></svg></button></span>');
        $('[data-a=sum]', li).addEventListener('click', function () {
          resultBox($('#docOut'), '<span class="muted">Summarizing...</span>');
          api('/api/documents/' + d.id + '/summarize', { method: 'POST' }).then(function (s) { resultBox($('#docOut'), '<div class="card">' + md(s.summary) + '<div class="muted small">Key terms: ' + esc(s.keywords.join(', ')) + ' (' + esc(s.mode) + ')</div></div>'); }).catch(fail);
        });
        $('[data-a=ask]', li).addEventListener('click', function () {
          resultBox($('#docOut'), '<form class="row" id="askForm"><input name="q" placeholder="Ask about ' + esc(d.filename) + '" required maxlength="500" aria-label="Question"><button class="btn primary" type="submit">Ask</button></form><div id="askOut"></div>');
          $('#askForm').addEventListener('submit', function (e) {
            e.preventDefault(); $('#askOut').innerHTML = '<span class="muted">Searching...</span>';
            api('/api/documents/' + d.id + '/ask', { method: 'POST', body: { question: e.target.q.value } }).then(function (a) {
              $('#askOut').innerHTML = '<div class="card">' + md(a.answer) + '<div class="muted small">' + esc(a.mode) + '</div></div>';
            }).catch(fail);
          });
        });
        $('[data-a=del]', li).addEventListener('click', function () { api('/api/documents/' + d.id, { method: 'DELETE' }).then(function () { $('#docOut').hidden = true; loadDocs(); }).catch(fail); });
        ul.appendChild(li);
      });
    }).catch(fail);
  }

  /* ------------------------------------------------------------ history */
  function loadHistory() {
    api('/api/conversations').then(function (r) {
      var q = ($('#historySearch').value || '').toLowerCase(), ul = $('#historyList'); ul.innerHTML = '';
      var items = r.items.filter(function (c) { return c.title.toLowerCase().indexOf(q) >= 0; });
      if (!items.length) return emptyLi(ul, q ? 'No conversations match.' : 'No conversations yet. Start one from Chat.');
      items.forEach(function (c) {
        var li = el('li', '', '<span><strong>' + esc(c.title) + '</strong><br><span class="muted small">' + esc(fmt(c.updated_at + 'Z')) + ' - ' + c.count + ' messages</span></span><span class="row"><button class="btn small" data-a="open">Open</button><button class="icon-btn" data-a="del" aria-label="Delete conversation"><svg class="ico"><use href="#i-trash"/></svg></button></span>');
        $('[data-a=open]', li).addEventListener('click', function () { openConversation(c.id); });
        $('[data-a=del]', li).addEventListener('click', function () { api('/api/conversations/' + c.id, { method: 'DELETE' }).then(function () { if (S.conv === c.id) { S.conv = null; welcome(); } loadHistory(); }).catch(fail); });
        ul.appendChild(li);
      });
    }).catch(fail);
  }

  /* ------------------------------------------------------------ settings */
  function fillSettings() {
    var f = $('#settingsForm'), s = S.settings;
    ['voice_engine', 'language', 'wake_word', 'city'].forEach(function (k) { f[k].value = s[k]; });
    ['voice_rate', 'voice_pitch', 'voice_volume'].forEach(function (k) { f[k].value = s[k]; });
    f.auto_speak.checked = !!s.auto_speak; f.continuous.checked = !!s.continuous;
    $('#o_rate').textContent = s.voice_rate; $('#o_pitch').textContent = s.voice_pitch; $('#o_vol').textContent = s.voice_volume;
  }
  function fillVoices() {
    var sel = $('#voiceSelect'); sel.innerHTML = '<option value="">System default</option>';
    var add = function (list, val, name) { list.forEach(function (v) { var o = el('option'); o.value = val(v); o.textContent = name(v); sel.appendChild(o); }); sel.value = S.settings.voice_name || ''; };
    if (S.settings.voice_engine === 'openai') {
      add(Voice.OPENAI_VOICES, function (v) { return v; }, function (v) { return v + ' (OpenAI)'; });
    } else if (S.settings.voice_engine === 'python') {
      api('/api/voice/voices').then(function (r) { add(r.items, function (v) { return v.id; }, function (v) { return v.name; }); }).catch(function () { /* unavailable */ });
    } else Voice.voices().then(function (list) { add(list, function (v) { return v.name; }, function (v) { return v.name + ' (' + v.lang + ')'; }); });
  }
  function loadSettings() {
    fillSettings(); fillVoices();
    api('/api/memory').then(function (r) {
      var ul = $('#memoryList'); ul.innerHTML = '';
      if (!r.items.length) return emptyLi(ul, 'Nothing yet. Say "my name is ..." or "remember that ...".');
      r.items.forEach(function (m) {
        var li = el('li', '', '<span><strong>' + esc(m.key.replace(/^fact \d+$/, 'note')) + '</strong>: ' + esc(m.value) + '</span><button class="icon-btn" aria-label="Forget"><svg class="ico"><use href="#i-trash"/></svg></button>');
        $('button', li).addEventListener('click', function () { api('/api/memory/' + m.id, { method: 'DELETE' }).then(loadSettings).catch(fail); });
        ul.appendChild(li);
      });
    }).catch(fail);
    var i = S.info, eng = Voice.engines(), rows = [['AI brain', i.agent ? 'OpenAI agent with real tools' : (i.ai_provider ? i.ai_provider + ' (no tool use)' : 'Offline engine: set OPENAI_API_KEY for Hindi/Hinglish and automation')],
      ['Speech recognition / voice in use', eng.stt + ' / ' + eng.tts], ['Browser automation (Playwright)', i.playwright ? 'installed' + (i.sites && i.sites.length ? ', sites: ' + i.sites.join(', ') : ', no SITE_* logins configured') : 'not installed'],
      ['Windows control', i.windows ? 'available' : 'only on Windows (this server is not Windows)'], ['Browser speech recognition', Voice.supported ? 'available' : 'not supported in this browser'],
      ['Python voice (this computer)', i.voice.python_tts ? 'speech available' + (i.voice.python_stt ? ', microphone available' : ', microphone package missing') : 'not installed'],
      ['Desktop automation', i.automation.allowed ? 'allowed' : i.automation.reason]];
    $('#statusList').innerHTML = rows.map(function (r) { return '<li><span>' + esc(r[0]) + '</span><span class="muted small">' + esc(r[1]) + '</span></li>'; }).join('');
  }
  function collectSettings() {
    var f = $('#settingsForm');
    return { voice_engine: f.voice_engine.value, voice_name: f.voice_name.value, voice_rate: parseFloat(f.voice_rate.value), voice_pitch: parseFloat(f.voice_pitch.value), voice_volume: parseFloat(f.voice_volume.value), language: f.language.value, auto_speak: f.auto_speak.checked, continuous: f.continuous.checked, wake_word: f.wake_word.value.trim(), city: f.city.value.trim() };
  }
  function saveSettings(patch) {
    return api('/api/settings', { method: 'PUT', body: patch }).then(function (s) { S.settings = s; Voice.configure(s, S.info); return s; });
  }

  /* ------------------------------------------------------------ boot */
  function bind() {
    $$('.nav button').forEach(function (b) { b.addEventListener('click', function () { showView(b.dataset.view); }); });
    $$('[data-go]').forEach(function (b) { b.addEventListener('click', function () { showView(b.dataset.go); }); });
    $('#menuBtn').addEventListener('click', function () { $('#sidebar').classList.add('open'); $('#scrim').classList.add('show'); });
    $('#scrim').addEventListener('click', closeSidebar);
    $('#composer').addEventListener('submit', function (e) { e.preventDefault(); var i = $('#chatInput'); var t = i.value; i.value = ''; send(t); });
    $('#miniComposer').addEventListener('submit', function (e) { e.preventDefault(); var i = $('#miniInput'); var t = i.value; i.value = ''; send(t); });
    $('#newChat').addEventListener('click', newChat);
    ['#micBtn', '#miniMic', '#topMic'].forEach(function (s) { wireMic($(s)); });
    $('#heroTalk').addEventListener('click', function () { showView('chat'); Voice.start(); });
    $('canvas.big').addEventListener('click', function () { showView('chat'); Voice.start(); });
    $('#fab').addEventListener('click', function () { var m = $('#mini'); m.hidden = !m.hidden; if (!m.hidden) $('#miniInput').focus(); });
    $('#miniClose').addEventListener('click', function () { $('#mini').hidden = true; });
    ['Hello', 'What\'s the weather?', 'Tell me the news', 'Add task review my notes', 'Open calculator'].forEach(function (t) {
      var b = el('button', 'chip'); b.type = 'button'; b.textContent = t; b.addEventListener('click', function () { send(t); }); $('#heroChips').appendChild(b);
    });
    document.addEventListener('themechange', function (e) { api('/api/settings', { method: 'PUT', body: { theme: e.detail } }).catch(function () { /* keep local theme */ }); });
    Voice.onChange = refreshVoiceUI; Voice.onError = function (m) { toast(m, 'error'); Voice.stop(); };
    Voice.onText = function (t) { return send(t, { voice: true }); }; Voice.api = api;
    Voice.drawWave($('#wave'));

    $('#taskForm').addEventListener('submit', function (e) {
      e.preventDefault(); var f = e.target, body = { title: f.title.value, priority: f.priority.value };
      if (f.due_date.value) body.due_date = f.due_date.value;
      api('/api/tasks', { method: 'POST', body: body }).then(function () { f.reset(); loadTasks(); }).catch(fail);
    });
    $$('#taskTabs button').forEach(function (b) { b.addEventListener('click', function () { $$('#taskTabs button').forEach(function (x) { x.classList.toggle('active', x === b); }); S.taskFilter = b.dataset.f; loadTasks(); }); });
    $('#noteForm').addEventListener('submit', function (e) {
      e.preventDefault(); var f = e.target, body = { title: f.title.value, content: f.content.value };
      api(S.editNote ? '/api/notes/' + S.editNote : '/api/notes', { method: S.editNote ? 'PATCH' : 'POST', body: body }).then(function () { resetNoteForm(); loadNotes(); }).catch(fail);
    });
    $('#noteCancel').addEventListener('click', resetNoteForm);
    $('#calPrev').addEventListener('click', function () { S.cal = new Date(S.cal.getFullYear(), S.cal.getMonth() - 1, 1); loadCalendar(); });
    $('#calNext').addEventListener('click', function () { S.cal = new Date(S.cal.getFullYear(), S.cal.getMonth() + 1, 1); loadCalendar(); });
    $('#eventForm').addEventListener('submit', function (e) {
      e.preventDefault(); var f = e.target;
      api('/api/events', { method: 'POST', body: { title: f.title.value, start: f.start.value, location: f.location.value } }).then(function () { f.title.value = ''; f.location.value = ''; toast('Event added.', 'ok'); loadCalendar(); }).catch(fail);
    });
    $('#reminderForm').addEventListener('submit', function (e) {
      e.preventDefault(); var f = e.target;
      api('/api/reminders', { method: 'POST', body: { title: f.title.value, remind_at: f.remind_at.value, kind: f.kind.value } }).then(function () { f.reset(); loadReminders(); if ('Notification' in window && Notification.permission === 'default') Notification.requestPermission(); }).catch(fail);
    });
    $('#docForm').addEventListener('submit', function (e) {
      e.preventDefault(); var fd = new FormData(e.target);
      api('/api/documents', { method: 'POST', form: fd }).then(function () { e.target.reset(); toast('Document uploaded.', 'ok'); loadDocs(); }).catch(fail);
    });
    $('#visionForm').addEventListener('submit', function (e) {
      e.preventDefault(); resultBox($('#visionOut'), '<span class="muted">Analyzing...</span>');
      api('/api/vision/analyze', { method: 'POST', form: new FormData(e.target) }).then(function (r) {
        var f = r.facts; resultBox($('#visionOut'), '<div class="card">' + md(r.description) + '<div class="muted small">' + esc(f.format + ' ' + f.width + 'x' + f.height + ', ' + f.orientation + ', ' + f.brightness + '. Colours: ' + f.dominant_colors.join(' ')) + ' (' + esc(r.mode) + ')</div></div>');
      }).catch(function (err) { $('#visionOut').hidden = true; fail(err); });
    });
    $('#historySearch').addEventListener('input', loadHistory);
    $('#clearHistory').addEventListener('click', function () { if (confirm('Delete all conversations?')) api('/api/conversations', { method: 'DELETE' }).then(function () { S.conv = null; welcome(); loadHistory(); }).catch(fail); });
    var sf = $('#settingsForm');
    ['voice_rate', 'voice_pitch', 'voice_volume'].forEach(function (k, i) { sf[k].addEventListener('input', function () { $(['#o_rate', '#o_pitch', '#o_vol'][i]).textContent = sf[k].value; }); });
    sf.voice_engine.addEventListener('change', function () { S.settings.voice_engine = sf.voice_engine.value; fillVoices(); });
    sf.addEventListener('submit', function (e) { e.preventDefault(); saveSettings(collectSettings()).then(function () { toast('Settings saved.', 'ok'); }).catch(fail); });
    $('#testVoice').addEventListener('click', function () { Voice.configure(Object.assign({}, S.settings, collectSettings()), S.info); Voice.speak('Hello, I am ' + S.bot + '. This is how I sound.'); });
    $('#pwForm').addEventListener('submit', function (e) {
      e.preventDefault(); api('/api/account/password', { method: 'POST', body: { current: e.target.current.value, new: e.target.new.value } }).then(function () { e.target.reset(); toast('Password updated.', 'ok'); }).catch(fail);
    });
    $('#alarmDismiss').addEventListener('click', function () { $('#alarmModal').hidden = true; Voice.cancel(); });
    $('#alarmSnooze').addEventListener('click', function () { if (S.alarm) api('/api/reminders/' + S.alarm.id + '/snooze', { method: 'POST', body: { minutes: 5 } }).then(function () { toast('Snoozed for 5 minutes.'); }).catch(fail); $('#alarmModal').hidden = true; Voice.cancel(); });
  }

  document.addEventListener('DOMContentLoaded', function () {
    bind();
    api('/api/bootstrap').then(function (b) {
      S.info = b; S.settings = b.settings; S.bot = b.bot_name;
      Voice.configure(b.settings, b);
      $('#aiPill').textContent = b.agent ? 'OpenAI agent' : (b.ai_provider ? 'AI: ' + b.ai_provider : 'Offline NLP');
      if (b.settings.continuous) toast(b.settings.wake_word ? 'Continuous mode is on. Press the microphone, then say "' + b.settings.wake_word + '" before a command.' : 'Continuous mode is on. Press the microphone and just talk.');
      welcome(); loadDashboard(); pollDue(); setInterval(pollDue, 15000);
    }).catch(fail);
  });
})();
