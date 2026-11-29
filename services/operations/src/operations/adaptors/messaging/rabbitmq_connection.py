"""Configure bounded RabbitMQ connections for publishers and consumers."""

import ssl
from urllib.parse import parse_qs, urlencode, urlsplit

import pika
from pika.adapters.blocking_connection import BlockingConnection


def broker_parameters(url: str) -> pika.URLParameters:
    """Resolve the AMQPS CA and require peer and hostname verification."""
    address = urlsplit(url)
    query = parse_qs(address.query, keep_blank_values=True)
    if "ssl_options" in query:
        raise ValueError("Broker SSL options are set by the connection adaptor")
    ca_files = query.pop("cacertfile", [])
    if ca_files and (address.scheme != "amqps" or len(ca_files) != 1 or not ca_files[0]):
        raise ValueError("Broker CA requires an AMQPS URL and exactly one certificate file")
    parameters = pika.URLParameters(address._replace(query=urlencode(query, doseq=True)).geturl())
    if address.scheme == "amqps":
        context = ssl.create_default_context(cafile=ca_files[0] if ca_files else None)
        parameters.ssl_options = pika.SSLOptions(context, parameters.host)
    parameters.heartbeat = 30
    parameters.blocked_connection_timeout = 5
    parameters.socket_timeout = 5
    return parameters


def broker_connection(url: str) -> BlockingConnection:
    return pika.BlockingConnection(broker_parameters(url))
