
"""The brain of Jarvis: rules + ML intent classification, slot filling, context, skills and fallbacks."""
import json
import random
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from urllib.parse import quote_plus

from ..extensions import db
from ..models import (AuditLog, AuthorizedCommand, CalendarEvent, Conversation, Document, Memory, Message, Note,
                      PendingAction, Reminder, Task, get_setting, utcnow)
from ..nlp.engine import get_classifier, pick_response
from . import agent, automation, codehelp, documents, lang, llm, skills, tools
from .timeparse import parse_when

YES = {"yes", "yeah", "yep", "sure", "confirm", "do it", "go ahead", "ok", "okay", "proceed", "y", "yes please", "haan", "han", "ha", "haan ji", "ji haan", "kar do", "kardo", "karo", "theek hai", "thik hai", "ok kar do", "confirm kar do", "हाँ", "हां", "जी हाँ", "जी हां", "कर दो", "करो", "ठीक है", "कन्फर्म"}
NO = {"no", "nope", "cancel", "stop", "dont", "don't", "abort", "never mind", "nevermind", "n", "no thanks", "nahi", "nahin", "mat karo", "rehne do", "ruko", "cancel karo", "नहीं", "मत करो", "रहने दो", "रुको", "कैंसिल"}


@dataclass
class Reply:
    text: str
    intent: str = ""
    confidence: float = 1.0
    source: str = "local"
    actions: list = field(default_factory=list)
    card: dict | None = None
    awaiting: dict | None = None
    suggestions: list = field(default_factory=list)


@dataclass
class Ctx:
    user: object
    prefs: object
    conv: object
    is_local: bool
    last_intent: str = ""
    awaiting: dict | None = None
    last_meta: dict = field(default_factory=dict)
    memory: dict = field(default_factory=dict)
    bot: str = "Friday"

    @property
    def name(self):
        return self.memory.get("name") or self.user.username

    @property
    def city(self):
        return self.prefs.city or get_setting("default_city", "")


def norm(t):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s'\u0900-\u097F]", " ", t.lower())).strip()


def _title(s):
    return s.strip(" ?.!,\"'")


# ------------------------------------------------------------------ rules
MATH_WORDS = re.compile(r"\b(plus|minus|times|divided by|multiplied by|percent of|squared|cubed|to the power of|square root of)\b|\d\s*[-+*/x×÷^%]\s*\d", re.I)
RULES = [
    (re.compile(r"```|^\s*(?:def |class |import |from \w+ import |function |#include)", re.I | re.M), "code_help"),
    (re.compile(r"^(?:please\s+)?(?:remind me|set (?:a |an )?reminder|add (?:a )?reminder)\b", re.I), "reminder"),
    (re.compile(r"^(?:please\s+)?(?:(?:set|create|add) (?:an? )?alarm\b|wake me up\b)", re.I), "alarm"),
    (re.compile(r"^(?:please\s+)?translate\b", re.I), "translate"),
    (re.compile(r"^(?:please\s+)?(?:run|execute) (?:the |an? )?(?:authorized )?command\b", re.I), "run_command"),
    (re.compile(r"^(?:please\s+)?(?:open|launch|go to|take me to)\s+\S", re.I), "open_app"),
    (re.compile(r"\b(?:kholo|khol do|khol dijiye|open karo|chalu karo|start karo)\b", re.I), "open_app"),
    (re.compile(r"\byoutube\b", re.I), "youtube"),
    (re.compile(r"^(?:please\s+)?(?:add|create|new)\s+(?:a\s+)?(?:task|todo|to-do)\b|^add .+ to my (?:to-?do|task)", re.I), "task_add"),
    (re.compile(r"^(?:please\s+)?(?:(?:take|make|add|write|save|create)\s+(?:a\s+)?note\b|note (?:that|down)\b|note:)", re.I), "note_add"),
    (re.compile(r"^(?:please\s+)?(?:schedule|(?:add|create|book|set up)\s+(?:an?\s+)?(?:event|meeting|appointment))\b", re.I), "event_add"),
    (re.compile(r"^(?:remember that|remember\b|my name is|call me|i live in|i am from|i'm from|my favou?rite)", re.I), "remember"),
]
KNOWLEDGE_Q = re.compile(r"^(?:who|what|when|where|why|how (?:tall|many|much|far|old|long|big|high|deep|fast))\b", re.I)
SELF_REF = re.compile(r"\b(you|your|yourself|my|me|i|we)\b", re.I)
SOFT_TAGS = {"how_are_you", "creator", "identity", "greeting", "compliment", "thanks", "goodbye", "help", "capabilities"}
FOLLOWUP = re.compile(r"^(?:and |what about |how about |what of )(?:in |for |the )?(.+?)\??$", re.I)
FOLLOWUP_INTENTS = {"weather", "wikipedia", "news", "time"}


def rule_route(text):
    for rx, tag in RULES:
        if rx.search(text):
            return tag
    if re.search(r"\d", text) and (MATH_WORDS.search(text) or re.fullmatch(r"[\s\d.+\-*/^()%x×÷]+", text)):
        return "calculate"
    return None


