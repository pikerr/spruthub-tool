import asyncio
import json
import unittest

from spruthub_client import SprutHubClient
from spruthub_domain import (
    build_summary,
    compute_history_stats,
    evaluate_diagnostics,
    extract_value,
    find_room_switch_targets,
    find_switch_target,
    format_history_csv,
    format_history_jsonl,
    match_catalog_template,
    parse_fields,
    project_value,
    resolve_accessory,
    resolve_room,
    resolve_scenario,
    summarize_devices,
)


class TestSprutHubDomain(unittest.TestCase):
    def test_extract_value(self) -> None:
        self.assertIs(extract_value({"boolValue": True}), True)
        self.assertEqual(extract_value({"intValue": 42}), 42)
        self.assertEqual(extract_value({"doubleValue": 21.5}), 21.5)
        self.assertEqual(extract_value({"stringValue": "ok"}), "ok")
        self.assertEqual(extract_value("raw"), "raw")
        self.assertIsNone(extract_value(None))

    def test_summarize_devices_filters_and_empty(self) -> None:
        accessories = [
            {
                "id": 10,
                "name": "Kitchen Light",
                "roomId": 1,
                "services": [
                    {"sId": 1, "type": "AccessoryInformation", "characteristics": [{"cId": 1, "control": {"type": "Name", "value": {"stringValue": "Kitchen Light"}}}]},
                    {
                        "sId": 2,
                        "type": "Lightbulb",
                        "characteristics": [
                            {"cId": 10, "control": {"type": "Name", "value": {"stringValue": "Light"}}},
                            {"cId": 11, "control": {"type": "On", "write": True, "value": {"boolValue": True}}},
                        ],
                    },
                ],
            },
            {
                "id": 20,
                "name": "Meta Only",
                "roomId": 2,
                "services": [
                    {"sId": 1, "type": "AccessoryInformation", "characteristics": []},
                ],
            },
        ]

        cli_view = summarize_devices(accessories, include_empty=False)
        self.assertEqual(len(cli_view), 1)
        self.assertEqual(cli_view[0]["accessory_id"], 10)
        self.assertEqual(cli_view[0]["services"][0]["characteristics"][0], {"cId": 11, "name": "On", "value": True, "writeable": True})

        mcp_view = summarize_devices(accessories, include_empty=True)
        self.assertEqual(len(mcp_view), 2)

        by_room = summarize_devices(accessories, room_id=1)
        self.assertEqual([d["accessory_id"] for d in by_room], [10])

        by_search = summarize_devices(accessories, search="kitchen")
        self.assertEqual([d["accessory_id"] for d in by_search], [10])

    def test_find_switch_target(self) -> None:
        acc = {
            "id": 100,
            "services": [
                {"sId": 1, "type": "TemperatureSensor", "characteristics": [{"cId": 2, "control": {"type": "CurrentTemperature", "value": {"doubleValue": 22.0}}}]},
                {"sId": 5, "type": "Switch", "characteristics": [{"cId": 9, "control": {"type": "On", "value": {"boolValue": False}}}]},
                {"sId": 6, "type": "Outlet", "characteristics": [{"cId": 12, "control": {"type": "On", "value": {"boolValue": True}}}]},
            ],
        }
        self.assertEqual(find_switch_target(acc), (5, 9))
        self.assertEqual(find_switch_target(acc, service_id=6), (6, 12))
        self.assertIsNone(find_switch_target(acc, service_id=1))

    def test_compute_history_stats(self) -> None:
        records = [
            {"value": {"doubleValue": 25.0}},
            {"value": {"intValue": 20}},
            {"value": {"boolValue": True}},  # booleans must be ignored
            {"value": {"doubleValue": 15.0}},
        ]
        stats = compute_history_stats(records)
        self.assertEqual(stats["count"], 3)
        self.assertEqual(stats["min"], 15.0)
        self.assertEqual(stats["max"], 25.0)
        self.assertEqual(stats["avg"], 20.0)
        self.assertEqual(stats["latest"], 25.0)
        self.assertEqual(stats["delta"], 10.0)
        self.assertEqual(compute_history_stats([{"value": {"boolValue": False}}]), {})

    def test_match_catalog_template(self) -> None:
        catalogs = [
            {"store": "MAIN", "controller": "zigbee", "file": "tuya/ts0001.json", "model": "TS0001"},
            {"store": "MAIN", "controller": "zigbee", "file": "aubess/ts000f.json", "model": "TS000F"},
        ]
        self.assertEqual(match_catalog_template(catalogs, "ts000f")["model"], "TS000F")
        self.assertEqual(match_catalog_template(catalogs, "unknown")["model"], "TS0001")
        self.assertIsNone(match_catalog_template([], "ts000f"))

    def test_resolve_room(self) -> None:
        rooms = [{"id": 1, "name": "Кухня"}, {"id": 2, "name": "Спальня"}]
        self.assertEqual(resolve_room(rooms, "2")["name"], "Спальня")
        self.assertEqual(resolve_room(rooms, "кухня")["id"], 1)
        self.assertIsNone(resolve_room(rooms, "Гараж"))

    def test_build_summary(self) -> None:
        summary = build_summary(
            hub_info={"name": "Home", "model": "SH2", "serial": "S1", "online": True, "version": {"current": {"version": "1.2.3", "revision": 10}}, "platform": {"manufacturer": "Sprut", "model": "Hub"}},
            account={"email": "owner@example.com"},
            rooms=[{"id": 1, "name": "Кухня", "sensors": [{"label": "22°C"}]}],
            accessories=[
                {
                    "id": 10,
                    "roomId": 1,
                    "online": True,
                    "services": [{"type": "Switch", "characteristics": [{"control": {"type": "On", "value": {"boolValue": True}}}]}],
                },
                {
                    "id": 11,
                    "roomId": 999,  # unassigned
                    "online": False,
                    "services": [{"type": "TemperatureSensor", "characteristics": []}],
                },
            ],
            scenarios=[{"index": "1", "active": True}, {"index": "2", "active": False}],
            extensions=[{"id": 1, "name": "Zigbee", "type": "ZIGBEE", "bundleType": "CONTROLLER", "state": "LOADED", "enabled": True, "childCount": 2}],
        )

        self.assertEqual(summary["hub"]["owner"], "owner@example.com")
        self.assertEqual(summary["stats"]["accessories_total"], 2)
        self.assertEqual(summary["stats"]["accessories_online"], 1)
        self.assertEqual(summary["stats"]["accessories_offline"], 1)
        self.assertEqual(summary["stats"]["controllable_total"], 1)
        self.assertEqual(summary["stats"]["turned_on_now"], 1)
        self.assertEqual(summary["stats"]["scenarios_active"], 1)
        self.assertEqual(summary["unassigned"], {"total": 1, "online": 0, "offline": 1})
        self.assertEqual(len(summary["rooms"]), 1)
        self.assertEqual(summary["rooms"][0]["turned_on"], 1)

    def test_evaluate_diagnostics_ok_warn_crit(self) -> None:
        now_ms = 1_700_000_000_000.0
        payload_ok, code_ok = evaluate_diagnostics(
            {"name": "Home", "online": True, "version": {"current": {"version": "1.0"}}},
            [{"id": 1, "name": "Zigbee", "bundleType": "CONTROLLER", "enabled": True, "state": "LOADED", "online": True}],
            [{"id": 1, "name": "Lamp", "online": True}],
            [],
            now_ms=now_ms,
        )
        self.assertEqual(code_ok, 0)
        self.assertEqual(payload_ok["status"], "ok")
        self.assertEqual(payload_ok["issues"], [])

        payload_warn, code_warn = evaluate_diagnostics(
            {"name": "Home", "online": True},
            [],
            [{"id": 1, "name": "Lamp", "online": True}, {"id": 2, "name": "Sensor", "online": False}],
            [
                {"level": "ERROR", "time": now_ms - 5_000, "path": "zigbee", "message": "timeout"},
                {"level": "ERROR", "time": now_ms - 7_200_000, "path": "zigbee", "message": "old"},
            ],
            log_window_minutes=60,
            now_ms=now_ms,
        )
        self.assertEqual(code_warn, 1)
        self.assertEqual(payload_warn["status"], "warn")
        self.assertEqual(payload_warn["counts"]["recent_errors"], 1)
        self.assertEqual(payload_warn["counts"]["accessories_offline"], 1)

        payload_crit, code_crit = evaluate_diagnostics(
            {"name": "Home", "online": False},
            RuntimeError("failed"),
            [],
            [],
            now_ms=now_ms,
        )
        self.assertEqual(code_crit, 12)
        self.assertEqual(payload_crit["status"], "crit")
        self.assertIsNone(payload_crit["counts"]["extensions_degraded"])
        self.assertEqual(payload_crit["issues"][0]["code"], "HUB_OFFLINE")

    def test_resolve_accessory(self) -> None:
        accessories = [
            {"id": 10, "name": "Kitchen Light", "roomId": 1},
            {"id": 11, "name": "Kitchen Fan", "roomId": 1},
            {"id": 20, "name": "Bedroom Light", "roomId": 2},
            {"id": 30, "name": "Desk Lamp", "room": 2},
        ]
        self.assertEqual(resolve_accessory(accessories, "10")["id"], 10)
        self.assertEqual(resolve_accessory(accessories, "  20 ")["id"], 20)
        self.assertEqual(resolve_accessory(accessories, "kitchen light")["id"], 10)
        self.assertEqual(resolve_accessory(accessories, "desk")["id"], 30)
        self.assertEqual(resolve_accessory(accessories, "light", room_id=1)["id"], 10)
        self.assertEqual(resolve_accessory(accessories, "light", room_id=2)["id"], 20)

        with self.assertRaises(LookupError):
            resolve_accessory(accessories, "Garage")
        with self.assertRaises(LookupError):
            resolve_accessory(accessories, "10", room_id=2)
        with self.assertRaises(LookupError):
            resolve_accessory(accessories, "   ")

        with self.assertRaises(ValueError) as ctx:
            resolve_accessory(accessories, "light")
        self.assertIn("Ambiguous accessory 'light'", str(ctx.exception))
        self.assertIn("Kitchen Light (#10)", str(ctx.exception))
        self.assertIn("Bedroom Light (#20)", str(ctx.exception))

    def test_resolve_scenario(self) -> None:
        scenarios = [
            {"index": "1", "name": "Morning Wakeup"},
            {"index": "2", "name": "Good Night"},
            {"index": 3, "name": "Night Light"},
        ]
        self.assertEqual(resolve_scenario(scenarios, "1")["name"], "Morning Wakeup")
        self.assertEqual(resolve_scenario(scenarios, "3")["name"], "Night Light")
        self.assertEqual(resolve_scenario(scenarios, "good night")["index"], "2")
        self.assertEqual(resolve_scenario(scenarios, "wakeup")["index"], "1")

        with self.assertRaises(LookupError):
            resolve_scenario(scenarios, "Party")
        with self.assertRaises(LookupError):
            resolve_scenario(scenarios, "")

        with self.assertRaises(ValueError) as ctx:
            resolve_scenario(scenarios, "night")
        self.assertIn("Ambiguous scenario 'night'", str(ctx.exception))
        self.assertIn("Good Night (2)", str(ctx.exception))
        self.assertIn("Night Light (3)", str(ctx.exception))

    def test_find_room_switch_targets(self) -> None:
        accessories = [
            {
                "id": 10,
                "name": "Kitchen Light",
                "roomId": 1,
                "services": [
                    {"sId": 2, "type": "Lightbulb", "characteristics": [{"cId": 11, "control": {"type": "On", "value": {"boolValue": False}}}]},
                ],
            },
            {
                "id": 11,
                "name": "Kitchen Temp",
                "roomId": 1,
                "services": [
                    {"sId": 3, "type": "TemperatureSensor", "characteristics": [{"cId": 12, "control": {"type": "CurrentTemperature", "value": {"doubleValue": 21.0}}}]},
                ],
            },
            {
                "id": 12,
                "name": "Kitchen Outlet",
                "room": 1,
                "services": [
                    {"sId": 4, "type": "Outlet", "characteristics": [{"cId": 15, "control": {"type": "On", "value": {"boolValue": True}}}]},
                ],
            },
            {
                "id": 20,
                "name": "Bedroom Light",
                "roomId": 2,
                "services": [
                    {"sId": 5, "type": "Lightbulb", "characteristics": [{"cId": 19, "control": {"type": "On", "value": {"boolValue": False}}}]},
                ],
            },
        ]
        self.assertEqual(
            find_room_switch_targets(accessories, 1),
            [(10, 2, 11, "Kitchen Light"), (12, 4, 15, "Kitchen Outlet")],
        )
        self.assertEqual(find_room_switch_targets(accessories, 99), [])

    def test_format_history_csv_and_jsonl(self) -> None:
        records = [
            {"id": 1, "timestamp": 1700000000, "value": {"doubleValue": 22.5}},
            {"id": 2, "timestamp": 1700000060, "value": {"boolValue": True}},
            {"id": 3, "timestamp": 1700000120, "value": {"stringValue": "a,b"}},
        ]
        csv_out = format_history_csv(records)
        self.assertEqual(
            csv_out,
            'id,timestamp,value\n1,1700000000,22.5\n2,1700000060,True\n3,1700000120,"a,b"\n',
        )
        self.assertEqual(format_history_csv([]), "id,timestamp,value\n")

        jsonl_out = format_history_jsonl(records)
        parsed = [json.loads(line) for line in jsonl_out.splitlines()]
        self.assertEqual(
            parsed,
            [
                {"id": 1, "timestamp": 1700000000, "value": 22.5},
                {"id": 2, "timestamp": 1700000060, "value": True},
                {"id": 3, "timestamp": 1700000120, "value": "a,b"},
            ],
        )
        self.assertEqual(format_history_jsonl([]), "")

    def test_parse_fields_and_project_value(self) -> None:
        self.assertIsNone(parse_fields(None))
        self.assertEqual(parse_fields("id, hub.name , stats.rooms_total"), ["id", "hub.name", "stats.rooms_total"])

        for bad in ("", "   ", "id,,name", "a..b", "__proto__", "hub.prototype", "constructor.x"):
            with self.assertRaises(ValueError):
                parse_fields(bad)

        data = {"id": 1, "hub": {"name": "Home", "version": "1.0"}, "extra": True}
        self.assertEqual(project_value(data, None), data)
        self.assertEqual(project_value(data, ["id", "hub.name", "missing"]), {"id": 1, "hub": {"name": "Home"}})
        # Parent-winner: "hub" supersedes "hub.name"
        self.assertEqual(project_value(data, ["hub.name", "hub"]), {"hub": {"name": "Home", "version": "1.0"}})

        items = [{"id": 1, "name": "A", "meta": 1}, {"id": 2, "name": "B", "meta": 2}]
        self.assertEqual(project_value(items, ["id", "name"]), [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}])
        self.assertEqual(project_value("scalar", ["id"]), "scalar")


