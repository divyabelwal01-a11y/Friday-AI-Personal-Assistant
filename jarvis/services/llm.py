
"""Cloud AI. OpenAI is the primary brain (chat, tool calling, speech-to-text, text-to-speech).
Keys come from environment variables only; with no key everything stays local."""
import base64
import os

import requests

last_error = None


def provider():
    want = os.getenv("AI_PROVIDER", "").strip().lower()
    has_o, has_a = bool(os.getenv("OPENAI_API_KEY")), bool(os.getenv("ANTHROPIC_API_KEY"))
    if want == "openai" and has_o:
        return "openai"
    if want == "anthropic" and has_a:
        return "anthropic"
    if not want:  # OpenAI is the primary brain; Anthropic is only used when no OpenAI key exists
        return "openai" if has_o else "anthropic" if has_a else None
    return None


def available():
    return provider() is not None


def chat(messages, system="", max_tokens=700, image=None):
    """messages: [{'role','content'}]. image: (bytes, mime) attached to the last user turn. Returns text or None."""
    global last_error
    p = provider()
    if not p:
        return None
    try:
        if p == "openai":
            msgs = ([{"role": "system", "content": system}] if system else []) + [dict(m) for m in messages]
            if image:
                b64 = base64.b64encode(image[0]).decode()
                msgs[-1]["content"] = [{"type": "text", "text": msgs[-1]["content"]},
                                       {"type": "image_url", "image_url": {"url": f"data:{image[1]};base64,{b64}"}}]
            r = requests.post("https://api.openai.com/v1/chat/completions", timeout=45,
                              headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
                              json={"model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"), "messages": msgs,
                                    "max_completion_tokens": max_tokens})
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"].strip()
        msgs = [dict(m) for m in messages]
        if image:
            b64 = base64.b64encode(image[0]).decode()
            msgs[-1]["content"] = [{"type": "image", "source": {"type": "base64", "media_type": image[1], "data": b64}},
                                   {"type": "text", "text": msgs[-1]["content"]}]
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=45,
                          headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                          json={"model": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"), "max_tokens": max_tokens,
                                "system": system, "messages": msgs})
        r.raise_for_status()
        return "".join(b.get("text", "") for b in r.json()["content"]).strip()
    except (requests.RequestException, KeyError, ValueError, IndexError) as exc:
        last_error = f"{exc.__class__.__name__}: {str(exc)[:160]}"
        return None


def openai_available():
    return bool(os.getenv("OPENAI_API_KEY"))


def _oa_headers():
    return {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}


def chat_tools(messages, system, tools=None, max_tokens=900):
    """One OpenAI chat turn with optional tool calling. Returns the assistant message dict, or None on failure."""
    global last_error
    if not openai_available():
        return None
    body = {"model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"), "max_completion_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}] + messages}
    if tools:
        body.update(tools=tools, tool_choice="auto")
    try:
        r = requests.post("https://api.openai.com/v1/chat/completions", headers=_oa_headers(), json=body, timeout=60)
        if r.status_code >= 400:
            last_error = f"OpenAI HTTP {r.status_code}: {r.text[:200]}"
            return None
        last_error = None
        return r.json()["choices"][0]["message"]
    except (requests.RequestException, KeyError, ValueError, IndexError) as exc:
        last_error = f"{exc.__class__.__name__}: {str(exc)[:160]}"
        return None


_STT_PROMPT = "Conversation with Friday in Hindi, English or Hinglish. Words like Jarvis, Python, Chrome, YouTube, D drive, File Explorer, WhatsApp. हिंदी, English, Hinglish."


def transcribe(data, filename="speech.wav", mime="audio/wav", language=None):
    """OpenAI speech-to-text. Auto-detects Hindi/English/Hinglish. Returns text, or None on failure."""
    global last_error
    if not openai_available():
        return None
    models = [os.getenv("OPENAI_STT_MODEL", "gpt-4o-mini-transcribe"), "whisper-1"]
    for model in dict.fromkeys(models):
        try:
            fields = {"model": model, "prompt": _STT_PROMPT, "response_format": "json"}
            if language:
                fields["language"] = language
            r = requests.post("https://api.openai.com/v1/audio/transcriptions", headers=_oa_headers(), data=fields,
                              files={"file": (filename, data, mime)}, timeout=60)
            if r.status_code >= 400:
                last_error = f"OpenAI STT HTTP {r.status_code}: {r.text[:160]}"
                continue
            last_error = None
            return (r.json().get("text") or "").strip()
        except (requests.RequestException, ValueError) as exc:
            last_error = f"{exc.__class__.__name__}: {str(exc)[:160]}"
    return None


def synthesize(text, voice="alloy", instructions=None):
    """OpenAI text-to-speech. Returns MP3 bytes, or None on failure."""
    global last_error
    if not openai_available():
        return None
    primary = os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts")
    for model in dict.fromkeys([primary, "tts-1"]):
        body = {"model": model, "voice": voice, "input": text[:3000], "response_format": "mp3"}
        if instructions and model.startswith("gpt-"):
            body["instructions"] = instructions
        try:
            r = requests.post("https://api.openai.com/v1/audio/speech", headers=_oa_headers(), json=body, timeout=60)
            if r.status_code >= 400:
                last_error = f"OpenAI TTS HTTP {r.status_code}: {r.text[:160]}"
                continue
            last_error = None
            return r.content
        except requests.RequestException as exc:
            last_error = f"{exc.__class__.__name__}: {str(exc)[:160]}"
    return None