# ------------------------------------------------------------------ entity extraction
CITY_RE = re.compile(r"\b(?:in|for|at|of)\s+([A-Za-z][A-Za-z .'-]{1,40}?)(?=\s+(?:today|tomorrow|tonight|now|right now|please|this week|this weekend)\b|[?.!,]|$)", re.I)
WIKI_PREFIX = re.compile(r"^(?:please\s+)?(?:(?:can|could) you\s+)?(?:tell me\s+(?:about|more about)|search (?:wikipedia|wiki) for|wikipedia|wiki|who (?:is|was|are|were)|what (?:is|are|was|were)|what's|who's|define|explain|look up|lookup|(?:give me )?(?:information|info) (?:on|about)|do you know about|what do you know about|describe|how (?:tall|old|big|far|long|high|deep|fast) (?:is|are|was)|when (?:did|was|is)|where (?:is|are|was))\s+(?:an?\s+|the\s+)?", re.I)
GOOGLE_PREFIX = re.compile(r"^(?:please\s+)?(?:can you\s+)?(?:google|search (?:google |the web |the internet )?for|search|look up|find|browse the internet for|do a web search on)\s+(.+?)(?:\s+(?:on|in) google|\s+online)?$", re.I)


def extract_city(text):
    m = CITY_RE.search(text)
    if m:
        c = m.group(1).strip()
        if c.lower() not in ("the", "my area", "my city", "here", "general", "the world"):
            return c
    return None


# ------------------------------------------------------------------ handlers
def h_static(tag):
    def fn(ctx, text, slot=None):
        resp = pick_response(tag, "Understood.")
        return Reply(resp.format(name=ctx.name, bot=ctx.bot))
    return fn


def h_greeting(ctx, text, slot=None):
    hour = datetime.now().hour
    part = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
    n = Task.query.filter_by(user_id=ctx.user.id, status="open").count()
    extra = f" You have {n} open task{'s' if n != 1 else ''}." if n else " Your task list is clear."
    return Reply(f"{part}, {ctx.name}. {get_setting('greeting', 'How can I help you today?')}{extra}")


CAPS = ("Here's what I can do:\n"
        "- **Ask**: \"Who is Marie Curie?\", \"Tell me a joke\", \"What's 15% of 240?\"\n"
        "- **Live info**: weather, news headlines, time in another city, translations\n"
        "- **Productivity**: tasks, notes, reminders, alarms and calendar events\n"
        "- **Computer**: open apps, folders, files and websites, search YouTube/Google, volume, lock, screenshots\n"
        "- **Documents**: upload a PDF in Documents, then ask me to summarize it or answer questions about it\n"
        "- **Code**: paste code in a ``` block for review, or ask for an example\n"
        "- **Memory**: say \"my name is ...\" or \"remember that ...\"")


def h_capabilities(ctx, text, slot=None):
    return Reply(CAPS, suggestions=["What's the weather?", "Remind me to stretch in 30 minutes", "Open notepad", "Tell me a joke"])


def h_time(ctx, text, slot=None):
    city = slot or extract_city(text)
    try:
        return Reply(skills.current_time(city if city and city.lower() != "here" else None))
    except skills.SkillError as e:
        return Reply(str(e))


def h_date(ctx, text, slot=None):
    return Reply(skills.current_date())


def h_joke(ctx, text, slot=None):
    return Reply(skills.random_joke())


def h_motivate(ctx, text, slot=None):
    return Reply(skills.random_motivation())


def h_weather(ctx, text, slot=None):
    city = _title(slot) if slot else (extract_city(text) or ctx.city)
    if not city:
        return Reply("Which city should I check?", awaiting={"intent": "weather"})
    try:
        w = skills.weather(city)
    except skills.SkillError as e:
        return Reply(str(e))
    rain = w["forecast"][0]["rain"]
    txt = (f"In {w['city']} it's {w['temp']}°C with {w['desc']} (feels like {w['feels']}°C). "
           f"Humidity {w['humidity']}%, wind {w['wind']} km/h. Chance of rain today: {rain}%.")
    return Reply(txt, card={"type": "weather", **w})


def h_news(ctx, text, slot=None):
    topic = _title(slot) if slot else None
    if not topic:
        m = re.search(r"\b(?:news|headlines|stories)\s+(?:about|on|regarding|for)\s+(.+)$", text, re.I)
        topic = _title(m.group(1)) if m else None
    try:
        items = skills.news(topic, get_setting("news_feed"))
    except skills.SkillError as e:
        return Reply(str(e))
    lines = [f"{i}. [{it['title']}]({it['link']})" for i, it in enumerate(items, 1)]
    head = f"Top headlines about {topic}:" if topic else "Here are the top headlines:"
    return Reply(head + "\n" + "\n".join(lines))


def h_wiki(ctx, text, slot=None):
    topic = _title(slot) if slot else _title(WIKI_PREFIX.sub("", text.strip()))
    if not topic:
        return Reply("What would you like me to look up?", awaiting={"intent": "wikipedia"})
    try:
        w = skills.wiki(topic)
    except skills.SkillError as e:
        return Reply(str(e))
    if not w:
        url = "https://www.google.com/search?q=" + quote_plus(topic)
        return Reply(f"I couldn't find a Wikipedia article for \"{topic}\". [Search Google instead]({url})")
    return Reply(w["extract"], source="wikipedia", card={"type": "wiki", **w})


def h_web_search(ctx, text, slot=None):
    m = GOOGLE_PREFIX.match(text.strip())
    q = _title(slot) if slot else (_title(m.group(1)) if m else "")
    if not q or q.lower() in ("it", "google"):
        return Reply("What should I search for?", awaiting={"intent": "web_search"})
    url = "https://www.google.com/search?q=" + quote_plus(q)
    return _open_website(ctx, url, "Google search")


def h_youtube(ctx, text, slot=None):
    q = _title(slot) if slot else ""
    if not q:
        m = (re.search(r"(?:search|play|find|watch|show me|open)?\s*(?:for\s+)?(.+?)\s+(?:on|in)\s+youtube", text, re.I)
             or re.search(r"youtube\s+(?:search\s+)?(?:for\s+)?(.+)$", text, re.I))
        q = _title(re.sub(r"^(?:please\s+)?(?:search|play|find|watch|show me|open youtube and search|open)\s+(?:for\s+)?", "", m.group(1), flags=re.I)) if m else ""
    if not q:
        url = "https://www.youtube.com/"
        return _open_website(ctx, url, "YouTube")
    url = "https://www.youtube.com/results?search_query=" + quote_plus(q)
    return _open_website(ctx, url, "YouTube search")


