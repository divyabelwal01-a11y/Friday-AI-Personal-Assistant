
"""Tokenizer shared by training and inference (NLTK Porter stemmer; no corpus downloads needed)."""
import re
from functools import lru_cache

from nltk.stem import PorterStemmer

_stemmer = PorterStemmer()
_TOKEN_RE = re.compile(r"[a-z0-9']+")


@lru_cache(maxsize=20000)
def _stem(tok):
    return _stemmer.stem(tok)


def tokenize(text):
    return [_stem(t.replace("'", "")) for t in _TOKEN_RE.findall(text.lower()) if t.replace("'", "")]
