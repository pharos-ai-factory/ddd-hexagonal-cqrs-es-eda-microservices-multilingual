"""Reject missing, wrongly typed or command-bearing gRPC query services."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import subprocess
import unittest

from contract_sources import OWNERS, ROOT, sources
from generate_query_grpc import catalogue
from protobuf_selection import compile_sources
from request_payloads import inspect

COMPILER_VERSION = "1.84.0"


class QueryGRPCContractTests(unittest.TestCase):
    def test_private_service_validation(self):
        try:
            compiler_version = version("grpcio-tools")
        except PackageNotFoundError:
            compiler_version = None
        if compiler_version != COMPILER_VERSION:
            result = subprocess.run(
                [
                    "uv",
                    "run",
                    "--no-project",
                    "--with",
                    f"grpcio-tools=={COMPILER_VERSION}",
                    "python",
                    str(Path(__file__).resolve()),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return

        definitions = sources("requests")
        for owner in OWNERS:
            name = owner + "_queries.proto"
            definitions[f"cafe/{owner}/queries/v1/{name}"] = ROOT / f"contracts/{owner}/grpc/v1/{name}"
        descriptors = compile_sources(definitions)
        queries = [q for q in inspect()["payloads"] if q["role"] == "Query" and q["visibility"] == "PUBLIC"]
        menu = next(file for file in descriptors.file if file.package == "cafe.menu.queries.v1")
        service = menu.service[0]
        method = service.method[0]
        bindings = catalogue(descriptors, queries)
        self.assertEqual(len(bindings["menu"]), 4)
        self.assertEqual(
            bindings["menu"][method.name]["path"], f"/{menu.package}.{service.name}/{method.name}"
        )

        for target, field, invalid, message in (
            (menu, "package", "cafe.other.queries.v1", "expected a single owner query service"),
            (service, "name", "OtherQueries", "expected a single owner query service"),
            (method, "name", "CreateDrink", "expected a unary RPC"),
            (method, "input_type", ".cafe.menu.requests.v1.CreateDrink", "expected a unary RPC"),
            (method, "output_type", ".cafe.menu.requests.v1.LoadedDrink", "expected a unary RPC"),
            (method, "client_streaming", True, "expected a unary RPC"),
            (method, "server_streaming", True, "expected a unary RPC"),
        ):
            with self.subTest(field=field):
                original = getattr(target, field)
                try:
                    setattr(target, field, invalid)
                    with self.assertRaisesRegex(ValueError, message):
                        catalogue(descriptors, queries)
                finally:
                    setattr(target, field, original)

        del service.method[-1]
        with self.assertRaisesRegex(ValueError, "missing query RPCs"):
            catalogue(descriptors, queries)


if __name__ == "__main__":
    unittest.main()
