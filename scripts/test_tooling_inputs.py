"""Check input boundaries for the repository's development helpers."""

from contextlib import chdir, nullcontext, redirect_stderr
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from browser import ROOT, main as run_browser, playwright_arguments
from check import main as check_main
from dev import compose
from developer import watch
from journey import Client


class ToolingInputsTest(unittest.TestCase):
    def test_browser_selects_a_repository_config_and_keeps_test_options(self):
        config = "tests/infrastructure/playwright.config.ts"
        self.assertEqual(
            playwright_arguments(["--config", str(ROOT / config), "--list"]),
            ["--config=" + config, "--list"],
        )
        self.assertEqual(playwright_arguments(["cafe.spec.ts", "--list"]), ["cafe.spec.ts", "--list"])

    def test_browser_rejects_external_config(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
            playwright_arguments(["--config", str(ROOT.parent / "playwright.config.ts")])
        self.assertEqual(error.exception.code, 2)

    def test_browser_checks_managed_configuration_before_starting_docker(self):
        with TemporaryDirectory() as temporary:
            checkout = Path(temporary).resolve()
            local = checkout / ".local"
            local.mkdir()
            directory = local / "directory.env"
            directory.mkdir()
            cases = (
                (checkout / "external.env", ValueError),
                (local / "missing.env", FileNotFoundError),
                (directory, ValueError),
            )
            with (
                patch("browser.ROOT", checkout),
                patch("secret_files.DEVELOPMENT_CONFIG_DIR", local),
                patch("sys.argv", ["browser.py"]),
                patch("browser.subprocess.check_output") as docker,
            ):
                for path, error in cases:
                    with (
                        self.subTest(path=path),
                        patch.dict("os.environ", {"CAFE_ENV_FILE": str(path)}),
                        self.assertRaises(error),
                    ):
                        run_browser()
            docker.assert_not_called()

    def test_development_commands_validate_selection_before_startup(self):
        with patch("dev.load") as load, patch("dev.up") as up:
            with self.assertRaisesRegex(ValueError, "Unknown development Compose action"):
                compose(Path("dev.env"), "pause")
            with self.assertRaisesRegex(ValueError, "Unknown development service"):
                watch(["unknown"], Path("dev.env"))
        load.assert_not_called()
        up.assert_not_called()

    def test_compose_keeps_config_relative_to_the_callers_directory(self):
        selected = ROOT / ".local/tooling-tests/local.env"
        environment = {"COMPOSE_PROJECT_NAME": "local-fixture"}
        with (
            chdir(ROOT / "scripts"),
            patch("dev.compose_env", return_value=environment) as read,
            patch("dev.subprocess.run") as execute,
        ):
            compose(Path("../.local/tooling-tests/local.env"), "config")
        read.assert_called_once_with(selected)
        args, kwargs = execute.call_args
        self.assertIn(f"--env-file={selected}", args[0])
        self.assertEqual(kwargs["cwd"], ROOT)
        self.assertEqual(kwargs["env"], environment)

    def test_compose_control_actions_reject_external_configuration(self):
        with patch("dev.load") as read, patch("dev.subprocess.run") as execute:
            for action in ("down", "stop", "logs"):
                with self.subTest(action=action), self.assertRaisesRegex(ValueError, r"checkout's \.local"):
                    compose(ROOT / "external.env", action)
        read.assert_not_called()
        execute.assert_not_called()

    def test_watch_keeps_config_relative_to_the_callers_directory(self):
        selected = ROOT / ".local/tooling-tests/local.env"
        with (
            chdir(ROOT / "scripts"),
            patch("dev.up") as up,
            patch("dev.compose_env") as read,
            patch("developer.subprocess.Popen"),
            patch("developer.os.killpg"),
            patch("developer.run") as execute,
        ):
            watch(["operations"], Path("../.local/tooling-tests/local.env"))
        up.assert_called_once_with(selected)
        read.assert_called_once_with(selected)
        self.assertIn(f"--env-file={selected}", execute.call_args.args[0])

    def test_check_watch_keeps_services_after_option_separator(self):
        with (
            patch("sys.argv", ["check.py", "--watch", "--", "web", "operations"]),
            patch("check_watch.watch") as check_watch,
        ):
            check_main()
        check_watch.assert_called_once_with(["web", "operations"])

    def test_provider_status_survives_a_non_json_response(self):
        client = Client({"DELIVERY_PORT": "12345", "DELIVERY_KEY": "local-fixture"})
        with patch("journey.http.client.HTTPConnection") as connect:
            for body in (b"", b"temporary failure"):
                with self.subTest(body=body):
                    response = BytesIO(body)
                    response.status = 503
                    connect.return_value.getresponse.return_value = nullcontext(response)
                    with self.assertRaisesRegex(AssertionError, r"/messages: HTTP 503"):
                        client.provider("/messages")

            response = BytesIO(b'[{"message":{}}]')
            response.status = 200
            connect.return_value.getresponse.return_value = nullcontext(response)
            self.assertEqual(client.provider("/messages"), [{"message": {}}])

    def test_journey_routes_requests_only_through_valid_loopback_ports(self):
        headers = {"Authorization": "Bearer local-fixture"}
        with patch("journey.http.client.HTTPConnection") as connect:
            for port in ("outside", "0", "65536"):
                with self.subTest(port=port), self.assertRaisesRegex(ValueError, "valid loopback port"):
                    Client.request_json(port, "/api/healthz", None, headers, 10)
            connect.assert_not_called()

            response = BytesIO(b'{"ready":true}')
            response.status = 200
            connection = connect.return_value
            connection.getresponse.return_value = nullcontext(response)
            self.assertEqual(
                Client.request_json("12345", "/api/healthz", None, headers, 10), (200, {"ready": True})
            )
            connect.assert_called_once_with("127.0.0.1", 12345, timeout=10)
            connection.request.assert_called_once_with("GET", "/api/healthz", body=None, headers=headers)
            connection.close.assert_called_once()