class _FakeTransport:
    def __init__(self, responses: list[dict]) -> None:
        self.sent: list[dict] = []
        self._responses = [json.dumps(r) for r in responses]
        self.closed = False

    async def send(self, payload: str) -> None:
        self.sent.append(json.loads(payload))

    async def recv(self) -> str:
        return self._responses.pop(0)

    async def close(self) -> None:
        self.closed = True


class TestClientTransportSeam(unittest.TestCase):
    def test_call_skips_events_unwraps_result_and_closes(self) -> None:
        transport = _FakeTransport([
            {"event": "characteristic.update", "data": {}},
            {"id": 1, "result": {"room": {"list": {"rooms": [{"id": 1, "name": "Кухня"}]}}}},
        ])

        async def _connect() -> _FakeTransport:
            return transport

        async def _run() -> list[dict]:
            async with SprutHubClient("ws://fake/spruthub", token="tok", connect_fn=_connect) as client:
                return await client.list_rooms()

        rooms = asyncio.run(_run())
        self.assertEqual(rooms, [{"id": 1, "name": "Кухня"}])
        self.assertEqual(transport.sent[0]["token"], "tok")
        self.assertEqual(transport.sent[0]["params"], {"room": {"list": {}}})
        self.assertTrue(transport.closed)

    def test_call_raises_on_rpc_error(self) -> None:
        transport = _FakeTransport([{"id": 1, "error": "invalid password"}])

        async def _connect() -> _FakeTransport:
            return transport

        async def _run() -> None:
            async with SprutHubClient("ws://fake/spruthub", token="bad", connect_fn=_connect) as client:
                await client.list_rooms()

        with self.assertRaises(RuntimeError) as ctx:
            asyncio.run(_run())
        self.assertIn("invalid password", str(ctx.exception))
        self.assertTrue(transport.closed)


if __name__ == "__main__":
    unittest.main()
