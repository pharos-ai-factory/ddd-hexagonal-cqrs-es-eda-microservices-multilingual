"""Exercise disposable coverage workspace and report collection policy."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import integration_coverage as coverage
import secret_files


class GoToolchainTests(unittest.TestCase):
    def test_coverage_uses_the_same_go_version_as_both_runtime_builds(self):
        version = coverage.GO_TOOLCHAIN.removeprefix("go")
        for image in ("services/api/Dockerfile", "devops/Dockerfile"):
            self.assertIn(f"FROM golang:{version}-alpine AS build", (coverage.ROOT / image).read_text())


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
        (self.reports / ".coverage").write_text("Python data")
        (self.reports / "typescript.lcov").write_text("TypeScript data")
        with (
            patch.object(coverage.subprocess, "run") as run,
            patch.object(coverage, "collect_reports") as collect,
        ):
            coverage.run()
        self.assertEqual(len(run.call_args_list), 3)
        for service, call in zip(("api", "storefront"), run.call_args_list[:2], strict=True):
            self.assertIn(f"/unit/{service}.out", call.args[0][-2])
            self.assertEqual(call.kwargs["env"]["CAFE_GO_PROJECT"], f"services/{service}")
        arguments = run.call_args.args[0]
        environment = run.call_args.kwargs["env"]
        workspace = Path(environment[coverage.COVERAGE_DIRECTORY])
        self.assertEqual(workspace.parent, self.reports)
        self.assertEqual(arguments[-2:], ["--env-file", str(workspace / "integration.env")])
        self.assertEqual(
            environment["CAFE_BROWSER_COVERAGE_DIR"], str((workspace / "browser").relative_to(self.root))
        )
        self.assertEqual(
            environment["CAFE_BROWSER_COVERAGE_MAP_DIR"],
            str((workspace / "browser-maps").relative_to(self.root)),
        )
        collect.assert_called_once_with(workspace)
        self.assertFalse(workspace.exists())

    def test_launcher_requires_both_unit_inputs_before_starting_services(self):
        with patch.object(coverage.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, r"sonar/\.coverage"):
                coverage.run()
            (self.reports / ".coverage").write_text("Python data")
            with self.assertRaisesRegex(RuntimeError, r"sonar/typescript\.lcov"):
                coverage.run()
        run.assert_not_called()

    def test_report_collection_separates_sources_and_keeps_the_native_lcov(self):
        with patch.object(coverage, "collect_profiles"):
            with self.assertRaisesRegex(RuntimeError, "operations-native"):
                coverage.collect_reports(self.workspace)
        stage = self.workspace / "reports"
        stage.rmdir()
        for group in ("operations-native", "operations-live", "tooling"):
            directory = self.workspace / group
            directory.mkdir()
            (directory / ".coverage.fixture").touch()
        (self.workspace / "browser").mkdir()
        (self.workspace / "browser/browser.lcov").write_text("browser report")
        native = "TN:\nSF:src/exercised.ts\nDA:1,1\nend_of_record\n"
        (self.workspace / "engagement-native.lcov").write_text(native)
        (self.reports / ".coverage").write_text("Python unit data")
        (self.reports / "typescript.lcov").write_text("TypeScript unit report")
        engagement_output = self.workspace / "engagement-report"

        def go_reports(workspace, destination, toolchain):
            self.assertEqual(
                (workspace, destination, toolchain), (self.workspace, stage, coverage.GO_TOOLCHAIN)
            )
            (destination / "merged-go").mkdir()
            for service in ("api", "storefront"):
                (destination / f"merged-go/{service}.out").write_text("Go report")

        def report(arguments, **options):
            if "combine" in arguments:
                Path(options["env"]["COVERAGE_FILE"]).write_text("Combined Python data")
            elif "xml" in arguments:
                (stage / "python.xml").write_text("Python report")

        with (
            patch.object(coverage, "collect_profiles", side_effect=go_reports),
            patch.object(coverage.subprocess, "run", side_effect=report) as run,
        ):
            with self.assertRaisesRegex(RuntimeError, "engagement-live.lcov"):
                coverage.collect_reports(self.workspace)
        combine, xml, node = (call.args[0] for call in run.call_args_list)
        self.assertIn("--rcfile=devops/operations.coveragerc", combine)
        self.assertIn("--append", combine)
        self.assertIn(str(stage / "python.xml"), xml)
        self.assertIn(str(self.workspace / "engagement-build"), node)
        self.assertIn(str(self.workspace / "engagement-data"), node)
        self.assertEqual(node[-1], str(engagement_output))
        self.assertEqual((self.reports / ".coverage").read_text(), "Python unit data")
        self.assertFalse((self.reports / "browser.lcov").exists())

        (self.workspace / "engagement-native.lcov").write_text(native)
        # The second collector uses a fresh staging directory.
        stage.rename(self.workspace / "failed-reports")
        engagement_output.rmdir()
        with (
            patch.object(coverage, "collect_profiles", side_effect=go_reports),
            patch.object(coverage.subprocess, "run") as run,
        ):

            def complete_report(arguments, **options):
                report(arguments, **options)
                if "scripts/browser/engagement-coverage.ts" in arguments:
                    (engagement_output / "engagement-live.lcov").write_text("Engagement report")

            run.side_effect = complete_report
            coverage.collect_reports(self.workspace)
        self.assertEqual((self.reports / "browser.lcov").read_text(), "browser report")
        self.assertEqual(
            (self.reports / "engagement-native.lcov").read_text(),
            native.replace("SF:src/", "SF:services/engagement/src/"),
        )
