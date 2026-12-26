import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import websockets
from websockets import State
from websockets.exceptions import ConnectionClosedError
from websockets.frames import Close

from spruthub_client import SprutHubClient, load_config


class FakeWS:
    def __init__(self, response: dict | None = None):
        self.state = State.OPEN
        self.response = response or {}
        self.sent: list[dict] = []

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))

    async def recv(self) -> str:
        return json.dumps(self.response)

    async def close(self) -> None:
        self.state = State.CLOSED


def _clean_env_vars() -> dict[str, str]:
    """Return a copy of os.environ without SPRUTHUB_* / SPRUTHUBCTL_* variables."""
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("SPRUTHUB_", "SPRUTHUBCTL_"))
    }


class TestClientProtocolAsync(unittest.IsolatedAsyncioTestCase):
    async def test_cid_is_optional_and_included_when_configured(self) -> None:
        ws = FakeWS({"id": 1, "result": {"hub": {"list": {"hubs": []}}}})
        client = SprutHubClient("ws://hub/spruthub", "secret", cid="browser-cid")
        client._ws = ws

        await client.call("hub.list", {})

        self.assertEqual(ws.sent[0]["cid"], "browser-cid")
        self.assertEqual(ws.sent[0]["token"], "secret")

    async def test_missing_cid_preserves_old_payload(self) -> None:
        ws = FakeWS({"id": 1, "result": {"hub": {"list": {"hubs": []}}}})
        client = SprutHubClient("ws://hub/spruthub", "secret")
        client._ws = ws

        await client.call("hub.list", {})

        self.assertNotIn("cid", ws.sent[0])

    async def test_recv_has_explicit_timeout(self) -> None:
        class SlowWS(FakeWS):
            async def recv(self) -> str:
                await asyncio.sleep(0.05)
                return "{}"

        client = SprutHubClient("ws://hub/spruthub", "secret", request_timeout=0.001)
        client._ws = SlowWS({})

        with self.assertRaises(TimeoutError):
            await client.call("hub.list", {})

    async def test_read_only_call_retries_once_on_disconnect(self) -> None:
        class FailingOnceWS(FakeWS):
            async def recv(self) -> str:
                raise ConnectionClosedError(Close(1006, "abnormal"), None)

        ws_fail = FailingOnceWS()
        ws_ok = FakeWS({"id": 2, "result": {"hub": {"list": {"hubs": [{"serial": "S1"}]}}}})
        connections = [ws_fail, ws_ok]
        connect_calls = 0

        async def fake_connect() -> FakeWS:
            nonlocal connect_calls
            ws = connections[connect_calls]
            connect_calls += 1
            return ws

        client = SprutHubClient("ws://hub/spruthub", "secret", connect_fn=fake_connect)
        result = await client.call("hub.list", {})

        self.assertEqual(connect_calls, 2)
        self.assertEqual(result, {"hubs": [{"serial": "S1"}]})
        self.assertEqual(len(ws_fail.sent), 1)
        self.assertEqual(len(ws_ok.sent), 1)

    async def test_read_only_call_raises_after_single_retry_exhausted(self) -> None:
        class AlwaysOSErrorWS(FakeWS):
            async def recv(self) -> str:
                raise OSError("broken pipe")

        connect_calls = 0

        async def fake_connect() -> FakeWS:
            nonlocal connect_calls
            connect_calls += 1
            return AlwaysOSErrorWS()

        client = SprutHubClient("ws://hub/spruthub", "secret", connect_fn=fake_connect)

        with self.assertRaisesRegex(RuntimeError, "SprutHub connection lost"):
            await client.call("accessory.get", {"id": 1})

        self.assertEqual(connect_calls, 2)
        self.assertIsNone(client._ws)

    async def test_mutating_call_does_not_retry_on_disconnect(self) -> None:
        class AlwaysFailWS(FakeWS):
            async def recv(self) -> str:
                raise OSError("connection reset")

        connect_calls = 0

        async def fake_connect() -> FakeWS:
            nonlocal connect_calls
            connect_calls += 1
            return AlwaysFailWS()

        client = SprutHubClient("ws://hub/spruthub", "secret", connect_fn=fake_connect)

        with self.assertRaisesRegex(RuntimeError, "SprutHub connection lost"):
            await client.call("characteristic.update", {"aId": 1})

        self.assertEqual(connect_calls, 1)
        self.assertIsNone(client._ws)

    async def test_explicit_retry_on_disconnect_override(self) -> None:
        class FailingOnceWS(FakeWS):
            async def recv(self) -> str:
                raise OSError("temporary drop")

        ws_fail = FailingOnceWS()
        ws_ok = FakeWS({"id": 2, "result": {"room": {"create": {"id": 10}}}})
        connections = [ws_fail, ws_ok]
        connect_calls = 0

        async def fake_connect() -> FakeWS:
            nonlocal connect_calls
            ws = connections[connect_calls]
            connect_calls += 1
            return ws

        client = SprutHubClient("ws://hub/spruthub", "secret", connect_fn=fake_connect)
        result = await client.call("room.create", {"name": "Kitchen"}, retry_on_disconnect=True)

        self.assertEqual(connect_calls, 2)
        self.assertEqual(result, {"id": 10})

    async def test_watch_events_streams_frames_and_handles_close(self) -> None:
        frames = [
            json.dumps({"event": {"characteristic": {"aId": 1, "value": True}}}),
            json.dumps({"event": {"accessory": {"id": 2, "online": False}}}),
        ]

        class StreamWS(FakeWS):
            def __init__(self, items: list[str]):
                super().__init__()
                self._items = list(items)

            async def recv(self) -> str:
                if self._items:
                    return self._items.pop(0)
                raise websockets.ConnectionClosedOK(Close(1000, "normal"), None)

        connect_calls = 0

        async def fake_connect() -> FakeWS:
            nonlocal connect_calls
            connect_calls += 1
            return StreamWS(frames)

        client = SprutHubClient("ws://hub/spruthub", "secret", connect_fn=fake_connect)
        received: list[dict] = []
        async for event in client.watch_events():
            received.append(event)

        self.assertEqual(connect_calls, 1)
        self.assertEqual(len(received), 2)
        self.assertEqual(received[0], {"event": {"characteristic": {"aId": 1, "value": True}}})
        self.assertEqual(received[1], {"event": {"accessory": {"id": 2, "online": False}}})
        self.assertIsNone(client._ws)


