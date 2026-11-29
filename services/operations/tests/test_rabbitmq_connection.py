"""AMQPS always verifies the broker and rejects URI TLS overrides."""

import ssl

import pytest

from operations.adaptors.messaging.rabbitmq_connection import broker_parameters


def test_amqps_verifies_certificate_and_hostname_with_system_roots() -> None:
    options = broker_parameters("amqps://rabbitmq/reference").ssl_options
    assert options is not None
    assert options.context.verify_mode == ssl.CERT_REQUIRED
    assert options.context.check_hostname
    assert options.server_hostname == "rabbitmq"


@pytest.mark.parametrize(
    "url",
    [
        "amqps://rabbitmq/reference?ssl_options=None",
        "amqp://rabbitmq/reference?cacertfile=ca.pem",
        "amqps://rabbitmq/reference?cacertfile=ca.pem&cacertfile=other.pem",
        "amqps://rabbitmq/reference?cacertfile=",
    ],
)
def test_broker_rejects_ambiguous_tls_configuration(url: str) -> None:
    with pytest.raises(ValueError, match="Broker"):
        broker_parameters(url)
