"""Dependency-free access to the bundled validated dataset checkpoint."""
from dataclasses import dataclass
import hashlib
from importlib.resources import files
import json
from pathlib import Path
import tarfile

from .dataset import digest
from .export import COLUMNS, validate_inline_flag


@dataclass(frozen=True)
class ValidatedExample:
    original: str
    includes: str
    contract: str
    implementation: str
    implementation_with_annotations: str
    has_inline_annotations: bool
    example_id: str
    file_name: str
    source_row_index: int


def load_validated_dataset(path=None) -> list[ValidatedExample]:
    """Load the bundled 292-row checkpoint, a portable archive, or a validated directory.

    No network, Frama-C, solver, pandas or PyArrow is required. Original data
    fields remain available through clear Python attributes, alongside provenance.
    Archives are read in memory and are never extracted to the filesystem.
    """
    if path is not None and Path(path).is_dir():
        root = Path(path)
        content = {name: (root / name).read_bytes() for name in ('dataset.jsonl', 'provenance.jsonl')}
    else:
        resource = files('acsl_study').joinpath('resources/validated.tar.xz') if path is None else Path(path)
        with resource.open('rb') as stream, tarfile.open(fileobj=stream, mode='r:*') as archive:
            prefix = '' if 'dataset.jsonl' in archive.getnames() else 'data/validated/'
            content = {name: archive.extractfile(prefix + name).read() for name in ('dataset.jsonl', 'provenance.jsonl')}
            if 'checkpoint.json' in archive.getnames():
                checkpoint = json.load(archive.extractfile('checkpoint.json'))
                for name, data in content.items():
                    if hashlib.sha256(data).hexdigest() != checkpoint['files_sha256'][name]:
                        raise ValueError(f'checkpoint checksum mismatch: {name}')
    rows = [json.loads(line) for line in content['dataset.jsonl'].splitlines() if line.strip()]
    provenance = [json.loads(line) for line in content['provenance.jsonl'].splitlines() if line.strip()]
    if not rows or len(rows) != len(provenance):
        raise ValueError('dataset and provenance must be nonempty and aligned')
    examples = []
    seen = set()
    for index, (row, meta) in enumerate(zip(rows, provenance)):
        if (set(row) != set(COLUMNS) or meta['row_index'] != index
                or digest(row) != meta['row_sha256'] or meta['example_id'] in seen):
            raise ValueError(f'dataset schema or provenance mismatch at row {index}')
        if not all(isinstance(row[key], str) for key in COLUMNS[:5]):
            raise ValueError(f'expected source strings at row {index}')
        validate_inline_flag(row)
        seen.add(meta['example_id'])
        examples.append(ValidatedExample(*(row[key] for key in COLUMNS),
                                         meta['example_id'], meta['file_name'], meta['source_row_index']))
    return examples
