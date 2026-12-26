import asyncio
import os
import sys
import json
import logging
from typing import Any, Dict, List, Optional, Union
from pathlib import Path

# Add current folder to path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    print(
        "Error: 'mcp' package is required to run the MCP server daemon.\n"
        "Run via: uvx --from git+https://github.com/pikerr/spruthub-tool[mcp] spruthub-mcp\n"
        "Or install dependencies with: uv pip install '.[mcp]' (or pip install 'spruthubctl[mcp]')",
        file=sys.stderr,
    )
    sys.exit(1)

from spruthub_client import SprutHubClient, load_config
from spruthub_domain import (
    build_summary,
    compute_history_stats,
    evaluate_diagnostics,
    find_switch_target,
    match_catalog_template,
    parse_fields,
    project_value,
    resolve_scenario,
    summarize_devices,
)

# Configure logging to stderr (stdio is reserved for JSON-RPC MCP messages)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stderr
)
logger = logging.getLogger("spruthubctl")

_client: Optional[SprutHubClient] = None


def get_client() -> SprutHubClient:
    """Return the active SprutHubClient, creating it lazily from config on first use."""
    global _client
    if _client is None:
        config = load_config()
        token = config.get("token", "")
        if not token:
            logger.warning("SPRUTHUB_TOKEN is not set. Tools requiring hub communication will fail until configured.")
        _client = SprutHubClient(
            ws_url=config.get("ws_url", "ws://127.0.0.1/spruthub"),
            token=token,
            serial=config.get("serial"),
            cid=config.get("cid"),
            request_timeout=float(config.get("timeout", 20.0)),
        )
    return _client


def set_client(client: Optional[SprutHubClient]) -> None:
    """Inject a custom SprutHubClient (e.g. in tests) or reset to None."""
    global _client
    _client = client

# Initialize MCP Server
app = MCPServer(
    name="SprutHub",
    version="1.0.0",
    instructions="MCP Server for controlling and monitoring SprutHub smart home devices (switches, sensors, lights, rooms)."
)


@app.tool()
async def sprut_get_hub_info() -> Dict[str, Any]:
    """Get general information about the SprutHub controller (name, model, firmware version, online status)."""
    info = await get_client().get_hub_info()
    return {
        "name": info.get("name"),
        "model": info.get("model"),
        "manufacturer": info.get("manufacturer"),
        "serial": info.get("serial"),
        "online": info.get("online"),
        "version": info.get("version", {}).get("current", {}).get("version"),
        "platform": info.get("platform", {}).get("model")
    }


@app.tool()
async def sprut_list_rooms() -> List[Dict[str, Any]]:
    """List all rooms in the smart home with their IDs, names, and sensor summary."""
    rooms = await get_client().list_rooms()
    result = []
    for r in rooms:
        result.append({
            "room_id": r.get("id"),
            "name": r.get("name"),
            "sensors": [s.get("label") for s in r.get("sensors", []) if s.get("label")],
            "actions_count": len(r.get("actions", []))
        })
    return result


@app.tool()
async def sprut_list_devices(
    room_id: int | None = None,
    search: str | None = None,
    fields: str | None = None,
) -> list[dict[str, Any]]:
    """List smart home accessories / devices with their controllable services and current values.

    Args:
        room_id: Optional filter to list devices only in a specific room.
        search: Optional case-insensitive substring filter by device name.
        fields: Optional comma-separated dot-notation field paths to project.
    """
    accessories = await get_client().list_accessories()
    devices = summarize_devices(accessories, room_id=room_id, search=search, include_empty=True)
    if fields is not None:
        return project_value(devices, parse_fields(fields))
    return devices


@app.tool()
async def sprut_get_device(accessory_id: int) -> Dict[str, Any]:
    """Get complete details and all characteristics of a specific accessory.
    
    Args:
        accessory_id: The ID of the accessory (e.g. 1155).
    """
    acc = await get_client().get_accessory(accessory_id)
    return acc


