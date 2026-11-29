"""Protected development configuration and per-developer secret-file references."""

import os
from pathlib import Path
import secrets
import stat
from urllib.parse import quote, urlencode


def atomic_private_write(path, text):
    """Atomically replace a private regular file in the selected directory."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            existing = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(existing.st_mode):
                raise ValueError("Configuration target must be a regular file")

        temporary = ".secret-" + secrets.token_hex(16)
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
        try:
            with os.fdopen(descriptor, "w") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
    finally:
        os.close(directory)


def read_configuration(path):
    if path.is_symlink():
        raise ValueError("Configuration target must be a regular file")
    return dict(
        line.split("=", 1) for line in path.read_text().splitlines() if line and not line.startswith("#")
    )


def resolve_files(values, directory):
    """Keep file references on disk; expand only in the launcher process."""
    result = dict(values)
    for key, filename in values.items():
        if not key.endswith("_FILE"):
            continue
        name = key.removesuffix("_FILE")
        if name in values:
            raise ValueError(f"{name} and {key} are mutually exclusive")
        try:
            path = Path(filename)
            if not path.is_absolute():
                path = directory / path
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
                raise OSError()
            value = path.read_text().removesuffix("\n").removesuffix("\r")
            if not value.strip():
                raise OSError()
        except (OSError, UnicodeError):
            raise ValueError(f"{key} requires a readable, non-empty private regular file") from None
        result.pop(key)
        result[name] = value
    return result


def broker_url(user, password, host, port, ca_file):
    query = urlencode({"cacertfile": str(ca_file)})
    return f"amqps://{user}:{quote(password, safe='')}@{host}:{port}/reference?{query}"


def compose_environment(values, owners):
    owners = tuple(owners)
    result = dict(os.environ, **values)
    for owner in owners:
        prefix = owner.upper()
        password = quote(values[prefix + "_DB_PASSWORD"], safe="")
        result[prefix + "_DATABASE_URL"] = (
            f"postgres://cafe_{owner}:{password}@postgres:5432/cafe_{owner}?sslmode=disable"
        )
    for client in (*owners, "api", "topology"):
        prefix = client.upper()
        result[prefix + "_BROKER_URL"] = broker_url(
            f"cafe_{client}",
            values[prefix + "_BROKER_PASSWORD"],
            "rabbitmq",
            5671,
            "/run/secrets/BROKER_TLS_CA",
        )
    return result
