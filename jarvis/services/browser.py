
"""Real browser automation with Playwright.

* One persistent, visible Chrome window (own profile folder, so cookies/logins survive restarts).
* All Playwright calls run on one dedicated worker thread (Playwright's sync API is thread-bound).
* Elements are addressed by numbers from browser_snapshot(); risky clicks need the user's confirmation.
* Site logins read credentials from environment variables (SITE_<KEY>_URL / _USER / _PASS) and never return them.
"""
import importlib.util
import os
import queue
import re
import threading
import time
from concurrent.futures import Future
from datetime import datetime
from pathlib import Path

PROFILE_DIR = Path(os.getenv("JARVIS_BROWSER_PROFILE", Path(__file__).resolve().parents[2] / "instance" / "browser_profile"))
RISKY = re.compile(r"\b(submit|send|save|confirm|pay|buy|purchase|order|checkout|delete|remove|post|publish|apply|attendance|"
                   r"check[\s-]?in|check[\s-]?out|punch|clock[\s-]?(in|out)|approve|reject|transfer|book|register|subscribe|"
                   r"unsubscribe|cancel|finish|complete|mark|update|create|add)\b|उपस्थिति|हाज़िरी|जमा|भेजें|हटाएं", re.I)

SNAPSHOT_JS = """() => {
  const sel = 'a[href],button,input:not([type=hidden]),select,textarea,[role=button],[role=link],[role=checkbox],[role=tab],[role=menuitem],[onclick]';
  const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !e.disabled; };
  document.querySelectorAll('[data-jv]').forEach(e => e.removeAttribute('data-jv'));
  const els = [...document.querySelectorAll(sel)].filter(vis).slice(0, 80);
  return els.map((e, i) => { e.setAttribute('data-jv', i);
    return {id: i, tag: e.tagName.toLowerCase(), type: e.type || '', role: e.getAttribute('role') || '',
      text: (e.innerText || e.value || '').trim().replace(/\\s+/g, ' ').slice(0, 70),
      label: (e.getAttribute('aria-label') || e.placeholder || e.name || e.id || e.title || '').slice(0, 50),
      href: e.href ? e.href.slice(0, 90) : '', value: (e.type === 'password' ? '' : (e.value || '')).toString().slice(0, 40),
      checked: !!e.checked}; });
}"""


def available():
    return importlib.util.find_spec("playwright") is not None


def is_risky(info, extra=""):
    """True when clicking this element is likely to submit or change data."""
    if (info.get("type") or "").lower() == "submit":
        return True
    blob = " ".join(str(info.get(k, "")) for k in ("text", "label", "value")) + " " + extra
    return bool(RISKY.search(blob))


def site_config(key):
    k = re.sub(r"\W", "_", key).upper()
    return {"url": os.getenv(f"SITE_{k}_URL"), "user": os.getenv(f"SITE_{k}_USER"), "password": os.getenv(f"SITE_{k}_PASS"),
            "user_sel": os.getenv(f"SITE_{k}_USER_SELECTOR"), "pass_sel": os.getenv(f"SITE_{k}_PASS_SELECTOR"),
            "submit_sel": os.getenv(f"SITE_{k}_SUBMIT_SELECTOR")}


def configured_sites():
    return sorted(m.group(1).lower() for k in os.environ if (m := re.fullmatch(r"SITE_(\w+?)_URL", k)))


class _Worker(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="jarvis-browser")
        self.q, self.pw, self.ctx, self.page = queue.Queue(), None, None, None
        self.start()

    def run(self):
        while True:
            fut, fn, args = self.q.get()
            try:
                fut.set_result(fn(self, *args))
            except BaseException as exc:  # noqa: BLE001 - relayed to the caller
                fut.set_exception(exc)

    def call(self, fn, *args, timeout=90):
        fut = Future()
        self.q.put((fut, fn, args))
        return fut.result(timeout=timeout)


_worker = None
_lock = threading.Lock()


def _w():
    global _worker
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = _Worker()
        return _worker


