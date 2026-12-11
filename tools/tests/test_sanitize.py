import json
from pathlib import Path
import pytest
from acsl_study.cli import main
from acsl_study.dataset import load, write_rows, fetch
from acsl_study.sanitize import sanitize
from test_extraction import record


def test_reproducible_reconciled_outputs_and_immutable_raw(tmp_path):
    source = tmp_path / 'input.jsonl'
    rows = [record(), record(), record('int f(int x) { return x; }')]
    write_rows(source, rows)
    original = source.read_bytes()
    summaries = []
    for name in ('a', 'b'):
        summary, failed = sanitize(source, tmp_path / name, tmp_path / (name + '-audit'), strict=True)
        summaries.append(summary)
        assert failed
        assert summary['accepted'] == 1 and summary['excluded'] == 2
        assert summary['exclusion_reasons'] == {'duplicate': 1, 'missing_contract': 1}
        assert len((tmp_path / name / 'audit.jsonl').read_text().splitlines()) == 3
    for name in ('examples.jsonl', 'excluded.jsonl', 'audit.jsonl', 'summary.json', 'raw_records.jsonl', 'manifest.json'):
        assert (tmp_path / 'a' / name).read_bytes() == (tmp_path / 'b' / name).read_bytes()
    assert source.read_bytes() == original
    assert summaries[0] == summaries[1]


def test_stable_id_survives_row_reordering(tmp_path):
    from acsl_study.sanitize import extract_row
    assert extract_row(record(), 0)['example_id'] == extract_row(record(), 99)['example_id']


@pytest.mark.parametrize('row', [{'file_name': 'x.c'}, {**record(), 'function_implementation': 1}])
def test_schema_drift_errors(tmp_path, row):
    path = tmp_path / 'bad.jsonl'
    write_rows(path, [row])
    with pytest.raises(ValueError, match='schema drift'):
        load(path)


def test_offline_fetch_and_no_overwrite(tmp_path):
    fixture = Path(__file__).parent / 'fixtures/sample_records.jsonl'
    out = tmp_path / 'raw'
    assert fetch(out, local=fixture) == 4
    assert load(out) == load(fixture)
    with pytest.raises(ValueError, match='output exists'):
        fetch(out, local=fixture)


def test_cli_limit_strict_and_errors(tmp_path, capsys):
    fixture = str(Path(__file__).parent / 'fixtures/sample_records.jsonl')
    args = ['dataset', 'sanitize', '--input', fixture, '--out', str(tmp_path / 'out'), '--report', str(tmp_path / 'audit')]
    assert main(args + ['--strict']) == 1
    assert main(args) == 2
    assert main(args + ['--overwrite', '--limit', '1']) == 0
    summary = json.loads((tmp_path / 'out/summary.json').read_text())
    assert summary['processed_rows'] == 1 and summary['unprocessed_rows'] == 3


def test_output_must_not_overlap_input(tmp_path):
    path = tmp_path / 'input.jsonl'
    write_rows(path, [record()])
    with pytest.raises(ValueError, match='output cannot'):
        sanitize(path, tmp_path, tmp_path / 'report', overwrite=True)


def test_grammar_rejection_does_not_exclude_reference(tmp_path):
    validator = tmp_path / 'validator'
    validator.write_text('#!/bin/sh\necho "Input string is invalid according to the grammar."\nexit 0\n')
    validator.chmod(0o755)
    source = tmp_path / 'input.jsonl'
    write_rows(source, [record()])
    summary, _ = sanitize(source, tmp_path / 'out', tmp_path / 'report', validator=validator)
    assert summary['accepted'] == 1
    assert summary['grammar_statuses'] == {'rejected': 1}


@pytest.mark.parametrize(('message', 'exit_code', 'expected'), [
    ('Input string is valid according to the grammar.', 0, 'accepted'),
    ('Input string is invalid according to the grammar.', 0, 'rejected'),
    ('Failed to initialize llama_grammar', 1, 'tool_error'),
    ('unexpected output', 0, 'tool_error'),
])
def test_verifier_verdict_protocol(tmp_path, message, exit_code, expected):
    from acsl_study.sanitize import grammar_check
    validator = tmp_path / 'validator'
    validator.write_text(f'#!/bin/sh\necho "{message}"\nexit {exit_code}\n')
    validator.chmod(0o755)
    assert grammar_check('/*@ ensures 1; */', validator, Path('gbnf/acsl.gbnf')) == expected


def test_real_verifier_when_available():
    from acsl_study.sanitize import grammar_check
    validator = Path('bin/gbnf-validator')
    if not validator.exists():
        pytest.skip('optional compiled grammar verifier is unavailable')
    grammar = Path('gbnf/acsl.gbnf')
    assert grammar_check('/*@ ensures \\result == 1; */', validator, grammar) == 'accepted'
    assert grammar_check('not ACSL', validator, grammar) == 'rejected'
    assert grammar_check('/*@ ensures \\result == 1;', validator, grammar) == 'rejected'


def test_crlf_normalized_before_offsets_are_computed_with_raw_preserved(tmp_path):
    from acsl_study.dataset import digest
    implementation = 'int f(int x) {\r\n  return x;\r\n}'
    row = record('/*@ ensures \\result == x; */\r\n' + implementation,
                 implementation=implementation)
    source = tmp_path / 'input.jsonl'
    write_rows(source, [row])
    original_bytes = source.read_bytes()
    out = tmp_path / 'processed'
    sanitize(source, out, tmp_path / 'report')
    example = json.loads((out / 'examples.jsonl').read_text())
    assert all('\r\n' not in value for value in example.values() if isinstance(value, str))
    offsets = example['target_source_offsets']
    assert example['evaluation_original_source'][offsets['function_start']:offsets['function_end']] == implementation.replace('\r\n', '\n')
    assert example['evaluation_original_source'][offsets['contract_start']:offsets['contract_end']] == example['reference_contract']
    assert example['original_record_sha256'] == digest(row)
    assert json.loads((out / 'raw_records.jsonl').read_text()) == row
    assert source.read_bytes() == original_bytes
