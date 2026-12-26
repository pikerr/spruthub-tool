"""Unit tests for new CLI features: --profile, --dry-run, name resolution, room switch, watch, history export, completion."""

import argparse
import asyncio
import io
import json
import sys
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import cli


def _make_switch_acc(acc_id: int, name: str, room_id: int = 1, s_id: int = 10, c_id: int = 11) -> dict:
    return {
        "id": acc_id,
        "name": name,
        "roomId": room_id,
        "services": [
            {
                "sId": s_id,
                "type": "Lightbulb",
                "characteristics": [
                    {"cId": c_id, "control": {"type": "On", "value": {"boolValue": False}}},
                ],
            }
        ],
    }


class TestProfileOption(unittest.TestCase):
    def test_profile_flag_passed_to_load_config(self) -> None:
        mock_client = MagicMock()
        mock_client.get_hub_info = AsyncMock(return_value={"name": "Dacha", "online": True})
        mock_client.close = AsyncMock()

        def fake_load_config(profile: str | None = None) -> dict:
            return {"ws_url": "ws://10.0.0.2/spruthub", "token": "tok", "profile_seen": profile}

        stdout = io.StringIO()
        with (
            patch.object(sys, "argv", ["spruttool", "--profile", "dacha", "info", "--json"]),
            patch.object(sys, "stdout", stdout),
            patch.object(cli, "load_config", side_effect=fake_load_config) as mock_load,
            patch.object(cli, "SprutHubClient", return_value=mock_client),
        ):
            cli.main()

        mock_load.assert_called_once_with(profile="dacha")
        self.assertIsNone(cli._active_profile)
        self.assertEqual(json.loads(stdout.getvalue())["name"], "Dacha")


class TestDryRun(unittest.TestCase):
    def test_dry_run_switch(self) -> None:
        acc = _make_switch_acc(1155, "Свет кухня", room_id=2)
        client = MagicMock()
        client.get_accessory = AsyncMock(return_value=acc)
        client.update_characteristic = AsyncMock()
        client.close = AsyncMock()

        args = argparse.Namespace(accessory_id="1155", state="on", service=None, json=True, text=False, fields=None, dry_run=True)
        stdout = io.StringIO()
        with patch.object(cli, "get_client", return_value=client), patch.object(sys, "stdout", stdout):
            asyncio.run(cli.cmd_switch(args))

        client.update_characteristic.assert_not_awaited()
        payload = json.loads(stdout.getvalue())
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["action"], "switch")
        self.assertEqual(payload["accessory_id"], 1155)
        self.assertTrue(payload["value"])

    def test_dry_run_set(self) -> None:
        client = MagicMock()
        client.update_characteristic = AsyncMock()
        client.close = AsyncMock()

        args = argparse.Namespace(accessory_id="42", service_id=10, characteristic_id=12, value="75", json=True, text=False, fields=None, dry_run=True)
        stdout = io.StringIO()
        with patch.object(cli, "get_client", return_value=client), patch.object(sys, "stdout", stdout):
            asyncio.run(cli.cmd_set(args))

        client.update_characteristic.assert_not_awaited()
        payload = json.loads(stdout.getvalue())
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["action"], "set")
        self.assertEqual(payload["value"], 75)

    def test_dry_run_restart(self) -> None:
        client = MagicMock()
        client.restart_hub = AsyncMock()
        client.close = AsyncMock()

        args = argparse.Namespace(yes=False, json=True, text=False, fields=None, dry_run=True)
        stdout = io.StringIO()
        with patch.object(cli, "get_client", return_value=client), patch.object(sys, "stdout", stdout):
            asyncio.run(cli.cmd_restart(args))

        client.restart_hub.assert_not_awaited()
        payload = json.loads(stdout.getvalue())
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["action"], "restart")

    def test_dry_run_room_delete(self) -> None:
        client = MagicMock()
        client.list_rooms = AsyncMock(return_value=[{"id": 5, "name": "Кухня"}])
        client.delete_room = AsyncMock()
        client.close = AsyncMock()

        args = argparse.Namespace(room="Кухня", yes=False, json=True, text=False, fields=None, dry_run=True)
        stdout = io.StringIO()
        with patch.object(cli, "get_client", return_value=client), patch.object(sys, "stdout", stdout):
            asyncio.run(cli.cmd_room_delete(args))

        client.delete_room.assert_not_awaited()
        payload = json.loads(stdout.getvalue())
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["action"], "room delete")
        self.assertEqual(payload["room_id"], 5)

    def test_dry_run_room_switch(self) -> None:
        client = MagicMock()
        client.list_rooms = AsyncMock(return_value=[{"id": 2, "name": "Кухня"}])
        client.list_accessories = AsyncMock(return_value=[
            _make_switch_acc(101, "Люстра", room_id=2),
            _make_switch_acc(102, "Подсветка", room_id=2),
        ])
        client.update_characteristic = AsyncMock()
        client.close = AsyncMock()

        args = argparse.Namespace(room="Кухня", state="off", json=True, text=False, fields=None, dry_run=True)
        stdout = io.StringIO()
        with patch.object(cli, "get_client", return_value=client), patch.object(sys, "stdout", stdout):
            asyncio.run(cli.cmd_room_switch(args))

        client.update_characteristic.assert_not_awaited()
        payload = json.loads(stdout.getvalue())
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["action"], "room switch")
        self.assertEqual(payload["count"], 2)
        self.assertFalse(payload["value"])


