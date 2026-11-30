"""Protected development configuration and per-developer secret-file references."""

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import secrets
import stat
from urllib.parse import quote, urlencode

DEVELOPMENT_CONFIG_DIR = Path(__file__).resolve().parents[1] / ".local"


def _local_configuration_path(path):
    path = Path(path)
    absolute = Path(os.path.abspath(path))
    checkout = DEVELOPMENT_CONFIG_DIR.parent
    # Resolve aliases before the checkout boundary. The remaining components
    # must identify real directories beneath the canonical .local directory.
    for folder in reversed((absolute, *absolute.parents)):
        if folder.name == DEVELOPMENT_CONFIG_DIR.name and folder.parent.resolve() == checkout:
            target = DEVELOPMENT_CONFIG_DIR / absolute.relative_to(folder)
            if target == DEVELOPMENT_CONFIG_DIR:
                raise ValueError("Select a file beneath this checkout's .local directory")
            if path.parent.resolve() != target.parent:
                raise ValueError("Development configuration directories must be real directories")
            return target
    return None


def configuration_path(path):
    """Keep development configuration in real directories beneath the checkout's .local."""
    target = _local_configuration_path(path)
    if target is None:
        raise ValueError("Select a configuration file beneath this checkout's .local directory")
    return target


@contextmanager
def _configuration_parent(target, *, create=False):
    checkout = DEVELOPMENT_CONFIG_DIR.parent
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(checkout, flags)
    try:
        for part in target.parent.relative_to(checkout).parts:
            if create:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=directory)
                except FileExistsError:
                    pass
            # Keep each operation within the previously opened directory.
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        yield directory
    finally:
        os.close(directory)


def atomic_private_write(path, text):
    """Atomically replace a private regular file beneath the checkout's .local directory."""
    target = configuration_path(path)
    with _configuration_parent(target, create=True) as directory:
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


def _read_regular_file(filename, *, private=False, directory=None):
    kind = "a private regular file owned by the current user" if private else "a regular file"
    try:
        descriptor = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    except OSError as error:
        if error.errno == errno.ELOOP:
            raise ValueError(f"Configuration target must be {kind}") from None
        raise
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or (
            private and (info.st_uid != os.geteuid() or info.st_mode & 0o077)
        ):
            raise ValueError(f"Configuration target must be {kind}")
        with open(descriptor, encoding="utf-8", closefd=False) as stream:
            return stream.read()
    finally:
        os.close(descriptor)


def read_managed_file(path, *, private=False):
    """Open configuration and development TLS files relative to the checkout."""
    target = configuration_path(path)
    with _configuration_parent(target) as directory:
        return _read_regular_file(target.name, private=private, directory=directory)


def read_configuration(path):
    return dict(
        line.split("=", 1)
        for line in read_managed_file(path).splitlines()
        if line and not line.startswith("#")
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
            # Only a credential reference from a loaded configuration may name
            # an external file. Managed references keep the checkout-anchored read.
            target = _local_configuration_path(path)
            value = (
                (
                    read_managed_file(target, private=True)
                    if target is not None
                    else _read_regular_file(path, private=True)
                )
                .removesuffix("\n")
                .removesuffix("\r")
            )
            if not value.strip():
                raise ValueError()
        except (OSError, ValueError):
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
