"""Pure domain logic shared by CLI and MCP adapters (in-process, no I/O)."""

from collections.abc import Callable
import csv
import io
import json
import time
from typing import Any

CONTROLLABLE_SERVICE_TYPES = frozenset({"Switch", "Lightbulb", "Outlet", "Thermostat", "Fan"})
SWITCH_SERVICE_TYPES = frozenset({"Switch", "Lightbulb", "Outlet"})
IGNORED_CHARACTERISTIC_NAMES = frozenset({"Name", "Identify", "C_Online"})
FORBIDDEN_FIELD_SEGMENTS = frozenset({"__proto__", "prototype", "constructor"})

CATEGORY_DEFINITIONS: tuple[tuple[str, Callable[[set[str], dict[str, Any]], bool], bool], ...] = (
    ("Выключатели и силовые реле", lambda st, a: "Switch" in st, True),
    ("Розетки", lambda st, a: "Outlet" in st, True),
    ("Освещение", lambda st, a: "Lightbulb" in st, True),
    ("Термостаты и климат", lambda st, a: "Thermostat" in st or "Fan" in st, True),
    ("Шторы и электроприводы", lambda st, a: "WindowCovering" in st, False),
    (
        "Датчики климата (T / H / P)",
        lambda st, a: any(t in st for t in ("TemperatureSensor", "HumiditySensor", "C_AtmosphericPressureSensor")),
        False,
    ),
    (
        "Датчики движения и освещенности",
        lambda st, a: any(t in st for t in ("MotionSensor", "LightSensor", "OccupancySensor")),
        False,
    ),
    (
        "Датчики открытия (двери / окна)",
        lambda st, a: any(t in st for t in ("ContactSensor", "DoorSensor")),
        False,
    ),
    (
        "Датчики безопасности (дым / газ / протечка)",
        lambda st, a: any(t in st for t in ("LeakSensor", "SmokeSensor", "C_GasSensor")),
        False,
    ),
    ("Беспроводные выключатели и кнопки", lambda st, a: "StatelessProgrammableSwitch" in st, False),
    ("Сетевые ретрансляторы Zigbee", lambda st, a: "C_Repeater" in st, False),
    ("Охранные системы", lambda st, a: "SecuritySystem" in st, False),
    ("Системный контроллер", lambda st, a: a.get("id") == 1, False),
)


def extract_value(val_dict: Any) -> Any:
    """Extract a scalar value from a SprutHub typed value wrapper dict."""
    if not val_dict or not isinstance(val_dict, dict):
        return val_dict
    for key in ("boolValue", "intValue", "longValue", "doubleValue", "stringValue"):
        if key in val_dict:
            return val_dict[key]
    return val_dict


def is_accessory_turned_on(accessory: dict[str, Any]) -> bool:
    """Return True if an online accessory has any controllable service currently ON."""
    if not accessory.get("online", True):
        return False
    for service in accessory.get("services", []):
        if service.get("type") in CONTROLLABLE_SERVICE_TYPES:
            for char in service.get("characteristics", []):
                ctl = char.get("control", {})
                if ctl.get("type") == "On" and ctl.get("value", {}).get("boolValue") is True:
                    return True
    return False


def summarize_devices(
    accessories: list[dict[str, Any]],
    *,
    room_id: int | None = None,
    search: str | None = None,
    include_empty: bool = False,
) -> list[dict[str, Any]]:
    """Build a compact summary of accessories with their non-meta services and characteristics."""
    query = search.lower() if search else None
    devices: list[dict[str, Any]] = []

    for acc in accessories:
        a_id = acc.get("id")
        a_name = acc.get("name", "Unknown")
        a_room = acc.get("roomId") or acc.get("room")

        if room_id is not None and a_room != room_id:
            continue
        if query and query not in str(a_name).lower():
            continue

        services_summary: list[dict[str, Any]] = []
        for service in acc.get("services", []):
            s_type = service.get("type")
            if s_type == "AccessoryInformation":
                continue

            chars_summary: list[dict[str, Any]] = []
            for char in service.get("characteristics", []):
                ctl = char.get("control", {})
                c_name = ctl.get("type") or ctl.get("name")
                if c_name in IGNORED_CHARACTERISTIC_NAMES:
                    continue
                chars_summary.append({
                    "cId": char.get("cId"),
                    "name": c_name,
                    "value": extract_value(ctl.get("value")),
                    "writeable": ctl.get("write", False),
                })

            if chars_summary:
                services_summary.append({
                    "sId": service.get("sId"),
                    "type": s_type,
                    "characteristics": chars_summary,
                })

        if services_summary or include_empty:
            devices.append({
                "accessory_id": a_id,
                "name": a_name,
                "room_id": a_room,
                "services": services_summary,
            })

    return devices