class TestNameResolutionAndRoomSwitch(unittest.TestCase):
    def test_switch_resolves_device_by_name(self) -> None:
        acc = _make_switch_acc(1155, "Свет кухня", room_id=2, s_id=10, c_id=11)
        client = MagicMock()
        client.list_accessories = AsyncMock(return_value=[acc])
        client.update_characteristic = AsyncMock(return_value={})
        client.close = AsyncMock()

        args = argparse.Namespace(accessory_id="Свет кухня", state="on", service=None, json=True, text=False, fields=None, dry_run=False)
        stdout = io.StringIO()
        with patch.object(cli, "get_client", return_value=client), patch.object(sys, "stdout", stdout):
            asyncio.run(cli.cmd_switch(args))

        client.update_characteristic.assert_awaited_once_with(a_id=1155, s_id=10, c_id=11, value=True)
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["accessory_id"], 1155)

    def test_room_switch_executes_all_targets(self) -> None:
        client = MagicMock()
        client.list_rooms = AsyncMock(return_value=[{"id": 2, "name": "Кухня"}])
        client.list_accessories = AsyncMock(return_value=[
            _make_switch_acc(101, "Люстра", room_id=2, s_id=10, c_id=11),
            _make_switch_acc(102, "Подсветка", room_id=2, s_id=20, c_id=21),
            _make_switch_acc(200, "Спальня свет", room_id=3, s_id=30, c_id=31),
        ])
        client.update_characteristic = AsyncMock(return_value={})
        client.close = AsyncMock()

        args = argparse.Namespace(room="Кухня", state="off", json=True, text=False, fields=None, dry_run=False)
        stdout = io.StringIO()
        with patch.object(cli, "get_client", return_value=client), patch.object(sys, "stdout", stdout):
            asyncio.run(cli.cmd_room_switch(args))

        self.assertEqual(client.update_characteristic.await_count, 2)
        payload = json.loads(stdout.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["count"], 2)


class TestWatchHistoryExportAndCompletion(unittest.TestCase):
    def test_watch_with_count_and_search(self) -> None:
        async def fake_events():
            yield {"event": {"type": "ping"}}
            yield {"event": {"type": "characteristic", "aId": 101}}
            yield {"event": {"type": "characteristic", "aId": 102}}

        client = MagicMock()
        client.watch_events = fake_events
        client.close = AsyncMock()

        args = argparse.Namespace(count=1, search="characteristic", json=True, text=False, fields=None)
        stdout = io.StringIO()
        with patch.object(cli, "get_client", return_value=client), patch.object(sys, "stdout", stdout):
            asyncio.run(cli.cmd_watch(args))

        lines = [line for line in stdout.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["event"]["aId"], 101)

    def test_history_export_csv_and_jsonl(self) -> None:
        acc = {
            "id": 50,
            "name": "Temp Sensor",
            "services": [
                {
                    "sId": 1,
                    "name": "Temperature",
                    "type": "TemperatureSensor",
                    "characteristics": [
                        {"cId": 2, "control": {"name": "CurrentTemperature", "type": "CurrentTemperature", "value": {"doubleValue": 22.5}}},
                    ],
                }
            ],
        }
        records = [
            {"id": 1, "timestamp": 1700000000000, "value": {"doubleValue": 22.5}},
            {"id": 2, "timestamp": 1700000060000, "value": {"doubleValue": 23.0}},
        ]
        client = MagicMock()
        client.get_accessory = AsyncMock(return_value=acc)
        client.get_history = AsyncMock(return_value=records)
        client.close = AsyncMock()

        for fmt in ("csv", "jsonl"):
            args = argparse.Namespace(
                accessory_id="50",
                characteristic="2",
                service=None,
                days=None,
                hours=None,
                limit=None,
                format=fmt,
                json=False,
                text=True,
                fields=None,
            )
            stdout = io.StringIO()
            with patch.object(cli, "get_client", return_value=client), patch.object(sys, "stdout", stdout):
                asyncio.run(cli.cmd_history(args))
            output = stdout.getvalue()
            if fmt == "csv":
                self.assertIn("id,timestamp,value", output)
                self.assertIn("1,1700000000000,22.5", output)
            else:
                lines = [json.loads(line) for line in output.splitlines() if line.strip()]
                self.assertEqual(len(lines), 2)
                self.assertEqual(lines[0]["value"], 22.5)

    def test_completion_zsh_and_bash(self) -> None:
        for shell, marker in (("bash", "_spruttool_completions"), ("zsh", "#compdef spruttool")):
            stdout = io.StringIO()
            with patch.object(sys, "stdout", stdout):
                asyncio.run(cli.cmd_completion(argparse.Namespace(shell=shell)))
            out = stdout.getvalue()
            self.assertIn(marker, out)
            self.assertIn("watch", out)
            self.assertIn("completion", out)


if __name__ == "__main__":
    unittest.main()