def h_calc(ctx, text, slot=None):
    try:
        expr, res = skills.solve_math(text)
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, TypeError):
        return Reply("I couldn't work that out. Try something like \"15% of 240\" or \"12 times 8\".")
    return Reply(f"{expr} = **{res}**")


LANG_ALT = "|".join(sorted(skills.LANGS, key=len, reverse=True))


def h_translate(ctx, text, slot=None):
    data = ctx.awaiting.get("data", {}) if ctx.awaiting else {}
    phrase, lang = data.get("phrase"), None
    if slot and phrase:
        lang = _title(slot).lower()
    else:
        t = text.strip()
        for rx in (rf"translate\s+(.+?)\s+(?:in)?to\s+({LANG_ALT})\b", rf"how (?:do|would) you say\s+(.+?)\s+in\s+({LANG_ALT})\b",
                   rf"(?:what is|say|convert)\s+(.+?)\s+(?:in|to)\s+({LANG_ALT})\b", rf"^(.+?)\s+in\s+({LANG_ALT})\b"):
            m = re.search(rx, t, re.I)
            if m:
                phrase, lang = m.group(1).strip(" \"'"), m.group(2).lower()
                break
        if not phrase:
            m = re.match(r"^(?:please\s+)?translate\s+(.+)$", t, re.I)
            phrase = _title(m.group(1)) if m else None
    if not phrase or phrase.lower() in ("this", "this sentence", "something"):
        return Reply("What text should I translate?", awaiting={"intent": "translate", "data": {}})
    if not lang:
        return Reply("Which language should I translate it to?", awaiting={"intent": "translate", "data": {"phrase": phrase}})
    try:
        out, code = skills.translate(phrase, lang)
    except skills.SkillError as e:
        return Reply(str(e))
    return Reply(f"\"{phrase}\" in {lang.title()}: **{out}**", source="mymemory")


REMIND_PREFIX = re.compile(r"^(?:please\s+)?(?:can you\s+|could you\s+)?(?:remind me|set (?:a |an )?(?:reminder|alarm)|create (?:a |an )?(?:reminder|alarm)|add (?:a |an )?(?:reminder|alarm)|wake me up)\s*(?:to|about|that|for|:)?\s*", re.I)


def _make_reminder(ctx, text, slot, kind):
    data = ctx.awaiting.get("data", {}) if ctx.awaiting else {}
    src = f"{data.get('title', '')} {slot}".strip() if slot else text
    when, rest = parse_when(src, bare_for=(kind == "alarm"))
    title = re.sub(r"\b(?:at|on|in|by|for|to)\s*$", "", REMIND_PREFIX.sub("", rest)).strip() or data.get("title", "")
    if kind == "alarm" and title.lower() in ("alarm", "an alarm", "a alarm", "for"):
        title = ""
    if when is None:
        return Reply("When should I set it for? For example \"in 20 minutes\" or \"tomorrow at 9am\".",
                     awaiting={"intent": kind, "data": {"title": title}})
    if when <= datetime.now():
        return Reply("That time has already passed. Give me a time in the future.", awaiting={"intent": kind, "data": {"title": title}})
    title = title or ("Alarm" if kind == "alarm" else "Reminder")
    r = Reminder(user_id=ctx.user.id, title=title[:200], remind_at=when, kind=kind)
    db.session.add(r)
    db.session.commit()
    label = "alarm" if kind == "alarm" else "reminder"
    return Reply(f"Done. I've set a {label} \"{title}\" for {when.strftime('%A %d %B, %I:%M %p').replace(' 0', ' ')}.",
                 card={"type": "reminder", "id": r.id, "title": title, "remind_at": when.isoformat(timespec="minutes")})


def h_reminder(ctx, text, slot=None):
    return _make_reminder(ctx, text, slot, "reminder")


def h_alarm(ctx, text, slot=None):
    return _make_reminder(ctx, text, slot, "alarm")


NOTE_PREFIX = re.compile(r"^(?:please\s+)?(?:(?:take|make|add|write|save|create|jot)\s+(?:a\s+|down\s+)?(?:new\s+)?note|note(?:\s+down)?|write (?:this )?down|jot down|save a note)\s*(?:that|:|to myself|saying|about)?\s*", re.I)


def h_note_add(ctx, text, slot=None):
    content = _title(slot) if slot else _title(NOTE_PREFIX.sub("", text.strip()))
    if not content:
        return Reply("What should the note say?", awaiting={"intent": "note_add"})
    n = Note(user_id=ctx.user.id, title=content[:40], content=content)
    db.session.add(n)
    db.session.commit()
    return Reply(f"Saved your note: \"{content}\".")


def h_note_list(ctx, text, slot=None):
    notes = Note.query.filter_by(user_id=ctx.user.id).order_by(Note.pinned.desc(), Note.updated_at.desc()).limit(5).all()
    if not notes:
        return Reply("You don't have any notes yet. Say \"take a note ...\" to create one.")
    return Reply("Your latest notes:\n" + "\n".join(f"- {n.content[:120]}" for n in notes))


TASK_PREFIX = re.compile(r"^(?:please\s+)?(?:(?:add|create|new|put)\s+(?:a\s+|an\s+)?(?:new\s+)?(?:task|todo|to-do)(?:\s+(?:to|called|named|:))?|i need to|remember to)\s*", re.I)


