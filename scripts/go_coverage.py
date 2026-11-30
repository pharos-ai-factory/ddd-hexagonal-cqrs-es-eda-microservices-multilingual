"""Combine actual Go unit, native integration and live service coverage for SonarQube."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("api", "storefront")
MODE = "mode: atomic"
BLOCK = re.compile(r"(.+):(\d+)\.(\d+),(\d+)\.(\d+) (\d+) (\d+)")


def merge_profiles(profiles, output):
    """Sum execution counts for identical Go source blocks and preserve zero-hit blocks."""
    blocks = {}
    for profile in profiles:
        with profile.open(encoding="utf-8") as report:
            if report.readline().strip() != MODE:
                raise ValueError(f"{profile} must be an atomic Go coverage profile")
            for number, line in enumerate(report, start=2):
                match = BLOCK.fullmatch(line.rstrip("\n"))
                if match is None:
                    raise ValueError(f"Invalid Go coverage block at {profile}:{number}")
                source, *fields = match.groups()
                start_line, start_column, end_line, end_column, statements, hits = map(int, fields)
                key = (source, start_line, start_column, end_line, end_column)
                prior_statements, prior_hits = blocks.get(key, (statements, 0))
                if statements != prior_statements:
                    raise ValueError(
                        f"Go coverage block size differs at {source}:{start_line}.{start_column}"
                    )
                blocks[key] = (statements, prior_hits + hits)
    with output.open("w", encoding="utf-8") as report:
        report.write(f"{MODE}\n")
        for (source, start_line, start_column, end_line, end_column), (statements, hits) in sorted(
            blocks.items()
        ):
            report.write(
                f"{source}:{start_line}.{start_column},{end_line}.{end_column} {statements} {hits}\n"
            )


def combine_module(module, unit_dir, integration_dir, staging):
    """Convert live binary counters with Go's toolchain, then combine all three reports."""
    project = ROOT / "services" / module
    raw = integration_dir / (module + "-live")
    if not any(raw.glob("covmeta.*")) or not any(raw.glob("covcounters.*")):
        raise ValueError(f"No live Go coverage counters in {raw}")
    live = staging / (module + "-live.out")
    subprocess.run(
        [
            sys.executable,
            "scripts/go.py",
            "tool",
            "covdata",
            "textfmt",
            "-i=" + os.path.relpath(raw, project),
            "-o=" + os.path.relpath(live, project),
        ],
        cwd=ROOT,
        env=dict(os.environ, CAFE_GO_PROJECT=f"services/{module}"),
        check=True,
    )
    reports = [unit_dir / (module + ".out"), integration_dir / (module + "-native.out"), live]
    merge_profiles(reports, staging / (module + ".out"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unit-dir", required=True, type=Path)
    parser.add_argument("--integration-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    if args.output_dir.resolve() == args.unit_dir.resolve():
        parser.error("Choose an output directory separate from the unit reports")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="go-coverage-", dir=args.output_dir) as directory:
        staging = Path(directory)
        for module in MODULES:
            combine_module(module, args.unit_dir, args.integration_dir, staging)
        for module in MODULES:
            report = module + ".out"
            (staging / report).replace(args.output_dir / report)


if __name__ == "__main__":
    main()
