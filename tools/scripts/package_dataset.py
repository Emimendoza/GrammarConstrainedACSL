"""Package the validated checkpoint only; never launch dataset/proof stages."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import tarfile


def package(source, output):
    names = ('dataset.jsonl', 'dataset.csv', 'provenance.jsonl', 'manifest.json')
    with tarfile.open(source, 'r:xz') as archive:
        contents = {name: archive.extractfile('data/validated/' + name).read() for name in names}
    contents['checkpoint.json'] = (json.dumps({
        'source_archive': 'blobs/dataset.tar.xz',
        'source_archive_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
        'files_sha256': {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()},
    }, sort_keys=True) + '\n').encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, 'w:xz') as archive:
        for name, data in sorted(contents.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    package(args.input, args.out)
