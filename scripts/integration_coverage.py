"""Collect source coverage from the existing disposable integration suite."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from contract_sources import ROOT
from secret_files import configuration_path

REPORTS = ROOT / ".local/sonar"
COVERAGE_DIRECTORY = "CAFE_COVERAGE_DIR"
RUNTIME_DATA = (
    "api-live",
    "realtime-gateway-live",
    "storefront-live",
    "topology-live",
    "operations-live",
    "engagement-live",
)
INTEGRATION_REPORTS = (
    "merged-go/api.out",
    "merged-go/storefront.out",
    "python.xml",
    "engagement-native.lcov",
    "engagement-live.lcov",
    "browser.lcov",
)
GO_TOOLCHAIN = "go1.27.1"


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


def collect_go_units(directory, environment):
    unit = directory / "unit"
    unit.mkdir()
    for service in ("api", "storefront"):
        project = ROOT / "services" / service
        output = os.path.relpath(unit / f"{service}.out", project)
        subprocess.run(
            [
                sys.executable,
                "scripts/go.py",
                "test",
                "-covermode=atomic",
                "-coverpkg=./...",
                "-coverprofile=" + output,
                "./...",
            ],
            cwd=ROOT,
            env=dict(environment, CAFE_GO_PROJECT=f"services/{service}"),
            check=True,
        )


def collect_reports(directory):
    stage = directory / "reports"
    stage.mkdir()
    subprocess.run(
        [
            sys.executable,
            "scripts/go_coverage.py",
            "--unit-dir",
            str(directory / "unit"),
            "--integration-dir",
            str(directory),
            "--output-dir",
            str(stage / "merged-go"),
        ],
        cwd=ROOT,
        env=dict(os.environ, GOTOOLCHAIN=GO_TOOLCHAIN),
        check=True,
    )
    python_data = [directory / part for part in ("operations-native", "operations-live", "tooling")]
    for data in python_data:
        if not any(data.glob(".coverage.*")):
            raise RuntimeError(f"No Python coverage from {data.name}")
    python_unit = stage / ".coverage"
    shutil.copyfile(REPORTS / ".coverage", python_unit)
    environment = dict(os.environ, COVERAGE_FILE=str(python_unit))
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
        [*coverage, "xml", "--omit=scripts/test_*.py", "-o", str(stage / "python.xml")],
        cwd=ROOT,
        env=environment,
        check=True,
    )
    # Monocart removes prior files in its output directory during generation.
    engagement_output = directory / "engagement-report"
    engagement_output.mkdir()
    subprocess.run(
        [
            "node",
            "--import",
            "tsx",
            "scripts/browser/engagement-coverage.ts",
            str(directory / "engagement-data"),
            str(directory / "engagement-build"),
            str(engagement_output),
        ],
        cwd=ROOT,
        check=True,
    )
    native = (directory / "engagement-native.lcov").read_text(encoding="utf-8")
    if not any(line.startswith("SF:src/") for line in native.splitlines()):
        raise RuntimeError("Engagement native coverage has no package-relative sources")
    (stage / "engagement-native.lcov").write_text(
        native.replace("\nSF:src/", "\nSF:services/engagement/src/"), encoding="utf-8"
    )
    reports = {name: stage / name for name in INTEGRATION_REPORTS}
    reports["engagement-live.lcov"] = engagement_output / "engagement-live.lcov"
    reports["browser.lcov"] = directory / "browser/browser.lcov"
    for report in (*reports.values(), REPORTS / "typescript.lcov"):
        if not report.is_file() or report.stat().st_size == 0:
            raise RuntimeError(f"Missing or empty SonarQube coverage report: {report.name}")
    (REPORTS / "merged-go").mkdir(exist_ok=True)
    for name, report in reports.items():
        report.replace(REPORTS / name)


def run():
    configuration_path(REPORTS / ".coverage")
    REPORTS.mkdir(parents=True, exist_ok=True)
    for name in (".coverage", "typescript.lcov"):
        path = REPORTS / name
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f"Generate the unit coverage input before integration collection: {path}")
    with TemporaryDirectory(prefix="integration-", dir=REPORTS) as workspace:
        directory = Path(workspace)
        environment = dict(os.environ, GOTOOLCHAIN=GO_TOOLCHAIN)
        collect_go_units(directory, environment)
        for name in RUNTIME_DATA:
            leaf = directory / name
            leaf.mkdir()
            # Containers retain their workload UIDs. Only these leaf mounts
            # are writable by those UIDs; the workspace parent is mode 0700.
            leaf.chmod(0o777)
        for name in ("operations-native", "tooling", "browser", "engagement-build", "engagement-data"):
            (directory / name).mkdir()
        environment["COVERAGE_FILE"] = str(directory / "tooling/.coverage")
        environment[COVERAGE_DIRECTORY] = str(directory)
        environment["CAFE_BROWSER_COVERAGE_DIR"] = str((directory / "browser").relative_to(ROOT))
        environment["CAFE_BROWSER_COVERAGE_MAP_DIR"] = str((directory / "browser-maps").relative_to(ROOT))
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
