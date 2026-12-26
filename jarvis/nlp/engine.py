
"""Intent classifier: word+char TF-IDF -> Logistic Regression (Scikit-learn), tokenized with NLTK."""
import json
import random
import threading
from collections import Counter
from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import FeatureUnion, Pipeline

from .text import tokenize

DATA_DIR = Path(__file__).parent / "data"
MODEL_DIR = Path(__file__).parent / "models"
INTENTS_FILE = DATA_DIR / "intents.json"
MODEL_FILE = MODEL_DIR / "intent_model.joblib"
METRICS_FILE = MODEL_DIR / "metrics.json"


def load_intents(path=INTENTS_FILE):
    return json.loads(Path(path).read_text(encoding="utf-8"))["intents"]


def save_intents(intents, path=INTENTS_FILE):
    Path(path).write_text(json.dumps({"intents": intents}, indent=2, ensure_ascii=False), encoding="utf-8")


def build_pipeline():
    features = FeatureUnion([
        ("word", TfidfVectorizer(tokenizer=tokenize, lowercase=False, token_pattern=None,
                                 ngram_range=(1, 2), sublinear_tf=True)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True)),
    ])
    return Pipeline([("features", features),
                     ("clf", LogisticRegression(max_iter=4000, C=30, class_weight="balanced"))])


def train(intents_file=INTENTS_FILE, model_file=MODEL_FILE, metrics_file=METRICS_FILE):
    """Train on the intents dataset, save the model + metrics, return the metrics dict."""
    intents = load_intents(intents_file)
    X, y = [], []
    for it in intents:
        for p in it.get("patterns", []):
            X.append(p)
            y.append(it["tag"])
    counts = Counter(y)
    if len(counts) < 2:
        raise ValueError("The dataset needs at least two intents with patterns.")
    metrics = {"examples": len(X), "intents": len(counts), "min_examples_per_intent": min(counts.values())}
    if min(counts.values()) >= 3:
        k = min(5, min(counts.values()))
        scores = cross_val_score(build_pipeline(), X, y, cv=StratifiedKFold(k, shuffle=True, random_state=42))
        metrics.update(cv_folds=k, cv_accuracy=round(float(scores.mean()), 4))
    pipe = build_pipeline().fit(X, y)
    Path(model_file).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(pipe, model_file)
    Path(metrics_file).write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics


class IntentClassifier:
    def __init__(self, model_file=MODEL_FILE):
        self.model_file = Path(model_file)
        self.pipe = None
        self._lock = threading.Lock()

    def load(self):
        if self.model_file.exists():
            self.pipe = joblib.load(self.model_file)
        return self.pipe is not None

    def ensure(self):
        with self._lock:
            if self.pipe is None and not self.load():
                train(model_file=self.model_file)
                self.load()

    def retrain(self):
        with self._lock:
            metrics = train(model_file=self.model_file)
            self.load()
        return metrics

    def predict(self, text, top_k=3):
        self.ensure()
        probs = self.pipe.predict_proba([text])[0]
        classes = self.pipe.classes_
        order = probs.argsort()[::-1][:top_k]
        return [(str(classes[i]), float(probs[i])) for i in order]


_classifier = None


def get_classifier():
    global _classifier
    if _classifier is None:
        _classifier = IntentClassifier()
    return _classifier


def pick_response(tag, default=""):
    for it in load_intents():
        if it["tag"] == tag and it.get("responses"):
            return random.choice(it["responses"])
    return default
