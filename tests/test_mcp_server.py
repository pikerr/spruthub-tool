import sys
import time
import types
import unittest
from typing import Any


def _install_mcp_stub_if_missing() -> None:
    try:
        import mcp.server.mcpserver  # noqa: F401
        return
    except ImportError:
        pass

    mcp_mod = types.ModuleType("mcp")
    mcp_server_mod = types.ModuleType("mcp.server")
    mcp_mcpserver_mod = types.ModuleType("mcp.server.mcpserver")

    class _StubMCPServer:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self.args = args
            self.kwargs = kwargs

        def tool(self) -> Any:
            def decorator(fn: Any) -> Any:
                return fn

            return decorator

        def run(self, *args: Any, **kwargs: Any) -> None:
            pass

    mcp_mcpserver_mod.MCPServer = _StubMCPServer  # type: ignore[attr-defined]
    mcp_server_mod.mcpserver = mcp_mcpserver_mod  # type: ignore[attr-defined]
    mcp_mod.server = mcp_server_mod  # type: ignore[attr-defined]

    sys.modules["mcp"] = mcp_mod
    sys.modules["mcp.server"] = mcp_server_mod
    sys.modules["mcp.server.mcpserver"] = mcp_mcpserver_mod


_install_mcp_stub_if_missing()

import server  # noqa: E402


class FakeClient:
    def __init__(self) -> None:
        self.ran_scenarios: list[str] = []
        self.logs_requested_count: int | None = None
        self.hub_info: dict[str, Any] = {
            "name": "HomeHub",
            "model": "SH-1",
            "serial": "SN-001",
            "online": True,
            "version": {"current": {"version": "1.2.3", "revision": "100"}},
            "platform": {"manufacturer": "Sprut", "model": "Pi4"},
        }
        self.account: dict[str, Any] = {"email": "owner@example.com"}
        self.rooms: list[dict[str, Any]] = [
            {"id": 1, "name": "Kitchen", "sensors": [{"label": "22.5°C"}]},
            {"id": 2, "name": "Bedroom", "sensors": []},
        ]
        self.accessories: list[dict[str, Any]] = [
            {
                "id": 101,
                "name": "Kitchen Lamp",
                "roomId": 1,
                "online": True,
                "services": [
                    {
                        "sId": 10,
                        "type": "Lightbulb",
                        "characteristics": [
                            {"cId": 11, "control": {"type": "On", "value": {"boolValue": True}, "write": True}}
                        ],
                    }
                ],
            },
            {
                "id": 102,
                "name": "Bedroom Sensor",
                "roomId": 2,
                "online": False,
                "services": [
                    {
                        "sId": 20,
                        "type": "TemperatureSensor",
                        "characteristics": [
                            {"cId": 21, "control": {"type": "CurrentTemperature", "value": {"doubleValue": 21.5}, "write": False}}
                        ],
                    }
                ],
            },
        ]
        self.scenarios: list[dict[str, Any]] = [
            {"index": "10", "name": "Good Night", "active": True, "rooms": [1, 2]},
            {"index": "20", "name": "Morning Routine", "active": False, "rooms": [1]},
        ]
        self.extensions: list[dict[str, Any]] = [
            {"id": 1, "name": "Zigbee", "type": "zigbee", "bundleType": "CONTROLLER", "state": "LOADED", "enabled": True, "online": True, "childCount": 2},
            {"id": 2, "name": "MQTT", "type": "mqtt", "bundleType": "BRIDGE", "state": "STOPPED", "enabled": True, "online": False, "childCount": 0},
        ]
        self.logs: list[dict[str, Any]] = [
            {"level": "ERROR", "time": time.time() * 1000.0, "path": "zigbee.driver", "message": "Timeout reading cluster"},
            {"level": "INFO", "time": time.time() * 1000.0, "path": "core", "message": "Heartbeat ok"},
        ]
        self.history: list[dict[str, Any]] = [
            {"id": 1, "timestamp": 1700000100, "value": {"doubleValue": 23.0}},
            {"id": 2, "timestamp": 1700000000, "value": {"doubleValue": 21.0}},
        ]

    async def get_hub_info(self) -> dict[str, Any]:
        return self.hub_info

    async def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "account.get":
            return self.account
        return {}

    async def list_rooms(self) -> list[dict[str, Any]]:
        return self.rooms

    async def list_accessories(self) -> list[dict[str, Any]]:
        return self.accessories

    async def list_scenarios(self) -> list[dict[str, Any]]:
        return self.scenarios

    async def run_scenario(self, index: str) -> None:
        self.ran_scenarios.append(index)

    async def list_extensions(self) -> list[dict[str, Any]]:
        return self.extensions

    async def get_logs(self, count: int = 50) -> list[dict[str, Any]]:
        self.logs_requested_count = count
        return self.logs

    async def get_history(
        self,
        accessory_id: int,
        service_id: int | None = None,
        characteristic_id: int | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        return self.history


class TestMCPServer(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.client = FakeClient()
        server.set_client(self.client)  # type: ignore[arg-type]

    def tearDown(self) -> None:
        server.set_client(None)

    async def test_sprut_diag(self) -> None:
        payload = await server.sprut_diag(log_count=25, log_window_minutes=30)
        self.assertEqual(self.client.logs_requested_count, 25)
        self.assertEqual(payload["status"], "warn")
        self.assertEqual(payload["hub"]["name"], "HomeHub")
        self.assertEqual(payload["counts"]["accessories_total"], 2)
        self.assertEqual(payload["counts"]["accessories_offline"], 1)
        self.assertEqual(payload["counts"]["extensions_degraded"], 1)
        self.assertEqual(payload["counts"]["recent_errors"], 1)
        issue_codes = {i["code"] for i in payload["issues"]}
        self.assertEqual(issue_codes, {"EXTENSION_DEGRADED", "ACCESSORY_OFFLINE", "LOG_ERROR"})

    async def test_sprut_list_devices_search_and_fields(self) -> None:
        filtered = await server.sprut_list_devices(search="kitchen")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["accessory_id"], 101)

        projected = await server.sprut_list_devices(search="lamp", fields="accessory_id,name")
        self.assertEqual(projected, [{"accessory_id": 101, "name": "Kitchen Lamp"}])

    async def test_sprut_run_scenario_by_index_and_name(self) -> None:
        res_by_index = await server.sprut_run_scenario("10")
        self.assertEqual(self.client.ran_scenarios[-1], "10")
        self.assertIn("Good Night", res_by_index)
        self.assertIn("10", res_by_index)

        res_by_name = await server.sprut_run_scenario("morning routine")
        self.assertEqual(self.client.ran_scenarios[-1], "20")
        self.assertIn("Morning Routine", res_by_name)
        self.assertIn("20", res_by_name)

        with self.assertRaises(LookupError):
            await server.sprut_run_scenario("nonexistent")

    async def test_sprut_get_summary_with_fields(self) -> None:
        projected = await server.sprut_get_summary(fields="hub.name,stats.accessories_total")
        self.assertEqual(
            projected,
            {"hub": {"name": "HomeHub"}, "stats": {"accessories_total": 2}},
        )

    async def test_sprut_get_history_with_fields(self) -> None:
        projected = await server.sprut_get_history(102, fields="accessory_id,records_count,stats.avg")
        self.assertEqual(
            projected,
            {"accessory_id": 102, "records_count": 2, "stats": {"avg": 22.0}},
        )


if __name__ == "__main__":
    unittest.main()
