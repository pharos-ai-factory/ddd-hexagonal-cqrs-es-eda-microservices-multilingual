"""Exercise persistence permissions, migration and developer file indirection."""

from contextlib import chdir
from pathlib import Path
import os
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import dev
from secret_files import atomic_private_write, compose_environment, resolve_files


class SecretFilesTest(unittest.TestCase):
    def setUp(self):
        self.checkout = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.local = self.checkout / ".local"
        self.enterContext(patch("secret_files.DEVELOPMENT_CONFIG_DIR", self.local))

    def test_existing_configuration_must_be_private(self):
        path = self.local / "dev.env"
        original = dev.configure(path)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        path.chmod(0o644)
        for operation in (dev.load, dev.configure):
            with (
                self.subTest(operation=operation),
                self.assertRaisesRegex(ValueError, "private regular file"),
            ):
                operation(path)
        path.chmod(0o600)
        self.assertEqual(original, dev.configure(path))

    def test_configures_a_relative_disposable_environment(self):
        path = Path(".local/generated-layout/integration.env")
        with chdir(self.checkout), patch("dev.free_port", side_effect=range(28000, 28000 + len(dev.PORTS))):
            values = dev.configure(path, disposable=True)
            self.assertEqual(dev.load(path), values)
        self.assertTrue(values["COMPOSE_PROJECT_NAME"].startswith("cafe-reference-test-"))
        self.assertEqual(int(values["PG_PORT"]), 28000)
        self.assertEqual(stat.S_IMODE((self.checkout / path).parent.stat().st_mode), 0o700)

    def test_configuration_accepts_a_symlinked_checkout_prefix(self):
        alias = self.checkout / "checkout-alias"
        alias.symlink_to(self.checkout, target_is_directory=True)
        path = alias / ".local/dev.env"
        self.assertEqual(dev.configure(path), dev.load(self.local / "dev.env"))
        self.assertEqual(dev.load(path), dev.load(self.local / "dev.env"))

    def test_a_symlink_at_the_local_boundary_is_refused(self):
        outside = self.checkout / "outside"
        outside.mkdir()
        self.local.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "must be real directories"):
            dev.configure(self.local / "dev.env")
        self.assertEqual(list(outside.iterdir()), [])

    def test_configuration_loading_refuses_nonregular_files(self):
        path = self.local / "dev.env"
        path.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "must be a private regular file"):
            dev.load(path)

    def test_configuration_outside_local_is_refused_for_reads_and_writes(self):
        path = self.checkout / "outside.env"
        path.write_text("NOTE=keep\n")
        for operation in (dev.load, dev.configure):
            with (
                self.subTest(operation=operation),
                self.assertRaisesRegex(ValueError, r"beneath this checkout's \.local directory"),
            ):
                operation(path)
        self.assertEqual(path.read_text(), "NOTE=keep\n")

    def test_symlinks_cannot_overwrite_another_file(self):
        target = self.checkout / "target"
        target.write_text("preserve")
        self.local.mkdir()
        link = self.local / "dev.env"
        link.symlink_to(target)
        with self.assertRaises(ValueError):
            atomic_private_write(link, "replacement")
        with self.assertRaisesRegex(ValueError, "must be a private regular file"):
            dev.load(link)
        self.assertEqual(target.read_text(), "preserve")

    def test_symlinked_configuration_directory_is_refused(self):
        outside = self.checkout / "outside"
        outside.mkdir()
        self.local.mkdir()
        link = self.local / "linked"
        link.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "must be real directories"):
            dev.configure(link / "dev.env")
        self.assertEqual(list(outside.iterdir()), [])

    def test_failed_atomic_write_preserves_original(self):
        path = self.local / "dev.env"
        atomic_private_write(path, "original")
        with patch("secret_files.os.replace", side_effect=OSError("test failure")):
            with self.assertRaises(OSError):
                atomic_private_write(path, "replacement")
        self.assertEqual(path.read_text(), "original")
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_external_credentials_are_never_copied_to_configuration(self):
        path = self.local / "dev.env"
        key = self.checkout / "developer.key"
        key.write_text("billable-provider-key\n")
        key.chmod(0o600)
        reference = "DELIVERY_KEY_FILE=../developer.key\n"
        atomic_private_write(path, reference)
        values = dev.configure(path)
        self.assertEqual(values["DELIVERY_KEY"], "billable-provider-key")
        self.assertNotIn("billable-provider-key", path.read_text())
        self.assertIn(reference, path.read_text())
        self.assertNotIn("DELIVERY_KEY_FILE", values)
        self.assertEqual(dev.load(path)["DELIVERY_KEY"], "billable-provider-key")
        key.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "private regular file"):
            dev.load(path)

    def test_credential_file_metadata_is_checked_on_the_open_descriptor(self):
        key = self.checkout / "external.key"
        key.write_text("local-fixture")
        key.chmod(0o600)
        values = {"DELIVERY_KEY_FILE": str(key)}
        self.assertEqual(resolve_files(values, self.local), {"DELIVERY_KEY": "local-fixture"})

        metadata = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=os.geteuid() + 1)
        with (
            patch("secret_files.os.fstat", return_value=metadata),
            self.assertRaisesRegex(ValueError, "DELIVERY_KEY_FILE requires a readable"),
        ):
            resolve_files(values, self.local)

    def test_managed_credential_reference_refuses_a_symlinked_directory(self):
        external = self.checkout / "external"
        external.mkdir()
        key = external / "provider.key"
        key.write_text("local-fixture")
        key.chmod(0o600)
        self.local.mkdir()
        (self.local / "linked").symlink_to(external, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "DELIVERY_KEY_FILE requires a readable"):
            resolve_files({"DELIVERY_KEY_FILE": "linked/provider.key"}, self.local)

    def test_external_file_errors_are_redacted(self):
        path = self.local / "dev.env"
        for body in ("KEY_FILE=secret-path\n", "KEY=value\nKEY_FILE=secret-path\n"):
            atomic_private_write(path, body)
            with self.assertRaises(ValueError) as failure:
                dev.load(path)
            self.assertNotIn("secret-path", str(failure.exception))
            self.assertNotIn("value", str(failure.exception))

    def test_derived_urls_encode_passwords(self):
        values = {
            "MENU_DB_PASSWORD": "a/b@c",
            "MENU_BROKER_PASSWORD": "x:y",
            "BROKER_PASSWORD": "p@ss",
            "API_BROKER_PASSWORD": "r:p",
            "TOPOLOGY_BROKER_PASSWORD": "t/p",
        }
        environment = compose_environment(values, ["menu"])
        self.assertIn(":a%2Fb%40c@postgres:", environment["MENU_DATABASE_URL"])
        self.assertIn(":x%3Ay@rabbitmq:", environment["MENU_BROKER_URL"])
        self.assertIn("cafe_topology:t%2Fp@rabbitmq:", environment["TOPOLOGY_BROKER_URL"])
        self.assertNotIn("BROKER_ADMIN_URL", environment)
