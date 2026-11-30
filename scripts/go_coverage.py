"""Combine actual Go unit, native integration and live service coverage for SonarQube."""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LIVE_WORKLOADS = {
    "api": ("api-live", "realtime-gateway-live"),
    "storefront": ("storefront-live", "topology-live"),
}
MODE = "mode: atomic"
BLOCK = re.compile(r"(.+):(\d+)\.(\d+),(\d+)\.(\d+) (\d+) (\d+)")


def merge_profiles(profiles, output):
    """Sum execution counts for identical Go source blocks and preserve zero-hit blocks."""
    blocks = {}
    source_layouts = {}
    for profile in profiles:
        profile_layouts = {}
        with profile.open(encoding="utf-8") as report:
            if report.readline().strip() != MODE:
                raise ValueError(f"{profile} must be an atomic Go coverage profile")
            for number, line in enumerate(report, start=2):
                match = BLOCK.fullmatch(line.rstrip("\n"))
                if match is None:
                    raise ValueError(f"Invalid Go coverage block at {profile}:{number}")
                source, *fields = match.groups()
                start_line, start_column, end_line, end_column, statements, hits = map(int, fields)
                span = (start_line, start_column, end_line, end_column)
                profile_layouts.setdefault(source, set()).add(span)
                key = (source, *span)
                prior_statements, prior_hits = blocks.get(key, (statements, 0))
                if statements != prior_statements:
                    raise ValueError(
                        f"Go coverage block size differs at {source}:{start_line}.{start_column}"
                    )
                blocks[key] = (statements, prior_hits + hits)
        # A different build target can omit entire source files. Shared sources
        # must have the same instrumentation layout under the pinned toolchain.
        for source, spans in profile_layouts.items():
            prior_profile, prior_spans = source_layouts.setdefault(source, (profile, spans))
            if spans != prior_spans:
                raise ValueError(
                    f"Go coverage block spans differ for {source} in {prior_profile} and {profile}"
                )
    with output.open("w", encoding="utf-8") as report:
        report.write(f"{MODE}\n")
        for (source, start_line, start_column, end_line, end_column), (statements, hits) in sorted(
            blocks.items()
        ):
            report.write(
                f"{source}:{start_line}.{start_column},{end_line}.{end_column} {statements} {hits}\n"
            )


def combine_module(module, unit_dir, integration_dir, staging, toolchain):
    """Convert live binary counters with Go's toolchain, then combine all three reports."""
    project = ROOT / "services" / module
    inputs = []
    for workload in LIVE_WORKLOADS[module]:
        raw = integration_dir / workload
        metadata = {file.name.removeprefix("covmeta.") for file in raw.glob("covmeta.*") if file.is_file()}
        counters = {file.name.split(".", 2)[1] for file in raw.glob("covcounters.*") if file.is_file()}
        if metadata.isdisjoint(counters):
            raise ValueError(f"No matching live Go coverage metadata and counters in {raw}")
        inputs.append(os.path.relpath(raw, project))
    live = staging / (module + "-live.out")
    subprocess.run(
        [
            sys.executable,
            "scripts/go.py",
            "tool",
            "covdata",
            "textfmt",
            "-i=" + ",".join(inputs),
            "-o=" + os.path.relpath(live, project),
        ],
        cwd=ROOT,
        env=dict(os.environ, GOTOOLCHAIN=toolchain, CAFE_GO_PROJECT=f"services/{module}"),
        check=True,
    )
    reports = [unit_dir / (module + ".out"), integration_dir / (module + "-native.out"), live]
    merge_profiles(reports, staging / (module + ".out"))


def collect_profiles(workspace, stage, toolchain):
    """Build Go reports using the integration collector's private workspace."""
    output = stage / "merged-go"
    output.mkdir()
    with tempfile.TemporaryDirectory(prefix="go-coverage-", dir=output) as directory:
        staging = Path(directory)
        for module in LIVE_WORKLOADS:
            combine_module(module, workspace / "unit", workspace, staging, toolchain)
        for module in LIVE_WORKLOADS:
            report = module + ".out"
            (staging / report).replace(output / report)
