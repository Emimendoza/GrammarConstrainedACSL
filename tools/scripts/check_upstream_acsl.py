#!/usr/bin/env python3
"""Audit pinned Frama-C annotations with the project's unchanged GBNF verifier."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent.parent
FIXTURES = TOOLS / "tests/fixtures/frama-c-33.0"
sys.path.insert(0, str(TOOLS / "src"))
from acsl_study.c_lexer import scan  # noqa: E402

VALID = "Input string is valid according to the grammar."
INVALID_PREFIX = "Input string is invalid according to the grammar"

EXPECTED = {
    "accepted_by_framac": "accepted",
    "context_invalid": "accepted",
    "line_comment_control": "rejected",
    "statement_control": "accepted",
}


def check(validator, grammar, fixture, data):
    fixture.write_bytes(data)
    try:
        rc = subprocess.run([validator, grammar, fixture], capture_output=True,
                            text=True, encoding="utf-8", errors="backslashreplace",
                            timeout=10, check=False)
    except subprocess.TimeoutExpired:
        return "tool_error", "verification exceeded 10 seconds"
    stdout = rc.stdout.splitlines()
    if rc.returncode == 0 and stdout and stdout[0] == VALID:
        return "accepted", ""
    if rc.returncode == 0 and stdout and stdout[0].startswith(INVALID_PREFIX):
        return "rejected", rc.stdout.strip()
    return "tool_error", (rc.stdout + rc.stderr).strip()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--validator", type=Path, default=TOOLS / "bin/gbnf-validator")
    p.add_argument("--grammar", type=Path, default=TOOLS / "gbnf/acsl.gbnf")
    p.add_argument("--check", action="store_true", help="fail when outcomes differ from the manifest expectations")
    p.add_argument("--json", type=Path, help="write full per-case report")
    args = p.parse_args()
    for path in [args.validator, args.grammar]:
        if not path.is_file():
            p.error(f"missing {path}")
    args.validator = args.validator.resolve()
    args.grammar = args.grammar.resolve()

    manifest = json.loads((FIXTURES / "cases.json").read_text())
    rows, skipped = [], 0
    with tempfile.TemporaryDirectory() as tdir:
        fixture = Path(tdir) / "annotation.acsl"
        for name, groups in manifest.items():
            original = (FIXTURES / "upstream" / name).read_bytes()
            # The pinned fixtures are UTF-8. Slice the original decoded text without
            # normalizing newline sequences; re-encoding must reproduce the input.
            source = original.decode("utf-8")
            annotations = [span for span in scan(source) if span.kind == "annotation"]
            spans = {source.count("\n", 0, span.start) + 1: span for span in annotations}
            if len(spans) != len(annotations):
                p.error(f"multiple annotations on one line in {name}")
            selected = set()
            for classification, lines in groups.items():
                if classification not in EXPECTED:
                    p.error(f"unrecognized case group {classification!r} in {name}")
                for line in lines:
                    if line not in spans or line in selected:
                        p.error(f"missing or duplicate annotation at {name}:{line}")
                    selected.add(line)
                    span = spans[line]
                    data = source[span.start:span.end].encode("utf-8")
                    result, diagnostics = check(args.validator, args.grammar, fixture, data)
                    rows.append(dict(file=name, line=line, classification=classification,
                                     result=result, expected=EXPECTED[classification],
                                     annotation_sha256=sha(data),
                                     diagnostics=diagnostics))
                    print(f"{classification:22} {result:10} {name}:{line}")
            skipped += len(spans) - len(selected)
    counts = {g: dict(Counter(r["result"] for r in rows if r["classification"] == g))
              for g in sorted({r["classification"] for r in rows})}
    print(f"Summary: {json.dumps(counts, sort_keys=True)}; {skipped} other annotations not tested")
    unexpected = [r for r in rows if r["result"] != r["expected"]]
    if args.json:
        args.json.write_text(json.dumps(dict(counts=counts, skipped=skipped, unexpected=len(unexpected),
            grammar_sha256=sha(args.grammar.read_bytes()),
            validator_sha256=sha(args.validator.read_bytes()), cases=rows), indent=2) + "\n")
    if args.check:
        for row in unexpected:
            print(f'Unexpected at {row["file"]}:{row["line"]}: expected {row["expected"]}, got {row["result"]}',
                  file=sys.stderr)
    return int((args.check and bool(unexpected)) or any(r["result"] == "tool_error" for r in rows))


if __name__ == "__main__":
    sys.exit(main())
