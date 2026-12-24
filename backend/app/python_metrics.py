"""Parse bounded Python samples in a separate interpreter. Never import repository modules."""

import ast
import json
from pathlib import Path
import subprocess
import sys
import warnings


def measure(sources):
    totals = dict(parsed=0, unparsed=0, functions=0, over_50_lines=0, bare_except=0)
    for source in sources:
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError, OverflowError):
            totals["unparsed"] += 1
            continue
        totals["parsed"] += 1
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                totals["functions"] += 1
                totals["over_50_lines"] += node.end_lineno - node.lineno >= 50
            elif isinstance(node, ast.ExceptHandler) and node.type is None:
                totals["bare_except"] += 1
    return totals


def python_evidence(snapshot):
    sources = [f.content for f in snapshot.files if f.path.lower().endswith(".py")]
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-S", str(Path(__file__).resolve())],
            input=json.dumps(sources).encode(), stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=4, check=True,
        )
        metrics = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        metrics = {"unavailable": True, "unparsed": len(sources)}
    return [{"category": "code", "metric": "python_ast", "value": metrics}]


if __name__ == "__main__":
    warnings.simplefilter("ignore")
    print(json.dumps(measure(json.load(sys.stdin))))