def h_task_add(ctx, text, slot=None):
    src = _title(slot) if slot else text.strip()
    m = re.match(r"^(?:please\s+)?add\s+(.+?)\s+to my (?:to-?do|task)(?: list)?\b(.*)$", src, re.I)
    body = f"{m.group(1)} {m.group(2)}" if m else TASK_PREFIX.sub("", src)
    priority = "high" if re.search(r"\b(high priority|urgent|important)\b", body, re.I) else "low" if re.search(r"\blow priority\b", body, re.I) else "medium"
    body = re.sub(r"\b(high|low) priority\b|\burgent\b", "", body, flags=re.I)
    due, rest = parse_when(body)
    title = _title(re.sub(r"\s+", " ", rest))
    if not title:
        return Reply("What is the task?", awaiting={"intent": "task_add"})
    t = Task(user_id=ctx.user.id, title=title[:200], priority=priority, due_date=due)
    db.session.add(t)
    db.session.commit()
    due_txt = f", due {due.strftime('%A %d %B, %I:%M %p').replace(' 0', ' ')}" if due else ""
    return Reply(f"Task added: \"{title}\" ({priority} priority{due_txt}).")


def h_task_list(ctx, text, slot=None):
    tasks = Task.query.filter_by(user_id=ctx.user.id, status="open").order_by(Task.due_date.is_(None), Task.due_date, Task.id).limit(10).all()
    if not tasks:
        return Reply("Your task list is empty. Enjoy the free time, or say \"add task ...\".")
    lines = [f"- #{t.id} {t.title}" + (f" (due {t.due_date.strftime('%d %b %I:%M %p')})" if t.due_date else "") for t in tasks]
    return Reply(f"You have {len(tasks)} open task{'s' if len(tasks) != 1 else ''}:\n" + "\n".join(lines))


def h_task_complete(ctx, text, slot=None):
    q = Task.query.filter_by(user_id=ctx.user.id, status="open")
    m = re.search(r"#?\b(\d+)\b", text)
    task = q.filter_by(id=int(m.group(1))).first() if m else None
    if not task:
        words = [w for w in re.findall(r"[a-z]+", re.sub(r"\b(complete|completed|finish|finished|done|mark|task|as|the|i|have|check|off|tick|my|first)\b", " ", text.lower())) if len(w) > 2]
        best, score = None, 0
        for t in q.all():
            s = sum(w in t.title.lower() for w in words)
            if s > score:
                best, score = t, s
        task = best
        if not task and re.search(r"\bfirst\b", text.lower()):
            task = q.order_by(Task.id).first()
    if not task:
        return Reply("I couldn't tell which task you mean. Say \"complete task 3\" using the number from your list.")
    task.status, task.completed_at = "done", datetime.utcnow()
    db.session.commit()
    return Reply(f"Marked \"{task.title}\" as done. Nice work, {ctx.name}.")


EVENT_PREFIX = re.compile(r"^(?:please\s+)?(?:schedule|add|create|book|set up|plan)\s+(?:an?\s+)?(?:(?:new\s+)?(?:event|appointment)\s*(?:called|named|for|titled|:)?\s*)?", re.I)


def h_event_add(ctx, text, slot=None):
    data = ctx.awaiting.get("data", {}) if ctx.awaiting else {}
    src = f"{data.get('title', '')} {slot}".strip() if slot else text
    when, rest = parse_when(src)
    title = _title(re.sub(r"\b(?:to|on|in|my calendar|the calendar|for)\s*$", "", EVENT_PREFIX.sub("", rest), flags=re.I))
    title = re.sub(r"\s+(?:to|on|in) my calendar$", "", title, flags=re.I) or data.get("title", "")
    if not title:
        return Reply("What is the event called?", awaiting={"intent": "event_add", "data": {}})
    if when is None:
        return Reply(f"When is \"{title}\"? For example \"tomorrow at 3pm\".", awaiting={"intent": "event_add", "data": {"title": title}})
    ev = CalendarEvent(user_id=ctx.user.id, title=title[:200], start=when, end=when + timedelta(hours=1))
    db.session.add(ev)
    db.session.commit()
    return Reply(f"Scheduled \"{title}\" for {when.strftime('%A %d %B, %I:%M %p').replace(' 0', ' ')}.")


def h_event_list(ctx, text, slot=None):
    now = datetime.now()
    start, end, label = now.replace(hour=0, minute=0), now.replace(hour=0, minute=0) + timedelta(days=7), "in the next 7 days"
    low = text.lower()
    if "tomorrow" in low:
        start = start + timedelta(days=1); end = start + timedelta(days=1); label = "tomorrow"
    elif "today" in low:
        end = start + timedelta(days=1); label = "today"
    evs = CalendarEvent.query.filter(CalendarEvent.user_id == ctx.user.id, CalendarEvent.start >= start, CalendarEvent.start < end).order_by(CalendarEvent.start).limit(10).all()
    if not evs:
        return Reply(f"You have no events {label}.")
    return Reply(f"Your events {label}:\n" + "\n".join(f"- {e.start.strftime('%a %d %b, %I:%M %p')}: {e.title}" for e in evs))


def _denied(ctx):
    ok, why = automation.check_permission(ctx.user, ctx.is_local)
    return None if ok else Reply(why)


def _browser_target(target):
    match = re.search(r"\s+in\s+(default browser|chrome|google chrome|edge|microsoft edge|firefox|mozilla firefox)$", target, re.I)
    if not match:
        return target, "default"
    requested = match.group(1).lower()
    browser = "default" if requested == "default browser" else (
        "chrome" if requested in ("chrome", "google chrome") else
        "edge" if requested in ("edge", "microsoft edge") else "firefox"
    )
    return target[:match.start()].strip(), browser


