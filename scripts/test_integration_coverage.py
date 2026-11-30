"""Exercise disposable coverage workspace and report collection policy."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import integration_coverage as coverage
import secret_files


class IntegrationCoverageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.reports = self.root / ".local/sonar"
        self.workspace = self.reports / "integration-fixture"
        self.workspace.mkdir(parents=True)
        self.enterContext(patch.multiple(coverage, ROOT=self.root, REPORTS=self.reports))
        self.enterContext(patch.object(secret_files, "DEVELOPMENT_CONFIG_DIR", self.root / ".local"))
        self.env_file = self.workspace / "integration.env"

    def test_coverage_is_opt_in_and_anchors_compose_to_the_disposable_project(self):
        with patch.dict(os.environ, {coverage.COVERAGE_DIRECTORY: ""}):
            self.assertEqual(coverage.compose_options(self.env_file, {}), [])
        with patch.dict(os.environ, {coverage.COVERAGE_DIRECTORY: str(self.workspace)}):
            with self.assertRaisesRegex(ValueError, "disposable"):
                coverage.compose_options(self.env_file, {"COMPOSE_PROJECT_NAME": "cafe-reference"})
            with self.assertRaisesRegex(ValueError, "disposable"):
                coverage.compose_options(
                    self.reports / "different.env", {"COMPOSE_PROJECT_NAME": "cafe-reference-test-fixture"}
                )
            environment = {"COMPOSE_PROJECT_NAME": "cafe-reference-test-fixture"}
            self.assertEqual(
                coverage.compose_options(self.env_file, environment),
                ["-f", str(self.root / "devops/integration-coverage.yaml")],
            )
            self.assertEqual(environment[coverage.COVERAGE_DIRECTORY], str(self.workspace))
        with patch.dict(os.environ, {coverage.COVERAGE_DIRECTORY: str(self.reports)}):
            with self.assertRaisesRegex(ValueError, "temporary integration workspace"):
                coverage.coverage_directory()

    def test_go_profile_stays_relative_to_the_service_working_directory(self):
        self.assertEqual(coverage.go_profile(None, "api"), [])
        output = coverage.go_profile(self.workspace, "api")
        self.assertEqual(output[:2], ["-covermode=atomic", "-coverpkg=./..."])
        self.assertEqual(
            (self.root / "services/api" / output[2].removeprefix("-coverprofile=")).resolve(),
            self.workspace / "api-native.out",
        )

    def test_launcher_uses_a_private_disposable_workspace_and_cleans_it_after_collection(self):
        with (
            patch.object(coverage.subprocess, "run") as run,
            patch.object(coverage, "collect_reports") as collect,
        ):
            coverage.run()
        arguments = run.call_args.args[0]
        environment = run.call_args.kwargs["env"]
        workspace = Path(environment[coverage.COVERAGE_DIRECTORY])
        self.assertEqual(workspace.parent, self.reports)
        self.assertEqual(arguments[-2:], ["--env-file", str(workspace / "integration.env")])
        self.assertEqual(
            environment["CAFE_BROWSER_COVERAGE_DIR"], str((workspace / "browser").relative_to(self.root))
        )
        collect.assert_called_once_with(workspace)
        self.assertFalse(workspace.exists())

    def test_report_collection_separates_sources_and_keeps_the_native_lcov(self):
        with patch.object(coverage.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "operations-native"):
                coverage.collect_reports(self.workspace)
            for group in ("operations-native", "operations-live", "tooling"):
                directory = self.workspace / group
                directory.mkdir()
                (directory / ".coverage.fixture").touch()
            (self.workspace / "browser").mkdir()
            (self.workspace / "browser/browser.lcov").write_text("browser report")
            (self.workspace / "engagement-native.lcov").write_text("native report")
            run.reset_mock()
            coverage.collect_reports(self.workspace)
        _, combine, xml, node = (call.args[0] for call in run.call_args_list)
        self.assertIn("--rcfile=devops/operations.coveragerc", combine)
        self.assertIn("--append", combine)
        self.assertIn(str(self.reports / "python.xml"), xml)
        self.assertIn(str(self.workspace / "engagement-build"), node)
        self.assertEqual((self.reports / "browser.lcov").read_text(), "browser report")
        self.assertEqual((self.reports / "engagement-native.lcov").read_text(), "native report")
