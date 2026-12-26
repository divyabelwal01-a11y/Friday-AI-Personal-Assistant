
"""Code assistance: Python static analysis (ast), a snippet library, and LLM help when configured."""
import ast
import re

from . import llm

SNIPPETS = [
    (("fibonacci",), "python", "def fibonacci(n):\n    a, b = 0, 1\n    for _ in range(n):\n        yield a\n        a, b = b, a + b\n\nprint(list(fibonacci(10)))"),
    (("binary search",), "python", "def binary_search(items, target):\n    lo, hi = 0, len(items) - 1\n    while lo <= hi:\n        mid = (lo + hi) // 2\n        if items[mid] == target:\n            return mid\n        if items[mid] < target:\n            lo = mid + 1\n        else:\n            hi = mid - 1\n    return -1"),
    (("flask", "hello"), "python", "from flask import Flask\n\napp = Flask(__name__)\n\n@app.route('/')\ndef home():\n    return 'Hello, World!'\n\nif __name__ == '__main__':\n    app.run(debug=True)"),
    (("reverse", "string"), "python", "def reverse_string(s: str) -> str:\n    return s[::-1]"),
    (("csv",), "python", "import csv\n\nwith open('data.csv', newline='', encoding='utf-8') as f:\n    for row in csv.DictReader(f):\n        print(row)"),
    (("sort", "dictionar"), "python", "people = [{'name': 'Ana', 'age': 31}, {'name': 'Raj', 'age': 25}]\npeople.sort(key=lambda p: p['age'])\nprint(people)"),
    (("palindrome",), "python", "def is_palindrome(s: str) -> bool:\n    cleaned = ''.join(c.lower() for c in s if c.isalnum())\n    return cleaned == cleaned[::-1]"),
    (("factorial",), "python", "def factorial(n):\n    result = 1\n    for i in range(2, n + 1):\n        result *= i\n    return result"),
    (("http", "request"), "python", "import requests\n\nr = requests.get('https://api.github.com', timeout=10)\nr.raise_for_status()\nprint(r.json())"),
    (("debounce",), "javascript", "function debounce(fn, ms = 300) {\n  let t;\n  return (...args) => {\n    clearTimeout(t);\n    t = setTimeout(() => fn(...args), ms);\n  };\n}"),
    (("fetch", "json"), "javascript", "async function getJson(url) {\n  const res = await fetch(url);\n  if (!res.ok) throw new Error(res.status);\n  return res.json();\n}"),
]
FENCE = re.compile(r"```(\w+)?\n?(.*?)```", re.S)


def extract_code(text):
    m = FENCE.search(text)
    if m:
        return (m.group(1) or "").lower(), m.group(2).strip()
    return "", ""


def analyze_python(code):
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [f"Syntax error on line {exc.lineno}: {exc.msg}."]
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    imports = [a.asname or a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names]
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    out = [f"Structure: {len(funcs)} function(s), {len(classes)} class(es), {len(code.splitlines())} lines."]
    for f in funcs:
        branches = sum(isinstance(n, (ast.If, ast.For, ast.While, ast.Try, ast.BoolOp)) for n in ast.walk(f))
        out.append(f"- `{f.name}({', '.join(a.arg for a in f.args.args)})` - complexity about {branches + 1}")
    issues = []
    for n in ast.walk(tree):
        if isinstance(n, ast.ExceptHandler) and n.type is None:
            issues.append(f"Line {n.lineno}: bare `except:` hides real errors; catch specific exceptions.")
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if any(isinstance(d, (ast.List, ast.Dict, ast.Set)) for d in n.args.defaults):
                issues.append(f"Line {n.lineno}: mutable default argument in `{n.name}`; use None and create it inside.")
            if not ast.get_docstring(n):
                issues.append(f"Line {n.lineno}: `{n.name}` has no docstring.")
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("eval", "exec"):
            issues.append(f"Line {n.lineno}: `{n.func.id}` on untrusted input is a security risk.")
    issues += [f"Import `{i}` looks unused." for i in imports if i not in names]
    out.append("Review notes:" if issues else "No common issues found.")
    out += ["- " + i for i in issues[:10]]
    return out


def assist(text, code="", language="", use_llm=True):
    """Returns {'text','source'}."""
    if use_llm and llm.available():
        prompt = text + (f"\n\n```{language}\n{code}\n```" if code and "```" not in text else "")
        out = llm.chat([{"role": "user", "content": prompt}], system="You are a precise senior engineer. Be concise and show code in fenced blocks.", max_tokens=900)
        if out:
            return {"text": out, "source": llm.provider()}
    if code:
        lang = language or ("python" if re.search(r"\bdef |\bimport |print\(", code) else "")
        if lang in ("python", "py"):
            return {"text": "**Python analysis**\n" + "\n".join(analyze_python(code)), "source": "local-ast"}
        return {"text": f"I can only analyse Python locally ({len(code.splitlines())} lines received). Add an AI API key for other languages.", "source": "local"}
    low = text.lower()
    for keys, lang, snippet in SNIPPETS:
        if all(k in low for k in keys):
            return {"text": f"Here's a working example:\n```{lang}\n{snippet}\n```", "source": "local-snippets"}
    topics = ", ".join(k[0] for k, _, _ in SNIPPETS[:8])
    return {"text": "Paste code in a ``` block and I'll analyse it, or ask for an example such as: " + topics + ". For open-ended coding help, add an AI API key.", "source": "local"}