def find_switch_target(accessory: dict[str, Any], service_id: int | None = None) -> tuple[int, int] | None:
    """Locate (service_id, characteristic_id) for a controllable switch/light/outlet on an accessory."""
    for service in accessory.get("services", []):
        if service_id is not None and service.get("sId") != service_id:
            continue
        if service.get("type") in SWITCH_SERVICE_TYPES:
            for char in service.get("characteristics", []):
                ctl = char.get("control", {})
                if ctl.get("type") == "On" or "boolValue" in ctl.get("value", {}):
                    s_id = service.get("sId")
                    c_id = char.get("cId")
                    if s_id is not None and c_id is not None:
                        return s_id, c_id
    return None


def compute_history_stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute numeric summary statistics (count, min, max, avg, latest, delta) for history records."""
    num_values: list[float] = []
    for record in records:
        val = extract_value(record.get("value"))
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            num_values.append(float(val))

    if not num_values:
        return {}

    return {
        "count": len(num_values),
        "min": min(num_values),
        "max": max(num_values),
        "avg": sum(num_values) / len(num_values),
        "latest": num_values[0],
        "delta": max(num_values) - min(num_values),
    }


def match_catalog_template(catalogs: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    """Find the best matching catalog template by file path or model name."""
    if not catalogs:
        return None
    query_lower = query.lower()
    for item in catalogs:
        file_name = item.get("file", "")
        model_name = (item.get("model") or "").lower()
        if file_name == query or query in file_name or query_lower == model_name:
            return item
    return catalogs[0]


def resolve_room(rooms: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    """Resolve a room by numeric ID or case-insensitive name."""
    target = query.strip()
    if target.isdigit():
        r_id = int(target)
        for room in rooms:
            if room.get("id") == r_id:
                return room
    target_lower = target.lower()
    for room in rooms:
        if (room.get("name") or "").lower() == target_lower:
            return room
    return None


def build_summary(
    hub_info: dict[str, Any],
    account: dict[str, Any],
    rooms: list[dict[str, Any]],
    accessories: list[dict[str, Any]],
    scenarios: list[dict[str, Any]],
    extensions: list[dict[str, Any]],
) -> dict[str, Any]:
    """Aggregate hub, rooms, devices, categories, scenarios, and extensions into a dashboard summary."""
    ver = hub_info.get("version", {}).get("current", {}) if isinstance(hub_info.get("version"), dict) else {}
    plat = hub_info.get("platform", {}) if isinstance(hub_info.get("platform"), dict) else {}
    owner = hub_info.get("owner") or account.get("email") or "Не указан"

    online_accs = sum(1 for a in accessories if a.get("online", True))
    offline_accs = len(accessories) - online_accs
    active_scenarios = sum(1 for s in scenarios if s.get("active"))

    cat_stats: list[dict[str, Any]] = []
    assigned_ids: set[Any] = set()

    for name, matcher, can_be_on in CATEGORY_DEFINITIONS:
        total = 0
        online = 0
        offline = 0
        turned_on = 0

        for acc in accessories:
            aid = acc.get("id")
            if aid in assigned_ids:
                continue

            stypes = {s.get("type") for s in acc.get("services", [])}
            if matcher(stypes, acc):
                assigned_ids.add(aid)
                total += 1
                is_onl = acc.get("online", True)
                if is_onl:
                    online += 1
                else:
                    offline += 1
                if can_be_on and is_accessory_turned_on(acc):
                    turned_on += 1

        if total > 0:
            cat_stats.append({
                "name": name,
                "total": total,
                "online": online,
                "offline": offline,
                "turned_on": turned_on if can_be_on else None,
            })

    remaining = [a for a in accessories if a.get("id") not in assigned_ids]
    if remaining:
        r_online = sum(1 for a in remaining if a.get("online", True))
        cat_stats.append({
            "name": "Прочие устройства",
            "total": len(remaining),
            "online": r_online,
            "offline": len(remaining) - r_online,
            "turned_on": None,
        })

    controllable_count = sum(c["total"] for c in cat_stats if c["turned_on"] is not None)
    turned_on_count = sum(c["turned_on"] for c in cat_stats if c["turned_on"] is not None)

    room_map: dict[Any, dict[str, Any]] = {
        r["id"]: {"room": r, "devices": [], "online_count": 0, "offline_count": 0, "on_count": 0}
        for r in rooms
    }
    unassigned: list[dict[str, Any]] = []

    for acc in accessories:
        rid = acc.get("roomId") or acc.get("room")
        is_onl = acc.get("online", True)
        is_on = is_accessory_turned_on(acc)

        if rid in room_map:
            room_map[rid]["devices"].append(acc)
            if is_onl:
                room_map[rid]["online_count"] += 1
            else:
                room_map[rid]["offline_count"] += 1
            if is_on:
                room_map[rid]["on_count"] += 1
        else:
            unassigned.append(acc)

    rooms_summary = [
        {
            "id": rid,
            "name": rdata["room"].get("name"),
            "online": rdata["online_count"],
            "turned_on": rdata["on_count"],
            "offline": rdata["offline_count"],
            "total": len(rdata["devices"]),
            "sensors": [s.get("label") for s in rdata["room"].get("sensors", []) if s.get("label")],
        }
        for rid, rdata in sorted(room_map.items())
    ]

    unassigned_online = sum(1 for a in unassigned if a.get("online", True))
    unassigned_summary = {
        "total": len(unassigned),
        "online": unassigned_online,
        "offline": len(unassigned) - unassigned_online,
    }

    extensions_summary = [
        {
            "id": e.get("id"),
            "name": e.get("name"),
            "type": e.get("type"),
            "bundle_type": e.get("bundleType"),
            "state": e.get("state"),
            "enabled": e.get("enabled"),
            "child_count": e.get("childCount", 0),
        }
        for e in extensions
    ]

    return {
        "hub": {
            "name": hub_info.get("name"),
            "model": hub_info.get("model"),
            "serial": hub_info.get("serial"),
            "owner": owner,
            "online": hub_info.get("online"),
            "version": ver.get("version"),
            "revision": ver.get("revision"),
            "platform": f"{plat.get('manufacturer', '')} {plat.get('model', '')}".strip(),
        },
        "stats": {
            "rooms_total": len(rooms),
            "accessories_total": len(accessories),
            "accessories_online": online_accs,
            "accessories_offline": offline_accs,
            "controllable_total": controllable_count,
            "turned_on_now": turned_on_count,
            "scenarios_total": len(scenarios),
            "scenarios_active": active_scenarios,
            "extensions_total": len(extensions),
        },
        "categories": cat_stats,
        "rooms": rooms_summary,
        "unassigned": unassigned_summary,
        "extensions": extensions_summary,
    }


def group_diag_issues(raw_issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group diagnostic issues by (code, component, severity, actionable_fix) with up to 5 sample targets."""
    grouped: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for item in raw_issues:
        key = (item["code"], item["component"], item["severity"], item["actionable_fix"])
        entry = grouped.get(key)
        if entry is None:
            entry = {
                "code": item["code"],
                "component": item["component"],
                "severity": item["severity"],
                "count": 0,
                "targets": [],
                "cause": item["cause"],
                "actionable_fix": item["actionable_fix"],
            }
            grouped[key] = entry
        entry["count"] += 1
        target = item.get("target")
        if target and len(entry["targets"]) < 5:
            entry["targets"].append(target)

    out: list[dict[str, Any]] = []
    for entry in grouped.values():
        entry["targets_truncated"] = max(0, entry["count"] - len(entry["targets"]))
        out.append(entry)
    return out


