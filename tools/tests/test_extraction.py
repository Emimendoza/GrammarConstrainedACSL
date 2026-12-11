import pytest
from acsl_study.extract import functions, contract_before, ExtractionError
from acsl_study.sanitize import extract_row


def record(source=None, implementation='int f(int x) { return x; }', **fields):
    return {'file_name': 'f.c', 'function_implementation': implementation,
            'verified_c_file_content': source or '/*@ ensures \\result == x; */\n' + implementation,
            **fields}


def test_simple_and_exact_contract():
    result = extract_row(record(), 0)
    assert result['function_name'] == 'f'
    assert result['reference_contract'] == '/*@ ensures \\result == x; */'
    assert result['model_input_code'] == 'int f(int x) { return x; }'
    assert result['reference_verification_status'] == 'not_run'
    assert result['prompt_context'] == ''


def test_multiple_functions_select_by_implementation():
    source = '/*@ ensures \\result == 0; */ int g(void) { return 0; }\n/*@ ensures \\result == x; */ int f(int x) { return x; }'
    result = extract_row(record(source), 0)
    assert '== x' in result['reference_contract']
    assert 'int g' in result['verification_context']
    assert 'int g' not in result['model_input_code']


def test_includes_and_helper_predicates_are_evaluation_only():
    source = '#include <stddef.h>\n/*@ predicate positive(integer x) = x > 0; */\n/*@ requires positive(x); ensures \\result == x; */\nint f(int x) { return x; }'
    result = extract_row(record(source, acsl_snippet='#include <stdio.h>\n' + source,
                                dependency_acls=source), 0)
    assert '#include' not in result['reference_contract']
    assert 'predicate positive' in result['verification_context']
    assert result['prompt_context'] == ''
    assert 'hint_contains_include_ignored' in result['warnings']


def test_internal_annotations_and_braces_in_literals():
    code = 'int f(int x) { /*@ loop invariant x >= 0; */ char *s = "}";\n//@ assert x >= 0;\nreturn x; }'
    result = extract_row(record(implementation=code), 0)
    assert 'loop invariant' not in result['model_input_code']
    assert 'assert x' not in result['model_input_code']
    assert '"}"' in result['model_input_code']
    assert 'loop invariant' in result['evaluation_original_source']


def test_prototype_contract_does_not_attach_to_definition():
    source = '/*@ ensures \\result == x; */ int f(int x);\nint f(int x) { return x; }'
    with pytest.raises(ExtractionError) as caught:
        extract_row(record(source), 0)
    assert caught.value.reason == 'missing_contract'


@pytest.mark.parametrize(('source', 'reason'), [
    ('int f(int x) { return x; }', 'missing_contract'),
    ('/*@ requires x > 0; */ /*@ ensures \\result == x; */ int f(int x) { return x; }', 'ambiguous_contract'),
    ('/*@ ensures 1; */ int f(int x) __attribute__((pure)) { return x; }', 'unsupported_c_syntax'),
    ('#if X\nint f(int x) { return x; }\n#endif', 'unsupported_c_syntax'),
    ('/*@ ensures 1; */ int f(int x) { return x+1; }', 'implementation_mismatch'),
    ('/*@ #include <stdio.h>\n ensures 1; */ int f(int x) { return x; }', 'contract_contains_c_code'),
])
def test_explicit_exclusion(source, reason):
    with pytest.raises(ExtractionError) as caught:
        extract_row(record(source), 0)
    assert caught.value.reason == reason


def test_multiple_target_functions_rejected():
    code = 'int f(int x) { return x; } int g(void) { return 0; }'
    with pytest.raises(ExtractionError, match='2 target'):
        extract_row(record(implementation=code), 0)


def test_answer_in_ordinary_comment_is_quarantined():
    code = 'int f(int x) { /* ensures \\result == x; */ return x; }'
    with pytest.raises(ExtractionError) as caught:
        extract_row(record(implementation=code), 0)
    assert caught.value.reason == 'potential_reference_leakage'
