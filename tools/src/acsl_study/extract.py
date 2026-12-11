"""Conservative extraction: ordinary top-level C function definitions only."""
from dataclasses import dataclass
import re
from .c_lexer import masked, scan, tokens


class ExtractionError(ValueError):
    def __init__(self, reason: str, detail: str):
        super().__init__(detail)
        self.reason = reason


@dataclass(frozen=True)
class Function:
    name: str
    start: int
    body_start: int
    end: int
    signature: str


def functions(source: str) -> list[Function]:
    code = masked(source)
    # Conditional compilation makes function identity configuration-dependent.
    if re.search(r"^\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b", code, re.M):
        raise ExtractionError("unsupported_c_syntax", "conditional preprocessing")
    code = re.sub(r"^[ \t]*#[^\n]*", lambda m: " " * len(m[0]), code, flags=re.M)
    result = []
    boundary = 0
    i = 0
    while i < len(code):
        if code[i] == ";":
            boundary = i + 1
        elif code[i] == "}":
            raise ExtractionError("parse_failure", "unmatched closing brace")
        elif code[i] == "{":
            header = code[boundary:i]
            # No attributes, K&R definitions, aggregate return definitions,
            # function pointers or nested declarators in this safe subset.
            match = re.fullmatch(r"\s*([A-Za-z_]\w*(?:\s+|\s*\*\s*))+?([A-Za-z_]\w*)\s*\(([^(){};]*)\)\s*", header)
            if not match:
                raise ExtractionError("unsupported_c_syntax", "unsupported top-level declarator")
            start = boundary + len(header) - len(header.lstrip())
            depth = 1
            j = i + 1
            while j < len(code) and depth:
                depth += (code[j] == "{") - (code[j] == "}")
                j += 1
            if depth:
                raise ExtractionError("parse_failure", "unclosed function body")
            result.append(Function(match[2], start, i, j, source[start:i].strip()))
            boundary = j
            i = j - 1
        i += 1
    if code[boundary:].strip():
        raise ExtractionError("parse_failure", "unrecognized trailing declaration")
    return result


def contract_before(source: str, function: Function):
    spans = scan(source)
    candidates = []
    cursor = function.start
    for span in reversed(spans):
        if span.end > cursor:
            continue
        if source[span.end:cursor].strip():
            break
        if span.kind == "annotation":
            candidates.append(span)
        elif span.kind != "comment":
            break
        cursor = span.start
    contracts = [s for s in candidates if re.search(
        r"\b(requires|ensures|assigns|behavior|terminates|decreases|allocates|frees|exits)\b",
        source[s.start:s.end])]
    if not contracts:
        raise ExtractionError("missing_contract", "no immediately preceding function contract")
    if len(contracts) != 1:
        raise ExtractionError("ambiguous_contract", "multiple adjacent function contracts")
    span = contracts[0]
    text = source[span.start:span.end]
    if not text.startswith("/*@") or not text.endswith("*/"):
        raise ExtractionError("unsupported_contract", "reference must be one block annotation")
    if re.search(r"#\s*include|\b(?:int|void|char|float|double)\s+\w+\s*\([^;]*\)\s*\{", text):
        raise ExtractionError("contract_contains_c_code", "C code in contract")
    if re.search(r"\b(loop\s+(?:invariant|assigns|variant)|assert|predicate|axiomatic|lemma|logic)\b", text):
        raise ExtractionError("ambiguous_contract", "mixed contract and auxiliary declarations")
    return span, text


def match_target(implementation: str, full_source: str):
    targets = functions(implementation)
    if len(targets) != 1:
        raise ExtractionError("multiple_target_functions", f"found {len(targets)} target definitions")
    target = targets[0]
    matches = [f for f in functions(full_source) if f.name == target.name]
    if len(matches) != 1:
        raise ExtractionError("ambiguous_target", "target name does not identify one definition")
    found = matches[0]
    if tokens(implementation[target.start:target.end]) != tokens(full_source[found.start:found.end]):
        raise ExtractionError("implementation_mismatch", "target tokens differ from verified source")
    return found
