
"""Unit tests for the pure-Python parts: calculator, time parser, documents, code helper."""
from datetime import datetime

import pytest

from jarvis.services import codehelp, documents, skills
from jarvis.services.timeparse import parse_when

NOW = datetime(2026, 10, 31, 14, 30)


@pytest.mark.parametrize("text,expected", [("12 times 8", 96), ("what is 15 percent of 240", 36), ("square root of 144", 12),
                                           ("2 to the power of 10", 1024), ("100 divided by 8", 12.5), ("3 * (4 + 5)", 27)])
def test_math(text, expected):
    assert skills.solve_math(text)[1] == expected


@pytest.mark.parametrize("bad", ['__import__("os").system("x")', "open('f')", "hello world", "9**9**9"])
def test_math_rejects_unsafe(bad):
    with pytest.raises(Exception):
        skills.solve_math(bad)


def test_relative_time():
    when, rest = parse_when("call mom in 10 minutes", NOW)
    assert when == datetime(2026, 10, 31, 14, 40) and rest == "call mom"


def test_tomorrow_time():
    when, rest = parse_when("buy milk tomorrow at 9am", NOW)
    assert when == datetime(2026, 11, 1, 9, 0) and rest == "buy milk"


def test_no_time():
    assert parse_when("finish report", NOW)[0] is None


def test_tonight():
    assert parse_when("tonight at 8 watch movie", NOW)[0] == datetime(2026, 10, 31, 20, 0)


def test_summary_and_answer():
    text = ("The deadline for the project is 15 December. Voice control uses the browser speech engine. "
            "Reminders are stored in SQLite for each user. Administrators manage datasets from a dashboard. "
            "The assistant can summarize PDF documents quickly.")
    assert documents.summarize(text, 2)["summary"]
    assert "15 December" in documents.answer("When is the deadline?", text)["answer"]


def test_code_review_flags_issues():
    out = "\n".join(codehelp.analyze_python("def f(a=[]):\n    try:\n        eval(a)\n    except:\n        pass\n"))
    assert "mutable default" in out and "bare" in out and "eval" in out


def test_snippet_lookup():
    assert "def fibonacci" in codehelp.assist("write a fibonacci function", use_llm=False)["text"]