def _open_website(ctx, url, label, browser="default"):
    result = tools.open_website(ctx, {"url": url, "browser": browser}, False)
    if result.get("ok") and result.get("verified"):
        return Reply(f"{label} opened successfully.")
    return Reply(result.get("message") or f"I couldn't verify that {label} opened.")


def _confirm(ctx, action, payload, label, question):
    p = automation.create_pending(ctx.user.id, action, payload, label)
    return Reply(f"{question} Please confirm (say yes or no).", card={"type": "confirm", "token": p.token, "label": label})


def h_open(ctx, text, slot=None):
    m = re.match(r"^(?:please\s+)?(?:can you\s+)?(?:open|launch|start|run|go to|take me to|show me|visit|navigate to|browse to?|bring up|fire up)\s+(.+)$", text.strip(), re.I)
    hm = re.match(r"^(?:please\s+)?(.+?)\s+(?:kholo|khol do|khol dijiye|open karo|chalu karo|start karo)$", text.strip(), re.I)
    target = _title(slot or (m.group(1) if m else hm.group(1) if hm else text))
    target, browser = _browser_target(target)
    low = re.sub(r"^(?:the|my|an?)\s+", "", target.lower())
    low = re.sub(r"\s+(?:app|application|folder|directory|website|site|page|program|in the browser)$", "", low).strip()
    if low in ("gmail", "email", "mail", "inbox", "my email", "my inbox", "emails"):
        return h_gmail(ctx, text, browser=browser)
    if low in ("google calendar", "calendar"):
        return h_gcal(ctx, text, browser=browser)
    fm = re.match(r"^(?:the\s+)?(?:file|document)\s+(.+)$", low)
    if fm or re.search(r"\.[a-z0-9]{2,4}$", low) and not automation.resolve_site(low):
        name = (fm.group(1) if fm else low)
        denied = _denied(ctx)
        if denied:
            return denied
        p = automation.find_file(name)
        if not p:
            return Reply(f"I couldn't find \"{name}\" in your Documents, Downloads, Desktop, Pictures, Music or Videos folders.")
        return _confirm(ctx, "open_file", {"path": str(p)}, f"Open file {p.name}", f"I found {p}. Open it?")
    key = automation.resolve_app(low)
    if key:
        denied = _denied(ctx)
        if denied:
            return denied
        ok, msg = automation.open_app(key)
        AuditLog.add(ctx.user.id, "open_app", key, ok)
        return Reply(msg)
    folder = automation.resolve_folder(low)
    if folder:
        denied = _denied(ctx)
        if denied:
            return denied
        ok, err = automation.open_path(folder)
        AuditLog.add(ctx.user.id, "open_folder", str(folder), ok)
        return Reply(f"Opening your {folder.name} folder." if ok else err)
    url = automation.resolve_site(low)
    if url:
        labels = {"youtube": "YouTube", "google": "Google", "google calendar": "Google Calendar",
                  "chatgpt": "ChatGPT", "gmail": "Gmail", "google maps": "Google Maps"}
        return _open_website(ctx, url, labels.get(low, low.title()), browser)
    return Reply(f"I don't have \"{target}\" on my approved list of apps, folders or websites. Try a website address like example.com.")


def h_gmail(ctx, text, slot=None, browser="default"):
    url = "https://mail.google.com/mail/u/0/#inbox"
    if re.search(r"\bcompose|write an email|send an email\b", text, re.I):
        url = "https://mail.google.com/mail/?view=cm&fs=1"
    return _open_website(ctx, url, "Gmail", browser)


def h_gcal(ctx, text, slot=None, browser="default"):
    url = "https://calendar.google.com/calendar/u/0/r"
    return _open_website(ctx, url, "Google Calendar", browser)


def h_system(ctx, text, slot=None):
    low = text.lower()
    if re.search(r"cancel (?:the )?(?:shutdown|restart)", low):
        kind = "cancel"
    elif re.search(r"\bunmute|\bmute\b", low):
        kind = "mute"
    elif re.search(r"volume (?:up|increase)|louder|increase (?:the )?volume|raise (?:the )?volume", low):
        kind = "up"
    elif re.search(r"volume down|quieter|lower (?:the )?volume|decrease (?:the )?volume|turn (?:the )?volume down", low):
        kind = "down"
    elif re.search(r"\block\b", low):
        kind = "lock"
    elif re.search(r"screenshot|capture the screen|screen ?shot", low):
        kind = "screenshot"
    elif re.search(r"shut ?down|power off|turn off (?:my |the )?(?:pc|computer)", low):
        kind = "shutdown"
    elif re.search(r"restart|reboot", low):
        kind = "restart"
    else:
        return Reply("Which system action? I can change the volume, mute, lock, take a screenshot, shut down or restart.")
    denied = _denied(ctx)
    if denied:
        return denied
    if kind in ("lock", "shutdown", "restart"):
        q = {"lock": "Lock your computer now?", "shutdown": "Shut down your computer in 30 seconds?", "restart": "Restart your computer in 30 seconds?"}[kind]
        return _confirm(ctx, kind, {}, kind.capitalize() + " computer", q)
    if kind == "cancel":
        ok, msg = automation.run_action("cancel", {})
    elif kind == "screenshot":
        ok, msg = automation.screenshot()
    else:
        ok, msg = automation.volume(kind)
    AuditLog.add(ctx.user.id, "system_" + kind, "", ok)
    return Reply(msg)


