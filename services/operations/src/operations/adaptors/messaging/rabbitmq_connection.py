"""Configure bounded RabbitMQ connections for publishers and consumers."""

import ssl
from urllib.parse import parse_qs, urlencode, urlsplit

import pika
from pika.adapters.blocking_connection import BlockingConnection


def broker_connection(url: str) -> BlockingConnection:
    address = urlsplit(url)
    query = parse_qs(address.query, keep_blank_values=True)
    ca_files = query.pop("cacertfile", [])
    parameters = pika.URLParameters(address._replace(query=urlencode(query, doseq=True)).geturl())
    if ca_files:
        if address.scheme != "amqps" or len(ca_files) != 1 or not ca_files[0]:
            raise ValueError("Broker CA requires an AMQPS URL and exactly one certificate file")
        context = ssl.create_default_context(cafile=ca_files[0])
        parameters.ssl_options = pika.SSLOptions(context, parameters.host)
    parameters.heartbeat = 30
    parameters.blocked_connection_timeout = 5
    parameters.socket_timeout = 5
    return pika.BlockingConnection(parameters)
