"""Issue private, per-project workload credentials for development Compose."""

from hashlib import sha256
import json
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory

from secret_files import atomic_private_write


def openssl(*arguments, **kwargs):
    return subprocess.run(["openssl", *arguments], check=True, capture_output=True, **kwargs)


def issue(directory):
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
        "/CN=Café Development Queries",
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
    )
    values = {"QUERY_GRPC_CA": ca_cert.read_text()}
    for name, usage in (
        ("cafe-api", "clientAuth"),
        ("storefront", "serverAuth"),
        ("operations", "serverAuth"),
        ("engagement", "serverAuth"),
    ):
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
            f"subjectAltName=DNS:{name}\nextendedKeyUsage={usage}\n"
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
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
        prefix = ("API" if name == "cafe-api" else name.upper()) + "_QUERY_GRPC"
        values[prefix + "_CERT"], values[prefix + "_KEY"] = cert.read_text(), key.read_text()
    return values


def provision(env_file):
    target = env_file.with_name(env_file.name + ".query-tls.json")
    if target.exists() or target.is_symlink():
        info = target.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise ValueError("Query credentials require a private regular file")
        values = json.loads(target.read_text())
        try:
            openssl("x509", "-noout", "-checkend", "604800", input=values["QUERY_GRPC_CA"].encode())
        except subprocess.CalledProcessError:
            pass
        else:
            return values
    try:
        with TemporaryDirectory() as directory:
            values = issue(Path(directory))
    except (OSError, subprocess.CalledProcessError):
        raise RuntimeError("Could not issue development query credentials with OpenSSL") from None
    atomic_private_write(target, json.dumps(values))
    return values


def compose_credentials(env_file):
    values = provision(env_file)
    values["QUERY_GRPC_CERT_REVISION"] = sha256(values["QUERY_GRPC_CA"].encode()).hexdigest()
    return values
