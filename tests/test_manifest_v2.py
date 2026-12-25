"""Compact unit tests for manifest-v2 CLI contract (no live SprutHub)."""

import argparse
import asyncio
import io
import json
import sys
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import cli


class TestExitCodeAndOutputContract(unittest.TestCase):
    def test_json_and_text_flags_before_and_after_subcommand(self) -> None:
        parser = cli.build_parser()
        a1 = parser.parse_args(["--json", "rooms"])
        a2 = parser.parse_args(["rooms", "--json"])
        a3 = parser.parse_args(["room", "create", "Hall", "--json"])
        a4 = parser.parse_args(["--text", "summary"])
        self.assertTrue(a1.json)
        self.assertFalse(hasattr(a1, "text"))
        self.assertTrue(a2.json)
        self.assertFalse(hasattr(a2, "text"))
        self.assertTrue(a3.json)
        self.assertFalse(hasattr(a3, "text"))
        self.assertTrue(a4.text)
        self.assertFalse(hasattr(a4, "json"))

    def test_auto_json_when_not_tty(self) -> None:
        ns = argparse.Namespace(json=False, text=False)
        with patch.object(sys.stdout, "isatty", return_value=False):
            self.assertTrue(cli._resolve_json_mode(ns))
        with patch.object(sys.stdout, "isatty", return_value=True):
            self.assertFalse(cli._resolve_json_mode(ns))

    def test_classify_error_read_vs_mutating(self) -> None:
        self.assertEqual(cli.classify_error(TimeoutError(), mutates=False)[1], 9)
        self.assertEqual(cli.classify_error(TimeoutError(), mutates=True)[1], 14)
        self.assertEqual(cli.classify_error(OSError("reset"), mutates=False)[1], 10)
        self.assertEqual(cli.classify_error(OSError("reset"), mutates=True)[1], 14)
        self.assertEqual(cli.classify_error(RuntimeError("SprutHub connection lost: eof"), mutates=True)[1], 14)
        self.assertEqual(cli.classify_error(RuntimeError("SprutHub RPC Error: invalid password"), mutates=False)[1], 4)
        self.assertEqual(cli.classify_error(RuntimeError("SprutHub RPC Error: boom"), mutates=False)[1], 11)
        self.assertEqual(cli.classify_error(json.JSONDecodeError("x", "y", 0), mutates=False)[1], 13)
        self.assertEqual(cli.classify_error(KeyboardInterrupt(), mutates=False)[1], 130)


class TestFieldsAndSchema(unittest.TestCase):
    def test_parse_fields_rejects_forbidden_and_empty(self) -> None:
        for bad in ("", "   ", "__proto__", "hub.constructor", "a..b"):
            with self.assertRaises(cli.CliError) as ctx:
                cli._parse_fields(bad)
            self.assertEqual(ctx.exception.exit_code, 2)

    def test_project_value_parent_winner_and_missing(self) -> None:
        data = {"hub": {"name": "Home", "serial": "S1"}, "extra": 1}
        projected = cli._project_value(data, ["hub", "hub.name", "missing.field"])
        self.assertEqual(projected, {"hub": {"name": "Home", "serial": "S1"}})

        items = [{"id": 1, "name": "A", "skip": True}, {"id": 2, "name": "B"}]
        self.assertEqual(
            cli._project_value(items, ["id", "name"]),
            [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}],
        )

    def test_build_schema_contains_expected_metadata(self) -> None:
        schema = cli.build_schema(cli.build_parser())
        self.assertEqual(schema["name"], "spruttool")
        g_flags = {f for opt in schema["global_options"] for f in opt["flags"]}
        self.assertTrue({"--json", "--text", "--fields"}.issubset(g_flags))
        by_name = {c["name"]: c for c in schema["commands"]}
        self.assertIn("doctor", by_name["diag"]["aliases"])
        self.assertEqual(by_name["summary"]["projection_fields"], cli.PROJECTION_FIELDS["summary"])
        self.assertTrue(by_name["switch"]["mutates"])
        self.assertTrue(by_name["schema"]["local"])
        self.assertFalse(by_name["rooms"]["mutates"])


