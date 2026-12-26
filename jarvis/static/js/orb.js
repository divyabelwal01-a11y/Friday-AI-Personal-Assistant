
(function () {
  'use strict';
  var S = { state: 'idle', level: 0 };
  var orbs = [];
  var SPEED = { idle: 1, listening: 1.8, thinking: 3.4, speaking: 2.2 };

  function css(name, fallback) {
    var v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }
  function rgba(hex, a) {
    var h = hex.replace('#', '');
    if (h.length === 3) h = h.split('').map(function (x) { return x + x; }).join('');
    var n = parseInt(h, 16);
    return 'rgba(' + (n >> 16 & 255) + ',' + (n >> 8 & 255) + ',' + (n & 255) + ',' + a + ')';
  }
  function amplitude(t) {
    if (S.state === 'listening') return Math.min(1, 0.12 + S.level);
    if (S.state === 'speaking') return 0.35 + 0.25 * Math.sin(t / 110);
    if (S.state === 'thinking') return 0.25 + 0.1 * Math.sin(t / 200);
    return 0.06 + 0.04 * Math.sin(t / 700);
  }
  function draw(o, t) {
    var c = o.c, ctx = o.ctx, w = c.width, h = c.height, cx = w / 2, cy = h / 2, r = Math.min(w, h) / 2 - 1;
    ctx.clearRect(0, 0, w, h);
    var a = css('--accent', '#22d3ee'), b = css('--accent2', '#3b82f6'), amp = amplitude(t), sp = SPEED[S.state] || 1;
    var g = ctx.createRadialGradient(cx, cy, r * 0.05, cx, cy, r);
    g.addColorStop(0, rgba(a, 0.55 + amp * 0.4)); g.addColorStop(0.45, rgba(b, 0.16 + amp * 0.25)); g.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill();
    var rings = [[0.86, [4, 10], 1, a], [0.7, [2, 6], -1.4, b], [0.54, [14, 8], 2, a], [0.38, [3, 5], -2.2, b]];
    rings.forEach(function (rg, i) {
      ctx.save(); ctx.translate(cx, cy); ctx.rotate(t / 1000 * sp * rg[2] * 0.5);
      ctx.strokeStyle = rg[3]; ctx.globalAlpha = 0.85; ctx.lineWidth = Math.max(1, r * 0.028);
      ctx.setLineDash(rg[1].map(function (d) { return d * r / 60; }));
      ctx.beginPath(); ctx.arc(0, 0, r * rg[0] * (1 + amp * 0.05 * (i + 1)), 0, Math.PI * 2); ctx.stroke(); ctx.restore();
    });
    for (var i = 0; i < 14; i++) {
      var ang = t / 1500 * sp * (i % 2 ? 1 : -1) + i * 0.45, rad = r * (0.3 + 0.55 * ((i * 37) % 100) / 100);
      ctx.fillStyle = rgba(i % 2 ? a : b, 0.8);
      ctx.beginPath(); ctx.arc(cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad, Math.max(1, r * 0.02), 0, Math.PI * 2); ctx.fill();
    }
    var core = ctx.createRadialGradient(cx, cy, 0, cx, cy, r * (0.2 + amp * 0.12));
    core.addColorStop(0, '#ffffff'); core.addColorStop(0.35, rgba(a, 0.95)); core.addColorStop(1, rgba(b, 0));
    ctx.fillStyle = core; ctx.beginPath(); ctx.arc(cx, cy, r * (0.24 + amp * 0.12), 0, Math.PI * 2); ctx.fill();
  }
  function frame(t) {
    orbs.forEach(function (o) { if (o.c.offsetParent !== null) draw(o, t); });
    requestAnimationFrame(frame);
  }
  function attach(c) {
    if (c.__orb) return;
    c.__orb = true; orbs.push({ c: c, ctx: c.getContext('2d') });
  }
  window.JarvisOrb = {
    attach: attach,
    setState: function (s) { S.state = s; document.dispatchEvent(new CustomEvent('orbstate', { detail: s })); },
    setLevel: function (v) { S.level = v; },
    get state() { return S.state; }
  };
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('canvas[data-orb]').forEach(attach);
    requestAnimationFrame(frame);
  });
})();
