import pytest
from acsl_study.c_lexer import scan, strip_annotations, tokens, UnsafeSource


def test_only_annotations_are_removed():
    source = r'''int f(void) {
      char *s = "/*@ quoted */ and \\";
      char c = '\'';
      /* ordinary comment with /*@ marker */
      /*@ loop invariant 0 <= i;
          loop assigns i; */
      //@ assert 1;
      return 1; // ordinary comment
    }'''
    cleaned = strip_annotations(source)
    assert '"/*@ quoted */' in cleaned
    assert '/* ordinary comment with /*@ marker */' in cleaned
    assert 'loop invariant' not in cleaned and 'assert 1' not in cleaned
    assert tokens(cleaned) == tokens(source)
    assert '      return 1; // ordinary comment' in cleaned
    assert not any(line and not line.strip() for line in cleaned.splitlines())


@pytest.mark.parametrize('source', ['/*@ ensures 1;', '"unterminated', "'x", 'int f() { //x\\\n next', '??/'])
def test_unsafe_lexical_input_is_rejected(source):
    with pytest.raises(UnsafeSource):
        scan(source)


def test_crlf_and_escaped_quotes():
    source = 'char *s = "\\\"{ }";\r\n//@ assert 1;\r\nint x;'
    cleaned = strip_annotations(source)
    assert cleaned == 'char *s = "\\\"{ }";\r\nint x;'
    assert tokens(source) == tokens(cleaned)


def test_annotation_lines_disappear_without_changing_surrounding_layout():
    source = ('int f(int x) {\n'
              '    /*@ loop invariant x >= 0;\n'
              '        loop assigns x; */\n'
              '    while (x > 0) {\n'
              '        //@ assert x > 0;\n'
              '        --x; /*@ assert x >= 0; */\n'
              '    }\n'
              '\n'
              '    return x;\n'
              '}')
    expected = ('int f(int x) {\n'
                '    while (x > 0) {\n'
                '        --x;\n'
                '    }\n'
                '    return x;\n'
                '}')
    assert strip_annotations(source) == expected
    assert tokens(source) == tokens(expected)


@pytest.mark.parametrize('source, expected', [
    ('int/*@ assert 1; */x;', 'int x;'),
    ('x+/*@ assert 1; */+y;', 'x+ +y;'),
    ('x;/*@ assert 1; *//*@ assert 2; */', 'x;'),
    ('/*@ assert 1; */\n', ''),
    ('//@ assert 1;', ''),
    ('int x; //@ assert 1;\r\n', 'int x;\r\n'),
    ('int x = /*@ assert 1;\n */ 1;', 'int x =\n  1;'),
])
def test_inline_annotations_keep_token_boundaries(source, expected):
    cleaned = strip_annotations(source)
    assert cleaned == expected
    assert tokens(cleaned) == tokens(source)


def test_nonblank_ordinary_comment_text_and_code_are_unchanged():
    source = 'int f() {\n\n    /* ordinary comment\n       \n    */\n    return 1;\n}'
    expected = 'int f() {\n    /* ordinary comment\n    */\n    return 1;\n}'
    assert strip_annotations(source) == expected
    with_annotation = source.replace('    return', '    /*@ assert 1; */\n    return')
    assert strip_annotations(with_annotation) == expected


def test_existing_blank_lines_are_removed_including_crlf():
    source = 'int f() {\r\n    \t\r\n    return 1;\r\n}'
    assert strip_annotations(source) == 'int f() {\r\n    return 1;\r\n}'


@pytest.mark.parametrize('source', ['\n\nint x;\n\n', ' \t\nint x;\n \t', '\r\nint x;\r\n\r\n'])
def test_no_empty_lines_remain_and_cleanup_is_idempotent(source):
    cleaned = strip_annotations(source)
    assert all(line.strip() for line in cleaned.splitlines())
    assert strip_annotations(cleaned) == cleaned
    assert tokens(cleaned) == tokens(source)


def test_token_matching_preserves_operators_numbers_and_wide_literals():
    assert tokens('x++') != tokens('x+ +')
    assert tokens('x >> 1') != tokens('x > > 1')
    assert tokens('1e+3') != tokens('1 e + 3')
    assert tokens('L"hello"') != tokens('L "hello"')
    assert tokens('x /* comment */ + 1') == tokens('x+1')
