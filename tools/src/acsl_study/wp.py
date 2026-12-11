"""Bounded, auditable WP evaluation; never equate an unproved goal with a bug."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

from .dataset import digest, prepare, versions, write_json, write_rows
from .export import COLUMNS, read_jsonl, validate_inline_flag
from .framac import reconstruction, run_process
from .c_lexer import scan

WP_FLAGS = ["-no-autoload-plugins", "-load-module", "wp", "-load-module", "rtegen",
            "-machdep", "x86_64", "-kernel-warn-key", "*=abort",
            "-wp", "-wp-verbose", "2", "-wp-rte", "-wp-model", "Typed", "-wp-cache", "none", "-wp-par", "1"]


def file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def goal_summary(goals):
    """Consume Frama-C 33's structured report, not its console exit status."""
    if not isinstance(goals, list):
        raise ValueError("WP report must be an array of goals")
    for goal in goals:
        if (not isinstance(goal, dict) or not isinstance(goal.get("goal"), str)
                or not isinstance(goal.get("passed"), bool) or not isinstance(goal.get("verdict"), str)
                or goal.get("smoke") is not False):
            raise ValueError("unexpected WP goal schema or smoke-test goal")
    passed = [g for g in goals if g["passed"] and g["verdict"] == "valid"]
    pending = [g for g in goals if not (g["passed"] and g["verdict"] == "valid")]
    if not goals:
        status = "no_goals"
    elif not pending:
        status = "proved"
    elif any(g["verdict"].lower() in {"failed", "failure"} for g in pending):
        status = "tool_error"
    elif any(g.get("timeout", 0) or g["verdict"].lower() == "timeout" for g in pending):
        status = "timeout"
    else:
        status = "unproved"
    return {"proof_status": status, "reported_goals": len(goals), "proved_goals": len(passed),
            "pending_goals": len(pending),
            "goal_verdicts": dict(sorted(Counter(g["verdict"] for g in goals).items()))}


def contract_flags(contract):
    return {"has_postcondition": bool(re.search(r"\bensures\b", contract)),
            "has_frame_condition": bool(re.search(r"\bassigns\b", contract)),
            "obvious_false_precondition": bool(re.search(r"\brequires\s+(?:\\false|0)\s*;", contract)),
            "obvious_true_postcondition": bool(re.search(r"\bensures\s+(?:\\true|1)\s*;", contract))}


