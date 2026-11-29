"""Verify the listener and live cross-language clients use authenticated TLS."""

import os
from pathlib import Path
import socket
import ssl
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from broker_tls import broker_ca_file  # noqa: E402
from contract_sources import OWNERS  # noqa: E402
from dev import load  # noqa: E402
from readiness import broker  # noqa: E402


def handshake(port, context, hostname):
    with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
        with context.wrap_socket(connection, server_hostname=hostname) as secured:
            return secured.version()


def main():
    env_file = Path(os.environ["CAFE_ENV_FILE"])
    values = load(env_file)
    assert values["COMPOSE_PROJECT_NAME"].startswith("cafe-reference-test-")
    port = int(values["AMQP_PORT"])
    trusted = ssl.create_default_context(cafile=broker_ca_file(env_file))
    assert handshake(port, trusted, "127.0.0.1") in ("TLSv1.2", "TLSv1.3")
    for context, hostname in (
        (trusted, "unexpected.example"),
        (ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), "127.0.0.1"),
    ):
        try:
            handshake(port, context, hostname)
        except ssl.SSLCertVerificationError:
            continue
        raise AssertionError("RabbitMQ TLS accepted the wrong identity or trust root")

    protocols = {listener["protocol"] for listener in broker(values, "overview")["listeners"]}
    assert protocols == {"amqp/ssl", "clustering", "http", "http/prometheus"}
    expected = {f"cafe_{owner}" for owner in (*OWNERS, "api")}
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        active = [
            connection for connection in broker(values, "connections") if connection["user"] in expected
        ]
        if expected <= {connection["user"] for connection in active}:
            assert all(
                connection["ssl"] and connection["ssl_protocol"] in ("tlsv1.2", "tlsv1.3")
                for connection in active
            )
            print("Verified RabbitMQ TLS listener, certificate and all owner/API connections")
            return
        time.sleep(0.25)
    raise AssertionError("RabbitMQ did not report all managed owner/API connections")


if __name__ == "__main__":
    main()