def h_run_command(ctx, text, slot=None):
    cmds = AuthorizedCommand.query.filter_by(enabled=True).order_by(AuthorizedCommand.name).all()
    m = re.search(r"(?:command|run|execute)\s+(?:the\s+)?(?:authorized\s+)?(?:command\s+)?(.+?)(?:\s+command)?$", text.strip(), re.I)
    name = _title(slot or (m.group(1) if m else ""))
    names = ", ".join(c.name for c in cmds) or "none configured"
    if re.search(r"\b(list|show|what|available)\b", text, re.I) or not name:
        return Reply(f"Authorized commands: {names}. Say \"run command <name>\".")
    if not any(c.name.lower() == name.lower() for c in cmds):
        return Reply(f"\"{name}\" isn't an authorized command. Available: {names}.")
    denied = _denied(ctx)
    if denied:
        return denied
    return _confirm(ctx, "run_command", {"name": name}, f"Run command {name}", f"Run the authorized command \"{name}\"?")


MEM_PATTERNS = [
    (re.compile(r"^(?:my name is|call me|i am called|you can call me)\s+(.+)$", re.I), lambda m: ("name", m.group(1))),
    (re.compile(r"^i(?:'m| am)? (?:live in|from)\s+(.+)$|^i live in\s+(.+)$", re.I), lambda m: ("city", m.group(1) or m.group(2))),
    (re.compile(r"^my favou?rite\s+([a-z ]{2,20}?)\s+is\s+(.+)$", re.I), lambda m: ("favorite " + m.group(1).strip().lower(), m.group(2))),
    (re.compile(r"^(?:please\s+)?remember(?: that)?\s+(.+)$", re.I), lambda m: ("fact " + str(abs(hash(m.group(1))) % 10**6), m.group(1))),
]


def remember(user_id, key, value):
    row = Memory.query.filter_by(user_id=user_id, key=key).first()
    if row:
        row.value = value[:300]
    else:
        db.session.add(Memory(user_id=user_id, key=key, value=value[:300]))
    db.session.commit()


def h_remember(ctx, text, slot=None):
    t = text.strip()
    for rx, fn in MEM_PATTERNS:
        m = rx.match(t)
        if m:
            key, value = fn(m)
            value = _title(value)
            if not value:
                break
            remember(ctx.user.id, key, value)
            if key == "city":
                ctx.prefs.city = value[:80]
                db.session.commit()
            if key == "name":
                return Reply(f"Nice to meet you, {value}. I'll call you that from now on.")
            if key.startswith("fact"):
                return Reply(f"Got it. I'll remember that {value}.")
            return Reply(f"Noted. Your {key} is {value}.")
    return Reply("Tell me what to remember, for example \"my name is Sam\" or \"remember that my locker code is 4321\".")


def h_recall(ctx, text, slot=None):
    low = text.lower()
    mem = ctx.memory
    if "name" in low or "who am i" in low:
        return Reply(f"Your name is {ctx.name}." if mem.get("name") else f"You haven't told me your name yet, so I'm using your username, {ctx.user.username}. Say \"my name is ...\".")
    m = re.search(r"favou?rite ([a-z ]+)", low)
    if m and ("favorite " + m.group(1).strip()) in mem:
        k = "favorite " + m.group(1).strip()
        return Reply(f"Your favorite {m.group(1).strip()} is {mem[k]}.")
    if "where do i live" in low and mem.get("city"):
        return Reply(f"You live in {mem['city']}.")
    if not mem:
        return Reply("I don't have anything stored about you yet. Try \"my name is ...\" or \"remember that ...\".")
    return Reply("Here's what I remember:\n" + "\n".join(f"- {k.replace('fact ', 'note ')}: {v}" for k, v in mem.items()))


def _pick_doc(ctx, text):
    docs = Document.query.filter_by(user_id=ctx.user.id).order_by(Document.id.desc()).all()
    low = text.lower()
    for d in docs:
        stem = re.sub(r"\.[a-z0-9]+$", "", d.filename.lower())
        if stem and stem in low:
            return d
    did = ctx.last_meta.get("doc_id")
    for d in docs:
        if d.id == did:
            return d
    return docs[0] if docs else None


def h_summarize(ctx, text, slot=None):
    d = _pick_doc(ctx, text)
    if not d:
        return Reply("You haven't uploaded a document yet. Open the Documents page and upload a PDF or text file first.", actions=[{"type": "navigate", "view": "documents"}])
    r = documents.summarize(d.text)
    rep = Reply(f"Summary of **{d.filename}**:\n{r['summary']}\n\nKey terms: {', '.join(r['keywords'])}", source=r["mode"])
    rep.card = {"type": "doc", "doc_id": d.id}
    return rep


def h_docqa(ctx, text, slot=None):
    d = _pick_doc(ctx, text)
    if not d:
        return Reply("Upload a document first from the Documents page, then ask me about it.", actions=[{"type": "navigate", "view": "documents"}])
    q = re.sub(r"^(?:according to|in|from|check|search|ask|look inside|find in) (?:my |the )?(?:uploaded )?(?:document|pdf|file)[ ,:]*", "", text.strip(), flags=re.I) or text
    r = documents.answer(q, d.text)
    return Reply(f"From **{d.filename}**: {r['answer']}", source=r["mode"], card={"type": "doc", "doc_id": d.id})


def h_code(ctx, text, slot=None):
    lang, code = codehelp.extract_code(text)
    if not code and "\n" in text.strip():
        code = text.strip()
    r = codehelp.assist(text, code, lang, use_llm=ctx.ai_enabled)
    return Reply(r["text"], source=r["source"])


def h_image(ctx, text, slot=None):
    return Reply("Open the Documents page and use the Vision panel to upload an image. I'll describe it and answer questions about it.",
                 actions=[{"type": "navigate", "view": "documents"}])