def evaluate_diagnostics(
    hub_info: dict[str, Any],
    ext_res: Any,
    acc_res: Any,
    log_res: Any,
    *,
    log_window_minutes: int = 60,
    now_ms: float | None = None,
) -> tuple[dict[str, Any], int]:
    """Evaluate hub, extensions, accessories, and logs into a (diag_payload, exit_code) pair."""
    raw_issues: list[dict[str, Any]] = []
    ver_cur = hub_info.get("version", {}).get("current", {}) if isinstance(hub_info.get("version"), dict) else {}
    hub_online = hub_info.get("online") if isinstance(hub_info, dict) else None
    hub_summary = {
        "name": hub_info.get("name") if isinstance(hub_info, dict) else None,
        "model": hub_info.get("model") if isinstance(hub_info, dict) else None,
        "serial": hub_info.get("serial") if isinstance(hub_info, dict) else None,
        "online": hub_online,
        "version": ver_cur.get("version") or (hub_info.get("version") if isinstance(hub_info.get("version"), str) else None),
    }

    if not hub_info or hub_online is False:
        raw_issues.append({
            "code": "HUB_OFFLINE",
            "component": "hub",
            "severity": "crit",
            "target": hub_summary.get("name") or hub_summary.get("serial") or "hub",
            "cause": "Hub reported offline or empty hub.list response.",
            "actionable_fix": "Check power/network connectivity of the SprutHub controller.",
        })

    extensions_degraded: int | None = None
    if isinstance(ext_res, list):
        extensions_degraded = 0
        for e in ext_res:
            if not e.get("enabled", True):
                continue
            if e.get("state") != "LOADED" or e.get("online") is False:
                extensions_degraded += 1
                btype = e.get("bundleType") or "OTHER"
                sev = "crit" if btype == "CONTROLLER" else "warn"
                raw_issues.append({
                    "code": "EXTENSION_DEGRADED",
                    "component": f"extension:{btype.lower()}",
                    "severity": sev,
                    "target": e.get("name") or str(e.get("id")),
                    "cause": f"Extension state={e.get('state')}, online={e.get('online')}.",
                    "actionable_fix": "Inspect extension status or restart the affected controller/bridge.",
                })

    accessories_total: int | None = None
    accessories_online: int | None = None
    accessories_offline: int | None = None
    if isinstance(acc_res, list):
        accessories_total = len(acc_res)
        accessories_offline = sum(1 for a in acc_res if a.get("online") is False)
        accessories_online = accessories_total - accessories_offline
        if accessories_offline > 0:
            sev = "crit" if (accessories_total > 0 and accessories_offline == accessories_total) else "warn"
            for a in acc_res:
                if a.get("online") is False:
                    raw_issues.append({
                        "code": "ACCESSORY_OFFLINE",
                        "component": "accessory",
                        "severity": sev,
                        "target": f"{a.get('name') or 'Accessory'} (#{a.get('id')})",
                        "cause": "Accessory reported online=false.",
                        "actionable_fix": "Check device power, battery, or Zigbee/BLE range.",
                    })

    recent_errors: int | None = None
    if isinstance(log_res, list):
        recent_errors = 0
        cur_ms = now_ms if now_ms is not None else time.time() * 1000.0
        window_ms = log_window_minutes * 60 * 1000.0
        for entry in log_res:
            lvl = (entry.get("level") or "").upper()
            ts = entry.get("time") or 0
            if "ERROR" in lvl and ts > 0 and (cur_ms - ts) <= window_ms:
                recent_errors += 1
                path = entry.get("path") or "unknown"
                raw_issues.append({
                    "code": "LOG_ERROR",
                    "component": path,
                    "severity": "warn",
                    "target": (entry.get("message") or "").strip()[:80] or path,
                    "cause": f"Recent ERROR log in {path} within last {log_window_minutes}m.",
                    "actionable_fix": f"Inspect logs with `spruttool logs --level ERROR --search \"{path}\"`.",
                })

    issues = group_diag_issues(raw_issues)
    if any(i["severity"] == "crit" for i in issues):
        status, exit_code = "crit", 12
    elif any(i["severity"] == "warn" for i in issues):
        status, exit_code = "warn", 1
    else:
        status, exit_code = "ok", 0

    payload = {
        "status": status,
        "hub": hub_summary,
        "counts": {
            "accessories_total": accessories_total,
            "accessories_online": accessories_online,
            "accessories_offline": accessories_offline,
            "extensions_degraded": extensions_degraded,
            "recent_errors": recent_errors,
        },
        "issues": issues,
    }
    return payload, exit_code


