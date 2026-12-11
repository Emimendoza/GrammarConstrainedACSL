import argparse
import json
from pathlib import Path
import random
import sys
from .dataset import fetch, load, PINNED_REVISION, encode
from .sanitize import sanitize
from .export import export_dataset
from .framac import validate_dataset
from .wp import prove_dataset


def main(argv=None):
    parser = argparse.ArgumentParser(description="Conservative CASP preparation; no inference")
    commands = parser.add_subparsers(dest="command", required=True)
    dataset = commands.add_parser("dataset").add_subparsers(dest="action", required=True)
    download = dataset.add_parser("fetch")
    download.add_argument("--repo", default="nicher92/CASP_dataset")
    download.add_argument("--revision", default=PINNED_REVISION)
    download.add_argument("--input", type=Path, help="offline JSONL/Parquet input")
    download.add_argument("--out", type=Path, required=True)
    download.add_argument("--overwrite", action="store_true")
    clean = dataset.add_parser("sanitize")
    clean.add_argument("--input", type=Path, required=True)
    clean.add_argument("--out", type=Path, required=True)
    clean.add_argument("--report", type=Path, required=True)
    clean.add_argument("--limit", type=int)
    clean.add_argument("--strict", action="store_true")
    clean.add_argument("--overwrite", action="store_true")
    clean.add_argument("--validator", type=Path)
    clean.add_argument("--grammar", type=Path, default=Path("gbnf/acsl.gbnf"))
    export = dataset.add_parser("export", help="export the five-column function dataset")
    export.add_argument("--input", type=Path, required=True)
    export.add_argument("--out", type=Path, required=True)
    export.add_argument("--overwrite", action="store_true")
    validate = dataset.add_parser("validate", help="Frama-C parse/typecheck both reconstructions")
    validate.add_argument("--input", type=Path, required=True)
    validate.add_argument("--out", type=Path, required=True)
    validate.add_argument("--report", type=Path, required=True)
    validate.add_argument("--frama-c", default="frama-c")
    validate.add_argument("--timeout", type=float, default=30)
    validate.add_argument("--jobs", type=int, default=4)
    validate.add_argument("--overwrite", action="store_true")
    prove = dataset.add_parser("prove", help="WP obligations for both validated function variants")
    prove.add_argument("--input", type=Path, required=True)
    prove.add_argument("--report", type=Path, required=True)
    prove.add_argument("--frama-c", default="frama-c")
    prove.add_argument("--z3", default="z3")
    prove.add_argument("--alt-ergo")
    prove.add_argument("--cvc5")
    prove.add_argument("--timeout", type=int, default=2, help="seconds per prover obligation")
    prove.add_argument("--process-timeout", type=float, default=30, help="seconds per function variant")
    prove.add_argument("--jobs", type=int, default=4)
    prove.add_argument("--memlimit", type=int, default=512, help="MB per prover process")
    prove.add_argument("--limit", type=int)
    mode = prove.add_mutually_exclusive_group()
    mode.add_argument("--overwrite", action="store_true")
    mode.add_argument("--resume", action="store_true")
    inspect = dataset.add_parser("inspect")
    inspect.add_argument("--input", type=Path, required=True)
    inspect.add_argument("--summary", action="store_true")
    inspect.add_argument("--sample", type=int, default=20)
    inspect.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        if args.action == "fetch":
            print(encode({"rows": fetch(args.out, repo=args.repo, revision=args.revision,
                                         local=args.input, overwrite=args.overwrite)}))
        elif args.action == "sanitize":
            summary, failed = sanitize(args.input, args.out, args.report, limit=args.limit,
                                      strict=args.strict, overwrite=args.overwrite,
                                      validator=args.validator, grammar=args.grammar)
            print(json.dumps(summary, indent=2, sort_keys=True))
            return 1 if failed else 0
        elif args.action == "export":
            print(json.dumps(export_dataset(args.input, args.out, overwrite=args.overwrite), indent=2))
        elif args.action == "validate":
            print(json.dumps(validate_dataset(args.input, args.out, args.report, frama_c=args.frama_c,
                                             timeout=args.timeout, jobs=args.jobs, overwrite=args.overwrite), indent=2))
        elif args.action == "prove":
            print(json.dumps(prove_dataset(args.input, args.report, frama_c=args.frama_c, z3=args.z3, alt_ergo=args.alt_ergo, cvc5=args.cvc5,
                                          timeout=args.timeout, process_timeout=args.process_timeout,
                                          jobs=args.jobs, memlimit=args.memlimit, limit=args.limit,
                                          overwrite=args.overwrite, resume=args.resume), indent=2))
        elif args.summary:
            print((args.input / "summary.json").read_text(), end="")
        else:
            if args.sample < 0:
                raise ValueError("--sample must be nonnegative")
            examples = [json.loads(line) for line in (args.input / "examples.jsonl").read_text().splitlines()]
            examples.sort(key=lambda r: r["example_id"])
            for row in random.Random(args.seed).sample(examples, min(args.sample, len(examples))):
                print(encode(row))
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"acsl-study: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
