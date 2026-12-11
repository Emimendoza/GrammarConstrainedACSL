"""Pinned public Parquet ingestion and immutable local snapshots."""
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import urllib.request

PINNED_REVISION = "336c919c7aa081cc8946ac2378f295e6a984dfb5"


def encode(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(encode(value).encode()).hexdigest()


def write_json(path: Path, value):
    path.write_text(encode(value) + "\n", encoding="utf-8")


def write_rows(path: Path, rows):
    path.write_text("".join(encode(row) + "\n" for row in rows), encoding="utf-8")


def prepare(path: Path, overwrite=False):
    if path.exists():
        if not overwrite:
            raise ValueError(f"output exists: {path}; choose a new run directory or --overwrite")
        # Keep unrelated files. Only explicitly named artifacts are replaced.
        if not path.is_dir():
            raise ValueError(f"not a directory: {path}")
    path.mkdir(parents=True, exist_ok=True)


def versions():
    packages = {}
    for name in ("acsl-study", "pyarrow", "pytest"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = "not_installed"
    def git(*args):
        r = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
        return r.stdout.strip() if r.returncode == 0 else "unknown"
    return {"python": platform.python_version(), "packages": packages,
            "sanitizer_git_revision": git("rev-parse", "HEAD"),
            "sanitizer_worktree_diff_sha256": hashlib.sha256(git("diff", "HEAD", "--", "src", "pyproject.toml").encode()).hexdigest(),
            "sanitizer_source_sha256": digest({p.name: p.read_text() for p in sorted(Path(__file__).parent.glob("*.py"))})}


def load(path: Path):
    if path.is_dir():
        path = path / "records.jsonl"
    if path.suffix == ".parquet":
        try:
            import pyarrow.parquet as pq
        except ImportError as exc:
            raise ValueError('Parquet input requires pip install -e ".[data]"') from exc
        rows = pq.read_table(path).to_pylist()
    elif path.suffix == ".jsonl":
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    else:
        raise ValueError("input must be a records.jsonl directory, JSONL or Parquet file")
    if not rows:
        raise ValueError("empty dataset")
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"row {i} is not an object")
        required = ("file_name", "verified_c_file_content", "function_implementation")
        missing = [k for k in required if k not in row]
        if missing:
            raise ValueError(f"schema drift at row {i}: missing columns {missing}")
        for key in ("file_name", "verified_c_file_content", "function_implementation", "c_code_snippet", "acsl_snippet", "dependency_acls"):
            if key in row and row[key] is not None and not isinstance(row[key], str):
                raise ValueError(f"schema drift at row {i}: {key} must be string or null")
    return rows


def fetch(out: Path, *, repo="nicher92/CASP_dataset", revision=PINNED_REVISION,
          local: Path | None = None, overwrite=False):
    if not local and not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("--revision must be an immutable 40-character commit SHA")
    if local and (local.resolve() == out.resolve() or out.resolve() in local.resolve().parents):
        raise ValueError("input cannot be inside output")
    if local:
        rows = load(local)
    prepare(out, overwrite)
    if local:
        source = local / "records.jsonl" if local.is_dir() else local
        shutil.copyfile(source, out / ("source" + source.suffix))
        provenance = {"mode": "local", "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
    else:
        # The pinned revision has one train shard. Fail explicitly on schema or layout drift.
        url = f"https://huggingface.co/datasets/{repo}/resolve/{revision}/data/train-00000-of-00001.parquet"
        with urllib.request.urlopen(url, timeout=60) as response:
            content = response.read()
        source = out / "source.parquet"
        source.write_bytes(content)
        rows = load(source)
        provenance = {"mode": "huggingface", "repo": repo, "revision": revision,
                      "split": "train", "url": url, "source_sha256": hashlib.sha256(content).hexdigest()}
    write_rows(out / "records.jsonl", rows)
    write_json(out / "manifest.json", {**provenance, **versions(), "rows": len(rows),
                                      "records_sha256": digest(rows), "normalization": "JSON serialization only; source strings unchanged"})
    return len(rows)
