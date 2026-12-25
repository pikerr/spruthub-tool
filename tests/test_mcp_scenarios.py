import pytest
from mcp import Client

import server


@pytest.mark.asyncio
async def test_scenario_tools_are_discoverable():
    async with Client(server.app) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}

    assert {
        "sprut_get_scenario",
        "sprut_create_scenario",
        "sprut_update_scenario",
        "sprut_delete_scenario",
    } <= tools


@pytest.mark.asyncio
async def test_update_schema_requires_fingerprint():
    async with Client(server.app) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}

    schema = tools["sprut_update_scenario"].input_schema
    assert "expected_fingerprint" in schema["required"]
    assert schema["properties"]["dry_run"]["default"] is True


@pytest.mark.asyncio
async def test_scenario_service_has_exactly_22_tools():
    async with Client(server.app) as client:
        tools = (await client.list_tools()).tools

    assert len(tools) == 22