class TestDiagAndSkill(unittest.TestCase):
    def _mock_client(self, hub=None, exts=None, accs=None, logs=None) -> MagicMock:
        c = MagicMock()
        c.get_hub_info = AsyncMock(return_value=hub if hub is not None else {"name": "H", "online": True})
        c.list_extensions = AsyncMock(side_effect=exts) if isinstance(exts, Exception) else AsyncMock(return_value=exts if exts is not None else [])
        c.list_accessories = AsyncMock(side_effect=accs) if isinstance(accs, Exception) else AsyncMock(return_value=accs if accs is not None else [])
        c.get_logs = AsyncMock(side_effect=logs) if isinstance(logs, Exception) else AsyncMock(return_value=logs if logs is not None else [])
        c.close = AsyncMock()
        return c

    def test_diag_ok_quiet_empty_stdout(self) -> None:
        client = self._mock_client(accs=[{"id": 1, "name": "Lamp", "online": True}])
        args = argparse.Namespace(json=True, text=False, fields=None, quiet=True, log_count=50, log_window_minutes=60)
        with patch.object(cli, "get_client", return_value=client), patch("builtins.print") as mock_print:
            asyncio.run(cli.cmd_diag(args))
            mock_print.assert_not_called()

    def test_diag_grouping_truncation_and_honest_null(self) -> None:
        now_ms = int(time.time() * 1000)
        accs = [{"id": i, "name": f"D{i}", "online": False} for i in range(1, 8)]
        logs = [
            {"level": "ERROR", "time": now_ms - 10_000, "path": "zigbee", "message": "fresh"},
            {"level": "ERROR", "time": now_ms - 10 * 3600 * 1000, "path": "zigbee", "message": "stale"},
        ]
        client = self._mock_client(exts=RuntimeError("boom"), accs=accs, logs=logs)
        args = argparse.Namespace(json=True, text=False, fields=None, quiet=False, log_count=50, log_window_minutes=60)
        with patch.object(cli, "get_client", return_value=client), patch("builtins.print") as mock_print:
            with self.assertRaises(SystemExit) as ctx:
                asyncio.run(cli.cmd_diag(args))
            self.assertEqual(ctx.exception.code, 12)
            payload = json.loads(mock_print.call_args[0][0])
            self.assertEqual(payload["status"], "crit")
            self.assertIsNone(payload["counts"]["extensions_degraded"])
            self.assertEqual(payload["counts"]["recent_errors"], 1)
            acc_issue = next(i for i in payload["issues"] if i["code"] == "ACCESSORY_OFFLINE")
            self.assertEqual(len(acc_issue["targets"]), 5)
            self.assertEqual(acc_issue["targets_truncated"], 2)

    def test_skill_show_reads_disk_file(self) -> None:
        version, content = cli._load_skill_markdown()
        self.assertTrue(content.startswith("---\nname: spruttool\n"))
        self.assertIn(version, content)

    def test_main_argparse_error_emits_json_stderr(self) -> None:
        stderr = io.StringIO()
        with (
            patch.object(sys, "argv", ["spruttool", "--json", "unknown-cmd"]),
            patch.object(sys, "stderr", stderr),
        ):
            with self.assertRaises(SystemExit) as ctx:
                cli.main()
        self.assertEqual(ctx.exception.code, 2)
        payload = json.loads(stderr.getvalue())
        self.assertEqual(payload["error"]["code"], "validation_error")
        self.assertEqual(payload["error"]["exit_code"], 2)

    def test_main_nested_subcommand_error_emits_json_stderr(self) -> None:
        stderr = io.StringIO()
        with (
            patch.object(sys, "argv", ["spruttool", "room", "create"]),
            patch.object(sys.stdout, "isatty", return_value=False),
            patch.object(sys, "stderr", stderr),
        ):
            with self.assertRaises(SystemExit) as ctx:
                cli.main()
        self.assertEqual(ctx.exception.code, 2)
        payload = json.loads(stderr.getvalue())
        self.assertEqual(payload["error"]["code"], "validation_error")

    def test_main_schema_and_text_fields_conflict(self) -> None:
        stdout = io.StringIO()
        with patch.object(sys, "argv", ["spruttool", "schema", "--json"]), patch.object(sys, "stdout", stdout):
            cli.main()
        self.assertEqual(json.loads(stdout.getvalue())["name"], "spruttool")

        stderr = io.StringIO()
        with (
            patch.object(sys, "argv", ["spruttool", "--text", "--fields", "id", "rooms"]),
            patch.object(sys, "stderr", stderr),
        ):
            with self.assertRaises(SystemExit) as ctx:
                cli.main()
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--fields cannot be combined with --text", stderr.getvalue())

    def test_install_missing_params_raises_validation_error(self) -> None:
        for fn, args in (
            (cli.cmd_install, argparse.Namespace(host=None, token=None, mcp=False)),
            (cli.cmd_install_mcp, argparse.Namespace(host=None, token=None, client="all")),
        ):
            with (
                patch.object(cli, "load_config", return_value={}),
                patch.object(sys.stdin, "isatty", return_value=False),
            ):
                with self.assertRaises(cli.CliError) as ctx:
                    asyncio.run(fn(args))
                self.assertEqual(ctx.exception.exit_code, 2)
                self.assertEqual(ctx.exception.code, "validation_error")


if __name__ == "__main__":
    unittest.main()
