
"""Smart features: safe calculator, time, weather (Open-Meteo), news (RSS), Wikipedia, translation, jokes."""
import ast
import math
import operator
import random
import re
from datetime import datetime
from urllib.parse import quote, quote_plus

import requests
from defusedxml import ElementTree as ET

HTTP_TIMEOUT = 8
UA = {"User-Agent": "JarvisAI/1.0 (UPDATEGADH educational project; https://updategadh.com/)"}


class SkillError(Exception):
    """A user-presentable failure (network down, nothing found, bad input)."""


def http_get(url, **params):
    try:
        r = requests.get(url, params=params or None, headers=UA, timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        return r
    except requests.RequestException as exc:
        raise SkillError("I couldn't reach the online service. Please check your internet connection.") from exc


# ---------------------------------------------------------------- calculator
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "log": math.log, "log10": math.log10,
          "abs": abs, "round": round, "floor": math.floor, "ceil": math.ceil, "factorial": math.factorial}
_CONSTS = {"pi": math.pi, "e": math.e}


def safe_eval(expr):
    """Evaluate arithmetic with an AST whitelist. Never uses eval()."""
    if len(expr) > 200:
        raise ValueError("Expression too long")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(b) > 1000:
                raise ValueError("Exponent too large")
            return _OPS[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Name) and n.id in _CONSTS:
            return _CONSTS[n.id]
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords:
            args = [ev(a) for a in n.args]
            if n.func.id == "factorial" and (args[0] > 500 or args[0] < 0 or args[0] != int(args[0])):
                raise ValueError("Bad factorial")
            return _FUNCS[n.func.id](*args)
        raise ValueError("Unsupported expression")

    return ev(ast.parse(expr, mode="eval"))


_WORDS = [(r"square root of\s+([\d.]+)", r"sqrt(\1)"), (r"([\d.]+)\s*(?:%|percent)\s*of\s*([\d.]+)", r"((\1/100)*\2)"),
          (r"([\d.]+)\s*squared", r"(\1**2)"), (r"([\d.]+)\s*cubed", r"(\1**3)"),
          (r"\bto the power of\b|\bpower\b|\^", "**"), (r"\bplus\b", "+"), (r"\bminus\b", "-"),
          (r"\bmultiplied by\b|\btimes\b|×", "*"), (r"(?<=\d)\s*x\s*(?=\d)", "*"), (r"\bdivided by\b|\bover\b|÷", "/"),
          (r"\bmodulo\b|\bmod\b", "%")]


def solve_math(text):
    """Turn spoken/typed maths into (expression, result). Raises ValueError when it can't."""
    t = text.lower().strip(" ?=.!")
    t = re.sub(r"^(?:please\s+)?(?:can you\s+)?(?:what(?:'s| is)|calculate|compute|how much is|solve|evaluate|tell me|do the math|work out)\s+", "", t)
    for pat, rep in _WORDS:
        t = re.sub(pat, rep, t)
    t = t.replace(",", "").strip()
    if not re.fullmatch(r"[0-9+\-*/().%\s a-z_]+", t) or not re.search(r"\d", t):
        raise ValueError("not math")
    result = safe_eval(t)
    if isinstance(result, float):
        result = int(result) if result.is_integer() and abs(result) < 1e15 else float(f"{result:.10g}")
    return t, result


# ---------------------------------------------------------------- time
CITY_TZ = {"london": "Europe/London", "new york": "America/New_York", "tokyo": "Asia/Tokyo", "paris": "Europe/Paris",
           "sydney": "Australia/Sydney", "dubai": "Asia/Dubai", "delhi": "Asia/Kolkata", "mumbai": "Asia/Kolkata",
           "los angeles": "America/Los_Angeles", "chicago": "America/Chicago", "singapore": "Asia/Singapore",
           "berlin": "Europe/Berlin", "beijing": "Asia/Shanghai", "moscow": "Europe/Moscow", "toronto": "America/Toronto",
           "jaipur": "Asia/Kolkata", "bangalore": "Asia/Kolkata", "san francisco": "America/Los_Angeles"}


def current_time(city=None):
    if city:
        tz = CITY_TZ.get(city.lower().strip())
        if not tz:
            raise SkillError(f"I don't have the timezone for {city} yet.")
        try:
            from zoneinfo import ZoneInfo
            now = datetime.now(ZoneInfo(tz))
        except Exception as exc:
            raise SkillError("Timezone data is unavailable. Install the 'tzdata' package.") from exc
        return f"It's {now.strftime('%I:%M %p').lstrip('0')} in {city.title()} ({now.strftime('%A')})."
    return f"It's {datetime.now().strftime('%I:%M %p').lstrip('0')}."


def current_date():
    return f"Today is {datetime.now().strftime('%A, %d %B %Y')}."


# ---------------------------------------------------------------- weather
WMO = {0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "rain showers", 81: "heavy rain showers",
       82: "violent rain showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorm",
       96: "thunderstorm with hail", 99: "severe thunderstorm with hail"}