HANDLERS = {
    "greeting": h_greeting, "capabilities": h_capabilities, "help": h_capabilities, "time": h_time, "date": h_date,
    "joke": h_joke, "motivate": h_motivate, "weather": h_weather, "news": h_news, "wikipedia": h_wiki,
    "web_search": h_web_search, "youtube": h_youtube, "calculate": h_calc, "translate": h_translate,
    "reminder": h_reminder, "alarm": h_alarm, "note_add": h_note_add, "note_list": h_note_list,
    "task_add": h_task_add, "task_list": h_task_list, "task_complete": h_task_complete,
    "event_add": h_event_add, "event_list": h_event_list, "open_app": h_open, "open_website": h_open,
    "open_folder": h_open, "open_file": h_open, "open_gmail": h_gmail, "open_calendar": h_gcal,
    "system_control": h_system, "run_command": h_run_command, "remember": h_remember, "recall": h_recall,
    "summarize_document": h_summarize, "document_qa": h_docqa, "code_help": h_code, "image_analysis": h_image,
}
for _t in ("goodbye", "thanks", "how_are_you", "identity", "creator", "compliment"):
    HANDLERS[_t] = h_static(_t)


# ------------------------------------------------------------------ fallback
def _history(conv, n):
    msgs = Message.query.filter_by(conversation_id=conv.id).order_by(Message.id.desc()).limit(n).all()
    return [{"role": m.role, "content": m.content} for m in reversed(msgs)]


def fallback(ctx, text, preds, force_knowledge=False):
    if ctx.ai_enabled and llm.available():
        facts = "; ".join(f"{k}: {v}" for k, v in ctx.memory.items())
        system = (f"You are {ctx.bot}, a concise, friendly personal AI assistant. The user's name is {ctx.name}. "
                  f"Known facts about the user: {facts or 'none'}. Today is {datetime.now():%A %d %B %Y}. Keep answers short and speakable.")
        hist = _history(ctx.conv, ctx.turns)
        if not hist or hist[-1]["content"] != text:
            hist.append({"role": "user", "content": text})
        out = llm.chat(hist, system=system)
        if out:
            return Reply(out, intent="ai_answer", confidence=preds[0][1] if preds else 0, source=llm.provider())
    if KNOWLEDGE_Q.match(text.strip()) or force_knowledge or text.strip().endswith("?"):
        topic = _title(WIKI_PREFIX.sub("", text.strip()))
        if topic and len(topic) > 2:
            try:
                w = skills.wiki(topic)
            except skills.SkillError:
                w = None
            if w:
                return Reply(w["extract"], intent="wikipedia", confidence=preds[0][1] if preds else 0, source="wikipedia", card={"type": "wiki", **w})
    sugg = [t.replace("_", " ") for t, p in preds[:2] if p > 0.12]
    hint = f" Did you mean something about {' or '.join(sugg)}?" if sugg else ""
    return Reply("I'm not sure I understood that." + hint + " Try rephrasing, or say \"what can you do\" to see my skills.",
                 intent="fallback", confidence=preds[0][1] if preds else 0,
                 suggestions=["What can you do?", "Tell me a joke", "What's the weather?"])


# ------------------------------------------------------------------ routing + persistence
def _build_ctx(user, conv, is_local):
    last = Message.query.filter_by(conversation_id=conv.id, role="assistant").order_by(Message.id.desc()).first() if conv.id else None
    meta = last.meta_dict() if last else {}
    ctx = Ctx(user=user, prefs=user.get_settings(), conv=conv, is_local=is_local,
              last_intent=(last.intent if last else "") or "", awaiting=meta.get("awaiting"), last_meta=meta,
              memory={m.key: m.value for m in Memory.query.filter_by(user_id=user.id)}, bot=get_setting("bot_name", "Friday"))
    ctx.threshold = float(get_setting("confidence_threshold", "0.35"))
    ctx.ai_enabled = get_setting("ai_enabled", "true") == "true"
    ctx.turns = int(get_setting("context_turns", "6"))
    ctx.pending_token = ctx.pending_label = None
    ctx.agent_on = ctx.ai_enabled and llm.openai_available()
    ctx.offline_note = ""
    return ctx


def _agent_reply(ctx, text, hidden=None):
    out = agent.respond(ctx, text, hidden)
    if not out:
        return None
    return Reply(out["text"], intent=out.get("tool") or "ai_answer", confidence=1.0, source="openai",
                 actions=out.get("actions", []), card=out.get("card"))


def finish_confirmation(ctx, pend, approve):
    """Run (or cancel) a pending sensitive action, then let the agent continue/report in the user's language."""
    if pend.action != "tool":
        return Reply(automation.resolve_pending(pend, approve, ctx.user, ctx.is_local), intent="confirmation", source="system")
    payload, result = pend.payload_dict(), None
    if not approve:
        pend.status = "cancelled"
        db.session.commit()
        note = f"[system] The user declined: {pend.label}. Nothing was done."
    else:
        ok, why = automation.check_permission(ctx.user, ctx.is_local)
        pend.status = "done"
        db.session.commit()
        result = tools.execute(payload["tool"], payload["args"], ctx, confirmed=True) if ok else {"ok": False, "message": why}
        AuditLog.add(ctx.user.id, "confirmed:" + payload["tool"], pend.label, bool(result.get("ok")))
        note = (f"[system] The user confirmed: {pend.label}. Real result: {json.dumps(result, ensure_ascii=False)[:1500]}. "
                "Continue the user's original request if more steps remain; otherwise report the true outcome briefly in the user's language.")
    actions = list((result or {}).pop("client_action", []) or [])
    if ctx.agent_on:
        rep = _agent_reply(ctx, None, hidden=note)
        if rep:
            rep.actions = actions + rep.actions
            return rep
    text = (result or {}).get("message") if approve else "Cancelled. Nothing was changed."
    return Reply(text or "Done.", intent="confirmation", source="system", actions=actions)


