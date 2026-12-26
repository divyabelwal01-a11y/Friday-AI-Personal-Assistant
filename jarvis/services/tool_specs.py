
"""OpenAI function-calling schemas for everything Jarvis can actually do. Pure data, no side effects."""


def _t(name, description, props=None, required=None):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": props or {}, "required": required or []}}}


S = {"type": "string"}
TOOLS = [
    # ---- Windows control
    _t("open_application", "Launch an installed desktop application (Notepad, Calculator, Chrome, Word, VS Code, ...). Verifies that a window appeared.",
       {"name": {**S, "description": "App name, e.g. 'notepad', 'chrome', 'vs code', 'file explorer'."}}, ["name"]),
    _t("open_location", "Open a drive, folder or file in Windows File Explorer. Give drive and/or path and/or a name to search for. Opening a folder already opens File Explorer, so do not also call open_application for Explorer.",
       {"drive": {**S, "description": "Drive letter such as 'D'."}, "path": {**S, "description": "Full or drive-relative path, e.g. 'D:\\\\Projects\\\\Python'."},
        "name": {**S, "description": "Folder or file name to search for when the exact path is unknown."},
        "kind": {"type": "string", "enum": ["folder", "file", "any"]}}),
    _t("find_paths", "Search drives for folders or files by name without opening them.",
       {"name": S, "drive": S, "kind": {"type": "string", "enum": ["folder", "file", "any"]}}, ["name"]),
    _t("list_drives", "List the drives on this computer with free space."),
    _t("list_open_windows", "List the titles of windows that are currently open."),
    _t("take_screenshot", "Capture the whole screen and save it as a PNG file. Returns the file path."),
    _t("open_website", "Open a URL in the real browser on this computer.",
       {"url": S, "browser": {"type": "string", "enum": ["chrome", "edge", "firefox", "default"]}}, ["url"]),
    _t("play_youtube", "Search YouTube and open the best matching video in the browser.", {"query": S}, ["query"]),
    _t("system_control", "Change the system state: volume_up, volume_down, mute, lock, shutdown, restart, cancel_shutdown.",
       {"action": {"type": "string", "enum": ["volume_up", "volume_down", "mute", "lock", "shutdown", "restart", "cancel_shutdown"]}}, ["action"]),
    _t("run_authorized_command", "Run an administrator-authorized named command (not arbitrary shell).", {"name": S}, ["name"]),
    # ---- Browser automation (Playwright, visible browser window)
    _t("browser_open", "Navigate the automation browser to a URL, or to a configured site key (e.g. 'attendance').", {"target": S}, ["target"]),
    _t("browser_snapshot", "Return the current page title, URL, visible text excerpt and a numbered list of interactive elements (links, buttons, inputs). Always call this before clicking or filling."),
    _t("browser_click", "Click an element by its number from the latest browser_snapshot. Buttons that submit or change data need the user's confirmation, which the system asks for.",
       {"element_id": {"type": "integer"}}, ["element_id"]),
    _t("browser_fill", "Type text into an input/textarea by its number from the latest snapshot.", {"element_id": {"type": "integer"}, "text": S}, ["element_id", "text"]),
    _t("browser_select", "Choose an option in a <select> by visible label or value.", {"element_id": {"type": "integer"}, "value": S}, ["element_id", "value"]),
    _t("browser_press", "Press a keyboard key in the page (Enter, Tab, Escape, ArrowDown ...).", {"key": S}, ["key"]),
    _t("browser_scroll", "Scroll the page.", {"direction": {"type": "string", "enum": ["down", "up", "top", "bottom"]}}, ["direction"]),
    _t("browser_read_page", "Return the readable text of the current page (up to 4000 characters)."),
    _t("browser_wait", "Wait a few seconds (max 10) for the page to update.", {"seconds": {"type": "number"}}, ["seconds"]),
    _t("browser_login", "Log in to a configured site (credentials come from the server's .env, never shown). Requires user confirmation.", {"site": S}, ["site"]),
    _t("browser_screenshot", "Save a screenshot of the browser page and return its path."),
    _t("browser_close", "Close the automation browser."),
    # ---- Productivity
    _t("add_task", "Add a to-do task.", {"title": S, "priority": {"type": "string", "enum": ["low", "medium", "high"]}, "due": {**S, "description": "ISO local datetime, e.g. 2026-11-02T18:00"}}, ["title"]),
    _t("list_tasks", "List tasks.", {"status": {"type": "string", "enum": ["open", "done", "all"]}}),
    _t("complete_task", "Mark a task done by id or title.", {"task_id": {"type": "integer"}, "title": S}),
    _t("add_note", "Save a note.", {"content": S, "title": S}, ["content"]),
    _t("set_reminder", "Create a reminder or alarm at an absolute local time.", {"title": S, "when": {**S, "description": "ISO local datetime"}, "kind": {"type": "string", "enum": ["reminder", "alarm"]}}, ["title", "when"]),
    _t("add_calendar_event", "Add a calendar event.", {"title": S, "start": {**S, "description": "ISO local datetime"}, "location": S}, ["title", "start"]),
    _t("list_events", "List calendar events in the next N days.", {"days": {"type": "integer"}}),
    _t("remember_fact", "Remember a fact about the user (name, preferences).", {"key": S, "value": S}, ["key", "value"]),
    # ---- Information
    _t("get_weather", "Current weather and 3-day forecast.", {"city": S}),
    _t("get_news", "Latest headlines, optionally about a topic.", {"topic": S}),
    _t("wikipedia_lookup", "Short Wikipedia summary of a topic.", {"query": S}, ["query"]),
    _t("ask_document", "Answer a question from one of the user's uploaded documents.", {"question": S, "filename": S}, ["question"]),
]
NAMES = {t["function"]["name"] for t in TOOLS}
