"""Verify Go profile union and reject inconsistent coverage inputs."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import go_coverage
from go_coverage import collect_profiles, combine_module, merge_profiles


class GoCoverageProfileTests(unittest.TestCase):
    def test_combines_hits_and_retains_uncovered_source(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            unit = directory / "unit.out"
            integration = directory / "integration.out"
            output = directory / "combined.out"
            unit.write_text(
                "mode: atomic\nowner/sample.go:5.1,6.3 1 1\nowner/sample.go:5.1,6.3 1 2\n"
                "owner/sample.go:10.1,11.3 1 0\nowner/unit_darwin.go:1.1,2.3 1 1\n"
            )
            integration.write_text(
                "mode: atomic\nowner/sample.go:10.1,11.3 1 0\nowner/sample.go:5.1,6.3 1 2\n"
                "owner/other_linux.go:1.3,3.4 2 1\n"
            )
            merge_profiles([unit, integration], output)
            self.assertEqual(
                output.read_text(),
                "mode: atomic\nowner/other_linux.go:1.3,3.4 2 1\nowner/sample.go:5.1,6.3 1 5\n"
                "owner/sample.go:10.1,11.3 1 0\nowner/unit_darwin.go:1.1,2.3 1 1\n",
            )

    def test_rejects_incompatible_profiles(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            source = directory / "source.out"
            output = directory / "combined.out"
            for contents, error in (
                ("mode: set\nowner/sample.go:5.1,6.3 1 1\n", "atomic Go coverage profile"),
                ("mode: atomic\ninvalid block\n", "Invalid Go coverage block"),
                (
                    "mode: atomic\nowner/sample.go:5.1,6.3 1 1\nowner/sample.go:5.1,6.3 2 1\n",
                    "block size differs",
                ),
            ):
                with self.subTest(error=error):
                    source.write_text(contents)
                    with self.assertRaisesRegex(ValueError, error):
                        merge_profiles([source], output)

    def test_shared_source_requires_identical_block_spans(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            unit = directory / "unit.out"
            live = directory / "live.out"
            output = directory / "combined.out"
            unit.write_text("mode: atomic\nowner/sample.go:5.1,6.3 1 1\nowner/sample.go:10.1,11.3 1 0\n")
            for spans in (
                "",
                "owner/sample.go:10.1,11.4 1 1\n",
                "owner/sample.go:10.1,11.3 1 1\nowner/sample.go:20.1,21.1 1 1\n",
            ):
                with self.subTest(spans=spans):
                    live.write_text("mode: atomic\nowner/sample.go:5.1,6.3 1 5\n" + spans)
                    with self.assertRaisesRegex(ValueError, r"block spans differ for owner/sample\.go"):
                        merge_profiles([unit, live], output)
                    self.assertFalse(output.exists())


class GoLiveWorkloadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.raw = self.root / "raw"
        self.unit = self.root / "unit"
        self.staging = self.root / "staging"
        for directory in (self.raw, self.unit, self.staging):
            directory.mkdir()
        self.enterContext(patch.object(go_coverage, "ROOT", self.root))

    def test_collection_publishes_only_the_two_module_profiles(self):
        def combine(module, unit, workspace, staging, toolchain):
            self.assertEqual(unit, self.raw / "unit")
            self.assertEqual(workspace, self.raw)
            self.assertEqual(toolchain, "go1.27.1")
            (staging / f"{module}.out").write_text(f"{module} report")
            (staging / f"{module}-live.out").write_text("intermediate report")

        with patch.object(go_coverage, "combine_module", side_effect=combine):
            collect_profiles(self.raw, self.staging, "go1.27.1")
        self.assertEqual(
            {entry.name: entry.read_text() for entry in (self.staging / "merged-go").iterdir()},
            {"api.out": "api report", "storefront.out": "storefront report"},
        )

    def test_all_live_workloads_are_passed_to_one_covdata_command_per_module(self):
        for module, workloads in (
            ("api", ("api-live", "realtime-gateway-live")),
            ("storefront", ("storefront-live", "topology-live")),
        ):
            with self.subTest(module=module):
                for workload in workloads:
                    raw = self.raw / workload
                    raw.mkdir()
                    (raw / f"covmeta.{workload}").touch()
                    (raw / f"covcounters.{workload}.1.100").touch()
                (self.unit / f"{module}.out").write_text("mode: atomic\nowner/sample.go:5.1,6.3 1 1\n")
                (self.raw / f"{module}-native.out").write_text("mode: atomic\nowner/sample.go:5.1,6.3 1 2\n")
                live = self.staging / f"{module}-live.out"
                live.write_text("mode: atomic\nowner/sample.go:5.1,6.3 1 3\n")
                with patch.object(go_coverage.subprocess, "run") as run:
                    combine_module(module, self.unit, self.raw, self.staging, "go1.27.1")
                run.assert_called_once()
                self.assertEqual(
                    run.call_args.args[0][2:],
                    [
                        "tool",
                        "covdata",
                        "textfmt",
                        "-i=" + ",".join(f"../../raw/{workload}" for workload in workloads),
                        f"-o=../../staging/{module}-live.out",
                    ],
                )
                self.assertEqual(run.call_args.kwargs["env"]["CAFE_GO_PROJECT"], f"services/{module}")
                self.assertEqual(run.call_args.kwargs["env"]["GOTOOLCHAIN"], "go1.27.1")
                self.assertEqual(
                    (self.staging / f"{module}.out").read_text(),
                    "mode: atomic\nowner/sample.go:5.1,6.3 1 6\n",
                )

    def test_each_workload_requires_metadata_for_its_own_counters(self):
        api = self.raw / "api-live"
        api.mkdir()
        (api / "covmeta.api").touch()
        (api / "covcounters.api.1.100").touch()
        gateway = self.raw / "realtime-gateway-live"
        gateway.mkdir()
        with patch.object(go_coverage.subprocess, "run") as run:
            for filename in ("covmeta.gateway", "covcounters.api.1.100"):
                with self.subTest(filename=filename):
                    (gateway / filename).touch()
                    with self.assertRaisesRegex(
                        ValueError, "No matching live Go coverage.*realtime-gateway-live"
                    ):
                        combine_module("api", self.unit, self.raw, self.staging, "go1.27.1")
            run.assert_not_called()
