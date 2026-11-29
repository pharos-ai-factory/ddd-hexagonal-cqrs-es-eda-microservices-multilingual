"""Issue private, per-project workload credentials for development Compose."""

from hashlib import sha256
import json
from pathlib import Path
import ssl
import stat
import subprocess
from tempfile import TemporaryDirectory

from secret_files import atomic_private_write

RENEWAL_WINDOW_SECONDS = 7 * 24 * 60 * 60
WORKLOADS = (
    ("API", "cafe-api", "client"),
    ("STOREFRONT", "storefront", "server"),
    ("OPERATIONS", "operations", "server"),
    ("ENGAGEMENT", "engagement", "server"),
)
CREDENTIALS = {"QUERY_GRPC_CA"} | {
    f"{workload}_QUERY_GRPC_{part}" for workload, _, _ in WORKLOADS for part in ("CERT", "KEY")
}


def openssl(*arguments, **kwargs):
    return subprocess.run(["openssl", *arguments], check=True, capture_output=True, **kwargs)


def issue_ca(directory, name):
    ca_key, ca_cert = directory / "ca.key", directory / "ca.pem"
    openssl(
        "req",
        "-new",
        "-x509",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-nodes",
        "-subj",
        f"/CN={name}",
        "-days",
        "90",
        "-keyout",
        ca_key,
        "-out",
        ca_cert,
        "-addext",
        "basicConstraints=critical,CA:TRUE,pathlen:0",
        "-addext",
        "keyUsage=critical,keyCertSign",
        "-addext",
        "subjectKeyIdentifier=hash",
    )
    return ca_key, ca_cert


def issue_leaf(directory, ca_key, ca_cert, name, role, identities):
    key, cert, request, extensions = (
        directory / f"{name}.{suffix}" for suffix in ("key", "pem", "csr", "ext")
    )
    openssl(
        "req",
        "-new",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-nodes",
        "-subj",
        f"/CN={name}",
        "-keyout",
        key,
        "-out",
        request,
    )
    extensions.write_text(
        f"subjectAltName={identities}\nextendedKeyUsage={role}Auth\n"
        "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
        "authorityKeyIdentifier=keyid,issuer\nsubjectKeyIdentifier=hash\n"
    )
    openssl(
        "x509",
        "-req",
        "-in",
        request,
        "-CA",
        ca_cert,
        "-CAkey",
        ca_key,
        "-CAcreateserial",
        "-days",
        "90",
        "-extfile",
        extensions,
        "-out",
        cert,
    )
    return cert.read_text(), key.read_text()


def issue(directory):
    ca_key, ca_cert = issue_ca(directory, "Café Development Queries")
    values = {"QUERY_GRPC_CA": ca_cert.read_text()}
    for workload, name, role in WORKLOADS:
        prefix = f"{workload}_QUERY_GRPC"
        values[prefix + "_CERT"], values[prefix + "_KEY"] = issue_leaf(
            directory, ca_key, ca_cert, name, role, f"DNS:{name}"
        )
    return values


def reusable_credentials(target):
    """Check the entire credential set before making it available to Compose."""
    try:
        values = json.loads(target.read_text())
    except (json.JSONDecodeError, UnicodeError):
        return None
    if (
        not isinstance(values, dict)
        or values.keys() != CREDENTIALS
        or not all(isinstance(value, str) and value.isascii() and value.strip() for value in values.values())
    ):
        return None

    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        ca, certificate, key = (directory / filename for filename in ("ca.pem", "leaf.pem", "leaf.key"))
        ca.write_text(values["QUERY_GRPC_CA"])
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        try:
            check_lifetime(ca)
            for workload, name, role in WORKLOADS:
                certificate.write_text(values[f"{workload}_QUERY_GRPC_CERT"])
                key.write_text(values[f"{workload}_QUERY_GRPC_KEY"])
                details = check_lifetime(certificate, "-text")
                if not has_dns_identity(details, name):
                    return None
                openssl("verify", "-trusted", ca, "-purpose", f"ssl{role}", certificate)
                context.load_cert_chain(certificate, key, password="")
        except (subprocess.CalledProcessError, ssl.SSLError):
            return None
    return values


def check_lifetime(certificate, *options):
    return openssl(
        "x509", "-noout", "-checkend", str(RENEWAL_WINDOW_SECONDS), "-in", certificate, *options, text=True
    ).stdout


def has_dns_identity(details, name):
    # OpenSSL and LibreSSL both render the SAN extension in the certificate text.
    lines = [line.strip() for line in details.splitlines()]
    return any(
        label.startswith("X509v3 Subject Alternative Name:") and f"DNS:{name}" in identities.split(", ")
        for label, identities in zip(lines, lines[1:])
    )


def provision(env_file):
    target = env_file.with_name(env_file.name + ".query-tls.json")
    try:
        if target.exists() or target.is_symlink():
            info = target.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise ValueError("Query credentials require a private regular file")
            values = reusable_credentials(target)
            if values is not None:
                return values
        with TemporaryDirectory() as directory:
            values = issue(Path(directory))
    except (OSError, subprocess.CalledProcessError):
        raise RuntimeError("Could not read or issue development query credentials with OpenSSL") from None
    atomic_private_write(target, json.dumps(values))
    return values


def compose_credentials(env_file):
    values = provision(env_file)
    values["QUERY_GRPC_CERT_REVISION"] = sha256(values["QUERY_GRPC_CA"].encode()).hexdigest()
    return values