def route(ctx, text):
    low = norm(text)
    pend = automation.latest_pending(ctx.user.id)
    if pend and (low in YES or low in NO):
        return finish_confirmation(ctx, pend, low in YES)
    if ctx.agent_on:
        rep = _agent_reply(ctx, text)
        if rep:
            return rep
        ctx.offline_note = f"(OpenAI is unreachable{': ' + llm.last_error if llm.last_error else ''}. Using the offline engine.) "
    elif ctx.awaiting:
        aw = ctx.awaiting
        if low in NO:
            return Reply("Okay, cancelled.", intent="cancel")
        if aw["intent"] in HANDLERS:
            rep = HANDLERS[aw["intent"]](ctx, text, slot=text)
            rep.intent, rep.source = aw["intent"], rep.source if rep.source != "local" else "slot-filling"
            return rep
    m = FOLLOWUP.match(text.strip())
    if m and ctx.last_intent in FOLLOWUP_INTENTS:
        rep = HANDLERS[ctx.last_intent](ctx, text, slot=m.group(1))
        rep.intent, rep.source = ctx.last_intent, "context"
        return rep

    tag = rule_route(text)
    preds = None
    if tag:
        conf, source = 1.0, "rule"
    else:
        preds = get_classifier().predict(text)
        tag, conf = preds[0]
        source = "ml"
        if tag in SOFT_TAGS and KNOWLEDGE_Q.match(text.strip()) and not SELF_REF.search(text):
            conf = 0.0
    if conf < ctx.threshold:
        return fallback(ctx, text, preds or [(tag, conf)])
    if tag not in HANDLERS:  # custom intent added from the admin dataset editor
        resp = pick_response(tag)
        if not resp:
            return fallback(ctx, text, preds or [(tag, conf)])
        return Reply(resp.format(name=ctx.name, bot=ctx.bot), intent=tag, confidence=conf, source=source)
    rep = HANDLERS[tag](ctx, text)
    rep.intent, rep.confidence = tag, conf
    if rep.source == "local":
        rep.source = source
    return rep


def _store_reply(ctx, user, conv, rep, user_text):
    ul = lang.detect(user_text)
    rl = lang.detect(rep.text) if rep.text else ul
    if rep.text and not rep.source == "openai" and ctx.offline_note:
        rep.text = ctx.offline_note + rep.text
    speech = lang.speech_lang(rl if rl != "en" or ul == "en" else ul, ctx.prefs.language)
    doc_id = (rep.card or {}).get("doc_id") or ctx.last_meta.get("doc_id")
    meta_out = {"card": rep.card, "actions": rep.actions, "awaiting": rep.awaiting, "doc_id": doc_id, "lang": rl}
    am = Message(conversation_id=conv.id, user_id=user.id, role="assistant", content=rep.text, intent=(rep.intent or "unknown")[:40],
                 confidence=round(rep.confidence, 3), source=rep.source, meta=json.dumps(meta_out))
    db.session.add(am)
    conv.updated_at = datetime.utcnow()
    db.session.commit()
    return {**am.to_dict(), "actions": rep.actions, "suggestions": rep.suggestions, "lang": rl, "speech_lang": speech}


def process(user, conv_id, text, is_local=False):
    """Handle one user message end to end and persist both sides of the exchange."""
    conv = db.session.get(Conversation, conv_id) if conv_id else None
    if conv and conv.user_id != user.id:
        conv = None
    if not conv:
        conv = Conversation(user_id=user.id, title=text[:60])
        db.session.add(conv)
        db.session.flush()
    ctx = _build_ctx(user, conv, is_local)
    um = Message(conversation_id=conv.id, user_id=user.id, role="user", content=text)
    db.session.add(um)
    db.session.flush()
    try:
        rep = route(ctx, text)
    except Exception as exc:  # never leak a stack trace to the chat
        db.session.rollback()
        conv = db.session.get(Conversation, conv.id) if conv.id and db.session.get(Conversation, conv.id) else Conversation(user_id=user.id, title=text[:60])
        db.session.add(conv)
        db.session.flush()
        um = Message(conversation_id=conv.id, user_id=user.id, role="user", content=text)
        db.session.add(um)
        db.session.flush()
        rep = Reply("Something went wrong while handling that request. It has been logged.", intent="error", source="system")
        AuditLog.add(user.id, "error", f"{exc.__class__.__name__}: {exc}"[:280], False)
    return {"conversation_id": conv.id, "user_message_id": um.id, "reply": _store_reply(ctx, user, conv, rep, text)}


def confirm(user, conv_id, token, approve, is_local=False):
    """Confirm/cancel a pending action from the UI button. Returns the same shape as process(), or None if expired."""
    pend = PendingAction.query.filter_by(token=str(token), user_id=user.id, status="pending").first()
    if not pend or pend.expires_at < utcnow():
        return None
    conv = db.session.get(Conversation, conv_id) if conv_id else None
    if not conv or conv.user_id != user.id:
        conv = Conversation(user_id=user.id, title="Confirmation")
        db.session.add(conv)
        db.session.flush()
    label = "Yes, confirm." if approve else "No, cancel."
    um = Message(conversation_id=conv.id, user_id=user.id, role="user", content=label)
    db.session.add(um)
    db.session.flush()
    ctx = _build_ctx(user, conv, is_local)
    rep = finish_confirmation(ctx, pend, approve)
    return {"conversation_id": conv.id, "user_message_id": um.id, "reply": _store_reply(ctx, user, conv, rep, label)}