def _ensure(w):
    """Return the active page, starting (or restarting) the browser when needed."""
    if w.ctx is not None:
        try:
            pages = [p for p in w.ctx.pages if not p.is_closed()]
            if pages:
                if w.page is None or w.page.is_closed():
                    w.page = pages[-1]
                return w.page
            w.page = w.ctx.new_page()
            return w.page
        except Exception:  # browser window was closed by the user
            w.ctx = None
    from playwright.sync_api import sync_playwright
    if w.pw is None:
        w.pw = sync_playwright().start()
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    opts = dict(user_data_dir=str(PROFILE_DIR), headless=os.getenv("JARVIS_BROWSER_HEADLESS", "false").lower() in ("1", "true", "yes"),
                no_viewport=True, args=["--start-maximized"], accept_downloads=True)
    channel = os.getenv("BROWSER_CHANNEL", "chrome")
    try:
        w.ctx = w.pw.chromium.launch_persistent_context(channel=channel, **opts) if channel else w.pw.chromium.launch_persistent_context(**opts)
    except Exception:
        w.ctx = w.pw.chromium.launch_persistent_context(**opts)  # fall back to Playwright's bundled Chromium
    w.ctx.on("page", lambda p: setattr(w, "page", p))
    w.page = w.ctx.pages[0] if w.ctx.pages else w.ctx.new_page()
    return w.page


def _state(page):
    try:
        return {"url": page.url, "title": page.title()}
    except Exception:
        return {"url": page.url, "title": ""}


def _settle(page, ms=4000):
    try:
        page.wait_for_load_state("domcontentloaded", timeout=ms)
    except Exception:
        pass
    try:
        page.wait_for_load_state("networkidle", timeout=1500)
    except Exception:
        pass


def _text(page, n):
    try:
        return re.sub(r"\n{3,}", "\n\n", page.inner_text("body", timeout=3000)).strip()[:n]
    except Exception:
        return ""


def _err(exc):
    msg = str(exc).splitlines()[0][:220]
    if "Timeout" in msg:
        return "The page or element did not respond in time. " + msg
    return msg


def _wrap(fn):
    def run(*args):
        try:
            return _w().call(fn, *args)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "message": "Browser action failed: " + _err(exc)}
    return run


# ------------------------------------------------------------------ actions (executed on the worker thread)
def _open(w, target):
    cfg = site_config(target)
    url = cfg["url"] or target.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    page = _ensure(w)
    page.goto(url, wait_until="domcontentloaded", timeout=30000)
    _settle(page)
    return {"ok": True, **_state(page), "message": f"Opened {page.url} (title: {page.title() or 'untitled'})."}


def _snapshot(w):
    page = _ensure(w)
    _settle(page, 1500)
    els = page.evaluate(SNAPSHOT_JS)
    return {"ok": True, **_state(page), "text": _text(page, 700), "elements": els,
            "message": f"{len(els)} interactive elements on '{page.title()}'."}


def _loc(page, element_id):
    return page.locator(f'[data-jv="{int(element_id)}"]').first


def _info(page, element_id):
    return page.evaluate("""id => { const e = document.querySelector('[data-jv="'+id+'"]'); if (!e) return null;
      return {tag: e.tagName.toLowerCase(), type: e.type || '', text: (e.innerText || e.value || '').trim().slice(0, 70),
              label: (e.getAttribute('aria-label') || e.title || e.name || '').slice(0, 50),
              form: e.form ? [...e.form.querySelectorAll('button,input[type=submit]')].map(b => (b.innerText || b.value || '')).join(' ') : ''}; }""", int(element_id))


def _click(w, element_id, confirmed):
    page = _ensure(w)
    info = _info(page, element_id)
    if info is None:
        return {"ok": False, "message": "That element number is no longer on the page. Call browser_snapshot again."}
    if not confirmed and is_risky(info):
        return {"needs_confirmation": True, "describe": f"click the {info['tag']} '{info['text'] or info['label']}' on {page.url}"}
    before = page.url
    _loc(page, element_id).click(timeout=8000)
    _settle(page)
    st = _state(page)
    return {"ok": True, **st, "navigated": st["url"] != before, "text": _text(page, 500),
            "message": f"Clicked '{info['text'] or info['label']}'. Page is now '{st['title']}' ({st['url']})."}


def _fill(w, element_id, text):
    page = _ensure(w)
    loc = _loc(page, element_id)
    loc.fill(text, timeout=8000)
    typ = loc.get_attribute("type") or ""
    got = loc.input_value(timeout=3000)
    ok = (len(got) == len(text)) if typ == "password" else (got == text)
    return {"ok": ok, "verified": ok, "message": "Filled the field and verified its value." if ok else "I typed the text but the field did not keep it."}


def _select(w, element_id, value):
    page = _ensure(w)
    loc = _loc(page, element_id)
    try:
        loc.select_option(label=value, timeout=5000)
    except Exception:
        loc.select_option(value=value, timeout=5000)
    chosen = loc.evaluate("e => e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : ''")
    return {"ok": True, "selected": chosen, "message": f"Selected '{chosen}'."}


