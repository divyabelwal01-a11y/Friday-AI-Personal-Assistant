
"""Document reading, extractive summarisation, question answering and image understanding."""
import io
import re
import zipfile

import numpy as np
from defusedxml import ElementTree as ET
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from . import llm

DOC_EXT = {".pdf", ".txt", ".md", ".csv", ".docx", ".py", ".js", ".json", ".html", ".log"}
IMG_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MAX_CHARS = 400_000


def extract_text(path, ext):
    ext = ext.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
    elif ext == ".docx":
        with zipfile.ZipFile(path) as z:
            root = ET.fromstring(z.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        text = "\n".join("".join(t.text or "" for t in p.iter(ns + "t")) for p in root.iter(ns + "p"))
    else:
        text = open(path, "r", encoding="utf-8", errors="replace").read()
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        raise ValueError("No readable text found (scanned PDFs need OCR, which isn't included).")
    return text[:MAX_CHARS]


def sentences(text):
    parts = re.split(r"(?<=[.!?])\s+|\n{2,}|\n(?=[A-Z0-9\-•])", text)
    return [s.strip() for s in parts if len(s.strip()) > 25]


def keywords(text, n=8):
    try:
        cv = CountVectorizer(stop_words="english", max_features=2000, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]{2,}\b")
        counts = cv.fit_transform([text]).toarray()[0]
    except ValueError:
        return []
    vocab = np.array(cv.get_feature_names_out())
    return [str(w) for w in vocab[counts.argsort()[::-1][:n]]]


def summarize(text, n=5):
    """Returns {'summary', 'keywords', 'mode'}; uses the LLM when configured, else TF-IDF sentence ranking."""
    kws = keywords(text)
    if llm.available():
        out = llm.chat([{"role": "user", "content": "Summarize this document in 5 concise bullet points:\n\n" + text[:12000]}],
                       system="You write accurate, concise summaries.", max_tokens=500)
        if out:
            return {"summary": out, "keywords": kws, "mode": llm.provider()}
    sents = sentences(text)
    if len(sents) <= n:
        return {"summary": "\n".join("- " + s for s in sents) or text[:600], "keywords": kws, "mode": "local-extractive"}
    vec = TfidfVectorizer(stop_words="english")
    try:
        m = vec.fit_transform(sents)
    except ValueError:
        return {"summary": text[:600], "keywords": kws, "mode": "local-extractive"}
    centroid = np.asarray(m.mean(axis=0))
    scores = cosine_similarity(m, centroid).ravel() * (1 + 0.15 * np.log1p([len(s.split()) for s in sents]))
    keep = sorted(scores.argsort()[::-1][:n])
    return {"summary": "\n".join("- " + sents[i] for i in keep), "keywords": kws, "mode": "local-extractive"}


def answer(question, text, k=3):
    """Retrieve the passages most similar to the question (TF-IDF cosine); LLM composes an answer when available."""
    sents = sentences(text)
    if not sents:
        return {"answer": "The document has no readable sentences.", "passages": [], "mode": "local"}
    chunks = [" ".join(sents[i:i + 3]) for i in range(0, len(sents), 2)]
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True)
    try:
        m = vec.fit_transform(chunks + [question])
    except ValueError:
        return {"answer": "I couldn't analyse that question.", "passages": [], "mode": "local"}
    sims = cosine_similarity(m[-1], m[:-1]).ravel()
    order = sims.argsort()[::-1][:k]
    top = [(chunks[i], float(sims[i])) for i in order if sims[i] > 0.04]
    if not top:
        return {"answer": "I couldn't find anything about that in the document.", "passages": [], "mode": "local"}
    passages = [c for c, _ in top]
    if llm.available():
        out = llm.chat([{"role": "user", "content": "Answer using only these excerpts. If the answer isn't there, say so.\n\nExcerpts:\n"
                         + "\n---\n".join(passages) + f"\n\nQuestion: {question}"}], max_tokens=400)
        if out:
            return {"answer": out, "passages": passages, "mode": llm.provider()}
    qv = TfidfVectorizer(stop_words="english").fit(sentences(passages[0]) + [question])
    best = max(sentences(passages[0]) or [passages[0]], key=lambda s: float(cosine_similarity(qv.transform([question]), qv.transform([s]))[0, 0]))
    return {"answer": best, "passages": passages, "mode": "local-retrieval"}


def analyze_image(data, mime, question=""):
    """Vision LLM when configured; otherwise real local measurements (size, colours, brightness, EXIF)."""
    from PIL import ExifTags, Image
    img = Image.open(io.BytesIO(data))
    img.load()
    rgb = img.convert("RGB")
    small = rgb.copy()
    small.thumbnail((120, 120))
    pal = small.quantize(5).convert("RGB").getcolors(10000) or []
    colors = [f"#{r:02x}{g:02x}{b:02x}" for _, (r, g, b) in sorted(pal, reverse=True)[:5]]
    arr = np.asarray(small.convert("L"), dtype=float)
    brightness = float(arr.mean())
    facts = {"format": img.format, "width": img.width, "height": img.height,
             "orientation": "landscape" if img.width > img.height else "portrait" if img.height > img.width else "square",
             "brightness": "bright" if brightness > 170 else "dark" if brightness < 85 else "balanced",
             "dominant_colors": colors}
    exif = getattr(img, "getexif", lambda: {})()
    tags = {ExifTags.TAGS.get(k, k): str(v)[:40] for k, v in dict(exif).items() if ExifTags.TAGS.get(k) in ("Make", "Model", "DateTime")}
    if tags:
        facts["exif"] = tags
    if llm.available():
        out = llm.chat([{"role": "user", "content": question or "Describe this image in detail."}], max_tokens=500, image=(data, mime))
        if out:
            return {"description": out, "facts": facts, "mode": llm.provider()}
    desc = (f"This is a {facts['orientation']} {facts['format']} image, {img.width}x{img.height}px, overall {facts['brightness']}. "
            f"Dominant colours: {', '.join(colors)}. Add an OpenAI or Anthropic API key to get object-level descriptions.")
    return {"description": desc, "facts": facts, "mode": "local-metrics"}
