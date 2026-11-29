"""Exercise private TLS, typed reads and error statuses on every owner workload."""

import json
from pathlib import Path
import sys

WORKLOADS = {
    "storefront": {"menu": ("Drink", "Edition"), "ordering": ("Order",)},
    "operations": {"preparation": ("Ticket",), "collection": ("Pickup",)},
    "engagement": {"loyalty": ("Account", "Reward"), "communication": ("Notification",)},
}


def probe():
    import grpc

    credentials = json.load(sys.stdin)
    ca = credentials["QUERY_GRPC_CA"].encode()
    authenticated = grpc.ssl_channel_credentials(
        ca, credentials["API_QUERY_GRPC_KEY"].encode(), credentials["API_QUERY_GRPC_CERT"].encode()
    )
    no_certificate = grpc.ssl_channel_credentials(ca)
    correlation = (("x-request-id", "ea44f9bc-71bb-4607-8f88-ea90cdf96481"),)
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


def verify(env_file):
    scripts = Path(__file__).resolve().parents[2] / "scripts"
    sys.path.insert(0, str(scripts))
    from dev import compose, load
    from query_tls import provision

    if not load(env_file)["COMPOSE_PROJECT_NAME"].startswith("cafe-reference-test-"):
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
    compose(
        env_file,
        "exec",
        "-T",
        "operations",
        "/app/.venv/bin/python",
        "-c",
        Path(__file__).read_text(),
        "--probe",
        input=json.dumps(probe_credentials),
        text=True,
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        probe()
    else:
        import os

        verify(Path(os.environ["CAFE_ENV_FILE"]))