@app.tool()
async def sprut_set_switch(accessory_id: int, on: bool, service_id: Optional[int] = None) -> str:
    """Turn a switch, light, or relay ON or OFF.
    
    Args:
        accessory_id: The ID of the accessory (e.g. 1155).
        on: True to turn ON, False to turn OFF.
        service_id: Optional service ID if the accessory has multiple switches. If omitted, the first Switch service is used automatically.
    """
    acc = await get_client().get_accessory(accessory_id)
    target = find_switch_target(acc, service_id=service_id)
    if target is None:
        return f"Error: No controllable switch/on-off characteristic found on accessory {accessory_id}"
    target_sid, target_cid = target
        
    await get_client().update_characteristic(
        a_id=accessory_id,
        s_id=target_sid,
        c_id=target_cid,
        value=on
    )
    status_str = "ON (true)" if on else "OFF (false)"
    return f"Success: Accessory {accessory_id} (service {target_sid}, char {target_cid}) set to {status_str}"


@app.tool()
async def sprut_set_characteristic(
    accessory_id: int,
    service_id: int,
    characteristic_id: int,
    value: Union[bool, int, float, str]
) -> str:
    """Set any characteristic on an accessory (brightness, temperature, mode, etc.).
    
    Args:
        accessory_id: The ID of the accessory.
        service_id: The ID of the service (sId).
        characteristic_id: The ID of the characteristic (cId).
        value: The target value to set (boolean, integer, float, or string).
    """
    await get_client().update_characteristic(
        a_id=accessory_id,
        s_id=service_id,
        c_id=characteristic_id,
        value=value
    )
    return f"Success: Accessory {accessory_id} [{service_id}.{characteristic_id}] updated to {value}"


@app.tool()
async def sprut_get_history(
    accessory_id: int,
    service_id: int | None = None,
    characteristic_id: int | None = None,
    days: float | None = None,
    hours: float | None = None,
    limit: int | None = None,
    fields: str | None = None,
) -> dict[str, Any]:
    """Retrieve historical telemetry data and statistics for sensor or accessory characteristics.

    Args:
        accessory_id: ID of the accessory.
        service_id: Optional Service ID (sId).
        characteristic_id: Optional Characteristic ID (cId).
        days: Optional time window in days (e.g. 7).
        hours: Optional time window in hours (e.g. 24).
        limit: Optional maximum number of records to retrieve.
        fields: Optional comma-separated dot-notation field paths to project.
    """
    if days or hours:
        records = await get_client().get_history_range(
            accessory_id=accessory_id,
            service_id=service_id,
            characteristic_id=characteristic_id,
            days=days,
            hours=hours,
            max_records=limit or 10000,
        )
    else:
        records = await get_client().get_history(
            accessory_id=accessory_id,
            service_id=service_id,
            characteristic_id=characteristic_id,
            limit=limit or 500,
        )

    stats = compute_history_stats(records)

    result = {
        "accessory_id": accessory_id,
        "service_id": service_id,
        "characteristic_id": characteristic_id,
        "records_count": len(records),
        "stats": stats,
        "history": records[:50] if len(records) > 50 else records,
    }
    if fields is not None:
        return project_value(result, parse_fields(fields))
    return result


@app.tool()
async def sprut_list_scenarios() -> List[Dict[str, Any]]:
    """List all automation scenarios configured in SprutHub."""
    scenarios = await get_client().list_scenarios()
    return [
        {
            "index": s.get("index"),
            "name": s.get("name"),
            "active": s.get("active"),
            "rooms": s.get("rooms", []),
        }
        for s in scenarios
    ]


@app.tool()
async def sprut_run_scenario(index: str) -> str:
    """Trigger / execute an automation scenario by index or name.

    Args:
        index: The index or name of the scenario (from sprut_list_scenarios).
    """
    scenarios = await get_client().list_scenarios()
    matched = resolve_scenario(scenarios, index)
    matched_index = str(matched["index"])
    matched_name = matched.get("name", "Unknown")
    await get_client().run_scenario(matched_index)
    return f"Success: Scenario '{matched_name}' [index {matched_index}] triggered."


@app.tool()
async def sprut_get_logs(count: int = 50, level: Optional[str] = None) -> List[Dict[str, Any]]:
    """Get recent system and driver logs from SprutHub.
    
    Args:
        count: Number of log entries to retrieve (default 50).
        level: Optional filter by log level (e.g. ERROR, WARN, INFO).
    """
    logs = await get_client().get_logs(count=count)
    if level:
        lvl = level.upper()
        logs = [l for l in logs if lvl in (l.get("level") or "").upper()]
    return logs


