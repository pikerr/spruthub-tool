import json

import pytest

from scenario_service import FingerprintMismatch, ScenarioDefinition, ScenarioService


CURRENT = {
    "index": "900",
    "name": "MCP-TEST",
    "desc": "before",
    "active": False,
    "onStart": False,
    "sync": False,
    "type": "BLOCK",
    "data": '{"blockId":0,"targets":[]}',
}
DEFINITION = ScenarioDefinition(
    name="MCP-TEST",
    desc="after",
    active=False,
    on_start=False,
    sync=False,
    type="BLOCK",
    data='{"blockId":0,"targets":[]}',
)


class FakeClient:
    def __init__(self):
        self.scenario = dict(CURRENT)
        self.calls = []

    async def call(self, method, params):
        self.calls.append((method, params))
        if method == "scenario.get":
            return dict(self.scenario)
        if method == "scenario.update":
            self.scenario.update({k: v for k, v in params.items() if k != "expand"})
            return dict(self.scenario)
        if method == "scenario.delete":
            self.scenario = {}
            return {}
        if method == "scenario.create":
            self.scenario = {"index": "900", **params}
            return dict(self.scenario)
        raise AssertionError(method)


@pytest.mark.asyncio
async def test_update_requires_current_fingerprint():
    client = FakeClient()
    service = ScenarioService(client)

    with pytest.raises(FingerprintMismatch):
        await service.update("900", "0" * 64, DEFINITION, dry_run=False)

    assert [call[0] for call in client.calls] == ["scenario.get"]


@pytest.mark.asyncio
async def test_update_dry_run_does_not_write():
    client = FakeClient()
    service = ScenarioService(client)
    current = await service.get("900")

    result = await service.update("900", current["fingerprint"], DEFINITION)

    assert result["dry_run"] is True
    assert [call[0] for call in client.calls] == ["scenario.get", "scenario.get"]


@pytest.mark.asyncio
async def test_update_real_reads_back_definition():
    client = FakeClient()
    service = ScenarioService(client)
    current = await service.get("900")

    result = await service.update(
        "900", current["fingerprint"], DEFINITION, dry_run=False
    )

    assert result["scenario"]["desc"] == "after"
    assert result["fingerprint"] != current["fingerprint"]


@pytest.mark.asyncio
async def test_create_is_inactive_by_default_and_delete_checks_name():
    client = FakeClient()
    service = ScenarioService(client)

    created = await service.create(DEFINITION, dry_run=False)
    assert created["scenario"]["active"] is False

    current = await service.get("900")
    with pytest.raises(ValueError, match="confirm_name"):
        await service.delete("900", current["fingerprint"], "WRONG", dry_run=False)


@pytest.mark.asyncio
async def test_create_cannot_start_active():
    service = ScenarioService(FakeClient())
    definition = DEFINITION.model_copy(update={"active": True})

    with pytest.raises(ValueError, match="active=false"):
        await service.create(definition, dry_run=False)


@pytest.mark.asyncio
async def test_create_cannot_run_on_hub_start():
    service = ScenarioService(FakeClient())
    definition = DEFINITION.model_copy(update={"on_start": True})

    with pytest.raises(ValueError, match="active=false"):
        await service.create(definition, dry_run=False)


@pytest.mark.asyncio
async def test_update_rejects_invalid_json_before_hub_read():
    client = FakeClient()
    service = ScenarioService(client)
    definition = DEFINITION.model_copy(update={"data": "{"})

    with pytest.raises(json.JSONDecodeError):
        await service.update("900", "0" * 64, definition)

    assert client.calls == []


@pytest.mark.asyncio
async def test_delete_dry_run_does_not_write():
    client = FakeClient()
    service = ScenarioService(client)
    current = await service.get("900")

    result = await service.delete(
        "900", current["fingerprint"], "MCP-TEST", dry_run=True
    )

    assert result["dry_run"] is True
    assert [call[0] for call in client.calls] == ["scenario.get", "scenario.get"]


@pytest.mark.asyncio
async def test_create_dry_run_does_not_write():
    client = FakeClient()
    service = ScenarioService(client)

    result = await service.create(DEFINITION, dry_run=True)

    assert result["dry_run"] is True
    assert client.calls == []


@pytest.mark.asyncio
async def test_scenario_data_is_limited_to_one_mebibyte():
    client = FakeClient()
    service = ScenarioService(client)
    definition = DEFINITION.model_copy(
        update={"data": '"' + ("a" * (1024 * 1024)) + '"'}
    )

    with pytest.raises(ValueError, match="1 MiB"):
        await service.create(definition)

    assert client.calls == []
