import csv
import json
from pathlib import Path
import sys
import pytest
from acsl_study.dataset import write_rows
from acsl_study.export import COLUMNS, export_dataset, includes, read_jsonl
from acsl_study.framac import reconstruction, rejection_reason, run_process, validate_dataset
from acsl_study.sanitize import extract_row
from test_extraction import record


def exported(tmp_path, bad_inline=False):
    implementation = 'int f(int x) {\n\n  //@ assert ' + ('missing_symbol' if bad_inline else 'x == x') + ';\n  return x;\n}'
    source = '#include <limits.h>\n/*@ ensures \\result == x; */\n' + implementation
    example = extract_row(record(source, implementation=implementation), 0)
    input_path = tmp_path / 'processed'
    input_path.mkdir()
    write_rows(input_path / 'examples.jsonl', [example])
    out = tmp_path / 'export'
    export_dataset(input_path, out)
    return out


def test_export_exact_five_columns_and_separate_original_inline_clean_views(tmp_path):
    out = exported(tmp_path)
    rows = read_jsonl(out / 'dataset.jsonl')
    assert len(rows) == 1 and set(rows[0]) == set(COLUMNS)
    row = rows[0]
    assert row[COLUMNS[1]] == '#include <limits.h>'
    assert 'ensures' in row[COLUMNS[0]] and 'assert' in row[COLUMNS[0]]
    assert '/*@' not in row[COLUMNS[3]] and '//@' not in row[COLUMNS[3]]
    assert 'assert x == x;' in row[COLUMNS[4]] and 'ensures' not in row[COLUMNS[4]]
    assert all(line.strip() for line in row[COLUMNS[4]].splitlines())
    assert '\n\n' in row[COLUMNS[0]]  # Original is verbatim, even blank lines.
    with (out / 'dataset.csv').open(newline='') as stream:
        csv_rows = list(csv.DictReader(stream))
    assert csv_rows == [{**r, "has_inline_annotations": str(r["has_inline_annotations"]).lower()} for r in rows] and tuple(csv_rows[0]) == COLUMNS
    plain = reconstruction(row)
    inline = reconstruction(row, inline=True)
    assert plain.startswith('#include <limits.h>\n/*@ ensures')
    assert 'assert' not in plain and 'assert' in inline
    with pytest.raises(ValueError, match='output exists'):
        export_dataset(tmp_path / 'processed', out)


def test_include_extraction_ignores_comments_and_literal_lookalikes():
    source = '/*\n#include <fake.h>\n*/\nchar *s = "#include <fake2.h>";\n  # include "real.h"\n#include <stddef.h> // real\n'
    assert includes(source) == '# include "real.h"\n#include <stddef.h>'
    assert includes('#include <stddef.h> /*@ ensures \\result == 1; */\n') == '#include <stddef.h>'


def fake_frama_c(tmp_path):
    executable = tmp_path / 'frama-c'
    executable.write_text(f'''#!{sys.executable}
import sys
from pathlib import Path
if '-version' in sys.argv:
    print('33.0 (Arsenic)')
    sys.exit(0)
source = Path(sys.argv[-1]).read_text()
if 'missing_symbol' in source:
    print('[kernel:annot-error] unbound logic variable missing_symbol')
    sys.exit(1)
print('[kernel] Parsing successful')
''')
    executable.chmod(0o755)
    return str(executable)


@pytest.mark.parametrize('bad_inline', [False, True])
def test_check_every_variant_and_filter_to_rows_passing_both(tmp_path, bad_inline):
    input_path = exported(tmp_path, bad_inline)
    out, report = tmp_path / 'validated', tmp_path / 'report'
    summary = validate_dataset(input_path, out, report, frama_c=fake_frama_c(tmp_path), jobs=2)
    assert summary['checks'] == 2 and summary['candidate_rows'] == 1
    assert summary['both_pass'] == (0 if bad_inline else 1)
    assert len(read_jsonl(out / 'dataset.jsonl')) == summary['both_pass']
    results = read_jsonl(report / 'results.jsonl')
    assert results[0]['status'] == 'parse_ok'
    assert results[1]['status'] == ('rejected' if bad_inline else 'parse_ok')
    assert all(r['proof_status'] == 'not_run' for r in results)
    for result in results:
        assert (report / result['source_path']).exists()
        assert result['stdout']
        assert '*=abort' in result['command']


