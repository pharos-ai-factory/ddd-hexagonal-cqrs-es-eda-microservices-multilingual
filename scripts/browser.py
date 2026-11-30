#!/usr/bin/env python3
"""Run the real browser lane with pinned Chromium and system libraries in Docker."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from secret_files import configuration_path, read_managed_file

ROOT = Path(__file__).resolve().parents[1]


def playwright_arguments(arguments):
    """Keep an explicitly selected config inside the mounted repository."""
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("-c", "--config", type=Path)
    parsed, selectors = parser.parse_known_args(arguments)
    if parsed.config is None:
        return selectors
    config = (ROOT / parsed.config).resolve()
    if not config.is_relative_to(ROOT):
        parser.error("Playwright config must be inside this repository")
    return ["--config=" + config.relative_to(ROOT).as_posix(), *selectors]


def main():
    arguments = playwright_arguments(sys.argv[1:])
    env_file = configuration_path(os.environ.get("CAFE_ENV_FILE", ROOT / ".local/dev.env"))
    read_managed_file(env_file)
    env_path = env_file.relative_to(ROOT)
    security = json.loads(
        subprocess.check_output(["docker", "info", "--format", "{{json .SecurityOptions}}"], text=True)
    )
    command = ["docker", "run", "--rm", "--network", "host", "--ipc", "host"]
    if "name=rootless" not in security:
        command += ["--user", f"{os.getuid()}:{os.getgid()}"]
    if directory := os.environ.get("CAFE_BROWSER_COVERAGE_DIR"):
        maps = os.environ.get("CAFE_BROWSER_COVERAGE_MAP_DIR")
        if not maps:
            raise SystemExit("Set CAFE_BROWSER_COVERAGE_MAP_DIR to the exported browser source maps")
        try:
            coverage_path = configuration_path(Path(directory) / "browser.lcov").parent.relative_to(ROOT)
            map_path = configuration_path(Path(maps) / "_next").parent.relative_to(ROOT)
        except ValueError as exc:
            raise SystemExit(
                f"Browser coverage directories must belong to this checkout's .local directory: {exc}"
            ) from None
        command += [
            "-e",
            "CAFE_BROWSER_COVERAGE_DIR=" + coverage_path.as_posix(),
            "-e",
            "CAFE_BROWSER_COVERAGE_MAP_DIR=" + map_path.as_posix(),
        ]
    command += [
        "-e",
        "CAFE_ENV_FILE=" + str(env_path),
        "-v",
        str(ROOT) + ":/work",
        "-w",
        "/work",
        "mcr.microsoft.com/playwright:v1.63.0-noble",
        "node",
        "node_modules/@playwright/test/cli.js",
        "test",
        "--output=" + str(env_path.parent / (env_path.stem + "-browser-results")),
        *arguments,
    ]
    subprocess.run(command, cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
