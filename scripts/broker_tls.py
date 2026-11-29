"""Issue and validate the development RabbitMQ server certificate."""

from hashlib import sha256
import json
from pathlib import Path
import ssl
import stat
import subprocess
from tempfile import TemporaryDirectory

from query_tls import check_lifetime, issue_ca, issue_leaf, openssl
from secret_files import atomic_private_write

CA = "BROKER_TLS_CA"
CERT = "BROKER_TLS_CERT"
KEY = "BROKER_TLS_KEY"


def broker_ca_file(env_file):
    return env_file.absolute().with_name(env_file.name + ".broker-ca.pem")


def write_host_ca(path, certificate):
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Broker CA requires a regular file")
        if not info.st_mode & 0o077 and path.read_text() == certificate:
            return
    except (FileNotFoundError, UnicodeError):
        pass
    atomic_private_write(path, certificate)


def reusable_credentials(target):
    try:
        values = json.loads(target.read_text())
    except (json.JSONDecodeError, UnicodeError):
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


def broker_credentials(env_file):
    target = env_file.with_name(env_file.name + ".broker-tls.json")
    ca_file = broker_ca_file(env_file)
    try:
        values = None
        if target.exists() or target.is_symlink():
            info = target.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise ValueError("Broker credentials require a private regular file")
            values = reusable_credentials(target)
        if values is None:
            with TemporaryDirectory() as temporary:
                directory = Path(temporary)
                ca_key, ca = issue_ca(directory, "Café Development RabbitMQ")
                cert, key = issue_leaf(
                    directory, ca_key, ca, "rabbitmq", "server", "DNS:rabbitmq,IP:127.0.0.1"
                )
                values = {CA: ca.read_text(), CERT: cert, KEY: key}
            atomic_private_write(target, json.dumps(values))
        write_host_ca(ca_file, values[CA])
    except (OSError, subprocess.CalledProcessError):
        raise RuntimeError("Could not read or issue development RabbitMQ credentials with OpenSSL") from None
    return values | {"BROKER_TLS_REVISION": sha256(values[CA].encode()).hexdigest()}