def _accessory_room_id(accessory: dict[str, Any]) -> Any:
    room_id = accessory.get("roomId")
    return room_id if room_id is not None else accessory.get("room")


def resolve_accessory(
    accessories: list[dict[str, Any]],
    query: str,
    *,
    room_id: int | None = None,
) -> dict[str, Any]:
    """Resolve an accessory by numeric ID, exact case-insensitive name, or unique substring."""
    candidates = [a for a in accessories if room_id is None or _accessory_room_id(a) == room_id]
    target = query.strip()

    if target.isdigit():
        a_id = int(target)
        for acc in candidates:
            if acc.get("id") == a_id:
                return acc

    target_lower = target.lower()
    if target_lower:
        exact = [a for a in candidates if str(a.get("name") or "").lower() == target_lower]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            matches = ", ".join(f"{a.get('name', 'Unknown')} (#{a.get('id')})" for a in exact)
            raise ValueError(f"Ambiguous accessory '{query}'. Matches: {matches}")

        partial = [a for a in candidates if target_lower in str(a.get("name") or "").lower()]
        if len(partial) == 1:
            return partial[0]
        if len(partial) > 1:
            matches = ", ".join(f"{a.get('name', 'Unknown')} (#{a.get('id')})" for a in partial)
            raise ValueError(f"Ambiguous accessory '{query}'. Matches: {matches}")

    raise LookupError(f"Accessory '{query}' not found.")