def _press(w, key, confirmed):
    page = _ensure(w)
    if key.lower() == "enter" and not confirmed:
        form_text = page.evaluate("() => { const f = document.activeElement && document.activeElement.form; return f ? [...f.querySelectorAll('button,input[type=submit]')].map(b => b.innerText || b.value || '').join(' ') : ''; }")
        if form_text and RISKY.search(form_text):
            return {"needs_confirmation": True, "describe": f"press Enter to submit a form ({form_text.strip()[:60]}) on {page.url}"}
    before = page.url
    page.keyboard.press(key)
    _settle(page, 2500)
    return {"ok": True, **_state(page), "navigated": page.url != before, "message": f"Pressed {key}."}


def _scroll(w, direction):
    page = _ensure(w)
    js = {"down": "window.scrollBy(0, innerHeight*0.8)", "up": "window.scrollBy(0, -innerHeight*0.8)",
          "top": "window.scrollTo(0, 0)", "bottom": "window.scrollTo(0, document.body.scrollHeight)"}[direction]
    page.evaluate(js)
    return {"ok": True, "message": f"Scrolled {direction}."}


def _read(w):
    page = _ensure(w)
    return {"ok": True, **_state(page), "text": _text(page, 4000), "message": "Read the page."}


def _wait(w, seconds):
    time.sleep(max(0, min(float(seconds), 10)))
    return {"ok": True, "message": f"Waited {seconds} seconds."}


def _login(w, site):
    cfg = site_config(site)
    if not (cfg["url"] and cfg["user"] and cfg["password"]):
        return {"ok": False, "message": f"No login configured for '{site}'. Add SITE_{site.upper()}_URL, _USER and _PASS to .env."}
    page = _ensure(w)
    page.goto(cfg["url"], wait_until="domcontentloaded", timeout=30000)
    _settle(page)
    pw = page.locator(cfg["pass_sel"] or "input[type=password]:visible").first
    user_sel = cfg["user_sel"] or "input:visible:not([type=password]):not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]):not([type=button])"
    if pw.count() == 0:  # two-step logins: username first, then the password page
        page.locator(user_sel).first.fill(cfg["user"], timeout=8000)
        _submit_login(page, cfg)
        _settle(page)
        pw = page.locator(cfg["pass_sel"] or "input[type=password]:visible").first
        if pw.count() == 0:
            return {"ok": False, "message": "I could not find a password field on the login page."}
    else:
        page.locator(user_sel).first.fill(cfg["user"], timeout=8000)
    pw.fill(cfg["password"], timeout=8000)
    _submit_login(page, cfg)
    _settle(page, 8000)
    still = page.locator("input[type=password]:visible").count() > 0
    alert = _text(page, 300) if still else ""
    if still:
        return {"ok": False, "message": "I submitted the login but the password field is still showing. The credentials may be wrong, or the site needs a captcha/2FA code.", "page_text": alert, **_state(page)}
    return {"ok": True, "verified": True, **_state(page), "message": f"Logged in to {site}. The page is now '{page.title()}'."}


def _submit_login(page, cfg):
    if cfg["submit_sel"]:
        page.locator(cfg["submit_sel"]).first.click(timeout=8000)
        return
    btn = page.locator("button[type=submit]:visible, input[type=submit]:visible").first
    if btn.count() == 0:
        btn = page.get_by_role("button", name=re.compile(r"log ?in|sign ?in|next|continue|submit|login", re.I)).first
    if btn.count():
        btn.click(timeout=8000)
    else:
        page.keyboard.press("Enter")


def _shot(w):
    page = _ensure(w)
    out = Path.home() / "Pictures" / "Jarvis"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"browser_{datetime.now():%Y%m%d_%H%M%S}.png"
    page.screenshot(path=str(path))
    ok = path.exists() and path.stat().st_size > 500
    return {"ok": ok, "path": str(path), "message": f"Saved browser screenshot to {path}." if ok else "Screenshot file is empty."}


def _close(w):
    if w.ctx is not None:
        try:
            w.ctx.close()
        except Exception:
            pass
    w.ctx = w.page = None
    return {"ok": True, "message": "Browser closed."}


open_url = _wrap(_open)
snapshot = _wrap(_snapshot)
click = _wrap(_click)
fill = _wrap(_fill)
select = _wrap(_select)
press = _wrap(_press)
scroll = _wrap(_scroll)
read_page = _wrap(_read)
wait = _wrap(_wait)
login = _wrap(_login)
screenshot = _wrap(_shot)
close = _wrap(_close)
