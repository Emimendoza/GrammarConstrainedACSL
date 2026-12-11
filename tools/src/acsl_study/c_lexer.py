"""Small fail-closed C lexer. Offsets refer to the unmodified source string."""
from dataclasses import dataclass
import re


class UnsafeSource(ValueError):
    pass


@dataclass(frozen=True)
class Span:
    kind: str
    start: int
    end: int


def scan(source: str) -> list[Span]:
    # Translation-phase splicing can create comment delimiters across lines.
    # Reject rather than lex a different program from the compiler.
    if re.search(r"\\\r?\n|\?\?[=/('\)!<>-]", source):
        raise UnsafeSource("line splicing or trigraphs require preprocessing")
    spans = []
    i = 0
    while i < len(source):
        start = i
        if source.startswith("/*", i):
            end = source.find("*/", i + 2)
            if end < 0:
                raise UnsafeSource("unterminated block comment")
            i = end + 2
            kind = "annotation" if source.startswith("/*@", start) else "comment"
        elif source.startswith("//", i):
            end = source.find("\n", i + 2)
            i = len(source) if end < 0 else end
            kind = "annotation" if source.startswith("//@", start) else "comment"
        elif source[i] in "\"'":
            quote = source[i]
            i += 1
            while i < len(source) and source[i] != quote:
                if source[i] in "\r\n":
                    raise UnsafeSource("newline in literal")
                i += 2 if source[i] == "\\" else 1
            if i >= len(source):
                raise UnsafeSource("unterminated literal")
            i += 1
            kind = "literal"
        else:
            i += 1
            continue
        spans.append(Span(kind, start, i))
    return spans


def blank(text: str) -> str:
    return "".join(c if c in "\r\n" else " " for c in text)


def strip_annotations(source: str) -> str:
    """Remove annotations without leaving padding or joining C tokens.

    Annotation-only and blank lines disappear, including blank comment lines.
    Nonblank code/comment text, indentation and literals are preserved.
    Original-source offsets belong to the raw source, not this compact view.
    """
    spans = scan(source)
    annotations = [span for span in spans if span.kind == "annotation"]
    result = []
    offset = 0
    for line in re.findall(r"[^\r\n]*(?:\r\n|\r|\n|$)", source):
        if not line:
            continue
        end = offset + len(line)
        overlaps = [span for span in annotations if span.start < end and span.end > offset]
        if not overlaps:
            if line.strip():
                result.append(line)
        else:
            parts = []
            cursor = 0
            for span in overlaps:
                start = max(span.start - offset, 0)
                stop = min(span.end - offset, len(line))
                parts.append(line[cursor:start])
                # A comment is a token separator. Retain physical line endings
                # on lines also containing C code or an ordinary comment.
                parts.append(re.sub(r"[^\r\n]+", " ", line[start:stop]))
                cursor = stop
            parts.append(line[cursor:])
            cleaned = "".join(parts)
            if cleaned.strip():
                if not line[cursor:].strip():
                    ending = re.search(r"(?:\r\n|\r|\n)$", cleaned)
                    newline = ending[0] if ending else ""
                    body = cleaned[:-len(newline)] if newline else cleaned
                    cleaned = body.rstrip(" \t") + newline
                result.append(cleaned)
        offset = end
    return "".join(result)


def masked(source: str, *, literals: bool = True) -> str:
    result = list(source)
    for span in scan(source):
        if literals or span.kind != "literal":
            result[span.start:span.end] = blank(source[span.start:span.end])
    return "".join(result)


def tokens(source: str) -> tuple[str, ...]:
    # Preserve literal bytes and token boundaries for implementation matching.
    pattern = (r'(?:u8|u|U|L)?"(?:\\.|[^"\\])*"|(?:u|U|L)?\'(?:\\.|[^\'\\])*\''
               r'|(?:\d|\.\d)(?:[eEpP][+-]|[\w.])*'
               r'|[A-Za-z_]\w*'
               r'|>>=|<<=|\.\.\.|##|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\|'
               r'|\*=|/=|%=|\+=|-=|&=|\^=|\|=|<:|:>|<%|%>|%:|[^\s]')
    return tuple(re.findall(pattern, masked(source, literals=False)))
