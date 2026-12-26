
"""Real Windows control without Flask dependencies: drives, path search, File Explorer, windows,
Start-Menu apps, browsers and screenshots. Every launcher verifies that a window actually appeared."""
import ctypes
import os
import re
import string
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

IS_WIN = sys.platform.startswith("win")
SKIP_DIRS = {"$recycle.bin", "system volume information", "windows", "program files", "program files (x86)", "programdata",
             "appdata", "node_modules", ".git", "__pycache__", ".venv", "venv", "site-packages", "$windows.~bt", "recovery"}
SAFE_EXT = {".pdf", ".txt", ".md", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".csv", ".rtf", ".odt", ".png", ".jpg",
            ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".mp3", ".wav", ".m4a", ".mp4", ".mkv", ".avi", ".mov", ".zip",
            ".py", ".js", ".json", ".html", ".css", ".log", ".ipynb"}
BROWSERS = {"chrome": ("chrome.exe", "Google Chrome"), "edge": ("msedge.exe", "Edge"), "firefox": ("firefox.exe", "Firefox")}

if IS_WIN:
    from ctypes import wintypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # correct screenshot size on scaled displays
    except Exception:
        pass


# ------------------------------------------------------------------ drives and paths
def list_drives():
    out = []
    if IS_WIN:
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        kinds = {2: "removable", 3: "fixed", 4: "network", 5: "cd-rom", 6: "ram disk"}
        for i, letter in enumerate(string.ascii_uppercase):
            if mask >> i & 1:
                root = f"{letter}:\\"
                kind = kinds.get(ctypes.windll.kernel32.GetDriveTypeW(root), "unknown")
                info = {"letter": letter, "path": root, "type": kind}
                try:
                    import shutil
                    u = shutil.disk_usage(root)
                    info.update(free_gb=round(u.free / 1e9, 1), total_gb=round(u.total / 1e9, 1))
                except OSError:
                    pass
                out.append(info)
    else:
        out.append({"letter": "/", "path": "/", "type": "fixed"})
    return out


def drive_root(text):
    """'d', 'D drive', 'd:', 'D:\\' -> 'D:\\' (or None)."""
    m = re.match(r"^\s*([A-Za-z])\s*(?::\\?|\s+drive)?\s*$", text or "")
    return f"{m.group(1).upper()}:\\" if m else None


def _skip(name):
    return name.lower() in SKIP_DIRS


def search(name, roots, kind="folder", max_depth=4, limit=8, budget=8.0):
    """Breadth-first search for a folder/file by name. Exact matches rank above partial ones."""
    want = name.strip().strip("\"'").lower()
    if not want:
        return []
    deadline, found, level = time.time() + budget, [], [(Path(r), 0) for r in roots]
    while level and time.time() < deadline:
        nxt = []
        for base, depth in level:
            try:
                entries = list(os.scandir(base))
            except OSError:
                continue
            for e in entries:
                try:
                    is_dir = e.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                n = e.name.lower()
                stem = Path(e.name).stem.lower()
                hit = n == want or (not is_dir and stem == want)
                part = want in n
                if (hit or part) and ((is_dir and kind in ("folder", "any")) or (not is_dir and kind in ("file", "any") and Path(e.name).suffix.lower() in SAFE_EXT)):
                    found.append((0 if hit else 1, depth, len(e.name), e.path, is_dir))
                if is_dir and depth < max_depth and not _skip(e.name):
                    nxt.append((Path(e.path), depth + 1))
        level = nxt
        if sum(1 for f in found if f[0] == 0) >= limit:
            break
    found.sort()
    return [{"path": p, "type": "folder" if d else "file", "exact": r == 0} for r, _, _, p, d in found[:limit]]


def fixed_roots(drive=None):
    if drive:
        root = drive_root(drive)
        return [root] if root and os.path.exists(root) else []
    if IS_WIN:
        return [d["path"] for d in list_drives() if d["type"] == "fixed"]
    return [str(Path.home())]


