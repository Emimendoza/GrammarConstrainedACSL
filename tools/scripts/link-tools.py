"""Expose local relocatable tool bundles through the repository bin directory."""
import argparse
import os
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--bin-dir', type=Path, required=True)
parser.add_argument('--z3', type=Path, required=True)
parser.add_argument('--frama-c', type=Path, required=True)
parser.add_argument('--alt-ergo', type=Path, required=True)
parser.add_argument('--cvc5', type=Path, required=True)
args = parser.parse_args()
links = []
for name, source in [('frama-c', args.frama_c), ('z3', args.z3), ('alt-ergo', args.alt_ergo), ('cvc5', args.cvc5)]:
    source = source.resolve(strict=True)
    if not source.is_file() or not os.access(source, os.X_OK):
        parser.error(f'not an executable: {source}')
    destination = args.bin_dir.resolve() / name
    if destination.exists() and destination.resolve() == source:
        continue
    if destination.exists() and not destination.is_symlink():
        parser.error(f'refusing to replace an existing non-symlink executable: {destination}')
    links.append((destination, source))
args.bin_dir.mkdir(parents=True, exist_ok=True)
for destination, source in links:
    destination.unlink(missing_ok=True)
    destination.symlink_to(source)
    print(f'{destination} -> {source}')
