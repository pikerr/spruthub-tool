import asyncio
import json

import pytest
from websockets import State

from spruthub_client import SprutHubClient, load_config


class FakeWS:
    def __init__(self, response):
        self.state = State.OPEN
        self.response = response
        self.sent = []

    async def send(self, text):
        self.sent.append(json.loads(text))

    async def recv(self):
        return json.dumps(self.response)


@pytest.mark.asyncio
async def test_cid_is_optional_and_included_when_configured():
    ws = FakeWS({"id": 1, "result": {"hub": {"list": {"hubs": []}}}})
    client = SprutHubClient("ws://hub/spruthub", "secret", cid="browser-cid")
    client._ws = ws

    await client.call("hub.list", {})

    assert ws.sent[0]["cid"] == "browser-cid"
    assert ws.sent[0]["token"] == "secret"


@pytest.mark.asyncio
async def test_missing_cid_preserves_old_payload():
    ws = FakeWS({"id": 1, "result": {"hub": {"list": {"hubs": []}}}})
    client = SprutHubClient("ws://hub/spruthub", "secret")
    client._ws = ws

    await client.call("hub.list", {})

    assert "cid" not in ws.sent[0]


@pytest.mark.asyncio
async def test_recv_has_explicit_timeout():
    class SlowWS(FakeWS):
        async def recv(self):
            await asyncio.sleep(0.05)

    client = SprutHubClient("ws://hub/spruthub", "secret", request_timeout=0.001)
    client._ws = SlowWS({})

    with pytest.raises(TimeoutError):
        await client.call("hub.list", {})


@pytest.mark.parametrize("prefix", ["SPRUTHUB_", "SPRUTHUBCTL_"])
def test_load_config_reads_cid_and_timeout_for_both_prefixes(monkeypatch, tmp_path, prefix):
    for other_prefix in ("SPRUTHUB_", "SPRUTHUBCTL_"):
        for key in ("HOST", "IP", "WS_URL", "TOKEN", "SERIAL", "CID", "TIMEOUT"):
            monkeypatch.delenv(other_prefix + key, raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv(prefix + "HOST", "hub.local")
    monkeypatch.setenv(prefix + "TOKEN", "secret")
    monkeypatch.setenv(prefix + "CID", "browser-cid")
    monkeypatch.setenv(prefix + "TIMEOUT", "7.5")

    config = load_config()

    assert config["ws_url"] == "ws://hub.local/spruthub"
    assert config["cid"] == "browser-cid"
    assert config["timeout"] == "7.5"


def test_cli_passes_cid_and_timeout_to_client(monkeypatch):
    import cli

    captured = {}

    class FakeClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(
        cli,
        "load_config",
        lambda: {
            "ws_url": "ws://hub.local/spruthub",
            "token": "secret",
            "serial": "serial",
            "cid": "browser-cid",
            "timeout": "7.5",
        },
    )
    monkeypatch.setattr(cli, "SprutHubClient", FakeClient)

    cli.get_client()

    assert captured == {
        "ws_url": "ws://hub.local/spruthub",
        "token": "secret",
        "serial": "serial",
        "cid": "browser-cid",
        "request_timeout": 7.5,
    }
