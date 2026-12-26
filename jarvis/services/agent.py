
"""OpenAI-driven agent: understands Hindi / English / Hinglish, calls real tools, reports real results."""
import json
from datetime import datetime

from . import browser, llm, tool_specs

MAX_STEPS = 8


def run_loop(messages, system, tools, execute, call, max_steps=MAX_STEPS):
    """Tool-calling loop. `call(msgs, system, tools)` returns an assistant message dict or None;
    `execute(name, args)` returns a result dict. Stops early when a tool awaits user confirmation."""
    msgs, trace, awaiting = list(messages), [], False
    for _ in range(max_steps):
        resp = call(msgs, system, None if awaiting else tools)
        if resp is None:
            return {"text": None, "trace": trace, "failed": True}
        calls = resp.get("tool_calls") or []
        if not calls or awaiting:
            return {"text": (resp.get("content") or "").strip(), "trace": trace}
        msgs.append({"role": "assistant", "content": resp.get("content") or "", "tool_calls": calls})
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except ValueError:
                args = {}
            if awaiting:
                result = {"ok": None, "status": "skipped", "message": "Waiting for the user's confirmation first."}
            elif name not in tool_specs.NAMES:
                result = {"ok": False, "message": f"Unknown tool {name}."}
            else:
                result = execute(name, args)
            if result.get("status") == "awaiting_confirmation":
                awaiting = True
            trace.append({"tool": name, "args": args, "result": result})
            msgs.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(result, ensure_ascii=False)[:3500]})
    last = trace[-1]["result"].get("message") if trace else ""
    return {"text": f"I ran out of steps. Last result: {last}", "trace": trace}


def build_system(ctx):
    facts = "; ".join(f"{k}: {v}" for k, v in ctx.memory.items()) or "none"
    sites = ", ".join(browser.configured_sites()) or "none configured"
    now = datetime.now()
    return f"""You are {ctx.bot}, a real-time personal AI assistant running on the user's Windows computer. User's name: {ctx.name}. Known facts: {facts}.
Now: {now:%A %d %B %Y, %H:%M} (local time). Configured website logins: {sites}.

LANGUAGE: Detect the language of the user's latest message - Hindi (Devanagari), Hinglish (Hindi written in Roman letters) or English - and reply in exactly that language and script. Hinglish in, Hinglish out. Replies are spoken aloud, so keep them short, natural and free of markdown, tables and URLs unless asked.

ACTING: You can really control this computer and a browser through tools. When the user asks you to do something, call the tools and do it; never just explain how, and never reply with only a link. One tool call at a time. Use find_paths/list_drives when a path is unclear. Opening a folder in File Explorer is one open_location call. For websites needing interaction: browser_open, then browser_snapshot, then browser_click/browser_fill using the element numbers, then browser_snapshot or browser_read_page to verify. Use browser_login for configured sites. The system itself asks the user to confirm sensitive actions (opening files, lock/shutdown, login, submit/attendance-style buttons): when a tool returns awaiting_confirmation, briefly ask the user to confirm in their language and stop calling tools.

HONESTY: Only say something succeeded if the tool result says ok true; mention when verified is false. If a tool fails, say what actually failed and suggest the next step. Never invent results. If the request is ambiguous (for example several matching folders), pick the best match, tell the user which one, or ask.
Example: "File Manager open karke D drive mein Python folder kholo" -> open_location(drive="D", name="Python", kind="folder"), then answer in Hinglish what was opened."""


def respond(ctx, text, hidden=None):
    """Run the agent for one user turn. Returns {'text','tool','actions','card'} or None when OpenAI is unreachable
    before anything was done (the caller then falls back to the offline engine)."""
    from . import tools
    from ..models import Message

    rows = Message.query.filter_by(conversation_id=ctx.conv.id).order_by(Message.id.desc()).limit(max(ctx.turns, 10)).all()
    history = [{"role": m.role, "content": m.content} for m in reversed(rows)]
    if hidden:
        history.append({"role": "user", "content": hidden})
    elif not history or history[-1]["content"] != text:
        history.append({"role": "user", "content": text})
    ctx.pending_token = ctx.pending_label = None
    actions = []

    def execute(name, args):
        res = tools.execute(name, args, ctx)
        actions.extend(res.pop("client_action", []) or [])
        return res

    out = run_loop(history, build_system(ctx), tool_specs.TOOLS, execute, lambda m, s, t: llm.chat_tools(m, s, t))
    if out.get("failed"):
        if not out["trace"]:
            return None
        last = out["trace"][-1]["result"].get("message", "")
        return {"text": f"I did part of it, then lost contact with OpenAI ({llm.last_error}). Last result: {last}", "tool": out["trace"][-1]["tool"], "actions": actions, "card": None}
    reply = out["text"] or (out["trace"][-1]["result"].get("message") if out["trace"] else "")
    card = {"type": "confirm", "token": ctx.pending_token, "label": ctx.pending_label} if ctx.pending_token else None
    return {"text": reply or "Done.", "tool": out["trace"][-1]["tool"] if out["trace"] else None, "actions": actions, "card": card}
