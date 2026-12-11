"""Public, single-source WP interface. No dataset or package installation side effects."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import tempfile

from .framac import run_process
from .wp import WP_FLAGS, goal_summary


def run_solvers(source: str, *, frama_c='frama-c', z3='z3',
                alt_ergo='alt-ergo', cvc5='cvc5', timeout=2,
                process_timeout=30, memlimit=512, function_name=None,
                include_dirs=()) -> dict:
    """Check complete C/ACSL source using WP/Qed and all requested SMT solvers.

    External tools must already be installed. Set an optional solver argument
    to None to omit it; at least one solver is required. Returns JSON-compatible
    results and complete diagnostics. No source or annotations are repaired.
    Tool setup/input errors raise ValueError; proof/frontend outcomes are returned.
    Temporary sources and sessions are removed after the call.
    """
    if not isinstance(source, str) or not source.strip():
        raise ValueError('source must be a nonempty C/ACSL string')
    if timeout < 1 or process_timeout <= 0 or memlimit < 1:
        raise ValueError('timeouts and memory limit must be positive')
    if function_name is not None and not re.fullmatch(r'[A-Za-z_]\w*', function_name):
        raise ValueError('function_name must be a C identifier')
    requested = {'frama-c': frama_c, 'z3': z3, 'alt-ergo': alt_ergo, 'cvc5': cvc5}
    paths, versions = {}, {}
    for name, tool in requested.items():
        if tool is None and name != 'frama-c':
            continue
        path = shutil.which(str(tool)) if tool is not None else None
        if not path:
            raise ValueError(f'{name} executable not found: {tool}; install the tool or provide its path')
        paths[name] = str(Path(path).resolve())
        switch = '--version' if name in ('alt-ergo', 'cvc5') else '-version'
        rc, out, err, expired = run_process([paths[name], switch], min(10, process_timeout))
        if rc or expired:
            raise ValueError(f'cannot probe {name}: {out}{err}')
        versions[name] = out.strip()
    if not versions['frama-c'].startswith('33.0 '):
        raise ValueError('this interface requires Frama-C 33.0')
    provers = [name for name in paths if name != 'frama-c']
    if not provers:
        raise ValueError('at least one SMT solver must be selected')
    env = {**os.environ, 'PATH': os.pathsep.join(dict.fromkeys(str(Path(p).parent) for p in paths.values()))
           + os.pathsep + os.environ.get('PATH', '')}
    normalized = source.replace('\r\n', '\n')
    with tempfile.TemporaryDirectory(prefix='acsl-study-') as directory:
        root = Path(directory)
        source_path = root / 'source.c'
        source_path.write_text(normalized, encoding='utf-8', newline='\n')
        config = root / 'why3.conf'
        config.write_text('[main]\nmagic = 14\n', encoding='utf-8')
        prefix = [paths['frama-c'], '-no-autoload-plugins', '-load-module', 'wp',
                  '-wp-why3-config', str(config)]
        rc, detected, err, expired = run_process(prefix + ['-wp-list-provers'], process_timeout, env=env)
        labels = {'z3': 'Z3', 'alt-ergo': 'Alt-Ergo', 'cvc5': 'CVC5'}
        if rc or expired or any(not re.search(r'Prover\s+' + re.escape(labels[p]) + r'\s', detected) for p in provers):
            raise ValueError(f'Frama-C could not detect every requested solver: {detected}{err}')
        output = root / 'goals.json'
        command = [paths['frama-c'], *WP_FLAGS, '-wp-prover', ','.join(provers),
                   '-wp-run-all-provers', '-wp-timeout', str(timeout), '-wp-memlimit', str(memlimit),
                   '-wp-why3-config', str(config), '-wp-session', str(root / 'session'),
                   '-wp-report-json', str(output)]
        if function_name:
            command += ['-wp-fct', function_name]
        for include in include_dirs:
            path = Path(include).resolve()
            if not path.is_dir():
                raise ValueError(f'include directory does not exist: {path}')
            command += ['-cpp-extra-args', '-I' + shlex.quote(str(path))]
        command.append(str(source_path))
        rc, stdout, stderr, expired = run_process(command, process_timeout, env=env)
        goals, error = [], None
        try:
            goals = json.loads(output.read_text())
            stats = goal_summary(goals)
        except (OSError, ValueError, TypeError) as exc:
            error = str(exc)
            stats = {'proof_status': 'tool_error', 'reported_goals': 0,
                     'proved_goals': 0, 'pending_goals': 0, 'goal_verdicts': {}}
        if expired:
            stats['proof_status'], error = 'timeout', 'function process timed out; goal coverage may be incomplete'
        elif rc:
            stats['proof_status'], error = 'tool_error', 'Frama-C exited unsuccessfully; see diagnostics'
        elif stats['proof_status'] == 'unproved':
            error = 'remaining obligations are not proved; no contract violation established'
        elif stats['proof_status'] == 'timeout':
            error = 'a pending goal reached a prover timeout'
        return {**stats, 'goals': goals, 'stdout': stdout, 'stderr': stderr,
                'returncode': rc, 'reason': error, 'provers': provers,
                'tool_versions': versions, 'prover_detection': detected,
                'command': command, 'temporary_files_removed': True,
                'source_sha256': hashlib.sha256(normalized.encode()).hexdigest(),
                'timeout_seconds_per_goal': timeout, 'process_timeout_seconds': process_timeout,
                'memory_limit_mb': memlimit, 'proof_is_conditional': True,
                'preconditions_checked_for_satisfiability': False,
                'counterexamples_checked': False,
                'rte_limitations': ['unaligned-pointer and invalid-function-pointer-call guards are unsupported by Frama-C 33']}
