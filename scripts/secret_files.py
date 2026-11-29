"""Protected development configuration and per-developer secret-file references."""

import os
from pathlib import Path
import secrets
import stat
from urllib.parse import quote

DEVELOPMENT_CONFIG_DIR = Path(__file__).resolve().parents[1] / ".local"


def configuration_write_path(path):
    """Keep generated development configuration in real checkout-local directories."""
    path = Path(path)
    target = Path(os.path.abspath(path))
    if target == DEVELOPMENT_CONFIG_DIR or not target.is_relative_to(DEVELOPMENT_CONFIG_DIR):
        raise ValueError("Write development configuration beneath this checkout's .local directory")
    if path.parent.resolve() != target.parent:
        raise ValueError("Development configuration directories must be real directories")
    return target


def atomic_private_write(path, text):
    """Atomically replace a private regular file beneath the checkout's .local directory."""
    target = configuration_write_path(path)
    checkout = DEVELOPMENT_CONFIG_DIR.parent
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(checkout, flags)
    try:
        for part in target.parent.relative_to(checkout).parts:
            try:
                os.mkdir(part, mode=0o700, dir_fd=directory)
            except FileExistsError:
                pass
            # Open each child relative to its parent so path validation cannot
            # be undone by replacing a directory with a symlink during the write.
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child

        try:
            existing = os.stat(target.name, dir_fd=directory, follow_symlinks=False)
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
            os.replace(temporary, target.name, src_dir_fd=directory, dst_dir_fd=directory)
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


def compose_environment(values, owners):
    result = dict(os.environ, **values)
    for owner in owners:
        prefix = owner.upper()
        password = quote(values[prefix + "_DB_PASSWORD"], safe="")
        result[prefix + "_DATABASE_URL"] = (
            f"postgres://cafe_{owner}:{password}@postgres:5432/cafe_{owner}?sslmode=disable"
        )
        password = quote(values[prefix + "_BROKER_PASSWORD"], safe="")
        result[prefix + "_BROKER_URL"] = f"amqp://cafe_{owner}:{password}@rabbitmq:5672/reference"
    password = quote(values["API_BROKER_PASSWORD"], safe="")
    result["API_BROKER_URL"] = f"amqp://cafe_api:{password}@rabbitmq:5672/reference"
    password = quote(values["TOPOLOGY_BROKER_PASSWORD"], safe="")
    result["TOPOLOGY_BROKER_URL"] = f"amqp://cafe_topology:{password}@rabbitmq:5672/reference"
    return result
