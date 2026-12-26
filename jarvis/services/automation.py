
"""Desktop automation with strict guard rails.

* Only applications on the APPS allow-list can be launched (fixed argv, shell=False).
* Folders/files must resolve inside allowed roots; files must have a safe extension.
* "Authorized commands" are admin-defined fixed argv lists - user text is never executed.
* Sensitive actions (open file, lock, shutdown, restart, run command) need explicit confirmation.
* Automation only works for requests coming straight from this machine (loopback).
"""
import ctypes
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from flask import current_app

from ..extensions import db
from ..models import AuditLog, AuthorizedCommand, PendingAction, get_setting, utcnow

IS_WIN, IS_MAC = sys.platform.startswith("win"), sys.platform == "darwin"
PLATFORM = "win" if IS_WIN else "mac" if IS_MAC else "linux"

# key -> (aliases, {platform: argv})   ("start" tokens on Windows are launched via cmd /c start)
APPS = {
    "notepad": (["notepad", "text editor"], {"win": ["notepad.exe"], "mac": ["open", "-a", "TextEdit"], "linux": ["gedit"]}),
    "calculator": (["calculator", "calc"], {"win": ["calc.exe"], "mac": ["open", "-a", "Calculator"], "linux": ["gnome-calculator"]}),
    "paint": (["paint", "mspaint"], {"win": ["mspaint.exe"], "mac": ["open", "-a", "Preview"], "linux": ["pinta"]}),
    "file explorer": (["file explorer", "explorer", "files", "file manager"], {"win": ["explorer.exe"], "mac": ["open", "-a", "Finder"], "linux": ["xdg-open", str(Path.home())]}),
    "task manager": (["task manager", "taskmgr"], {"win": ["taskmgr.exe"], "mac": ["open", "-a", "Activity Monitor"], "linux": ["gnome-system-monitor"]}),
    "chrome": (["chrome", "google chrome"], {"win": ["cmd", "/c", "start", "", "chrome"], "mac": ["open", "-a", "Google Chrome"], "linux": ["google-chrome"]}),
    "edge": (["edge", "microsoft edge"], {"win": ["cmd", "/c", "start", "", "msedge"], "mac": ["open", "-a", "Microsoft Edge"], "linux": ["microsoft-edge"]}),
    "firefox": (["firefox", "mozilla firefox"], {"win": ["cmd", "/c", "start", "", "firefox"], "mac": ["open", "-a", "Firefox"], "linux": ["firefox"]}),
    "vs code": (["vs code", "vscode", "visual studio code", "code"], {"win": ["cmd", "/c", "start", "", "code"], "mac": ["open", "-a", "Visual Studio Code"], "linux": ["code"]}),
    "word": (["word", "microsoft word", "ms word"], {"win": ["cmd", "/c", "start", "", "winword"], "mac": ["open", "-a", "Microsoft Word"], "linux": ["libreoffice", "--writer"]}),
    "excel": (["excel", "microsoft excel", "ms excel"], {"win": ["cmd", "/c", "start", "", "excel"], "mac": ["open", "-a", "Microsoft Excel"], "linux": ["libreoffice", "--calc"]}),
    "powerpoint": (["powerpoint", "microsoft powerpoint", "ppt"], {"win": ["cmd", "/c", "start", "", "powerpnt"], "mac": ["open", "-a", "Microsoft PowerPoint"], "linux": ["libreoffice", "--impress"]}),
    "spotify": (["spotify"], {"win": ["cmd", "/c", "start", "", "spotify"], "mac": ["open", "-a", "Spotify"], "linux": ["spotify"]}),
    "settings": (["settings", "system settings"], {"win": ["cmd", "/c", "start", "", "ms-settings:"], "mac": ["open", "-a", "System Settings"], "linux": ["gnome-control-center"]}),
}
SITES = {
    "youtube": "https://www.youtube.com/", "github": "https://github.com/", "stack overflow": "https://stackoverflow.com/",
    "linkedin": "https://www.linkedin.com/", "reddit": "https://www.reddit.com/", "wikipedia": "https://www.wikipedia.org/",
    "amazon": "https://www.amazon.in/", "netflix": "https://www.netflix.com/", "google": "https://www.google.com/",
    "google maps": "https://maps.google.com/", "maps": "https://maps.google.com/", "whatsapp web": "https://web.whatsapp.com/",
    "twitter": "https://x.com/", "x": "https://x.com/", "facebook": "https://www.facebook.com/", "instagram": "https://www.instagram.com/",
    "google drive": "https://drive.google.com/", "chatgpt": "https://chatgpt.com/", "updategadh": "https://updategadh.com/",
    "gmail": "https://mail.google.com/", "google calendar": "https://calendar.google.com/",
}
FOLDER_ALIASES = {"downloads": "Downloads", "documents": "Documents", "desktop": "Desktop", "pictures": "Pictures",
                  "photos": "Pictures", "music": "Music", "videos": "Videos"}