def resolve_location(drive=None, path=None, name=None, kind="any", allow_all=True, extra_roots=()):
    """Work out which existing folder/file the user means. Returns {'path','type','candidates'} or {'error'}."""
    root = drive_root(drive) if drive else None
    if drive and not root:
        return {"error": f"'{drive}' is not a valid drive letter."}
    if path:
        p = os.path.expandvars(os.path.expanduser(str(path).strip().strip("\"'")))
        if p.startswith("\\\\"):
            return {"error": "Network (UNC) paths are not allowed."}
        if root and not re.match(r"^[A-Za-z]:", p):
            p = os.path.join(root, p.lstrip("\\/"))
        elif re.fullmatch(r"[A-Za-z]:", p):
            p += "\\"
        if os.path.exists(p):
            return {"path": os.path.normpath(p), "type": "folder" if os.path.isdir(p) else "file", "candidates": []}
        name = name or os.path.basename(p.rstrip("\\/"))
        parent = os.path.dirname(p.rstrip("\\/"))
        root = (os.path.splitdrive(p)[0] + "\\") if os.path.splitdrive(p)[0] else root
    if not name:
        if root and os.path.exists(root):
            return {"path": root, "type": "folder", "candidates": []}
        return {"error": "Tell me which drive, folder or file to open."}
    roots = [root] if root else (list(fixed_roots()) + [str(Path.home())])
    if not allow_all:
        roots = list(extra_roots)
    hits = search(name, roots, kind="folder" if kind == "folder" else kind)
    if not hits:
        where = f"on drive {root[0]}" if root else "on your drives"
        return {"error": f"I couldn't find '{name}' {where}."}
    best = hits[0]
    return {"path": best["path"], "type": best["type"], "candidates": [h["path"] for h in hits[1:5]]}


# ------------------------------------------------------------------ windows
def list_windows():
    """[(hwnd, title, class_name)] for visible top-level windows."""
    if not IS_WIN:
        return []
    res = []
    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf, cls = ctypes.create_unicode_buffer(n + 1), ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                user32.GetClassNameW(hwnd, cls, 256)
                res.append((int(hwnd), buf.value, cls.value))
        return True

    user32.EnumWindows(proc(cb), 0)
    return res


def bring_to_front(hwnd):
    if not IS_WIN:
        return
    u = ctypes.windll.user32
    u.keybd_event(0x12, 0, 0, 0)  # tapping ALT lets SetForegroundWindow succeed
    u.keybd_event(0x12, 0, 2, 0)
    u.ShowWindow(hwnd, 9)
    u.SetForegroundWindow(hwnd)


def close_window(hwnd):
    if IS_WIN:
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE


def wait_window(match, before=(), timeout=8.0):
    """Wait for a window whose (title, class) satisfies match. Returns (hwnd, 'new'|'existing') or (None, None)."""
    end = time.time() + timeout
    while time.time() < end:
        wins = [(h, t, c) for h, t, c in list_windows() if match(t, c)]
        new = [w for w in wins if w[0] not in before]
        if new:
            return new[0][0], "new"
        if wins and time.time() > end - timeout + 1.5:
            return wins[0][0], "existing"
        time.sleep(0.25)
    return None, None


def _verdict(hwnd, state, what):
    if hwnd is None:
        return {"ok": False, "verified": False, "message": f"I started {what}, but I could not confirm that its window appeared."}
    bring_to_front(hwnd)
    note = "opened" if state == "new" else "was already open, so I brought it to the front"
    return {"ok": True, "verified": True, "message": f"{what} {note} (window confirmed)."}


def _spawn(argv):
    try:
        return subprocess.Popen(argv, shell=False, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL), None
    except FileNotFoundError:
        return None, "That program is not installed or not on the PATH."
    except OSError as exc:
        return None, f"Windows refused to start it ({exc.__class__.__name__})."


