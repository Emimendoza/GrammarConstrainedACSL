from pathlib import Path
import pytest
from acsl_study import run_solvers


@pytest.mark.parametrize('source', ['', '   ', None, 1])
def test_empty_or_nontext_input_rejected(source):
    with pytest.raises(ValueError, match='nonempty'):
        run_solvers(source)


def test_missing_tool_is_actionable():
    with pytest.raises(ValueError, match='executable not found'):
        run_solvers('int f() {return 0;}', frama_c='/definitely/missing/frama-c')


@pytest.mark.parametrize('contract,expected', [(r'ensures \result == x;', 'proved'), (r'ensures \result == x+1;', None)])
def test_real_portfolio_on_source_string(contract, expected):
    paths = dict(frama_c='_build/frama-c-bundle/bin/frama-c', z3='.venv/bin/z3',
                 alt_ergo='_build/provers/bin/alt-ergo', cvc5='_build/provers/bin/cvc5')
    if not all(Path(p).is_file() for p in paths.values()):
        pytest.skip('optional external proof tools unavailable')
    source = '/*@ assigns \\nothing; ' + contract + ' */\nint f(int x) {return x;}'
    result = run_solvers(source, **paths, timeout=1, process_timeout=15)
    assert result['provers'] == ['z3', 'alt-ergo', 'cvc5']
    if expected:
        assert result['proof_status'] == expected
        assert result['goals'] and all(g['passed'] for g in result['goals'])
    else:
        assert result['proof_status'] in ('unproved', 'timeout')
    assert not Path(result['command'][-1]).exists()
    assert result['stdout'] and result['proof_is_conditional']
