"""Verify Go profile union and reject inconsistent coverage inputs."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from go_coverage import merge_profiles


class GoCoverageProfileTests(unittest.TestCase):
    def test_combines_hits_and_retains_uncovered_source(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            unit = directory / "unit.out"
            integration = directory / "integration.out"
            output = directory / "combined.out"
            unit.write_text("mode: atomic\nowner/sample.go:5.1,6.3 1 1\nowner/sample.go:10.1,11.3 1 0\n")
            integration.write_text("mode: atomic\nowner/sample.go:5.1,6.3 1 2\nowner/other.go:1.3,3.4 2 1\n")
            merge_profiles([unit, integration], output)
            self.assertEqual(
                output.read_text(),
                "mode: atomic\nowner/other.go:1.3,3.4 2 1\nowner/sample.go:5.1,6.3 1 3\nowner/sample.go:10.1,11.3 1 0\n",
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
