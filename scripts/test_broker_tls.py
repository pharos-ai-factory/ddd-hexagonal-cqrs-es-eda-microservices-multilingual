"""Verify independent broker credentials and URL trust configuration."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, unquote, urlsplit

from broker_tls import CA, CERT, KEY, broker_ca_file, broker_credentials
from dev import configure, test_environment as host_environment
from query_tls import provision as query_credentials
from secret_files import compose_environment


class BrokerTLSTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.env_file = Path(temporary.name) / ".local" / "dev.env"
        self.target = self.env_file.with_name(self.env_file.name + ".broker-tls.json")

    def test_private_broker_credentials_are_reused_and_separate_from_query_credentials(self):
        credentials = broker_credentials(self.env_file)
        self.assertEqual(broker_credentials(self.env_file), credentials)
        self.assertNotEqual(credentials[CA], query_credentials(self.env_file)["QUERY_GRPC_CA"])
        self.assertEqual(broker_ca_file(self.env_file).read_text(), credentials[CA])
        self.assertEqual(self.target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(broker_ca_file(self.env_file).stat().st_mode & 0o777, 0o600)

    def test_mismatched_server_key_renews_the_certificate_and_ca_file(self):
        credentials = broker_credentials(self.env_file)
        self.target.write_text(
            json.dumps({CA: credentials[CA], CERT: credentials[CERT], KEY: credentials[CERT]})
        )
        replaced = broker_credentials(self.env_file)
        self.assertNotEqual(replaced["BROKER_TLS_REVISION"], credentials["BROKER_TLS_REVISION"])
        self.assertEqual(broker_ca_file(self.env_file).read_text(), replaced[CA])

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
        self.assertEqual(host["NODE_EXTRA_CA_CERTS"], host["BROKER_TLS_CA_FILE"])
