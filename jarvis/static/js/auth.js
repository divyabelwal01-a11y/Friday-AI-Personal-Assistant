
document.addEventListener('DOMContentLoaded', function () {
  var c = document.getElementById('authOrb');
  if (c && window.JarvisOrb) { c.setAttribute('data-orb', ''); window.JarvisOrb.attach(c); }
});