SAFE_EXT = {".pdf", ".txt", ".md", ".docx", ".xlsx", ".pptx", ".csv", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp3", ".mp4", ".wav"}
SENSITIVE = {"open_file", "lock", "shutdown", "restart", "run_command"}


def resolve_app(name):
    n = name.lower().strip()
    for key, (aliases, _) in APPS.items():
        if n == key or n in aliases:
            return key
    return None


def resolve_site(name):
    n = name.lower().strip()
    if n in SITES:
        return SITES[n]
    m = re.fullmatch(r"(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})(/\S*)?", n)
    if m:
        return "https://" + m.group(1) + (m.group(2) or "")
    return None


def allowed_roots():
    home = Path.home()
    roots = [home / v for v in set(FOLDER_ALIASES.values())]
    try:
        roots += [Path(p) for p in current_app.config.get("EXTRA_ALLOWED_FOLDERS", [])]
    except RuntimeError:
        pass
    return [r.resolve() for r in roots if r.exists()]


def _inside_allowed(path):
    p = Path(path).resolve()
    return any(p == r or r in p.parents for r in allowed_roots())


def resolve_folder(name):
    n = name.lower().strip()
    if n in FOLDER_ALIASES:
        p = Path.home() / FOLDER_ALIASES[n]
        return p if p.exists() else None
    for r in allowed_roots():
        if r.name.lower() == n:
            return r
    return None


def find_file(name, max_depth=3, max_entries=6000):
    """Search allowed roots for a file by name. Returns a Path or None."""
    name = name.strip().strip("\"'").lower()
    if not name or any(c in name for c in "\\/:*?<>|"):
        return None
    seen = 0
    for root in allowed_roots():
        base_depth = len(root.parts)
        for dirpath, dirs, files in os.walk(root):
            if len(Path(dirpath).parts) - base_depth >= max_depth:
                dirs[:] = []
            for f in files:
                seen += 1
                if seen > max_entries:
                    return None
                if f.lower() == name or (Path(f).stem.lower() == name and Path(f).suffix.lower() in SAFE_EXT):
                    p = Path(dirpath) / f
                    if p.suffix.lower() in SAFE_EXT and _inside_allowed(p):
                        return p
    return None


def check_permission(user, is_local):
    if get_setting("automation_enabled", "true") != "true":
        return False, "Desktop automation is switched off by the administrator."
    if current_app.config.get("LOCAL_AUTOMATION_ONLY", True) and not is_local:
        return False, "Desktop automation only works when Jarvis is opened on the computer it controls."
    if not (user.can_automate or user.is_admin):
        return False, "Your account doesn't have desktop automation permission. Ask an administrator."
    return True, ""


def _spawn(argv):
    try:
        subprocess.Popen(argv, shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, ""
    except FileNotFoundError:
        return False, "That program isn't installed or isn't on this computer's PATH."
    except OSError as exc:
        return False, f"The system refused to start it ({exc.__class__.__name__})."


def open_app(key):
    argv = APPS[key][1].get(PLATFORM)
    if not argv:
        return False, f"{key} isn't supported on this operating system."
    ok, err = _spawn(argv)
    return ok, (f"Opening {key}." if ok else err)


def open_path(path):
    path = str(path)
    try:
        if IS_WIN:
            os.startfile(path)  # noqa: S606 - path validated against allowed roots by callers
            return True, ""
        return _spawn(["open" if IS_MAC else "xdg-open", path])
    except OSError as exc:
        return False, f"I couldn't open it ({exc.__class__.__name__})."


def volume(direction):
    if IS_WIN:
        vk = {"up": 0xAF, "down": 0xAE, "mute": 0xAD}[direction]
        for _ in range(5 if direction != "mute" else 1):
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        return True, {"up": "Volume up.", "down": "Volume down.", "mute": "Toggled mute."}[direction]
    if IS_MAC:
        script = {"up": "set volume output volume ((output volume of (get volume settings)) + 10)",
                  "down": "set volume output volume ((output volume of (get volume settings)) - 10)",
                  "mute": "set volume output muted not (output muted of (get volume settings))"}[direction]
        return _spawn(["osascript", "-e", script])[0], "Done."
    arg = {"up": "5%+", "down": "5%-", "mute": "toggle"}[direction]
    return _spawn(["amixer", "-D", "pulse", "sset", "Master", arg])[0], "Done."


def screenshot():
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab()
    except Exception:
        return False, "Screenshots aren't supported in this environment."
    out = Path.home() / "Pictures" / "Jarvis"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
    img.save(path)
    return True, f"Screenshot saved to {path}"


def _power(kind):
    table = {
        "lock": {"win": None, "mac": ["pmset", "displaysleepnow"], "linux": ["loginctl", "lock-session"]},
        "shutdown": {"win": ["shutdown", "/s", "/t", "30"], "mac": ["osascript", "-e", 'tell app "System Events" to shut down'], "linux": ["systemctl", "poweroff"]},
        "restart": {"win": ["shutdown", "/r", "/t", "30"], "mac": ["osascript", "-e", 'tell app "System Events" to restart'], "linux": ["systemctl", "reboot"]},
        "cancel": {"win": ["shutdown", "/a"], "mac": None, "linux": ["shutdown", "-c"]},
    }
    if kind == "lock" and IS_WIN:
        return bool(ctypes.windll.user32.LockWorkStation()), "Locking the workstation."
    argv = table[kind][PLATFORM]
    if not argv:
        return False, "That isn't supported on this operating system."
    ok, err = _spawn(argv)
    msg = {"lock": "Locking your screen.", "shutdown": "Shutting down in 30 seconds. Say 'cancel shutdown' to abort.",
           "restart": "Restarting in 30 seconds. Say 'cancel shutdown' to abort.", "cancel": "Shutdown cancelled."}[kind]
    return ok, (msg if ok else err)


def run_authorized(name):
    cmd = AuthorizedCommand.query.filter(db.func.lower(AuthorizedCommand.name) == name.lower(), AuthorizedCommand.enabled.is_(True)).first()
    if not cmd:
        return False, f"'{name}' isn't an authorized command."
    try:
        res = subprocess.run(cmd.argv_list(), shell=False, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"The command failed ({exc.__class__.__name__})."
    out = (res.stdout or res.stderr or "(no output)").strip()
    return res.returncode == 0, out[:1500]


def run_action(action, payload):
    """Execute an already-approved action. Returns (ok, message)."""
    if action == "open_file":
        p = Path(payload["path"])
        if p.suffix.lower() not in SAFE_EXT or not p.exists() or not _inside_allowed(p):
            return False, "That file is outside the folders I'm allowed to use."
        ok, err = open_path(p)
        return ok, (f"Opening {p.name}." if ok else err)
    if action in ("lock", "shutdown", "restart", "cancel"):
        return _power(action)
    if action == "run_command":
        return run_authorized(payload["name"])
    return False, "Unknown action."


def create_pending(user_id, action, payload, label):
    PendingAction.query.filter_by(user_id=user_id, status="pending").update({"status": "cancelled"})
    p = PendingAction(user_id=user_id, action=action, payload=json.dumps(payload), label=label)
    db.session.add(p)
    db.session.commit()
    return p


def latest_pending(user_id):
    p = PendingAction.query.filter_by(user_id=user_id, status="pending").order_by(PendingAction.id.desc()).first()
    if p and p.expires_at < utcnow():
        p.status = "expired"
        db.session.commit()
        return None
    return p


def resolve_pending(p, approve, user, is_local):
    if not approve:
        p.status = "cancelled"
        db.session.commit()
        return "Cancelled. Nothing was changed."
    ok, why = check_permission(user, is_local)
    if not ok:
        p.status = "cancelled"
        db.session.commit()
        return why
    p.status = "done"
    db.session.commit()
    ok, msg = run_action(p.action, p.payload_dict())
    AuditLog.add(user.id, p.action, p.label, ok)
    return msg