def prove_dataset(input_path: Path, report: Path, *, frama_c="frama-c", z3="z3", alt_ergo=None, cvc5=None,
                  timeout=2, process_timeout=30, jobs=4, memlimit=512,
                  limit=None, overwrite=False, resume=False):
    if timeout < 1 or process_timeout <= 0 or jobs < 1 or memlimit < 1 or (limit is not None and limit < 1):
        raise ValueError("timeouts, jobs, memory limit and optional row limit must be positive")
    if overwrite and resume:
        raise ValueError("choose --overwrite or --resume, not both")
    if (input_path.resolve() == report.resolve() or input_path.resolve() in report.resolve().parents
            or report.resolve() in input_path.resolve().parents):
        raise ValueError("proof report and dataset directories must not overlap")
    executables = [shutil.which(str(tool)) for tool in (frama_c, z3)]
    if not all(executables):
        raise ValueError("Frama-C and Z3 are required; run make frama-c-install proof-install")
    executable, solver = [str(Path(path).resolve()) for path in executables]
    env = {**os.environ, "PATH": str(Path(solver).parent) + os.pathsep + os.environ.get("PATH", "")}
    tool_versions = []
    for tool, expected in ((executable, r"^33\.0 \(Arsenic\)"), (solver, r"Z3 version 4\.13\.3\b")):
        code, stdout, stderr, expired = run_process([tool, "-version"], 10, env=env)
        if expired or code or not re.search(expected, stdout):
            raise ValueError(f"unexpected tool version: {stdout!r} {stderr!r}")
        tool_versions.append(stdout.strip())
    extra_tools = {}
    for name, tool, switch in (("alt-ergo", alt_ergo, "--version"), ("cvc5", cvc5, "--version")):
        if tool is None:
            continue
        path = shutil.which(str(tool))
        if not path:
            raise ValueError(f"requested prover not found: {tool}")
        path = str(Path(path).resolve())
        rc, output, error, expired = run_process([path, switch], 10)
        if rc or expired:
            raise ValueError(f"cannot probe {name}: {error}")
        extra_tools[name] = {"path": path, "version": output.strip(), "sha256": file_hash(path)}
        env["PATH"] = str(Path(path).parent) + os.pathsep + env["PATH"]
    prover_names = ["z3", *extra_tools]
    rows = read_jsonl(input_path / "dataset.jsonl")
    provenance = read_jsonl(input_path / "provenance.jsonl")
    if not rows or len(rows) != len(provenance):
        raise ValueError("validated dataset/provenance must be nonempty and aligned")
    ids = set()
    for index, (row, meta) in enumerate(zip(rows, provenance)):
        if (type(row.get("has_inline_annotations")) is not bool or set(row) != set(COLUMNS) or digest(row) != meta["row_sha256"]
                or not re.fullmatch(r"[0-9a-f]{64}", meta["example_id"])
                or meta["example_id"] in ids or meta["row_index"] != index):
            raise ValueError("validated dataset schema, row order or provenance checksum mismatch")
        validate_inline_flag(row)
        ids.add(meta["example_id"])
    source_count = len(rows)
    rows, provenance = rows[:limit], provenance[:limit]
    config = {"dataset_rows_sha256": digest(rows), "provenance_sha256": digest(provenance),
              "frama_c_version": tool_versions[0], "z3_version": tool_versions[1],
              "frama_c_sha256": file_hash(executable), "z3_sha256": file_hash(solver),
              "flags": WP_FLAGS, "provers": prover_names, "extra_tools": extra_tools, "prover_timeout_seconds": timeout,
              "process_timeout_seconds": process_timeout, "jobs": jobs, "memory_limit_mb": memlimit,
              "implementation_sha256": digest({name: file_hash(Path(__file__).with_name(name))
                                               for name in ("wp.py", "framac.py", "export.py")})}
    fingerprint = digest(config)
    manifest_path = report / "manifest.json"
    if resume:
        if not manifest_path.exists() or json.loads(manifest_path.read_text()).get("config_sha256") != fingerprint:
            raise ValueError("resume requires a matching proof manifest; choose a new report directory for changed inputs/options")
    prepare(report, overwrite or resume)
    manifest = {**versions(), **config, "config_sha256": fingerprint,
                "input_rows": source_count, "selected_rows": len(rows), "limit": limit,
                "proof_scope": "all structured WP goals under original preconditions and Typed/x86_64 model; RTE enabled; no counterexample or precondition-satisfiability check",
                "rte_limitations": ["Frama-C 33 skips unaligned-pointer and invalid-function-pointer-call guards"],
                "complete": False}
    write_json(manifest_path, manifest)
    # Keep Why3 configuration and all session files within the report directory.
    why3_config = report / "why3.conf"
    why3_config.write_text("[main]\nmagic = 14\n", encoding="utf-8")
    code, detected, errors, expired = run_process(
        [executable, "-no-autoload-plugins", "-load-module", "wp", "-wp-why3-config",
         str(why3_config.resolve()), "-wp-list-provers"], 10, env=env)
    if expired or code or not re.search(r"Prover Z3\s+4\.13\.3", detected):
        raise ValueError(f"Frama-C cannot detect the pinned Z3 prover: {detected} {errors}")
    for name in extra_tools:
        label = "Alt-Ergo" if name == "alt-ergo" else "CVC5"
        if label not in detected:
            raise ValueError(f"Frama-C did not detect {label}: {detected}")
    (report / "prover-detection.txt").write_text(detected + errors, encoding="utf-8")

    def check(task):
        index, row, meta, inline = task
        variant = "with_inline" if inline else "without_inline"
        run_dir = report / "runs" / f"{meta['example_id']}.{variant}"
        run_dir.mkdir(parents=True, exist_ok=True)
        source = reconstruction(row, inline)
        source_sha = hashlib.sha256(source.encode()).hexdigest()
        result_path = run_dir / "result.json"
        if resume and result_path.exists():
            cached = json.loads(result_path.read_text())
            if cached.get("config_sha256") == fingerprint and cached.get("source_sha256") == source_sha:
                return cached
        source_path = run_dir / "source.c"
        source_path.write_text(source, encoding="utf-8")
        raw_report = run_dir / "goals.json"
        raw_report.unlink(missing_ok=True)
        command = [executable, *WP_FLAGS, "-wp-fct", meta["function_name"],
                   "-wp-prover", ",".join(prover_names), "-wp-run-all-provers", "-wp-timeout", str(timeout), "-wp-memlimit", str(memlimit),
                   "-wp-why3-config", str(why3_config.resolve()),
                   "-wp-session", str((run_dir / "session").resolve()),
                   "-wp-report-json", str(raw_report.resolve()), str(source_path.resolve())]
        skip = inline and not row["has_inline_annotations"]
        code, stdout, stderr, expired = (0, "", "", False) if skip else run_process(command, process_timeout, env=env)
        (run_dir / "stdout.txt").write_text(stdout, encoding="utf-8")
        (run_dir / "stderr.txt").write_text(stderr, encoding="utf-8")
        goals = []
        report_error = None
        try:
            if raw_report.exists():
                goals = json.loads(raw_report.read_text())
                stats = goal_summary(goals)
            else:
                raise ValueError("WP did not produce a goal report")
        except (ValueError, TypeError) as exc:
            report_error = str(exc)
            stats = {"proof_status": "tool_error", "reported_goals": 0,
                     "proved_goals": 0, "pending_goals": 0, "goal_verdicts": {}}
        reason = report_error
        if skip:
            stats["proof_status"] = "skipped"
            reason = "no_inline_annotations"
        elif expired:
            stats["proof_status"] = "timeout"
            reason = "process_timeout; goal report may be incomplete"
        elif code != 0:
            stats["proof_status"] = "tool_error"
            reason = "nonzero Frama-C exit status; see stdout/stderr"
        elif stats["proof_status"] == "unproved":
            reason = "remaining obligations are not proved; no contract violation established"
        elif stats["proof_status"] == "timeout":
            reason = "one or more pending goals hit a prover timeout"
        elif stats["proof_status"] == "no_goals":
            reason = "no structured WP goals; not counted as a proof success"
        result = {"row_index": index, "source_row_index": meta["source_row_index"],
                  "example_id": meta["example_id"], "function_name": meta["function_name"],
                  "variant": variant, "has_inline_annotations": row["has_inline_annotations"], "provers": prover_names, **stats, "reason": reason, "returncode": code,
                  "config_sha256": fingerprint, "source_sha256": source_sha, "command": [] if skip else command, "executed": not skip,
                  "run_directory": str(run_dir.relative_to(report)), "goals": goals,
                  "contract_flags": contract_flags(row[COLUMNS[2]]),
                  "has_admitted_annotations": any(re.search(r"\badmit\b", source[s.start:s.end])
                                                  for s in scan(source) if s.kind == "annotation"),
                  "warning_lines": [line for line in (stdout + stderr).splitlines() if "Warning:" in line],
                  "proof_is_conditional": True, "counterexample_status": "not_run"}
        temporary = result_path.with_suffix(".tmp")
        write_json(temporary, result)
        temporary.replace(result_path)
        return result

    tasks = [(i, row, meta, inline) for i, (row, meta) in enumerate(zip(rows, provenance)) for inline in (False, True)]
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(check, tasks))
    write_rows(report / "results.jsonl", results)
    variants = {}
    for variant in ("without_inline", "with_inline"):
        selected = [r for r in results if r["variant"] == variant]
        variants[variant] = {"rows": len(selected), "statuses": dict(sorted(Counter(r["proof_status"] for r in selected).items())),
                             "reported_goals": sum(r["reported_goals"] for r in selected),
                             "proved_goals": sum(r["proved_goals"] for r in selected),
                             "pending_goals": sum(r["pending_goals"] for r in selected)}
    pairs = Counter((results[2*i]["proof_status"] == "proved", results[2*i+1]["proof_status"] == "proved") for i in range(len(rows)) if rows[i]["has_inline_annotations"])
    summary = {"input_rows": source_count, "evaluated_rows": len(rows), "runs": sum(r["proof_status"] != "skipped" for r in results), "variant_records": len(results), "provers": prover_names, "variants": variants,
               "paired_rows": sum(r["has_inline_annotations"] for r in rows), "rows_without_inline_annotations": sum(not r["has_inline_annotations"] for r in rows), "both_proved": pairs[(True, True)], "proved_only_with_inline": pairs[(False, True)],
               "proved_only_without_inline": pairs[(True, False)], "neither_proved": pairs[(False, False)],
               "frama_c_version": tool_versions[0], "z3_version": tool_versions[1],
               "counterexamples_checked": False, "preconditions_checked_for_satisfiability": False}
    write_json(report / "summary.json", summary)
    lines = ["# WP contract evaluation", "", f"Rows: {len(rows)}; runs: {len(results)}. Frama-C {tool_versions[0]}; {tool_versions[1]}.", "",
             "Proved means all nonempty structured WP goals were discharged under original preconditions and the selected model.",
             "Unproved/timeout does not establish a contract violation. Zero-goal cases are not proof successes.",
             "RTE is enabled but Frama-C skips unaligned-pointer and invalid-function-pointer-call guards.",
             "Warnings, assumptions and goal-level reports remain available per run. Preconditions were not checked for satisfiability.", "",
             "| Source row | Function | Without inline | With inline |", "| ---: | --- | --- | --- |"]
    for i, meta in enumerate(provenance):
        first, second = results[2*i:2*i+2]
        labels = [f"{r['proof_status']} ({r['proved_goals']}/{r['reported_goals']})" for r in (first, second)]
        lines.append(f"| {meta['source_row_index']} | {meta['function_name']} | {labels[0]} | {labels[1]} |")
    (report / "audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_json(manifest_path, {**manifest, "complete": True})
    return summary