class TestLoadConfigAndCli(unittest.TestCase):
    def test_load_config_reads_cid_and_timeout_for_both_prefixes(self) -> None:
        for prefix in ("SPRUTHUB_", "SPRUTHUBCTL_"):
            with self.subTest(prefix=prefix), tempfile.TemporaryDirectory() as tmpdir:
                env = _clean_env_vars()
                env["XDG_CONFIG_HOME"] = str(Path(tmpdir) / "xdg")
                env["APPDATA"] = str(Path(tmpdir) / "appdata")
                env[prefix + "HOST"] = "hub.local"
                env[prefix + "TOKEN"] = "secret"
                env[prefix + "CID"] = "browser-cid"
                env[prefix + "TIMEOUT"] = "7.5"

                old_cwd = os.getcwd()
                try:
                    os.chdir(tmpdir)
                    with patch.dict(os.environ, env, clear=True):
                        config = load_config()
                finally:
                    os.chdir(old_cwd)

                self.assertEqual(config["ws_url"], "ws://hub.local/spruthub")
                self.assertEqual(config["cid"], "browser-cid")
                self.assertEqual(config["timeout"], "7.5")

    def test_load_config_multi_profile_param_env_and_default(self) -> None:
        cfg_data = {
            "default_profile": "home",
            "profiles": {
                "home": {"host": "192.168.1.10", "token": "tok-home", "serial": "SER-HOME"},
                "dacha": {"host": "10.0.0.5", "token": "tok-dacha", "serial": "SER-DACHA"},
            },
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            (Path(tmpdir) / "config.json").write_text(json.dumps(cfg_data), encoding="utf-8")
            base_env = _clean_env_vars()
            base_env["XDG_CONFIG_HOME"] = str(Path(tmpdir) / "xdg")
            base_env["APPDATA"] = str(Path(tmpdir) / "appdata")

            old_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)

                # 1. Uses default_profile when no profile param or env var is given
                with patch.dict(os.environ, base_env, clear=True):
                    cfg_default = load_config()
                self.assertEqual(cfg_default["ws_url"], "ws://192.168.1.10/spruthub")
                self.assertEqual(cfg_default["token"], "tok-home")

                # 2. Uses explicit profile parameter
                with patch.dict(os.environ, base_env, clear=True):
                    cfg_dacha = load_config(profile="dacha")
                self.assertEqual(cfg_dacha["ws_url"], "ws://10.0.0.5/spruthub")
                self.assertEqual(cfg_dacha["token"], "tok-dacha")

                # 3. Uses SPRUTHUBCTL_PROFILE env var
                env_with_profile = {**base_env, "SPRUTHUBCTL_PROFILE": "dacha"}
                with patch.dict(os.environ, env_with_profile, clear=True):
                    cfg_env_profile = load_config()
                self.assertEqual(cfg_env_profile["ws_url"], "ws://10.0.0.5/spruthub")
                self.assertEqual(cfg_env_profile["token"], "tok-dacha")

                # 4. Env vars still override profile values
                env_override = {
                    **base_env,
                    "SPRUTHUBCTL_PROFILE": "dacha",
                    "SPRUTHUBCTL_TOKEN": "tok-override",
                }
                with patch.dict(os.environ, env_override, clear=True):
                    cfg_override = load_config()
                self.assertEqual(cfg_override["ws_url"], "ws://10.0.0.5/spruthub")
                self.assertEqual(cfg_override["token"], "tok-override")
            finally:
                os.chdir(old_cwd)

    def test_load_config_backward_compatible_without_profiles(self) -> None:
        cfg_data = {"host": "192.168.1.20", "token": "legacy-tok"}
        with tempfile.TemporaryDirectory() as tmpdir:
            (Path(tmpdir) / "config.json").write_text(json.dumps(cfg_data), encoding="utf-8")
            base_env = _clean_env_vars()
            base_env["XDG_CONFIG_HOME"] = str(Path(tmpdir) / "xdg")
            base_env["APPDATA"] = str(Path(tmpdir) / "appdata")

            old_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                with patch.dict(os.environ, base_env, clear=True):
                    cfg = load_config()
            finally:
                os.chdir(old_cwd)

            self.assertEqual(cfg["ws_url"], "ws://192.168.1.20/spruthub")
            self.assertEqual(cfg["token"], "legacy-tok")

    def test_cli_passes_cid_and_timeout_to_client(self) -> None:
        import cli

        captured: dict = {}

        class FakeClient:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        fake_cfg = {
            "ws_url": "ws://hub.local/spruthub",
            "token": "secret",
            "serial": "serial",
            "cid": "browser-cid",
            "timeout": "7.5",
        }
        with patch.object(cli, "load_config", return_value=fake_cfg), patch.object(
            cli, "SprutHubClient", FakeClient
        ):
            cli.get_client()

        self.assertEqual(
            captured,
            {
                "ws_url": "ws://hub.local/spruthub",
                "token": "secret",
                "serial": "serial",
                "cid": "browser-cid",
                "request_timeout": 7.5,
            },
        )


if __name__ == "__main__":
    unittest.main()