def test_changed_export_cannot_use_stale_provenance(tmp_path):
    input_path = exported(tmp_path)
    rows = read_jsonl(input_path / 'dataset.jsonl')
    rows[0][COLUMNS[3]] = 'int f(int x) { return 100; }'
    write_rows(input_path / 'dataset.jsonl', rows)
    with pytest.raises(ValueError, match='checksum mismatch'):
        validate_dataset(input_path, tmp_path / 'out', tmp_path / 'report', frama_c=fake_frama_c(tmp_path))


def test_timeout_is_distinct_from_rejection():
    code, _, _, expired = run_process([sys.executable, '-c', 'import time; time.sleep(10)'], .05)
    assert expired and code < 0


def test_progress_message_is_not_a_preprocessing_failure():
    assert rejection_reason('[kernel] Parsing f.c (with preprocessing)\n[kernel:annot-error] unbound logic variable helper') == 'missing_dependency_or_declaration'
    assert rejection_reason('fatal error: missing.h: No such file or directory') == 'preprocessing_or_missing_header'
    assert rejection_reason('[kernel:annot-error] invalid predicate type') == 'annotation_parse_or_type_error'


def test_real_frama_c_rejects_unknown_inline_annotation(tmp_path):
    executable = Path('_build/frama-c-bundle/bin/frama-c')
    if not executable.exists():
        pytest.skip('optional Frama-C 33.0 bundle is unavailable')
    input_path = exported(tmp_path, bad_inline=True)
    summary = validate_dataset(input_path, tmp_path / 'out', tmp_path / 'report', frama_c=str(executable))
    assert summary['variants']['without_inline'] == {'parse_ok': 1}
    assert summary['variants']['with_inline'] == {'rejected': 1}
    assert summary['both_pass'] == 0


def test_false_inline_flag_skips_second_check_and_persists(tmp_path):
    from acsl_study.dataset import digest
    input_path = exported(tmp_path)
    rows = read_jsonl(input_path / 'dataset.jsonl')
    row = rows[0]
    row[COLUMNS[4]] = row[COLUMNS[3]]
    row['has_inline_annotations'] = False
    row[COLUMNS[0]] = row[COLUMNS[2]] + '\n' + row[COLUMNS[3]]
    meta = read_jsonl(input_path / 'provenance.jsonl')
    meta[0]['row_sha256'] = digest(row)
    write_rows(input_path / 'dataset.jsonl', rows)
    write_rows(input_path / 'provenance.jsonl', meta)
    report = tmp_path / 'report'
    summary = validate_dataset(input_path, tmp_path / 'validated', report, frama_c=fake_frama_c(tmp_path))
    assert summary['checks'] == 1 and summary['both_pass'] == 1
    result = read_jsonl(report / 'results.jsonl')[1]
    assert result['status'] == 'skipped' and not result['executed'] and result['command'] == []
    assert read_jsonl(tmp_path / 'validated/dataset.jsonl')[0]['has_inline_annotations'] is False


def test_inline_flag_ignores_comment_and_string_lookalikes():
    from acsl_study.export import validate_inline_flag
    row = {COLUMNS[4]: 'int f() { char *s="/*@ text */"; /* ordinary /*@ */ return 0; }', 'has_inline_annotations': False}
    validate_inline_flag(row)
    row['has_inline_annotations'] = True
    with pytest.raises(ValueError, match='matching'):
        validate_inline_flag(row)


def test_csv_records_use_lf_not_default_excel_crlf(tmp_path):
    out = exported(tmp_path)
    content = (out / 'dataset.csv').read_bytes()
    assert b'\r\n' not in content
    assert content.endswith(b'\n')
    with (out / 'dataset.csv').open(newline='') as stream:
        assert len(list(csv.DictReader(stream))) == 1
