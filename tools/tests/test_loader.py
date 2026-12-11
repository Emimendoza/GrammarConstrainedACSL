import json
from pathlib import Path
import subprocess
import sys
import pytest
from acsl_study import load_validated_dataset, ValidatedExample
from acsl_study.dataset import write_rows
from acsl_study.export import read_jsonl


def test_bundled_checkpoint_matches_committed_archive():
    bundled = load_validated_dataset()
    assert bundled == load_validated_dataset(Path('blobs/dataset.tar.xz'))
    assert len(bundled) == 292
    assert all(isinstance(row, ValidatedExample) for row in bundled)
    assert sum(row.has_inline_annotations for row in bundled) == 137
    assert all(type(row.has_inline_annotations) is bool for row in bundled)
    assert len({row.example_id for row in bundled}) == 292


def test_directory_loading_and_tamper_detection(tmp_path):
    import tarfile
    with tarfile.open('src/acsl_study/resources/validated.tar.xz') as archive:
        for name in ('dataset.jsonl', 'provenance.jsonl'):
            (tmp_path / name).write_bytes(archive.extractfile(name).read())
    assert load_validated_dataset(tmp_path) == load_validated_dataset()
    rows = read_jsonl(tmp_path / 'dataset.jsonl')
    rows[0]['has_inline_annotations'] = 'false'
    write_rows(tmp_path / 'dataset.jsonl', rows)
    with pytest.raises(ValueError, match='provenance mismatch'):
        load_validated_dataset(tmp_path)


def test_packaging_is_reproducible(tmp_path):
    output = tmp_path / 'checkpoint.tar.xz'
    subprocess.run([sys.executable, 'scripts/package_dataset.py', '--input', 'blobs/dataset.tar.xz', '--out', str(output)], check=True)
    assert output.read_bytes() == Path('src/acsl_study/resources/validated.tar.xz').read_bytes()
