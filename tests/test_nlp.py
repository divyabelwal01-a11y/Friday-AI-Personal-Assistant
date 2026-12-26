
import pytest

from jarvis.nlp import engine
from jarvis.nlp.build_dataset import build


@pytest.fixture(scope="module")
def clf(tmp_path_factory):
    d = tmp_path_factory.mktemp("model")
    f = d / "m.joblib"
    engine.train(model_file=f, metrics_file=d / "metrics.json")
    return engine.IntentClassifier(f)


@pytest.mark.parametrize("text,tag", [("hello there", "greeting"), ("what's the weather in london", "weather"),
                                      ("remind me to call dad in 10 minutes", "reminder"), ("lock the computer", "system_control"),
                                      ("summarize my pdf", "summarize_document"), ("play lofi music on youtube", "youtube"),
                                      ("tell me a joke", "joke"), ("take a note buy milk", "note_add")])
def test_intents(clf, text, tag):
    assert clf.predict(text)[0][0] == tag


def test_gibberish_has_low_confidence(clf):
    assert clf.predict("zxqv blorp wumpus")[0][1] < 0.35


def test_dataset_is_substantial():
    intents = engine.load_intents()
    assert len(intents) >= 40 and sum(len(i["patterns"]) for i in intents) >= 600
    assert build() and engine.load_intents()