def resolve_scenario(scenarios: list[dict[str, Any]], query: str) -> dict[str, Any]:
    """Resolve a scenario by exact str(index), exact case-insensitive name, or unique substring."""
    target = query.strip()

    if target:
        for sc in scenarios:
            if sc.get("index") is not None and str(sc.get("index")) == target:
                return sc

        target_lower = target.lower()
        exact = [s for s in scenarios if str(s.get("name") or "").lower() == target_lower]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            matches = ", ".join(f"{s.get('name', 'Unknown')} ({s.get('index')})" for s in exact)
            raise ValueError(f"Ambiguous scenario '{query}'. Matches: {matches}")

        partial = [s for s in scenarios if target_lower in str(s.get("name") or "").lower()]
        if len(partial) == 1:
            return partial[0]
        if len(partial) > 1:
            matches = ", ".join(f"{s.get('name', 'Unknown')} ({s.get('index')})" for s in partial)
            raise ValueError(f"Ambiguous scenario '{query}'. Matches: {matches}")

    raise LookupError(f"Scenario '{query}' not found.")


def find_room_switch_targets(
    accessories: list[dict[str, Any]],
    room_id: int,
) -> list[tuple[int, int, int, str]]:
    """Return (accessory_id, service_id, characteristic_id, accessory_name) for switchable devices in a room."""
    targets: list[tuple[int, int, int, str]] = []
    for acc in accessories:
        if _accessory_room_id(acc) != room_id:
            continue
        a_id = acc.get("id")
        if a_id is None:
            continue
        switch_target = find_switch_target(acc)
        if switch_target is not None:
            s_id, c_id = switch_target
            targets.append((int(a_id), s_id, c_id, str(acc.get("name") or "Unknown")))
    return targets


def format_history_csv(records: list[dict[str, Any]]) -> str:
    """Format history records as CSV with header id,timestamp,value."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["id", "timestamp", "value"])
    for r in records:
        writer.writerow([r.get("id"), r.get("timestamp"), extract_value(r.get("value"))])
    return buf.getvalue()


def format_history_jsonl(records: list[dict[str, Any]]) -> str:
    """Format history records as JSON Lines with id, timestamp, and extracted value."""
    lines = [
        json.dumps(
            {
                "id": r.get("id"),
                "timestamp": r.get("timestamp"),
                "value": extract_value(r.get("value")),
            },
            ensure_ascii=False,
        )
        for r in records
    ]
    return "\n".join(lines)


def parse_fields(raw_fields: str | None) -> list[str] | None:
    """Parse and validate a comma-separated list of dot-notation field paths."""
    if raw_fields is None:
        return None
    if not raw_fields.strip():
        raise ValueError("--fields must not be empty.")
    paths: list[str] = []
    for part in raw_fields.split(","):
        path = part.strip()
        if not path:
            raise ValueError("--fields contains an empty field path.")
        for seg in path.split("."):
            if not seg or seg in FORBIDDEN_FIELD_SEGMENTS:
                raise ValueError(f"Invalid or forbidden field segment: '{seg}'.")
        paths.append(path)
    return paths


def _project_dict(obj: dict[str, Any], paths: list[str]) -> dict[str, Any]:
    # Parent-winner: drop paths whose strict ancestor prefix is already selected.
    sorted_paths = sorted(set(paths), key=lambda p: (len(p.split(".")), p))
    effective: list[str] = []
    effective_set: set[str] = set()
    for path in sorted_paths:
        parts = path.split(".")
        if any(".".join(parts[:i]) in effective_set for i in range(1, len(parts))):
            continue
        effective.append(path)
        effective_set.add(path)

    result: dict[str, Any] = {}
    for path in effective:
        parts = path.split(".")
        src: Any = obj
        found = True
        for seg in parts:
            if isinstance(src, dict) and seg in src:
                src = src[seg]
            else:
                found = False
                break
        if not found:
            continue
        dst = result
        for seg in parts[:-1]:
            if seg not in dst or not isinstance(dst[seg], dict):
                dst[seg] = {}
            dst = dst[seg]
        dst[parts[-1]] = src
    return result


def project_value(data: Any, paths: list[str] | None) -> Any:
    """Project a dict or list of dicts to the selected dot-notation field paths."""
    if not paths:
        return data
    if isinstance(data, list):
        return [_project_dict(item, paths) if isinstance(item, dict) else item for item in data]
    if isinstance(data, dict):
        return _project_dict(data, paths)
    return data