# ------------------------------------------------------------------ apps
def start_menu_apps():
    dirs = [Path(os.environ.get("ProgramData", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
    out = {}
    for d in dirs:
        if d.exists():
            for p in d.rglob("*.lnk"):
                out.setdefault(p.stem.lower(), p)
    return out


def find_start_menu_app(name):
    n = name.lower().strip()
    apps = start_menu_apps()
    if n in apps:
        return apps[n], []
    ranked = sorted((len(k), k) for k in apps if k.startswith(n)) or sorted((len(k), k) for k in apps if n in k)
    return (apps[ranked[0][1]], [k for _, k in ranked[1:4]]) if ranked else (None, difflib_close(n, list(apps)))


def difflib_close(n, names):
    import difflib
    return difflib.get_close_matches(n, names, n=3, cutoff=0.5)


def launch(argv, hints, what):
    """Start a program and confirm a window containing one of `hints` appeared."""
    before = {h for h, _, _ in list_windows()}
    proc, err = _spawn(argv)
    if err:
        return {"ok": False, "message": err}
    if not IS_WIN:
        time.sleep(1)
        return {"ok": proc.poll() in (None, 0), "verified": False, "message": f"Started {what} (window verification is Windows-only)."}
    hints = [h.lower() for h in hints]
    hwnd, state = wait_window(lambda t, c: any(h in t.lower() for h in hints), before)
    return _verdict(hwnd, state, what)


def launch_shortcut(path, what):
    before = {h for h, _, _ in list_windows()}
    try:
        os.startfile(str(path))  # type: ignore[attr-defined]
    except (OSError, AttributeError) as exc:
        return {"ok": False, "message": f"Could not start {what}: {exc}"}
    words = [w for w in re.split(r"\W+", Path(path).stem.lower()) if len(w) > 2]
    hwnd, state = wait_window(lambda t, c: any(w in t.lower() for w in words), before, timeout=10)
    return _verdict(hwnd, state, what)


# ------------------------------------------------------------------ explorer, browsers, screenshots
def explorer_open(path):
    """Open a folder (or select a file) in File Explorer and verify the Explorer window."""
    p = os.path.normpath(str(path))
    if not IS_WIN:
        proc, err = _spawn(["xdg-open", p])
        return {"ok": err is None, "verified": False, "message": err or f"Opened {p} (verification is Windows-only)."}
    before = {h for h, _, _ in list_windows()}
    is_dir = os.path.isdir(p)
    proc, err = _spawn(["explorer.exe", p] if is_dir else ["explorer.exe", "/select,", p])
    if err:
        return {"ok": False, "message": err}
    title = os.path.basename(p.rstrip("\\")) if is_dir else os.path.basename(os.path.dirname(p))
    drive_tag = f"({p[0].upper()}:)" if len(p) <= 3 else None

    def match(t, c):
        return c == "CabinetWClass" and (t.lower() == title.lower() or (drive_tag and drive_tag in t))

    hwnd, state = wait_window(match, before, timeout=8)
    res = _verdict(hwnd, state, f"File Explorer at {p}")
    if hwnd is None:
        res["message"] = f"I asked File Explorer to open {p}, but I could not see that window appear."
    return res


def _app_path(exe):
    if not IS_WIN:
        return None
    try:
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                    v = winreg.QueryValue(k, None)
                    if v and os.path.exists(v):
                        return v
            except OSError:
                continue
    except ImportError:
        pass
    return None


def open_url(url, browser="chrome"):
    if not re.match(r"^https?://", url, re.I):
        return {"ok": False, "message": "Only http and https addresses can be opened."}
    exe, hint = BROWSERS.get(browser, (None, None))
    path = _app_path(exe) if exe else None
    if browser == "default" or not path:
        before = {h for h, _, _ in list_windows()}
        ok = webbrowser.open(url)
        if not ok:
            return {"ok": False, "verified": False, "message": "The default browser could not be opened."}
        if not IS_WIN:
            return {"ok": True, "verified": False, "message": "The default browser accepted the request, but its window could not be verified on this operating system."}
        browser_titles = ("chrome", "edge", "firefox", "brave", "opera")
        browser_classes = ("chrome_widgetwin", "mozillawindowclass")
        hwnd, state = wait_window(
            lambda title, cls: any(name in title.lower() for name in browser_titles)
            or any(name in cls.lower() for name in browser_classes),
            before,
        )
        if hwnd is None:
            return {"ok": False, "verified": False, "message": "I asked the default browser to open the website, but could not confirm that its window appeared."}
        return _verdict(hwnd, state, "The website in the default browser")
    res = launch([path, url], [hint], f"{hint} with {url}")
    if res.get("verified"):
        res["message"] = f"{hint} is open with {url} (window confirmed; the page itself loads inside the browser)."
    return res


def screenshot(folder=None):
    try:
        from PIL import ImageGrab
        img = ImageGrab.grab(all_screens=True) if IS_WIN else ImageGrab.grab()
    except Exception as exc:
        return {"ok": False, "message": f"Screenshot failed: {exc.__class__.__name__}."}
    out = Path(folder) if folder else Path.home() / "Pictures" / "Jarvis"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
    img.save(path)
    size = path.stat().st_size if path.exists() else 0
    if size < 1000:
        return {"ok": False, "message": "The screenshot file came out empty."}
    return {"ok": True, "verified": True, "path": str(path), "width": img.width, "height": img.height,
            "message": f"Screenshot saved to {path} ({img.width}x{img.height}, {size // 1024} KB)."}