@app.tool()
async def sprut_list_extensions() -> List[Dict[str, Any]]:
    """List installed protocols and extensions (Zigbee, BLE, HomeKit, MQTT, etc.) and their status."""
    return await get_client().list_extensions()


@app.tool()
async def sprut_create_room(name: str) -> Dict[str, Any]:
    """Create a new room in the smart home.
    
    Args:
        name: Name for the new room.
    """
    return await get_client().create_room(name)


@app.tool()
async def sprut_update_room(room_id: int, name: Optional[str] = None) -> str:
    """Update or rename an existing room.
    
    Args:
        room_id: ID of the room to update.
        name: Optional new name for the room.
    """
    await get_client().update_room(room_id=room_id, name=name)
    return f"Success: Room ID {room_id} updated."


@app.tool()
async def sprut_delete_room(room_id: int) -> str:
    """Delete a room from the smart home.
    
    Args:
        room_id: ID of the room to delete.
    """
    await get_client().delete_room(room_id)
    return f"Success: Room ID {room_id} deleted."


@app.tool()
async def sprut_list_catalog(search: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    """List or search device templates in the SprutHub catalog.
    
    Args:
        search: Optional query to search by model or manufacturer (e.g. Aubess, TS000F).
        limit: Max number of templates to return.
    """
    return await get_client().list_catalog(search=search, limit=limit)


@app.tool()
async def sprut_get_catalog_template(
    file_or_model: str,
    store: Optional[str] = None,
    controller: Optional[str] = None,
) -> Dict[str, Any]:
    """Get full device template and definition from catalog.
    
    Args:
        file_or_model: Template file path or model name.
        store: Optional catalog store (default MAIN).
        controller: Optional controller (e.g. zigbee).
    """
    if not store or not controller:
        cats = await get_client().list_catalog(search=file_or_model, limit=10)
        matched = match_catalog_template(cats, file_or_model)
        if not matched:
            raise ValueError(f"Catalog template '{file_or_model}' not found.")

        store = matched.get("store", "MAIN")
        controller = matched.get("controller", "zigbee")
        file_or_model = matched.get("file")

    return await get_client().get_catalog(store=store, controller=controller, file=file_or_model)


@app.tool()
async def sprut_restart_hub() -> str:
    """Restart the SprutHub controller service."""
    await get_client().restart_hub()
    return "Success: SprutHub restart signal sent."


@app.tool()
async def sprut_get_summary(fields: str | None = None) -> dict[str, Any]:
    """Get a comprehensive smart home dashboard summary (hub info, users, room counts, device breakdown, extensions, scenarios).

    Args:
        fields: Optional comma-separated dot-notation field paths to project.
    """
    hub_info, account, rooms, accessories, scenarios, extensions = await asyncio.gather(
        get_client().get_hub_info(),
        get_client().call("account.get", {}),
        get_client().list_rooms(),
        get_client().list_accessories(),
        get_client().list_scenarios(),
        get_client().list_extensions(),
    )
    result = build_summary(hub_info, account, rooms, accessories, scenarios, extensions)
    if fields is not None:
        return project_value(result, parse_fields(fields))
    return result


@app.tool()
async def sprut_diag(log_count: int = 50, log_window_minutes: int = 60) -> dict[str, Any]:
    """Run health diagnostics across hub, extensions, accessories, and recent error logs.

    Args:
        log_count: Number of recent log entries to inspect (default 50).
        log_window_minutes: Time window in minutes for recent ERROR logs (default 60).
    """
    client = get_client()
    hub_info = await client.get_hub_info()
    ext_res, acc_res, log_res = await asyncio.gather(
        client.list_extensions(),
        client.list_accessories(),
        client.get_logs(count=log_count),
        return_exceptions=True,
    )
    payload, _ = evaluate_diagnostics(
        hub_info,
        ext_res,
        acc_res,
        log_res,
        log_window_minutes=log_window_minutes,
    )
    return payload


def main():
    app.run(transport="stdio")


if __name__ == "__main__":
    main()
