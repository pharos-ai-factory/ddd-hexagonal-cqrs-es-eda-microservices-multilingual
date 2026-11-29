"""Exercise private TLS, typed reads and error statuses on every owner workload."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen

WORKLOADS = {
    "storefront": {"menu": ("Drink", "Edition"), "ordering": ("Order",)},
    "operations": {"preparation": ("Ticket",), "collection": ("Pickup",)},
    "engagement": {"loyalty": ("Account", "Reward"), "communication": ("Notification",)},
}


def probe(drain=False):
    import grpc

    credentials = json.load(sys.stdin)
    ca = credentials["QUERY_GRPC_CA"].encode()
    authenticated = grpc.ssl_channel_credentials(
        ca, credentials["API_QUERY_GRPC_KEY"].encode(), credentials["API_QUERY_GRPC_CERT"].encode()
    )
    no_certificate = grpc.ssl_channel_credentials(ca)
    correlation = (("x-request-id", "ea44f9bc-71bb-4607-8f88-ea90cdf96481"),)
    if drain:
        with grpc.secure_channel("storefront:9090", authenticated) as channel:
            method = channel.unary_unary("/cafe.menu.queries.v1.MenuQueries/ListDrinks")
            method(b"", metadata=correlation, timeout=25)
        return

    missing_id = b"\x0a\x24c1448fee-0916-48ac-984b-f18d8bb606dd"

    def call(channel, method, payload=b"", metadata=correlation):
        return channel.unary_unary(method)(payload, metadata=metadata, timeout=5)

    def rejects(channel, method, code, payload=b"", metadata=correlation):
        try:
            call(channel, method, payload, metadata)
        except grpc.RpcError as error:
            assert error.code() == code, (method, error.code(), error.details())
        else:
            raise AssertionError(f"{method} accepted a rejected call")

    for workload, owners in WORKLOADS.items():
        address = workload + ":9090"
        with grpc.secure_channel(address, authenticated) as channel:
            for owner, resources in owners.items():
                service = f"/cafe.{owner}.queries.v1.{owner.title()}Queries"
                for resource in resources:
                    call(channel, f"{service}/List{resource}s")
                    rejects(channel, f"{service}/Get{resource}", grpc.StatusCode.NOT_FOUND, missing_id)
                    rejects(channel, f"{service}/Get{resource}", grpc.StatusCode.INVALID_ARGUMENT)
                    rejects(
                        channel, f"{service}/List{resource}s", grpc.StatusCode.INVALID_ARGUMENT, b"\x0a\x00"
                    )
                rejects(channel, service + "/Create", grpc.StatusCode.UNIMPLEMENTED)
                rejects(
                    channel, f"{service}/List{resources[0]}s", grpc.StatusCode.INVALID_ARGUMENT, metadata=()
                )
        with grpc.secure_channel(address, no_certificate) as channel:
            rejects(channel, f"{service}/List{resources[0]}s", grpc.StatusCode.UNAVAILABLE)
    print("All 16 owner query RPCs verified over mutual TLS, including missing and invalid reads")


def wait_for(predicate, message):
    deadline = time.monotonic() + 8
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError(message)
        time.sleep(0.05)


def verify_drain(env_file, values, run_probe):
    from dev import compose, wait_ready

    def sql(*args, **kwargs):
        return compose(
            env_file,
            "exec",
            "-T",
            "postgres",
            "psql",
            "-XqAt",
            "-U",
            "postgres",
            "-d",
            "cafe_menu",
            "-v",
            "ON_ERROR_STOP=1",
            *args,
            text=True,
            **kwargs,
        )

    def observed(statement):
        return sql("-c", statement, stdout=subprocess.PIPE, timeout=5).stdout.strip() == "t"

    def http_stopped():
        try:
            with urlopen(f"http://127.0.0.1:{values['STOREFRONT_PORT']}/healthz", timeout=0.25):
                return False
        except OSError:
            return True

    read_fd, write_fd = os.pipe()
    stop = None
    try:
        with os.fdopen(read_fd) as lock_input, os.fdopen(write_fd, "w") as lock_commands:
            with ThreadPoolExecutor(max_workers=3) as tasks:
                held = tasks.submit(sql, stdin=lock_input, stdout=subprocess.DEVNULL, timeout=40)
                try:
                    # EOF closes this PostgreSQL session and releases the test transaction's lock.
                    lock_commands.write("BEGIN; LOCK TABLE cafe.aggregates IN ACCESS EXCLUSIVE MODE;\n")
                    lock_commands.flush()
                    locks = "SELECT EXISTS (SELECT FROM pg_locks WHERE relation = 'cafe.aggregates'::regclass"
                    wait_for(
                        lambda: observed(locks + " AND mode = 'AccessExclusiveLock' AND granted)"),
                        "PostgreSQL did not acquire the fixture lock",
                    )
                    read = tasks.submit(run_probe, "--drain")
                    wait_for(
                        lambda: observed(locks + " AND mode = 'AccessShareLock' AND NOT granted)"),
                        "The private gRPC read did not reach PostgreSQL",
                    )
                    stop = tasks.submit(compose, env_file, "stop", "storefront", timeout=40)
                    wait_for(http_stopped, "Storefront did not start shutting down")
                    # Release the query beyond Compose's default 10-second window but inside the RPC drain.
                    time.sleep(10.25)
                finally:
                    lock_commands.close()
                held.result(timeout=5)
                read.result(timeout=5)
                stop.result(timeout=20)
    finally:
        if stop is not None:
            compose(env_file, "start", "storefront")
            wait_ready(values, ("STOREFRONT",))
    print("An in-flight gRPC read drained after the default Compose shutdown window")


def verify(env_file):
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts))
    from dev import compose, load
    from query_tls import provision

    values = load(env_file)
    if not values["COMPOSE_PROJECT_NAME"].startswith("cafe-reference-test-"):
        raise ValueError("The gRPC probe requires a disposable test project")
    credentials = provision(env_file)
    probe_credentials = {
        name: credentials[name]
        for name in (
            "QUERY_GRPC_CA",
            "API_QUERY_GRPC_CERT",
            "API_QUERY_GRPC_KEY",
        )
    }

    # Run inside the disposable network without publishing owner gRPC ports.
    def run_probe(phase):
        compose(
            env_file,
            "exec",
            "-T",
            "operations",
            "/app/.venv/bin/python",
            "-c",
            Path(__file__).read_text(),
            phase,
            input=json.dumps(probe_credentials),
            text=True,
            timeout=30,
        )

    run_probe("--probe")
    verify_drain(env_file, values, run_probe)


if __name__ == "__main__":
    if sys.argv[1:] in (["--probe"], ["--drain"]):
        probe(drain=sys.argv[1:] == ["--drain"])
    else:
        verify(Path(os.environ["CAFE_ENV_FILE"]))