def weather(city):
    geo = http_get("https://geocoding-api.open-meteo.com/v1/search", name=city, count=1, language="en", format="json").json()
    if not geo.get("results"):
        raise SkillError(f"I couldn't find a place called {city}.")
    g = geo["results"][0]
    f = http_get("https://api.open-meteo.com/v1/forecast", latitude=g["latitude"], longitude=g["longitude"],
                 current="temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                 daily="temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
                 timezone="auto", forecast_days=3).json()
    c, d = f["current"], f["daily"]
    days = [{"date": d["time"][i], "max": d["temperature_2m_max"][i], "min": d["temperature_2m_min"][i],
             "rain": d["precipitation_probability_max"][i], "desc": WMO.get(d["weather_code"][i], "")} for i in range(len(d["time"]))]
    return {"city": f"{g['name']}, {g.get('country', '')}".strip(", "), "temp": c["temperature_2m"],
            "feels": c["apparent_temperature"], "humidity": c["relative_humidity_2m"], "wind": c["wind_speed_10m"],
            "desc": WMO.get(c["weather_code"], "unknown conditions"), "forecast": days}


# ---------------------------------------------------------------- news
def news(topic=None, feed=None, limit=5):
    url = (f"https://news.google.com/rss/search?q={quote_plus(topic)}&hl=en-IN&gl=IN&ceid=IN:en" if topic
           else (feed or "http://feeds.bbci.co.uk/news/rss.xml"))
    r = http_get(url)
    try:
        root = ET.fromstring(r.content)
    except Exception as exc:
        raise SkillError("The news feed returned something I couldn't read.") from exc
    items = []
    for it in root.iter("item"):
        title, link = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
        if title and link.startswith("http"):
            items.append({"title": title, "link": link, "date": (it.findtext("pubDate") or "")[:25]})
        if len(items) >= limit:
            break
    if not items:
        raise SkillError("I couldn't find any headlines right now.")
    return items


# ---------------------------------------------------------------- wikipedia
def _trim(text, limit=650):
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end > 200 else cut.rstrip() + "..."


def wiki(query):
    s = http_get("https://en.wikipedia.org/w/api.php", action="query", list="search", srsearch=query,
                 srlimit=1, format="json").json()
    hits = s.get("query", {}).get("search", [])
    if not hits:
        return None
    title = hits[0]["title"]
    d = http_get("https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(title.replace(" ", "_"), safe="")).json()
    extract = d.get("extract", "")
    if not extract:
        return None
    if d.get("type") == "disambiguation":
        extract += " (This term has several meanings.)"
    return {"title": d.get("title", title), "extract": _trim(extract),
            "url": d.get("content_urls", {}).get("desktop", {}).get("page"),
            "thumbnail": (d.get("thumbnail") or {}).get("source")}


# ---------------------------------------------------------------- translation
LANGS = {"spanish": "es", "french": "fr", "german": "de", "hindi": "hi", "italian": "it", "portuguese": "pt",
         "japanese": "ja", "korean": "ko", "chinese": "zh-CN", "arabic": "ar", "russian": "ru", "bengali": "bn",
         "tamil": "ta", "telugu": "te", "urdu": "ur", "turkish": "tr", "dutch": "nl", "marathi": "mr",
         "gujarati": "gu", "punjabi": "pa", "english": "en"}


def translate(text, language, source="en"):
    code = LANGS.get(language.lower().strip())
    if not code:
        raise SkillError(f"I don't support {language} yet. Try: " + ", ".join(sorted(LANGS)[:8]) + "...")
    data = http_get("https://api.mymemory.translated.net/get", q=text[:480], langpair=f"{source}|{code}").json()
    out = (data.get("responseData") or {}).get("translatedText")
    if not out:
        raise SkillError("The translation service didn't return a result.")
    return out, code


# ---------------------------------------------------------------- jokes & motivation
JOKES = [
    "Why do programmers prefer dark mode? Because light attracts bugs.",
    "I told my computer I needed a break. It said: no problem, I'll go to sleep.",
    "Why did the developer go broke? Because he used up all his cache.",
    "There are 10 kinds of people: those who understand binary and those who don't.",
    "A SQL query walks into a bar, sees two tables and asks: can I join you?",
    "Why was the JavaScript developer sad? He didn't know how to null his feelings.",
    "How many programmers does it take to change a light bulb? None, that's a hardware problem.",
    "Why do Python developers wear glasses? Because they can't C.",
    "My code never has bugs. It just develops random features.",
    "Why did the AI cross the road? To optimize the other side.",
    "What's a computer's favourite snack? Microchips.",
    "Debugging: being the detective in a crime movie where you are also the murderer.",
]
MOTIVATION = [
    "Small steps every day beat big plans you never start. Take the next small step.",
    "You don't need to feel ready. You only need to begin, and momentum will do the rest.",
    "Progress is quiet. Keep showing up and the results will make the noise.",
    "Hard things become routine through repetition. Do one rep today.",
    "Done is better than perfect, and perfect never ships.",
    "Your future self is relying on the work you do now. Make them proud.",
]


def random_joke():
    return random.choice(JOKES)


def random_motivation():
    return random.choice(MOTIVATION)
