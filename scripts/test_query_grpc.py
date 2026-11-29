"""Reject missing, wrongly typed or command-bearing gRPC query services."""

import os
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


class QueryGRPCContractTests(unittest.TestCase):
    def test_private_service_validation(self):
        code = """
from contract_sources import OWNERS, ROOT, sources
from generate_query_grpc import catalogue
from protobuf_selection import compile_sources
from request_payloads import inspect

definitions = sources("requests")
for owner in OWNERS:
    name = owner + "_queries.proto"
    definitions[f"cafe/{owner}/queries/v1/{name}"] = ROOT / f"contracts/{owner}/grpc/v1/{name}"
descriptors = compile_sources(definitions)
queries = [q for q in inspect()["payloads"] if q["role"] == "Query" and q["visibility"] == "PUBLIC"]
methods = next(f.service[0].method for f in descriptors.file if f.package == "cafe.menu.queries.v1")
assert len(catalogue(descriptors, queries)["menu"]) == 4

def refuses(message):
    try:
        catalogue(descriptors, queries)
    except ValueError as error:
        assert message in str(error), str(error)
    else:
        raise AssertionError("invalid query declaration was accepted")

first = methods[0]
original = first.input_type
first.input_type = ".cafe.menu.requests.v1.CreateDrink"
refuses("expected a unary RPC")
first.input_type = original
first.output_type = ".cafe.menu.requests.v1.LoadedDrink"
refuses("expected a unary RPC")
del methods[-1]
first.output_type = ".cafe.menu.requests.v1.Drinks"
refuses("missing query RPCs")
"""
        result = subprocess.run(
            ["uv", "run", "--no-project", "--with", "grpcio-tools==1.84.0", "python", "-c", code],
            cwd=ROOT,
            env=os.environ | {"PYTHONPATH": str(ROOT / "scripts")},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
