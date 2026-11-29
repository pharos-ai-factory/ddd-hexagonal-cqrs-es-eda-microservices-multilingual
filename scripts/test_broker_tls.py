"""Verify independent broker credentials and URL trust configuration."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

from broker_tls import CA, CERT, KEY, broker_ca_file, broker_credentials
from dev import compose, configure, test_environment as host_environment
from query_tls import provision as query_credentials
from secret_files import compose_environment


class BrokerTLSTest(unittest.TestCase):
    def setUp(self):
        self.checkout = Path(self.enterContext(TemporaryDirectory())).resolve()
        local = self.checkout / ".local"
        local.mkdir()
        self.enterContext(patch("secret_files.DEVELOPMENT_CONFIG_DIR", local))
        self.env_file = local / "dev.env"
        self.target = self.env_file.with_name(self.env_file.name + ".broker-tls.json")

    def test_private_broker_credentials_are_reused_and_separate_from_query_credentials(self):
        credentials = broker_credentials(self.env_file, renew=True)
        self.assertEqual(broker_credentials(self.env_file), credentials)
        self.assertNotEqual(credentials[CA], query_credentials(self.env_file)["QUERY_GRPC_CA"])
        self.assertEqual(broker_ca_file(self.env_file).read_text(), credentials[CA])
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(broker_ca_file(self.env_file).stat().st_mode & 0o777, 0o600)

    def test_mismatched_server_key_renews_the_certificate_and_ca_file(self):
        credentials = broker_credentials(self.env_file, renew=True)
        self.target.write_text(
            json.dumps({CA: credentials[CA], CERT: credentials[CERT], KEY: credentials[CERT]})
        )
        with self.assertRaisesRegex(RuntimeError, "run pnpm dev:up"):
            broker_credentials(self.env_file)
        self.assertEqual(broker_ca_file(self.env_file).read_text(), credentials[CA])
        replaced = broker_credentials(self.env_file, renew=True)
        self.assertNotEqual(replaced["BROKER_TLS_REVISION"], credentials["BROKER_TLS_REVISION"])
        self.assertEqual(broker_ca_file(self.env_file).read_text(), replaced[CA])

    def test_external_valid_sidecars_are_reused_without_writes(self):
        credentials = broker_credentials(self.env_file, renew=True)
        external = self.checkout / "external.env"
        bundle = external.with_name("external.env.broker-tls.json")
        ca_file = broker_ca_file(external)
        bundle.write_bytes(self.target.read_bytes())
        ca_file.write_text(credentials[CA])
        bundle.chmod(0o600)
        ca_file.chmod(0o600)

        self.assertEqual(broker_credentials(external), credentials)
        ca_file.unlink()
        with self.assertRaisesRegex(RuntimeError, "run pnpm dev:up"):
            broker_credentials(external)
        with self.assertRaisesRegex(ValueError, r"checkout's \.local directory"):
            broker_credentials(external, renew=True)
        self.assertFalse(ca_file.exists())

    def test_symlink_ca_file_is_rejected_before_issuance(self):
        external = self.checkout / "outside.pem"
        external.write_text("existing CA file")
        broker_ca_file(self.env_file).symlink_to(external)
        with self.assertRaisesRegex(ValueError, "private regular file"):
            broker_credentials(self.env_file, renew=True)
        self.assertFalse(self.target.exists())
        self.assertEqual(external.read_text(), "existing CA file")

    def test_host_and_compose_urls_identify_broker_and_quote_password(self):
        values = configure(self.env_file, disposable=True)
        password = "a:b@c/x?"
        values["MENU_BROKER_PASSWORD"] = password
        compose = compose_environment(values, ("menu",))
        host = host_environment(values, self.env_file)
        for source, hostname, ca in (
            (compose, "rabbitmq", "/run/secrets/BROKER_TLS_CA"),
            (host, "127.0.0.1", str(broker_ca_file(self.env_file))),
        ):
            url = urlsplit(source["MENU_BROKER_URL"])
            self.assertEqual((url.scheme, url.hostname, url.path), ("amqps", hostname, "/reference"))
            self.assertEqual(unquote(url.password), password)
            self.assertEqual(parse_qs(url.query), {"cacertfile": [ca]})
        self.assertEqual(host["BROKER_TLS_CA_FILE"], str(broker_ca_file(self.env_file)))

    def test_read_only_calls_check_current_validity_without_renewing(self):
        with self.assertRaisesRegex(RuntimeError, "run pnpm dev:up"):
            broker_credentials(self.env_file)
        self.assertFalse(self.target.exists())
        credentials = broker_credentials(self.env_file, renew=True)
        with patch("broker_tls.check_lifetime") as check_lifetime:
            self.assertEqual(broker_credentials(self.env_file), credentials)
            check_lifetime.assert_not_called()

    def test_compose_control_actions_skip_broker_and_query_certificate_loading(self):
        configure(self.env_file)
        self.target.write_text("invalid broker credentials")
        query = self.env_file.with_name("dev.env.query-tls.json")
        query.write_text("invalid query credentials")
        with (
            patch("dev.broker_credentials") as broker_tls,
            patch("dev.compose_credentials") as query_tls,
            patch("dev.subprocess.run") as run,
        ):
            for action in ("logs", "stop", "down"):
                with self.subTest(action=action):
                    compose(self.env_file, action)
                    self.assertEqual(run.call_args.args[0][-1], action)
                    self.assertEqual(run.call_args.kwargs["env"]["BROKER_TLS_REVISION"], "")
                    self.assertEqual(run.call_args.kwargs["env"]["QUERY_GRPC_CERT_REVISION"], "")
        broker_tls.assert_not_called()
        query_tls.assert_not_called()
        self.assertEqual(self.target.read_text(), "invalid broker credentials")
        self.assertEqual(query.read_text(), "invalid query credentials")
        self.assertFalse(broker_ca_file(self.env_file).exists())
