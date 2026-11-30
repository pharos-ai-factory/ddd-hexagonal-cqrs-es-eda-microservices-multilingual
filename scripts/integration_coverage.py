"""Collect source coverage from the existing disposable integration suite."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from contract_sources import ROOT
from secret_files import configuration_path

REPORTS = ROOT / ".local/sonar"
COVERAGE_DIRECTORY = "CAFE_COVERAGE_DIR"
RUNTIME_DATA = ("api-live", "storefront-live", "operations-live", "engagement-live")


def coverage_directory():
    """Resolve the temporary workspace shared by the integration subprocesses."""
    value = os.environ.get(COVERAGE_DIRECTORY)
    if not value:
        return None
    directory = configuration_path(Path(value) / "integration.env").parent
    if directory.parent != REPORTS or not directory.name.startswith("integration-"):
        raise ValueError("Coverage needs a temporary integration workspace beneath .local/sonar")
    return directory


def compose_options(env_file, environment):
    """Attach the instrumentation override to its disposable Compose project."""
    directory = coverage_directory()
    if directory is None:
        return []
    if env_file.parent != directory or not environment.get("COMPOSE_PROJECT_NAME", "").startswith(
        "cafe-reference-test-"
    ):
        raise ValueError("Coverage requires its disposable integration project")
    environment[COVERAGE_DIRECTORY] = str(directory)
    return ["-f", str(ROOT / "devops/integration-coverage.yaml")]


def go_profile(directory, service):
    if directory is None:
        return []
    output = os.path.relpath(directory / f"{service}-native.out", ROOT / "services" / service)
    return ["-covermode=atomic", "-coverpkg=./...", "-coverprofile=" + output]


def collect_reports(directory):
    subprocess.run(
        [
            sys.executable,
            "scripts/go_coverage.py",
            "--unit-dir",
            str(REPORTS),
            "--integration-dir",
            str(directory),
            "--output-dir",
            str(REPORTS / "merged-go"),
        ],
        cwd=ROOT,
        check=True,
    )
    python_data = [directory / part for part in ("operations-native", "operations-live", "tooling")]
    for data in python_data:
        if not any(data.glob(".coverage.*")):
            raise RuntimeError(f"No Python coverage from {data.name}")
    environment = dict(os.environ, COVERAGE_FILE=str(REPORTS / ".coverage"))
    coverage = [sys.executable, "-m", "coverage"]
    subprocess.run(
        [
            *coverage,
            "combine",
            "--append",
            "--rcfile=devops/operations.coveragerc",
            *map(str, python_data),
        ],
        cwd=ROOT,
        env=environment,
        check=True,
    )
    subprocess.run(
        [*coverage, "xml", "--omit=scripts/test_*.py", "-o", str(REPORTS / "python.xml")],
        cwd=ROOT,
        env=environment,
        check=True,
    )
    subprocess.run(
        [
            "node",
            "--import",
            "tsx",
            "scripts/browser/engagement-coverage.ts",
            str(directory / "engagement-live"),
            str(directory / "engagement-build"),
            str(REPORTS),
        ],
        cwd=ROOT,
        check=True,
    )
    (directory / "engagement-native.lcov").replace(REPORTS / "engagement-native.lcov")
    (directory / "browser/browser.lcov").replace(REPORTS / "browser.lcov")


def run():
    configuration_path(REPORTS / ".coverage")
    REPORTS.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="integration-", dir=REPORTS) as workspace:
        directory = Path(workspace)
        for name in RUNTIME_DATA:
            leaf = directory / name
            leaf.mkdir()
            # Containers retain their workload UIDs. Only these leaf mounts
            # are writable by those UIDs; the workspace parent is mode 0700.
            leaf.chmod(0o777)
        for name in ("operations-native", "tooling", "browser", "engagement-build"):
            (directory / name).mkdir()
        environment = dict(os.environ, COVERAGE_FILE=str(directory / "tooling/.coverage"))
        environment[COVERAGE_DIRECTORY] = str(directory)
        environment["CAFE_WEB_COVERAGE"] = "1"
        environment["CAFE_BROWSER_COVERAGE_DIR"] = str((directory / "browser").relative_to(ROOT))
        subprocess.run(
            [
                sys.executable,
                "-m",
                "coverage",
                "run",
                "--branch",
                "--parallel-mode",
                "--source=scripts",
                "scripts/integration.py",
                "--env-file",
                str(directory / "integration.env"),
            ],
            cwd=ROOT,
            env=environment,
            check=True,
        )
        collect_reports(directory)


if __name__ == "__main__":
    run()
