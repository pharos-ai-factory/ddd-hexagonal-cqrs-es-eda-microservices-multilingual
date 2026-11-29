"""Exercise development query credential reuse and recovery with real certificates."""

import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from query_tls import CREDENTIALS, compose_credentials, issue, openssl, provision
from secret_files import atomic_private_write


class QueryTLSTest(unittest.TestCase):
    def setUp(self):
        self.checkout = Path(self.enterContext(TemporaryDirectory())).resolve()
        local = self.checkout / ".local"
        local.mkdir()
        self.enterContext(patch("secret_files.DEVELOPMENT_CONFIG_DIR", local))
        self.env_file = local / "dev.env"
        self.sidecar = self.env_file.with_name("dev.env.query-tls.json")

    def test_reuses_complete_matching_credentials(self):
        initial = compose_credentials(self.env_file)
        self.assertEqual(compose_credentials(self.env_file), initial)
        self.assertEqual(stat.S_IMODE(self.sidecar.stat().st_mode), 0o600)

    def test_regenerates_corrupt_or_incomplete_credentials(self):
        original = provision(self.env_file)
        incomplete = original.copy()
        del incomplete["API_QUERY_GRPC_KEY"]
        for invalid in ("{", "[]", json.dumps(incomplete)):
            with self.subTest(invalid=invalid[:2]):
                atomic_private_write(self.sidecar, invalid)
                recovered = provision(self.env_file)
                self.assertEqual(recovered.keys(), CREDENTIALS)
                self.assertNotEqual(recovered["QUERY_GRPC_CA"], original["QUERY_GRPC_CA"])
                self.assertEqual(provision(self.env_file), recovered)

    def test_regenerates_mismatched_certificate_key(self):
        original = provision(self.env_file)
        invalid = original | {"API_QUERY_GRPC_KEY": original["STOREFRONT_QUERY_GRPC_KEY"]}
        atomic_private_write(self.sidecar, json.dumps(invalid))
        recovered = provision(self.env_file)
        self.assertNotEqual(recovered["QUERY_GRPC_CA"], original["QUERY_GRPC_CA"])
        self.assertEqual(provision(self.env_file), recovered)

    def test_rotates_a_leaf_near_expiry_before_the_ca_expires(self):
        signing = self.env_file.parent / "signing"
        signing.mkdir(mode=0o700)
        original = issue(signing)
        expiring = signing / "expiring.pem"
        openssl(
            "x509",
            "-req",
            "-in",
            signing / "cafe-api.csr",
            "-CA",
            signing / "ca.pem",
            "-CAkey",
            signing / "ca.key",
            "-CAcreateserial",
            "-days",
            "1",
            "-extfile",
            signing / "cafe-api.ext",
            "-out",
            expiring,
        )
        atomic_private_write(
            self.sidecar, json.dumps(original | {"API_QUERY_GRPC_CERT": expiring.read_text()})
        )
        self.assertNotEqual(provision(self.env_file)["QUERY_GRPC_CA"], original["QUERY_GRPC_CA"])

    def test_external_environment_reuses_existing_sidecar_without_writing(self):
        initial = provision(self.env_file)
        external = self.checkout / "external.env"
        sidecar = external.with_name("external.env.query-tls.json")
        sidecar.write_text(json.dumps(initial))
        sidecar.chmod(0o600)
        self.assertEqual(provision(external), initial)
        self.assertEqual(json.loads(sidecar.read_text()), initial)

        sidecar.write_text("{}")
        with (
            patch("query_tls.issue") as issue,
            self.assertRaisesRegex(ValueError, r"checkout's \.local directory"),
        ):
            provision(external)
        issue.assert_not_called()
        self.assertEqual(sidecar.read_text(), "{}")

    def test_external_sidecar_must_be_private_and_owned_by_the_current_user(self):
        external = self.checkout / "external.env"
        sidecar = external.with_name("external.env.query-tls.json")
        sidecar.write_text("{}")
        sidecar.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "private regular file"):
            provision(external)

        sidecar.chmod(0o600)
        metadata = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=os.geteuid() + 1)
        with (
            patch("secret_files.os.fstat", return_value=metadata),
            self.assertRaisesRegex(ValueError, "owned by the current user"),
        ):
            provision(external)
        self.assertEqual(sidecar.read_text(), "{}")

    def test_does_not_replace_a_symlink(self):
        original = self.env_file.parent / "external.json"
        original.write_text("preserve")
        self.sidecar.symlink_to(original)
        with self.assertRaisesRegex(ValueError, "private regular file"):
            provision(self.env_file)
        self.assertEqual(original.read_text(), "preserve")
