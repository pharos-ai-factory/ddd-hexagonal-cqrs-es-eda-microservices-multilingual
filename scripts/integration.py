#!/usr/bin/env python3
"""Run real PostgreSQL/RabbitMQ evidence in an isolated disposable project."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
from inspect_workflow import query
from dev import ROOT, configure, compose, test_environment, up, wait_ready
from integration_coverage import coverage_directory, go_profile
from journey import run


def execute(env_file, keep=False):
    coverage = coverage_directory()
    reports = ROOT / ".local/bdd"
    reports.mkdir(parents=True, exist_ok=True)
    values = configure(env_file, disposable=True)
    if not values["COMPOSE_PROJECT_NAME"].startswith("cafe-reference-test-"):
        raise RuntimeError("Integration fixtures require a disposable test project")
    passed = False
    failures = []
    profile_python = [sys.executable, "-m", "coverage", "run", "--branch", "--parallel-mode"]
    go_test = [
        sys.executable,
        "scripts/go.py",
        "test",
        "-race",
        "-tags",
        "integration",
        "-count=1",
        "-timeout=120s",
    ]

    def check(label, arguments, environment):
        # Independent test failures must not hide the other regression lanes.
        if coverage is not None and arguments[0] == sys.executable and arguments[1].endswith(".py"):
            arguments = [*profile_python, "--source=scripts", *arguments[1:]]
        result = subprocess.run(arguments, cwd=ROOT, env=environment, check=False)
        if result.returncode:
            failures.append(label)
            print(f"{label} failed; continuing independent checks", flush=True)

    previous_pause = os.environ.get("PAUSED_CONSUMERS")
    try:
        os.environ["PAUSED_CONSUMERS"] = "loyalty.issue-reward,ordering.record-collection.command"
        up(env_file)
        environment = test_environment(values, env_file)
        check(
            "RabbitMQ TLS listener and clients",
            [sys.executable, "tests/infrastructure/broker_transport.py"],
            dict(os.environ, CAFE_ENV_FILE=str(env_file.resolve())),
        )
        # Foundation fixtures cannot compete with live application relays.
        compose(env_file, "stop", "storefront", "operations", "engagement", "api")
        check(
            "Context migrations",
            [sys.executable, "tests/infrastructure/context_migrations.py"],
            dict(os.environ, CAFE_ENV_FILE=str(env_file.resolve())),
        )
        check(
            "Go PostgreSQL/RabbitMQ",
            [
                *go_test,
                *go_profile(coverage, "storefront"),
                "./adaptors/persistence/postgres",
                "./adaptors/messaging/amqp",
                "./contexts/ordering/application/...",
            ],
            dict(environment, BDD_REPORT_DIR=str(reports), CAFE_GO_PROJECT="services/storefront"),
        )
        python_test = ["uv", "run", "--project", "services/operations", "pytest"]
        python_environment = environment
        if coverage is not None:
            operations = ROOT / "services/operations/src"
            python_test = [*profile_python, "--source=" + str(operations / "operations"), "-m", "pytest"]
            python_environment = dict(
                environment,
                COVERAGE_FILE=str(coverage / "operations-native/.coverage"),
                PYTHONPATH=str(operations),
            )
        check(
            "Python PostgreSQL/RabbitMQ",
            [
                *python_test,
                "-q",
                "services/operations/tests/persistence_integration.py",
                "services/operations/tests/command_transaction_integration.py",
                "services/operations/tests/realtime_bus_integration.py",
                "services/operations/tests/delivery_integration.py",
                "services/operations/tests/identity_integration.py",
                "services/operations/tests/internal_commands_integration.py",
                "services/operations/tests/publication_outbox_integration.py",
            ],
            python_environment,
        )
        engagement_cases = (
            "src/adaptors/persistence/postgres-database.integration.ts",
            "src/adaptors/persistence/command-transaction.integration.ts",
            "src/adaptors/persistence/realtime-bus.integration.ts",
            "src/adaptors/messaging/rabbitmq-consumer.integration.ts",
            "src/adaptors/persistence/corrupt-receipts.integration.ts",
            "src/adaptors/persistence/command-outbox.integration.ts",
            "src/adaptors/persistence/integration-event-outbox.integration.ts",
        )
        engagement_test = ["pnpm", "--filter", "@cafe/engagement", "exec", "tsx", "--test", *engagement_cases]
        if coverage is not None:
            engagement_test = [
                "pnpm",
                "--filter",
                "@cafe/engagement",
                "exec",
                "node",
                "--enable-source-maps",
                "--import",
                "tsx",
                "--test",
                "--experimental-test-coverage",
                "--test-coverage-include=src/**/*.ts",
                "--test-coverage-exclude=**/*.integration.ts",
                "--test-reporter=spec",
                "--test-reporter-destination=stdout",
                "--test-reporter=lcov",
                "--test-reporter-destination=" + str(coverage / "engagement-native.lcov"),
                *engagement_cases,
            ]
        check("TypeScript PostgreSQL/RabbitMQ", engagement_test, environment)
        # Component fixtures deliberately contain partial roots. The journey
        # starts from empty business tables in this disposable project only.
        for owner in ("menu", "ordering", "preparation", "collection", "loyalty", "communication"):
            compose(
                env_file,
                "exec",
                "-T",
                "postgres",
                "psql",
                "-U",
                "postgres",
                "-d",
                "cafe_" + owner,
                "-v",
                "ON_ERROR_STOP=1",
                "-c",
                "TRUNCATE cafe.realtime_publications,cafe.aggregates,cafe.command_receipts,cafe.consumer_receipts,cafe.projections,cafe.command_replies"
                + (
                    ",cafe.internal_commands"
                    if owner in ("menu", "ordering", "preparation", "collection", "loyalty", "communication")
                    else ""
                )
                + " CASCADE",
                stdout=subprocess.DEVNULL,
            )
        compose(env_file, "start", "storefront", "operations", "engagement", "api")
        wait_ready(values)
        check(
            "Private gRPC queries",
            [sys.executable, "tests/infrastructure/query_grpc.py"],
            dict(os.environ, CAFE_ENV_FILE=str(env_file.resolve())),
        )

        def recovery(stage, client, customer, order):
            if stage == "before_place":
                compose(env_file, "stop", "operations")
            elif stage == "after_place":
                current = client.request("STOREFRONT", "/v1/ordering/orders/" + order)
                assert current["state"]["status"] == "placed"
                compose(env_file, "start", "operations")
                wait_ready(values, ("OPERATIONS",))
            elif stage == "after_collection":
                deadline = time.monotonic() + 30
                while True:
                    accepted = query(
                        env_file,
                        "ordering",
                        f"SELECT c.id FROM cafe.internal_commands c JOIN cafe.internal_command_dispatches d ON d.event_id=c.id WHERE c.target='{order}' AND d.completed_at IS NOT NULL",
                    )
                    if accepted:
                        break
                    if time.monotonic() > deadline:
                        raise AssertionError("Go command was not durably accepted and published")
                    time.sleep(0.1)
                current = client.request("STOREFRONT", "/v1/ordering/orders/" + order)
                assert current["version"] == 3 and not current["state"].get("collectionRecorded", False)
                print("Ordering accepted RecordCollection while its private command consumer was paused")
                os.environ["PAUSED_CONSUMERS"] = "loyalty.issue-reward"
                compose(env_file, "up", "-d", "--no-deps", "storefront")
                wait_ready(values, ("STOREFRONT",))
            elif stage == "after_earning":
                rewards = client.request("ENGAGEMENT", "/v1/loyalty/rewards")
                assert not any(item["state"]["customerId"] == customer for item in rewards), (
                    "Reward was issued while its private consumer was paused"
                )
                print("LoyaltyAccount earned its grant while Reward issuance was paused")
                os.environ["PAUSED_CONSUMERS"] = ""
                compose(env_file, "up", "-d", "--no-deps", "engagement")
                wait_ready(values, ("ENGAGEMENT",))

        run(values, recovery=recovery)
        live = dict(os.environ, CAFE_ENV_FILE=str(env_file.resolve()))
        check(
            "Live OpenAPI conformance",
            [sys.executable, "scripts/go.py", "run", "./tests/httpconformance"],
            dict(
                live,
                CAFE_GO_PROJECT="services/api",
                CAFE_DISPOSABLE_PROJECT=values["COMPOSE_PROJECT_NAME"],
                CAFE_HTTP_API_URL="http://127.0.0.1:" + values["API_PORT"],
                CAFE_HTTP_API_KEY=values["API_KEY"],
            ),
        )
        check(
            "Overlapping API instances and reconnects",
            [*go_test, *go_profile(coverage, "api"), "./adaptors/messaging"],
            dict(environment, CAFE_GO_PROJECT="services/api"),
        )
        check("RabbitMQ request recovery", [sys.executable, "tests/infrastructure/request_recovery.py"], live)
        check(
            "Gherkin live workflows",
            [
                "node",
                "--import",
                "tsx",
                "node_modules/@cucumber/cucumber/bin/cucumber.js",
                "--config",
                "tests/acceptance/cucumber.mjs",
            ],
            dict(live, CAFE_TEST_PYTHON=sys.executable, BROKER_TLS_CA_FILE=environment["BROKER_TLS_CA_FILE"]),
        )
        check(
            "Gherkin infrastructure reports",
            ["node", "scripts/check_bdd_reports.mjs", "infrastructure"],
            live,
        )
        check(
            "Realtime publisher permissions",
            [sys.executable, "tests/infrastructure/realtime_permissions.py"],
            live,
        )
        check(
            "Developer readiness and inspection",
            [sys.executable, "tests/infrastructure/developer_tools.py"],
            live,
        )
        check("Workflow diagnostics", [sys.executable, "tests/infrastructure/diagnostics.py"], live)
        if coverage is not None:
            subprocess.run(
                [
                    "docker",
                    "buildx",
                    "build",
                    "--build-arg",
                    "CAFE_WEB_COVERAGE=1",
                    "--target",
                    "browser-coverage-maps",
                    "--output",
                    "type=local,dest=" + str(coverage / "browser-maps"),
                    "-f",
                    "services/web/Dockerfile",
                    ".",
                ],
                cwd=ROOT,
                check=True,
            )
        check("Browser recovery", [sys.executable, "scripts/browser.py"], live)
        check("Valkey permissions", [sys.executable, "tests/infrastructure/valkey_permissions.py"], live)
        check("Session revocation", [sys.executable, "tests/infrastructure/session_revocation.py"], live)
        if failures:
            raise RuntimeError("Integration checks failed: " + ", ".join(failures))
        passed = True
        print("PostgreSQL, RabbitMQ, Gherkin workflows, provider recovery and browser journey passed")
    finally:
        if previous_pause is None:
            os.environ.pop("PAUSED_CONSUMERS", None)
        else:
            os.environ["PAUSED_CONSUMERS"] = previous_pause
        try:
            if not passed:
                compose(env_file, "logs", "--tail", "30", "storefront", "operations", "engagement")
            elif coverage is not None:
                compose(
                    env_file,
                    "stop",
                    "api",
                    "realtime-gateway",
                    "storefront",
                    "operations",
                    "engagement",
                    "topology",
                )
                compose(
                    env_file,
                    "cp",
                    "engagement:/repo/services/engagement/dist/.",
                    str(coverage / "engagement-build"),
                )
                # V8 writes its counters as mode 0600 under the service UID.
                # Copy them as the invoking user before removing the container.
                compose(env_file, "cp", "engagement:/coverage/.", str(coverage / "engagement-data"))
        finally:
            if not keep:
                compose(env_file, "down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env-file",
        type=Path,
        default=ROOT / ".local/integration.env",
        help="write disposable configuration beneath this checkout's .local directory",
    )
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()
    execute(args.env_file, args.keep)
