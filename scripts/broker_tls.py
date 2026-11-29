"""Issue and validate the development RabbitMQ server certificate."""

from hashlib import sha256
import json
from pathlib import Path
import ssl
import subprocess
from tempfile import TemporaryDirectory

from query_tls import check_lifetime, issue_ca, issue_leaf, openssl
from secret_files import atomic_private_write, configuration_write_path, read_regular_file

CA = "BROKER_TLS_CA"
CERT = "BROKER_TLS_CERT"
KEY = "BROKER_TLS_KEY"


def broker_ca_file(env_file):
    return env_file.absolute().with_name(env_file.name + ".broker-ca.pem")


def read_host_ca(path):
    try:
        return read_regular_file(path, private=True)
    except (FileNotFoundError, UnicodeError):
        return None


def reusable_credentials(target, *, renew):
    try:
        values = json.loads(read_regular_file(target, private=True))
    except (FileNotFoundError, json.JSONDecodeError, UnicodeError):
        return None
    if (
        not isinstance(values, dict)
        or values.keys() != {CA, CERT, KEY}
        or not all(isinstance(value, str) and value.isascii() and value.strip() for value in values.values())
    ):
        return None

    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        ca, cert, key = (directory / name for name in ("ca.pem", "server.pem", "server.key"))
        ca.write_text(values[CA])
        cert.write_text(values[CERT])
        key.write_text(values[KEY])
        try:
            if renew:
                check_lifetime(ca)
                check_lifetime(cert)
            for option, identity in (("-verify_hostname", "rabbitmq"), ("-verify_ip", "127.0.0.1")):
                openssl(
                    "verify", "-x509_strict", "-trusted", ca, "-purpose", "sslserver", option, identity, cert
                )
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, key, password="")
        except (subprocess.CalledProcessError, ssl.SSLError):
            return None
    return values


def broker_credentials(env_file, *, renew=False):
    target = env_file.with_name(env_file.name + ".broker-tls.json")
    ca_file = broker_ca_file(env_file)
    try:
        cached_ca = read_host_ca(ca_file)
        values = reusable_credentials(target, renew=renew)
        if not renew and (values is None or cached_ca != values[CA]):
            raise RuntimeError("RabbitMQ credentials are missing or invalid; run pnpm dev:up")
        if values is None:
            target = configuration_write_path(target)
            ca_file = configuration_write_path(ca_file)
            with TemporaryDirectory() as temporary:
                directory = Path(temporary)
                ca_key, ca = issue_ca(directory, "Café Development RabbitMQ")
                cert, key = issue_leaf(
                    directory, ca_key, ca, "rabbitmq", "server", "DNS:rabbitmq,IP:127.0.0.1"
                )
                values = {CA: ca.read_text(), CERT: cert, KEY: key}
            atomic_private_write(target, json.dumps(values))
        if cached_ca != values[CA]:
            atomic_private_write(ca_file, values[CA])
    except (OSError, subprocess.CalledProcessError):
        raise RuntimeError("Could not read or issue development RabbitMQ credentials with OpenSSL") from None
    return values | {"BROKER_TLS_REVISION": sha256(values[CA].encode()).hexdigest()}
