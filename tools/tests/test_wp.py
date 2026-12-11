import json
from pathlib import Path
import pytest
from acsl_study.dataset import digest, write_rows
from acsl_study.export import COLUMNS
from acsl_study.wp import contract_flags, goal_summary, prove_dataset


def goal(verdict='valid', passed=True, **fields):
    return {'goal': 'typed_f_ensures', 'passed': passed, 'verdict': verdict, 'smoke': False, **fields}


@pytest.mark.parametrize('goals,status', [
    ([goal()], 'proved'),
    ([goal(), goal('unknown', False)], 'unproved'),
    ([goal('invalid', False)], 'unproved'),
    ([goal('timeout', False, timeout=1)], 'timeout'),
    ([goal('failed', False, failed=1)], 'tool_error'),
    ([], 'no_goals'),
    # A timed-out prover attempt followed by a successful proof is successful.
    ([goal(timeout=1)], 'proved'),
])
def test_wp_status_uses_goals_not_exit_status(goals, status):
    result = goal_summary(goals)
    assert result['proof_status'] == status
    assert result['reported_goals'] == len(goals)
    assert result['proved_goals'] + result['pending_goals'] == len(goals)


@pytest.mark.parametrize('report', [{}, [{'passed': True}], [goal(smoke=True)]])
def test_unknown_report_schema_and_smoke_goals_fail_closed(report):
    with pytest.raises(ValueError):
        goal_summary(report)


def test_obvious_vacuity_flags_do_not_claim_satisfiability_analysis():
    flags = contract_flags(r'/*@ requires \false; ensures \true; assigns \nothing; */')
    assert flags['obvious_false_precondition']
    assert flags['obvious_true_postcondition']
    assert flags['has_frame_condition']
    assert not contract_flags('/*@ assigns x; */')['has_postcondition']


def real_tools():
    executable = Path('_build/frama-c-bundle/bin/frama-c')
    solver = Path('.venv/bin/z3')
    if not executable.exists() or not solver.exists():
        pytest.skip('optional Frama-C 33.0 and pinned Z3 are not installed')
    return str(executable), str(solver)


def test_real_wp_distinguishes_true_false_and_runtime_safety_and_resumes(tmp_path):
    executable, solver = real_tools()
    rows, provenance = [], []
    for name, contract, body in [
        ('identity', r'/*@ assigns \nothing; ensures \result == x; */', 'return x;'),
        ('wrong', r'/*@ assigns \nothing; ensures \result == x+1; */', 'return x;'),
        ('overflow', r'/*@ assigns \nothing; ensures \result == x+1; */', 'return x+1;'),
    ]:
        implementation = f'int {name}(int x) {{ {body} }}'
        row = dict(zip(COLUMNS, (contract + '\n' + implementation, '', contract, implementation, implementation, False)))
        rows.append(row)
        provenance.append({'row_index': len(rows)-1, 'source_row_index': len(rows)-1,
                           'example_id': digest(row), 'function_name': name, 'row_sha256': digest(row)})
    dataset = tmp_path / 'dataset'
    dataset.mkdir()
    write_rows(dataset / 'dataset.jsonl', rows)
    write_rows(dataset / 'provenance.jsonl', provenance)
    report = tmp_path / 'report'
    summary = prove_dataset(dataset, report, frama_c=executable, z3=solver, timeout=1, jobs=2)
    results = [json.loads(line) for line in (report / 'results.jsonl').read_text().splitlines()]
    assert summary['runs'] == 3
    assert summary['variant_records'] == 6
    assert all(r['proof_status'] == 'proved' for r in results if r['function_name'] == 'identity' and r['variant']=='without_inline')
    assert all(r['proof_status'] != 'proved' for r in results if r['function_name'] != 'identity')
    overflow = next(r for r in results if r['function_name'] == 'overflow')
    assert any('overflow' in g['goal'] and not g['passed'] for g in overflow['goals'])
    cached = next((report / 'runs').glob('*/result.json'))
    before = cached.stat().st_mtime_ns
    repeated = prove_dataset(dataset, report, frama_c=executable, z3=solver, timeout=1, jobs=2, resume=True)
    assert repeated == summary
    assert cached.stat().st_mtime_ns == before
    with pytest.raises(ValueError, match='matching proof manifest'):
        prove_dataset(dataset, report, frama_c=executable, z3=solver, timeout=2, jobs=2, resume=True)
