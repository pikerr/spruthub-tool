#!/usr/bin/env python3
"""SprutHub CLI: Lightweight command-line utility for SprutHub smart home control."""

import argparse
import asyncio
from datetime import datetime
import importlib.metadata
import json
import os
import sys
import time
from pathlib import Path
from typing import Any
import unicodedata

# Add current folder to path
BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from spruthub_client import SprutHubClient, load_config, normalize_ws_url

DEFAULT_TIMEOUT = 30.0
FORBIDDEN_FIELD_SEGMENTS = frozenset({"__proto__", "prototype", "constructor"})

MUTATING_COMMANDS = frozenset({
    "install",
    "install-mcp",
    "skill install",
    "switch",
    "set",
    "scenario run",
    "restart",
    "room create",
    "room rename",
    "room delete",
})

LOCAL_COMMANDS = frozenset({
    "install",
    "install-mcp",
    "skill show",
    "skill install",
    "schema",
})

PROJECTION_FIELDS: dict[str, list[str]] = {
    "summary": ["hub", "hub.name", "hub.model", "hub.serial", "hub.online", "hub.version", "stats", "categories", "rooms", "extensions"],
    "rooms": ["id", "name", "sensors"],
    "devices": ["accessory_id", "name", "room_id", "services"],
    "scenarios": ["index", "name", "active", "rooms"],
    "logs": ["time", "level", "path", "message"],
    "extensions": ["id", "name", "type", "bundleType", "state", "enabled", "online", "childCount"],
    "diag": ["status", "hub", "counts", "issues"],
}

AUTH_ERROR_MARKERS = ("auth", "token", "unauthorized", "forbidden", "invalid password", "login")


class CliError(Exception):
    """Structured CLI error mapped to an explicit exit code."""

    def __init__(self, code: str, exit_code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code
        self.message = message


def _get_package_version() -> str:
    try:
        return importlib.metadata.version("spruthubctl")
    except importlib.metadata.PackageNotFoundError:
        return "0.0.0"


def _resolve_json_mode(args: argparse.Namespace) -> bool:
    if getattr(args, "text", False):
        return False
    if getattr(args, "json", False):
        return True
    return not sys.stdout.isatty()


def _parse_fields(raw_fields: str | None) -> list[str] | None:
    if raw_fields is None:
        return None
    if not raw_fields.strip():
        raise CliError("validation_error", 2, "--fields must not be empty.")
    paths: list[str] = []
    for part in raw_fields.split(","):
        path = part.strip()
        if not path:
            raise CliError("validation_error", 2, "--fields contains an empty field path.")
        segments = path.split(".")
        for seg in segments:
            if not seg or seg in FORBIDDEN_FIELD_SEGMENTS:
                raise CliError("validation_error", 2, f"Invalid or forbidden field segment: '{seg}'.")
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


def _project_value(data: Any, paths: list[str] | None) -> Any:
    if not paths:
        return data
    if isinstance(data, list):
        return [_project_dict(item, paths) if isinstance(item, dict) else item for item in data]
    if isinstance(data, dict):
        return _project_dict(data, paths)
    return data


def _emit_json(data: Any, args: argparse.Namespace) -> None:
    paths = _parse_fields(getattr(args, "fields", None))
    projected = _project_value(data, paths)
    print(json.dumps(projected, indent=2, ensure_ascii=False))


def _emit_error(code: str, exit_code: int, message: str, json_mode: bool) -> None:
    if json_mode:
        print(
            json.dumps(
                {"error": {"code": code, "exit_code": exit_code, "message": message}},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
    else:
        print(f"Error: {message}", file=sys.stderr)


def classify_error(exc: BaseException, mutates: bool = False) -> tuple[str, int, str]:
    """Map an exception to (symbolic_code, exit_code, message)."""
    if isinstance(exc, CliError):
        return exc.code, exc.exit_code, exc.message
    if isinstance(exc, KeyboardInterrupt):
        return "cancelled", 130, "Operation cancelled by user."
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        if mutates:
            return "outcome_unknown", 14, "Mutation timed out; outcome is unknown. Do not blindly retry."
        return "timeout", 9, f"Request timed out: {exc or f'{int(DEFAULT_TIMEOUT)}s'}"
    if isinstance(exc, json.JSONDecodeError):
        return "invalid_response", 13, f"Invalid JSON response: {exc}"
    if isinstance(exc, OSError):
        if mutates:
            return "outcome_unknown", 14, f"Network error during mutation; outcome is unknown: {exc}"
        return "network_error", 10, f"Network error: {exc}"
    if isinstance(exc, RuntimeError):
        msg = str(exc)
        low = msg.lower()
        if "connection lost" in low or "connection closed" in low or "not connected" in low:
            if mutates:
                return "outcome_unknown", 14, f"Connection lost during mutation; outcome is unknown: {msg}"
            return "network_error", 10, msg
        if any(m in low for m in AUTH_ERROR_MARKERS):
            return "authentication_error", 4, msg
        return "provider_error", 11, msg
    return "generic_failure", 1, str(exc) or exc.__class__.__name__


def _get_command_key(args: argparse.Namespace) -> str:
    cmd = getattr(args, "command", "") or ""
    if cmd == "doctor":
        return "diag"
    for attr in ("scenario_action", "room_action", "catalog_action", "skill_action"):
        sub = getattr(args, attr, None)
        if sub:
            return f"{cmd} {sub}"
    return cmd


def _vis_len(s: Any) -> int:
    w = 0
    for ch in str(s):
        if ch in ("🟢", "🔴", "⚪", "⚡") or unicodedata.east_asian_width(ch) in ("W", "F"):
            w += 2
        else:
            w += 1
    return w


def _pad(s: Any, target_width: int, align: str = "left") -> str:
    s_str = str(s) if s is not None else ""
    vw = _vis_len(s_str)
    sp = max(0, target_width - vw)
    if align == "right":
        return " " * sp + s_str
    return s_str + " " * sp


def _extract_val(val_dict: Any) -> Any:
    if not val_dict or not isinstance(val_dict, dict):
        return val_dict
    for k in ("boolValue", "intValue", "longValue", "doubleValue", "stringValue"):
        if k in val_dict:
            return val_dict[k]
    return val_dict


def get_client() -> SprutHubClient:
    try:
        config = load_config()
    except json.JSONDecodeError as e:
        raise CliError("configuration_error", 3, f"Invalid config.json: {e}") from e
    token = config.get("token")
    if not token:
        raise CliError(
            "configuration_error",
            3,
            "SprutHub token (local password) not found. Set SPRUTHUBCTL_TOKEN / SPRUTHUB_TOKEN or save in ~/.config/spruthubctl/config.json",
        )

    return SprutHubClient(
        ws_url=config.get("ws_url", "ws://127.0.0.1/spruthub"),
        token=token,
        serial=config.get("serial"),
        cid=config.get("cid"),
        request_timeout=float(config.get("timeout", 20.0)),
    )


async def cmd_info(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        info = await client.get_hub_info()
        if _resolve_json_mode(args):
            _emit_json(info, args)
            return

        print(f"Hub: {info.get('name')} (Model: {info.get('model')})")
        print(f"Serial: {info.get('serial')}")
        print(f"Online: {info.get('online')}")
        ver = info.get("version", {}).get("current", {}).get("version") or info.get("version")
        print(f"Version: {ver}")
    finally:
        await client.close()


async def cmd_summary(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        hub_info, account, rooms, accessories, scenarios, extensions = await asyncio.gather(
            client.get_hub_info(),
            client.call("account.get", {}),
            client.list_rooms(),
            client.list_accessories(),
            client.list_scenarios(),
            client.list_extensions(),
        )

        ver = hub_info.get("version", {}).get("current", {})
        plat = hub_info.get("platform", {})
        owner = hub_info.get("owner") or account.get("email") or "Не указан"

        online_accs = sum(1 for a in accessories if a.get("online", True))
        offline_accs = len(accessories) - online_accs
        active_scenarios = sum(1 for s in scenarios if s.get("active"))

        # Category definitions
        cat_defs = [
            ("Выключатели и силовые реле", lambda st, a: "Switch" in st, True),
            ("Розетки", lambda st, a: "Outlet" in st, True),
            ("Освещение", lambda st, a: "Lightbulb" in st, True),
            ("Термостаты и климат", lambda st, a: "Thermostat" in st or "Fan" in st, True),
            ("Шторы и электроприводы", lambda st, a: "WindowCovering" in st, False),
            ("Датчики климата (T / H / P)", lambda st, a: any(t in st for t in ("TemperatureSensor", "HumiditySensor", "C_AtmosphericPressureSensor")), False),
            ("Датчики движения и освещенности", lambda st, a: any(t in st for t in ("MotionSensor", "LightSensor", "OccupancySensor")), False),
            ("Датчики открытия (двери / окна)", lambda st, a: any(t in st for t in ("ContactSensor", "DoorSensor")), False),
            ("Датчики безопасности (дым / газ / протечка)", lambda st, a: any(t in st for t in ("LeakSensor", "SmokeSensor", "C_GasSensor")), False),
            ("Беспроводные выключатели и кнопки", lambda st, a: "StatelessProgrammableSwitch" in st, False),
            ("Сетевые ретрансляторы Zigbee", lambda st, a: "C_Repeater" in st, False),
            ("Охранные системы", lambda st, a: "SecuritySystem" in st, False),
            ("Системный контроллер", lambda st, a: a.get("id") == 1, False),
        ]

        cat_stats = []
        assigned_ids = set()

        for name, matcher, can_be_on in cat_defs:
            total = 0
            online = 0
            offline = 0
            turned_on = 0

            for a in accessories:
                aid = a.get("id")
                if aid in assigned_ids:
                    continue

                stypes = {s.get("type") for s in a.get("services", [])}
                if matcher(stypes, a):
                    assigned_ids.add(aid)
                    total += 1
                    is_onl = a.get("online", True)
                    if is_onl:
                        online += 1
                    else:
                        offline += 1

                    if can_be_on and is_onl:
                        is_on = False
                        for s in a.get("services", []):
                            if s.get("type") in ("Switch", "Lightbulb", "Outlet", "Thermostat", "Fan"):
                                for c in s.get("characteristics", []):
                                    ctl = c.get("control", {})
                                    if ctl.get("type") == "On" and ctl.get("value", {}).get("boolValue") is True:
                                        is_on = True
                        if is_on:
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

        room_map = {r["id"]: {"room": r, "devices": [], "online_count": 0, "offline_count": 0, "on_count": 0} for r in rooms}
        unassigned = []

        for a in accessories:
            rid = a.get("roomId") or a.get("room")
            is_onl = a.get("online", True)
            is_on = False
            if is_onl:
                for s in a.get("services", []):
                    if s.get("type") in ("Switch", "Lightbulb", "Outlet", "Thermostat", "Fan"):
                        for c in s.get("characteristics", []):
                            ctl = c.get("control", {})
                            if ctl.get("type") == "On" and ctl.get("value", {}).get("boolValue") is True:
                                is_on = True

            if rid in room_map:
                room_map[rid]["devices"].append(a)
                if is_onl:
                    room_map[rid]["online_count"] += 1
                else:
                    room_map[rid]["offline_count"] += 1
                if is_on:
                    room_map[rid]["on_count"] += 1
            else:
                unassigned.append(a)

        if _resolve_json_mode(args):
            out = {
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
                "rooms": [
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
                ],
                "extensions": extensions,
            }
            _emit_json(out, args)
            return

        print("==========================================================================================")
        print("                            СПРУТХАБ: СВОДНЫЙ ОТЧЕТ (SUMMARY)                             ")
        print("==========================================================================================")
        print(f"Контроллер: {hub_info.get('name')} (Sprut.hub {hub_info.get('model')}) | Владелец: {owner}")
        print(f"Серийный №: {hub_info.get('serial')} | Платформа: {plat.get('manufacturer')} {plat.get('model')} (MAC: {plat.get('mac')})")
        print(f"Версия ПО:  v{ver.get('version')} (rev {ver.get('revision')}, template {ver.get('template')}, ветка {hub_info.get('version', {}).get('branch')}) | Java: JDK {plat.get('jdk')}")
        print(f"Статус:     {'🟢 ОНЛАЙН' if hub_info.get('online') else '🔴 ОФЛАЙН'} | Язык: {hub_info.get('lang')}")
        print("------------------------------------------------------------------------------------------")
        print("ОБЩАЯ СТАТИСТИКА:")
        print(f"  • Комнат:         {len(rooms)}")
        print(f"  • Аксессуаров:    {len(accessories)} (в сети: {online_accs}, офлайн: {offline_accs})")
        print(f"  • Управляемых:    {controllable_count} (включено прямо сейчас: {turned_on_count})")
        print(f"  • Сценариев:      {len(scenarios)} (активных: {active_scenarios}, выключенных: {len(scenarios) - active_scenarios})")
        print(f"  • Расширений:     {len(extensions)} (контроллеры, мосты, службы уведомлений)")
        print("------------------------------------------------------------------------------------------")
        print("УСТРОЙСТВА ПО КАТЕГОРИЯМ:")
        print(f"  {_pad('Категория', 42)} | {_pad('🟢 В сети', 11)} | {_pad('⚡ Вкл', 8)} | {_pad('🔴 Офлайн', 11)} | {_pad('Всего', 6)}")
        print("  " + "-" * 88)
        for c in cat_stats:
            on_disp = str(c["turned_on"]) if c["turned_on"] is not None else "-"
            print(f"  {_pad(c['name'], 42)} | {_pad(c['online'], 11)} | {_pad(on_disp, 8)} | {_pad(c['offline'], 11)} | {_pad(c['total'], 6)}")
        print("------------------------------------------------------------------------------------------")
        print("КОНТРОЛЛЕРЫ И РАСШИРЕНИЯ:")
        by_type: dict[str, list[dict[str, Any]]] = {}
        for e in extensions:
            btype = e.get("bundleType") or "OTHER"
            by_type.setdefault(btype, []).append(e)

        type_labels = {
            "CONTROLLER": "Протокольные контроллеры",
            "BRIDGE": "Мосты интеграций",
            "NOTIFICATION": "Службы уведомлений",
            "PLUGIN": "Плагины и сервисы",
        }
        for btype, elist in by_type.items():
            print(f"  [{type_labels.get(btype, btype)}]")
            for e in elist:
                status_icon = "🟢" if e.get("state") == "LOADED" else ("⚪" if not e.get("enabled") else "🔴")
                child_str = f"{e.get('childCount', 0)} устройств" if "childCount" in e else ""
                version_str = ""
                for sp in e.get("spaces", []):
                    h = sp.get("label", {}).get("header", "")
                    if "v" in h:
                        version_str = h.split()[-1]
                        break
                ver_disp = f"({version_str})" if version_str else ""
                print(f"    {status_icon} {e.get('name'):<20} | Тип: {e.get('type'):<10} {ver_disp:<10} | {e.get('state'):<10} | {child_str}")
        print("------------------------------------------------------------------------------------------")
        print("КОМНАТЫ И РАСПРЕДЕЛЕНИЕ УСТРОЙСТВ:")
        print(f"  {_pad('ID', 4)} | {_pad('Комната', 20)} | {_pad('🟢 В сети', 11)} | {_pad('⚡ Вкл', 8)} | {_pad('🔴 Офлайн', 11)} | {_pad('Всего', 6)} | Сенсоры")
        print("  " + "-" * 92)
        for rid, rdata in sorted(room_map.items()):
            r = rdata["room"]
            dev_total = len(rdata["devices"])
            onl_cnt = rdata["online_count"]
            on_cnt = rdata["on_count"]
            off_cnt = rdata["offline_count"]
            sensors = [s.get("label") for s in r.get("sensors", []) if s.get("label")]
            sensors_str = ", ".join(sensors[:3]) if sensors else "-"
            if len(sensors) > 3:
                sensors_str += f" (+{len(sensors)-3})"
            print(f"  {_pad(rid, 4)} | {_pad(r.get('name'), 20)} | {_pad(onl_cnt, 11)} | {_pad(on_cnt, 8)} | {_pad(off_cnt, 11)} | {_pad(dev_total, 6)} | {sensors_str}")

        if unassigned:
            u_onl = sum(1 for a in unassigned if a.get("online", True))
            u_off = len(unassigned) - u_onl
            print(f"  {_pad('--', 4)} | {_pad('Без комнаты', 20)} | {_pad(u_onl, 11)} | {_pad('-', 8)} | {_pad(u_off, 11)} | {_pad(len(unassigned), 6)} | -")
        print("==========================================================================================")
    finally:
        await client.close()


async def cmd_rooms(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        rooms = await client.list_rooms()
        if _resolve_json_mode(args):
            _emit_json(rooms, args)
            return

        print(f"Rooms ({len(rooms)}):")
        for r in rooms:
            sensors = [s.get("label") for s in r.get("sensors", []) if s.get("label")]
            sensors_str = f" [Sensors: {', '.join(sensors)}]" if sensors else ""
            print(f"  ID {r.get('id'):<4} | {r.get('name')}{sensors_str}")
    finally:
        await client.close()


async def cmd_devices(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        accessories = await client.list_accessories()
        results = []

        for a in accessories:
            a_id = a.get("id")
            a_name = a.get("name", "Unknown")
            a_room = a.get("roomId") or a.get("room")

            if args.room is not None and a_room != args.room:
                continue

            if args.search:
                q = args.search.lower()
                if q not in a_name.lower():
                    continue

            services_summary = []
            for s in a.get("services", []):
                s_type = s.get("type")
                if s_type == "AccessoryInformation":
                    continue

                chars_summary = []
                for c in s.get("characteristics", []):
                    ctl = c.get("control", {})
                    c_name = ctl.get("type") or ctl.get("name")
                    if c_name in ("Name", "Identify", "C_Online"):
                        continue
                    val = _extract_val(ctl.get("value"))
                    chars_summary.append({
                        "cId": c.get("cId"),
                        "name": c_name,
                        "value": val,
                    })

                if chars_summary:
                    services_summary.append({
                        "sId": s.get("sId"),
                        "type": s_type,
                        "characteristics": chars_summary,
                    })

            if services_summary:
                results.append({
                    "accessory_id": a_id,
                    "name": a_name,
                    "room_id": a_room,
                    "services": services_summary,
                })

        if _resolve_json_mode(args):
            _emit_json(results, args)
            return

        print(f"Controllable Devices ({len(results)}):")
        for dev in results:
            chars = []
            for s in dev["services"]:
                for c in s["characteristics"]:
                    chars.append(f"{c['name']}={c['value']}")
            status = f" ({', '.join(chars)})" if chars else ""
            print(f"  ID {dev['accessory_id']:<5} | [Room {dev['room_id']}] {dev['name']}{status}")
    finally:
        await client.close()


async def cmd_device(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        acc = await client.get_accessory(args.accessory_id)
        _emit_json(acc, args)
    finally:
        await client.close()


async def cmd_switch(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        acc = await client.get_accessory(args.accessory_id)
        target_sid = None
        target_cid = None

        for s in acc.get("services", []):
            if args.service is not None and s.get("sId") != args.service:
                continue
            if s.get("type") in ("Switch", "Lightbulb", "Outlet"):
                for c in s.get("characteristics", []):
                    ctl = c.get("control", {})
                    if ctl.get("type") == "On" or "boolValue" in ctl.get("value", {}):
                        target_sid = s.get("sId")
                        target_cid = c.get("cId")
                        break
                if target_sid:
                    break

        if target_sid is None or target_cid is None:
            raise CliError("not_found", 6, f"Controllable switch not found on accessory {args.accessory_id}")

        is_on = args.state.lower() in ("on", "true", "1")
        await client.update_characteristic(
            a_id=args.accessory_id,
            s_id=target_sid,
            c_id=target_cid,
            value=is_on,
        )
        if _resolve_json_mode(args):
            _emit_json(
                {
                    "ok": True,
                    "action": "switch",
                    "accessory_id": args.accessory_id,
                    "service_id": target_sid,
                    "characteristic_id": target_cid,
                    "value": is_on,
                },
                args,
            )
            return
        status_text = "ON" if is_on else "OFF"
        print(f"Success: Accessory {args.accessory_id} set to {status_text}")
    finally:
        await client.close()


async def cmd_set(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        # Parse value type
        val_raw = args.value
        val: Any
        if val_raw.lower() in ("true", "false"):
            val = val_raw.lower() == "true"
        elif val_raw.isdigit():
            val = int(val_raw)
        else:
            try:
                val = float(val_raw)
            except ValueError:
                val = val_raw

        await client.update_characteristic(
            a_id=args.accessory_id,
            s_id=args.service_id,
            c_id=args.characteristic_id,
            value=val,
        )
        if _resolve_json_mode(args):
            _emit_json(
                {
                    "ok": True,
                    "action": "set",
                    "accessory_id": args.accessory_id,
                    "service_id": args.service_id,
                    "characteristic_id": args.characteristic_id,
                    "value": val,
                },
                args,
            )
            return
        print(f"Success: Accessory {args.accessory_id} [{args.service_id}.{args.characteristic_id}] = {val}")
    finally:
        await client.close()


async def cmd_history(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        a_id = args.accessory_id
        acc = await client.get_accessory(a_id)

        # Build list of available characteristics
        telemetry_chars = []
        for s in acc.get("services", []):
            sid = s.get("sId")
            sname = s.get("name") or s.get("type", "")
            for c in s.get("characteristics", []):
                cid = c.get("cId")
                ctl = c.get("control", {})
                cname = ctl.get("name") or ctl.get("type", "")
                ctype = ctl.get("type", "")
                if ctype in (
                    "Identify",
                    "Name",
                    "C_Online",
                    "C_Room",
                    "SerialNumber",
                    "Manufacturer",
                    "Model",
                    "FirmwareRevision",
                    "C_CatalogId",
                ):
                    continue
                val = _extract_val(ctl.get("value"))
                telemetry_chars.append({
                    "sId": sid,
                    "cId": cid,
                    "sName": sname,
                    "cName": cname,
                    "type": ctype,
                    "current": val,
                })

        target_sid = args.service
        target_cid = None

        if args.characteristic:
            query = str(args.characteristic).strip().lower()
            if "." in query and all(part.isdigit() for part in query.split(".", 1)):
                parts = query.split(".", 1)
                target_sid = int(parts[0])
                target_cid = int(parts[1])
            elif query.isdigit():
                target_cid = int(query)
            else:
                matches = [
                    tc
                    for tc in telemetry_chars
                    if query in tc["sName"].lower()
                    or query in tc["cName"].lower()
                    or query in tc["type"].lower()
                ]
                if len(matches) == 1:
                    target_sid = matches[0]["sId"]
                    target_cid = matches[0]["cId"]
                elif len(matches) > 1:
                    exact = [
                        tc
                        for tc in matches
                        if query == tc["sName"].lower() or query == tc["cName"].lower()
                    ]
                    if len(exact) == 1:
                        target_sid = exact[0]["sId"]
                        target_cid = exact[0]["cId"]
                    else:
                        matches_desc = ", ".join(
                            f"{m['sName']}/{m['cName']} (sId={m['sId']}, cId={m['cId']})" for m in matches
                        )
                        raise CliError("validation_error", 2, f"Ambiguous characteristic '{args.characteristic}'. Matches: {matches_desc}")
                else:
                    raise CliError("not_found", 6, f"Characteristic '{args.characteristic}' not found on accessory {a_id}.")
        else:
            if len(telemetry_chars) == 1:
                target_sid = telemetry_chars[0]["sId"]
                target_cid = telemetry_chars[0]["cId"]
            else:
                acc_name = acc.get("name") or "Accessory"
                if _resolve_json_mode(args):
                    _emit_json(
                        {"accessory_id": a_id, "name": acc_name, "characteristics": telemetry_chars},
                        args,
                    )
                    return
                print(f"Accessory {a_id} ({acc_name}) has {len(telemetry_chars)} measurable characteristics:")
                for tc in telemetry_chars:
                    curr_val = f" = {tc['current']}" if tc["current"] is not None else ""
                    print(f"  - sId={tc['sId']:<2} cId={tc['cId']:<2} | {tc['sName']:<15} | {tc['cName']} ({tc['type']}){curr_val}")
                print(f"\nSpecify characteristic by name or cId:\n  spruthub-cli history {a_id} <name_or_cId> [--days 7]")
                return

        # Fetch history
        if args.days or args.hours:
            records = await client.get_history_range(
                accessory_id=a_id,
                service_id=target_sid,
                characteristic_id=target_cid,
                days=args.days,
                hours=args.hours,
                max_records=args.limit or 10000,
            )
        else:
            records = await client.get_history(
                accessory_id=a_id,
                service_id=target_sid,
                characteristic_id=target_cid,
                limit=args.limit or 500,
            )

        matched_info = next(
            (tc for tc in telemetry_chars if tc["cId"] == target_cid and (target_sid is None or tc["sId"] == target_sid)),
            {"sName": str(target_sid or ""), "cName": str(target_cid), "type": "Unknown", "current": None},
        )

        num_values = []
        for r in records:
            v = _extract_val(r.get("value"))
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                num_values.append(float(v))

        stats = {}
        if num_values:
            stats = {
                "count": len(num_values),
                "min": min(num_values),
                "max": max(num_values),
                "avg": sum(num_values) / len(num_values),
                "latest": num_values[0],
                "delta": max(num_values) - min(num_values),
            }

        if _resolve_json_mode(args):
            out = {
                "accessory_id": a_id,
                "service_id": target_sid,
                "characteristic_id": target_cid,
                "name": f"{matched_info['sName']} / {matched_info['cName']}",
                "stats": stats,
                "records_count": len(records),
                "history": records,
            }
            _emit_json(out, args)
            return

        from datetime import datetime
        acc_name = acc.get("name") or f"ID {a_id}"
        char_label = f"{matched_info['sName']} -> {matched_info['cName']}"
        print(f"History: {acc_name} | {char_label} (sId={target_sid}, cId={target_cid})")
        print(f"Total points: {len(records)}")

        if not records:
            print("No history records found for the requested period.")
            return

        first_ts = records[-1]["timestamp"] / 1000
        last_ts = records[0]["timestamp"] / 1000
        first_dt = datetime.fromtimestamp(first_ts).strftime("%Y-%m-%d %H:%M:%S")
        last_dt = datetime.fromtimestamp(last_ts).strftime("%Y-%m-%d %H:%M:%S")
        print(f"Period: {first_dt} — {last_dt}")

        if stats:
            print(f"Stats: Min: {stats['min']:.4g} | Max: {stats['max']:.4g} | Avg: {stats['avg']:.4g} | Latest: {stats['latest']:.4g} | Delta: {stats['delta']:.4g}")

        if (last_ts - first_ts) > 86400:
            by_day = {}
            for r in records:
                dt_day = datetime.fromtimestamp(r["timestamp"] / 1000).strftime("%Y-%m-%d")
                val = _extract_val(r.get("value"))
                if isinstance(val, (int, float)) and not isinstance(val, bool):
                    by_day.setdefault(dt_day, []).append(float(val))

            print("\nDaily breakdown:")
            for day in sorted(by_day.keys()):
                vals = by_day[day]
                print(f"  {day}: min={min(vals):.4g}, max={max(vals):.4g}, avg={sum(vals)/len(vals):.4g} (samples: {len(vals)})")
        else:
            print("\nRecent points (up to 15):")
            for r in records[:15]:
                dt_str = datetime.fromtimestamp(r["timestamp"] / 1000).strftime("%H:%M:%S")
                val = _extract_val(r.get("value"))
                print(f"  {dt_str} | {val}")
    finally:
        await client.close()


async def cmd_scenarios(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        scenarios = await client.list_scenarios()
        if args.search:
            q = args.search.lower()
            scenarios = [s for s in scenarios if q in (s.get("name") or "").lower()]

        if _resolve_json_mode(args):
            _emit_json(scenarios, args)
            return

        print(f"Scenarios ({len(scenarios)}):")
        for s in scenarios:
            idx = s.get("index")
            name = s.get("name") or "Unnamed"
            status = "ACTIVE" if s.get("active") else "DISABLED"
            rooms = s.get("rooms", [])
            rooms_str = f" [Rooms: {rooms}]" if rooms else ""
            print(f"  [{idx:>3}] {name:<35} | {status}{rooms_str}")
    finally:
        await client.close()


async def cmd_scenario_run(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        scenarios = await client.list_scenarios()
        target_index = None
        target_name = None

        query = str(args.scenario).strip()
        for s in scenarios:
            if str(s.get("index")) == query:
                target_index = s.get("index")
                target_name = s.get("name")
                break
            if query.lower() == (s.get("name") or "").lower():
                target_index = s.get("index")
                target_name = s.get("name")
                break

        if not target_index:
            matches = [s for s in scenarios if query.lower() in (s.get("name") or "").lower()]
            if len(matches) == 1:
                target_index = matches[0].get("index")
                target_name = matches[0].get("name")
            elif len(matches) > 1:
                matches_desc = ", ".join(f"[{m.get('index')}] {m.get('name')}" for m in matches)
                raise CliError("validation_error", 2, f"Ambiguous scenario name '{query}'. Matches: {matches_desc}")
            else:
                raise CliError("not_found", 6, f"Scenario '{query}' not found.")

        await client.run_scenario(target_index)
        if _resolve_json_mode(args):
            _emit_json(
                {
                    "ok": True,
                    "action": "scenario run",
                    "scenario_index": target_index,
                    "name": target_name,
                },
                args,
            )
            return
        print(f"Success: Scenario '{target_name}' [index {target_index}] executed.")
    finally:
        await client.close()


async def cmd_logs(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        from datetime import datetime

        logs = await client.get_logs(count=args.count or 50)
        if args.level:
            lvl = args.level.upper()
            logs = [l for l in logs if lvl in (l.get("level") or "").upper()]
        if args.search:
            q = args.search.lower()
            logs = [
                l
                for l in logs
                if q in (l.get("message") or "").lower() or q in (l.get("path") or "").lower()
            ]

        if _resolve_json_mode(args):
            _emit_json(logs, args)
            return

        print(f"SprutHub Logs ({len(logs)}):")
        for l in logs:
            ts_ms = l.get("time", 0)
            dt_str = (
                datetime.fromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d %H:%M:%S")
                if ts_ms
                else "Unknown"
            )
            lvl = (l.get("level") or "").replace("LOG_LEVEL_", "")
            path = l.get("path") or ""
            msg = l.get("message") or ""
            print(f"[{dt_str}] [{lvl:<5}] [{path}]: {msg}")
    finally:
        await client.close()


async def cmd_extensions(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        exts = await client.list_extensions()
        if _resolve_json_mode(args):
            _emit_json(exts, args)
            return

        print(f"Extensions / Protocols ({len(exts)}):")
        for e in exts:
            e_id = e.get("id")
            name = e.get("name") or "Unnamed"
            etype = e.get("type") or ""
            online = "ONLINE" if e.get("online", True) else "OFFLINE"
            enabled = "ENABLED" if e.get("enabled", True) else "DISABLED"
            print(f"  ID {e_id:<2} | {name:<20} | Type: {etype:<12} | {enabled} | {online}")
    finally:
        await client.close()


async def cmd_restart(args: argparse.Namespace) -> None:
    if not args.yes:
        if not sys.stdin.isatty():
            raise CliError("confirmation_required", 7, "Restart requires explicit confirmation. Re-run with --yes.")
        confirm = input("Are you sure you want to restart SprutHub? [y/N]: ").strip().lower()
        if confirm not in ("y", "yes"):
            print("Restart aborted.")
            return

    client = get_client()
    try:
        await client.restart_hub()
        if _resolve_json_mode(args):
            _emit_json({"ok": True, "action": "restart"}, args)
            return
        print("Success: Restart signal sent to SprutHub controller.")
    finally:
        await client.close()


async def cmd_room_create(args: argparse.Namespace) -> None:
    name = args.name.strip()
    if not name:
        raise CliError("validation_error", 2, "Room name cannot be empty.")

    client = get_client()
    try:
        res = await client.create_room(name)
        new_id = res.get("id")
        if _resolve_json_mode(args):
            _emit_json({"ok": True, "action": "room create", "room_id": new_id, "name": name}, args)
            return
        print(f"Success: Room '{name}' created with ID {new_id}.")
    finally:
        await client.close()


async def cmd_room_rename(args: argparse.Namespace) -> None:
    target = str(args.room).strip()
    new_name = args.new_name.strip()
    if not new_name:
        raise CliError("validation_error", 2, "New room name cannot be empty.")

    client = get_client()
    try:
        rooms = await client.list_rooms()
        room_id = None
        current_name = None

        if target.isdigit():
            r_id = int(target)
            for r in rooms:
                if r.get("id") == r_id:
                    room_id = r_id
                    current_name = r.get("name")
                    break
        if room_id is None:
            for r in rooms:
                if r.get("name", "").lower() == target.lower():
                    room_id = r.get("id")
                    current_name = r.get("name")
                    break

        if room_id is None:
            raise CliError("not_found", 6, f"Room '{target}' not found.")

        await client.update_room(room_id=room_id, name=new_name)
        if _resolve_json_mode(args):
            _emit_json({"ok": True, "action": "room rename", "room_id": room_id, "name": new_name}, args)
            return
        print(f"Success: Room ID {room_id} ('{current_name}') renamed to '{new_name}'.")
    finally:
        await client.close()


async def cmd_room_delete(args: argparse.Namespace) -> None:
    target = str(args.room).strip()
    client = get_client()
    try:
        rooms = await client.list_rooms()
        room_id = None
        room_name = None

        if target.isdigit():
            r_id = int(target)
            for r in rooms:
                if r.get("id") == r_id:
                    room_id = r_id
                    room_name = r.get("name")
                    break
        if room_id is None:
            for r in rooms:
                if r.get("name", "").lower() == target.lower():
                    room_id = r.get("id")
                    room_name = r.get("name")
                    break

        if room_id is None:
            raise CliError("not_found", 6, f"Room '{target}' not found.")

        if not args.yes:
            if not sys.stdin.isatty():
                raise CliError("confirmation_required", 7, f"Deleting room '{room_name}' (ID {room_id}) requires confirmation. Re-run with --yes.")
            confirm = (
                input(f"Are you sure you want to delete room '{room_name}' (ID {room_id})? [y/N]: ")
                .strip()
                .lower()
            )
            if confirm not in ("y", "yes"):
                print("Deletion aborted.")
                return

        await client.delete_room(room_id)
        if _resolve_json_mode(args):
            _emit_json({"ok": True, "action": "room delete", "room_id": room_id, "name": room_name}, args)
            return
        print(f"Success: Room '{room_name}' (ID {room_id}) deleted.")
    finally:
        await client.close()


async def cmd_catalog_list(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        cats = await client.list_catalog(search=args.search, limit=args.limit or 50)
        if _resolve_json_mode(args):
            _emit_json(cats, args)
            return

        print(f"Catalog Templates ({len(cats)}):")
        for c in cats:
            m = c.get("model") or "-"
            man = c.get("manufacturer") or "-"
            ctl = c.get("controller") or "-"
            f = c.get("file") or "-"
            s = c.get("store") or "MAIN"
            print(f"  [{ctl:<6}] {man:<15} | Model: {m:<15} | File: {f} ({s})")
    finally:
        await client.close()


async def cmd_catalog_get(args: argparse.Namespace) -> None:
    client = get_client()
    try:
        store = args.store
        controller = args.controller
        file_path = args.file

        if not store or not controller:
            cats = await client.list_catalog(search=file_path, limit=10)
            matched = None
            for c in cats:
                if (
                    c.get("file") == file_path
                    or file_path in c.get("file", "")
                    or file_path.lower() == (c.get("model") or "").lower()
                ):
                    matched = c
                    break
            if not matched and cats:
                matched = cats[0]

            if not matched:
                raise CliError("not_found", 6, f"Catalog template '{file_path}' not found.")

            store = matched.get("store", "MAIN")
            controller = matched.get("controller", "zigbee")
            file_path = matched.get("file")

        cat_details = await client.get_catalog(store=store, controller=controller, file=file_path)
        if _resolve_json_mode(args):
            _emit_json(cat_details, args)
            return

        tmpl = cat_details.get("template")
        if tmpl and isinstance(tmpl, str):
            try:
                parsed = json.loads(tmpl)
                print(json.dumps(parsed, indent=2, ensure_ascii=False))
                return
            except Exception:
                pass
        print(json.dumps(cat_details, indent=2, ensure_ascii=False))
    finally:
        await client.close()


SKILL_FILE = BASE_DIR / "skills" / "spruttool" / "SKILL.md"


def _load_skill_markdown() -> tuple[str, str]:
    if not SKILL_FILE.exists():
        raise CliError("configuration_error", 3, f"Skill file not found: {SKILL_FILE}")
    version = _get_package_version()
    content = SKILL_FILE.read_text(encoding="utf-8").replace("__VERSION__", version)
    return version, content


def install_skill() -> list[str]:
    _, content = _load_skill_markdown()
    home = Path.home()
    candidates = [
        ("Antigravity", home / ".gemini" / "config" / "skills", True),
        ("Claude Code", home / ".claude" / "skills", (home / ".claude").exists()),
        ("Agents", home / ".agents" / "skills", (home / ".agents").exists()),
    ]
    installed: list[str] = []
    for label, skills_root, should_install in candidates:
        if not should_install:
            continue
        legacy_skill = skills_root / "spruthub" / "SKILL.md"
        if legacy_skill.exists():
            print(f"Warning: Legacy skill found at {legacy_skill}. Please remove it manually.", file=sys.stderr)
        target_dir = skills_root / "spruttool"
        target_dir.mkdir(parents=True, exist_ok=True)
        target_file = target_dir / "SKILL.md"
        target_file.write_text(content, encoding="utf-8")
        installed.append(f"{label} ({target_file})")
    return installed


def _maybe_emit_skill_hint() -> None:
    if os.environ.get("AI_AGENT") != "1":
        return
    xdg_home = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    ts_file = Path(xdg_home) / "spruthubctl" / ".skill-hint-ts"
    now = time.time()
    try:
        if ts_file.exists() and (now - float(ts_file.read_text(encoding="utf-8").strip())) < 86400:
            return
        ts_file.parent.mkdir(parents=True, exist_ok=True)
        ts_file.write_text(str(int(now)), encoding="utf-8")
    except Exception:
        pass
    print("Hint: Run `spruttool skill show` or `spruttool schema --json` for exact protocol.", file=sys.stderr)


async def cmd_skill_show(args: argparse.Namespace) -> None:
    version, content = _load_skill_markdown()
    if _resolve_json_mode(args):
        _emit_json({"name": "spruttool", "version": version, "content": content}, args)
        return
    print(content, end="" if content.endswith("\n") else "\n")


async def cmd_skill_install(args: argparse.Namespace) -> None:
    installed = install_skill()
    if _resolve_json_mode(args):
        _emit_json({"ok": True, "action": "skill install", "installed": installed}, args)
        return
    for target in installed:
        print(f"✓ Installed Skill for {target}")


def _group_diag_issues(raw_issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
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


async def cmd_diag(args: argparse.Namespace) -> None:
    client = get_client()
    json_mode = _resolve_json_mode(args)
    quiet = bool(getattr(args, "quiet", False))
    log_count = int(getattr(args, "log_count", 50) or 50)
    log_window_min = int(getattr(args, "log_window_minutes", 60) or 60)
    raw_issues: list[dict[str, Any]] = []

    try:
        hub_info = await client.get_hub_info()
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

        ext_res, acc_res, log_res = await asyncio.gather(
            client.list_extensions(),
            client.list_accessories(),
            client.get_logs(count=log_count),
            return_exceptions=True,
        )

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
            now_ms = time.time() * 1000.0
            window_ms = log_window_min * 60 * 1000.0
            for entry in log_res:
                lvl = (entry.get("level") or "").upper()
                ts = entry.get("time") or 0
                if "ERROR" in lvl and ts > 0 and (now_ms - ts) <= window_ms:
                    recent_errors += 1
                    path = entry.get("path") or "unknown"
                    raw_issues.append({
                        "code": "LOG_ERROR",
                        "component": path,
                        "severity": "warn",
                        "target": (entry.get("message") or "").strip()[:80] or path,
                        "cause": f"Recent ERROR log in {path} within last {log_window_min}m.",
                        "actionable_fix": f"Inspect logs with `spruttool logs --level ERROR --search \"{path}\"`.",
                    })

        issues = _group_diag_issues(raw_issues)
        if any(i["severity"] == "crit" for i in issues):
            status, exit_code = "crit", 12
        elif any(i["severity"] == "warn" for i in issues):
            status, exit_code = "warn", 1
        else:
            status, exit_code = "ok", 0

        if status == "ok" and quiet:
            if exit_code != 0:
                sys.exit(exit_code)
            return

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

        if json_mode:
            _emit_json(payload, args)
        else:
            if not quiet:
                def _fmt(v: Any) -> str:
                    return "N/A" if v is None else str(v)

                print(f"Diag Status: {status.upper()}")
                print(
                    f"Hub: {_fmt(hub_summary['name'])} | Model: {_fmt(hub_summary['model'])} | "
                    f"Serial: {_fmt(hub_summary['serial'])} | Version: {_fmt(hub_summary['version'])} | "
                    f"Online: {_fmt(hub_summary['online'])}"
                )
                print(
                    f"Counts: accessories={_fmt(accessories_total)} (online={_fmt(accessories_online)}, "
                    f"offline={_fmt(accessories_offline)}), extensions_degraded={_fmt(extensions_degraded)}, "
                    f"recent_errors={_fmt(recent_errors)}"
                )
            for iss in issues:
                extra = f" ... and {iss['targets_truncated']} more ({iss['count']})" if iss["targets_truncated"] else ""
                targets_str = ", ".join(iss["targets"]) + extra
                print(f"[{iss['severity'].upper()}] {iss['code']} ({iss['component']}): {targets_str}")
                print(f"  Fix: {iss['actionable_fix']}")

        if exit_code != 0:
            sys.exit(exit_code)
    finally:
        await client.close()


def _action_type_name(action: argparse.Action) -> str | None:
    if isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction)):
        return "bool"
    t = action.type
    if t is int:
        return "int"
    if t is float:
        return "float"
    if t is str or (t is None and action.nargs != 0):
        return "str"
    return None


def _serialize_action(action: argparse.Action) -> dict[str, Any]:
    flags = list(action.option_strings)
    takes_value = action.nargs != 0 and not isinstance(action, (argparse._StoreTrueAction, argparse._StoreFalseAction))
    default = None if action.default is argparse.SUPPRESS else action.default
    return {
        "flags": flags,
        "name": action.dest,
        "takesValue": takes_value,
        "mandatory": bool(getattr(action, "required", False)) if flags else action.nargs not in ("?", "*"),
        "type": _action_type_name(action),
        "choices": list(action.choices) if action.choices else None,
        "default": default,
        "help": action.help,
    }


def _extract_subparser_schema(
    name: str,
    subparser: argparse.ArgumentParser,
    aliases: list[str],
    prefix: str = "",
    global_flags: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    full_key = f"{prefix} {name}".strip()
    arguments: list[dict[str, Any]] = []
    options: list[dict[str, Any]] = []
    subcommands: list[dict[str, Any]] = []

    for action in subparser._actions:
        if isinstance(action, argparse._HelpAction):
            continue
        if isinstance(action, argparse._SubParsersAction):
            seen: dict[int, list[str]] = {}
            for sub_name, sp in action.choices.items():
                seen.setdefault(id(sp), []).append(sub_name)
            for names in seen.values():
                primary = names[0]
                sub_aliases = names[1:]
                subcommands.append(
                    _extract_subparser_schema(primary, action.choices[primary], sub_aliases, full_key, global_flags)
                )
            continue
        if action.option_strings:
            if any(f in global_flags for f in action.option_strings):
                continue
            options.append(_serialize_action(action))
        else:
            arguments.append(_serialize_action(action))

    entry: dict[str, Any] = {
        "name": name,
        "aliases": aliases,
        "description": subparser.description or "",
        "mutates": full_key in MUTATING_COMMANDS,
        "local": full_key in LOCAL_COMMANDS,
        "arguments": arguments,
        "options": options,
        "subcommands": subcommands,
    }
    if full_key in PROJECTION_FIELDS:
        entry["projection_fields"] = PROJECTION_FIELDS[full_key]
    return entry


def build_schema(parser: argparse.ArgumentParser) -> dict[str, Any]:
    global_options: list[dict[str, Any]] = []
    global_flags: set[str] = set()
    commands: list[dict[str, Any]] = []

    for action in parser._actions:
        if isinstance(action, argparse._HelpAction) or isinstance(action, argparse._SubParsersAction):
            continue
        if action.option_strings:
            global_options.append(_serialize_action(action))
            global_flags.update(action.option_strings)

    gf = frozenset(global_flags)
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            seen: dict[int, list[str]] = {}
            for cmd_name, sp in action.choices.items():
                seen.setdefault(id(sp), []).append(cmd_name)
            for names in seen.values():
                primary = names[0]
                aliases = names[1:]
                commands.append(_extract_subparser_schema(primary, action.choices[primary], aliases, "", gf))

    return {
        "name": "spruttool",
        "version": _get_package_version(),
        "global_options": global_options,
        "commands": commands,
    }


async def cmd_install(args: argparse.Namespace) -> None:
    host = args.host
    token = args.token

    # Load existing config if available (without relying on fallback localhost ws_url)
    config = load_config()
    raw_cfg_host = config.get("host") or config.get("ip")
    if not raw_cfg_host and config.get("ws_url"):
        ws = config["ws_url"]
        if ws != "ws://127.0.0.1/spruthub":
            import urllib.parse
            parsed = urllib.parse.urlparse(ws)
            raw_cfg_host = parsed.hostname or ws

    existing_host = raw_cfg_host if raw_cfg_host not in ("127.0.0.1", "localhost") else None
    existing_token = config.get("token")

    if not host:
        if sys.stdin.isatty():
            prompt = f"SprutHub IP or host [{existing_host}]: " if existing_host else "SprutHub IP or host (e.g. 192.168.1.100): "
            user_input = input(prompt).strip()
            host = user_input or existing_host
        else:
            host = existing_host

    if not token:
        if sys.stdin.isatty():
            token_prompt = "SprutHub local password / token [keep existing]: " if existing_token else "SprutHub local password / token: "
            user_input = input(token_prompt).strip()
            token = user_input or existing_token
        else:
            token = existing_token

    if not host or not token:
        missing = []
        if not host:
            missing.append("--host <IP>")
        if not token:
            missing.append("--token <TOKEN>")
        raise CliError(
            "validation_error",
            2,
            f"Missing required connection parameters: {', '.join(missing)}. "
            "Usage: spruttool install --host 192.168.1.100 --token YOUR_TOKEN [--mcp]",
        )

    # Save XDG config (preferred ~/.config/spruthubctl/config.json with legacy fallback)
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        cfg_dir = Path(appdata) / "spruthubctl" if appdata else Path.home() / ".config" / "spruthubctl"
        legacy_dir = Path(appdata) / "spruthub" if appdata else Path.home() / ".config" / "spruthub"
    else:
        xdg_home = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
        cfg_dir = Path(xdg_home) / "spruthubctl"
        legacy_dir = Path(xdg_home) / "spruthub"

    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_file = cfg_dir / "config.json"
    with open(cfg_file, "w", encoding="utf-8") as f:
        json.dump({"host": host, "token": token}, f, indent=2)
    try:
        cfg_file.chmod(0o600)
    except Exception:
        pass
    print(f"✓ Configuration saved to {cfg_file}")

    # Backward compatibility: also sync to legacy ~/.config/spruthub/config.json if directory exists
    if legacy_dir.exists():
        try:
            legacy_file = legacy_dir / "config.json"
            with open(legacy_file, "w", encoding="utf-8") as f:
                json.dump({"host": host, "token": token}, f, indent=2)
            legacy_file.chmod(0o600)
        except Exception:
            pass

    # Detect and install skill to known agent directories
    installed_targets = install_skill()
    for target in installed_targets:
        print(f"✓ Installed Skill for {target}")

    # Optional: Register MCP in Claude Desktop / Cursor
    claude_cfg = get_claude_desktop_config_path()
    cursor_cfg = get_cursor_mcp_config_path()
    enable_mcp = getattr(args, "mcp", False)

    if not enable_mcp and sys.stdin.isatty():
        if claude_cfg.parent.exists() or cursor_cfg.parent.exists():
            ans = input("\nDetected MCP client (Claude Desktop / Cursor). Register SprutHub MCP server? [Y/n]: ").strip().lower()
            if ans in ("", "y", "yes", "д", "да"):
                enable_mcp = True

    if enable_mcp:
        print("\nRegistering SprutHub MCP server in clients...")
        reg_claude = register_mcp_server(claude_cfg, host, token, "Claude Desktop")
        print(f"✓ Registered SprutHub MCP server in Claude Desktop ({reg_claude})")
        print(f"  (Backup saved to {claude_cfg.name}.bak)")

        if cursor_cfg.parent.exists():
            reg_cursor = register_mcp_server(cursor_cfg, host, token, "Cursor")
            print(f"✓ Registered SprutHub MCP server in Cursor ({reg_cursor})")

    # Verify connection
    print("\nVerifying connection to SprutHub...")
    client = SprutHubClient(ws_url=normalize_ws_url(host), token=token)
    try:
        info = await client.get_hub_info()
        name = info.get("name", "SprutHub")
        model = info.get("model", "")
        ver = info.get("version", {}).get("current", {}).get("version", "") if isinstance(info.get("version"), dict) else info.get("version", "")
        print(f"✓ Success! Connected to {name} (Model: {model}, v{ver})")
        print("\nAll set! Your AI agent can now seamlessly control your smart home.")
    except Exception as e:
        print(f"Warning: Connection check failed: {e}\nPlease verify host and token.", file=sys.stderr)
    finally:
        await client.close()


def get_claude_desktop_config_path() -> Path:
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        return Path(appdata) / "Claude" / "claude_desktop_config.json" if appdata else Path.home() / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"
    elif sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        xdg_home = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
        return Path(xdg_home) / "Claude" / "claude_desktop_config.json"


def get_cursor_mcp_config_path() -> Path:
    return Path.home() / ".cursor" / "mcp.json"


def register_mcp_server(config_path: Path, host: str, token: str, client_name: str) -> str:
    """Safely register SprutHub MCP server in a client configuration JSON with automatic backup."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    existing_data: dict[str, Any] = {}

    if config_path.exists():
        backup_path = config_path.with_suffix(".json.bak")
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if content:
                    existing_data = json.loads(content)
            # Create backup
            with open(backup_path, "w", encoding="utf-8") as f:
                json.dump(existing_data, f, indent=2, ensure_ascii=False)
        except Exception as e:
            pass

    if not isinstance(existing_data, dict):
        existing_data = {}

    if "mcpServers" not in existing_data or not isinstance(existing_data["mcpServers"], dict):
        existing_data["mcpServers"] = {}

    existing_data["mcpServers"]["spruthub"] = {
        "command": "uvx",
        "args": [
            "--from",
            "git+https://github.com/pikerr/spruthub-tool[mcp]",
            "spruthub-mcp"
        ],
        "env": {
            "SPRUTHUB_HOST": host,
            "SPRUTHUB_TOKEN": token
        }
    }

    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(existing_data, f, indent=2, ensure_ascii=False)

    return str(config_path)


async def cmd_install_mcp(args: argparse.Namespace) -> None:
    config = load_config()
    raw_cfg_host = config.get("host") or config.get("ip")
    if not raw_cfg_host and config.get("ws_url"):
        ws = config["ws_url"]
        if ws != "ws://127.0.0.1/spruthub":
            import urllib.parse
            parsed = urllib.parse.urlparse(ws)
            raw_cfg_host = parsed.hostname or ws

    existing_host = raw_cfg_host if raw_cfg_host not in ("127.0.0.1", "localhost") else None
    existing_token = config.get("token")

    host = args.host
    token = args.token

    if not host:
        if sys.stdin.isatty():
            prompt = f"SprutHub IP or host [{existing_host}]: " if existing_host else "SprutHub IP or host (e.g. 192.168.1.100): "
            user_input = input(prompt).strip()
            host = user_input or existing_host
        else:
            host = existing_host

    if not token:
        if sys.stdin.isatty():
            token_prompt = "SprutHub local password / token [keep existing]: " if existing_token else "SprutHub local password / token: "
            user_input = input(token_prompt).strip()
            token = user_input or existing_token
        else:
            token = existing_token

    if not host or not token:
        missing = []
        if not host:
            missing.append("--host <IP>")
        if not token:
            missing.append("--token <TOKEN>")
        raise CliError(
            "validation_error",
            2,
            f"Missing required connection parameters: {', '.join(missing)}. "
            "Usage: spruttool install-mcp --host 192.168.1.100 --token YOUR_TOKEN [--client claude|cursor|all]",
        )

    claude_cfg = get_claude_desktop_config_path()
    cursor_cfg = get_cursor_mcp_config_path()

    if args.client in ("claude", "all"):
        reg = register_mcp_server(claude_cfg, host, token, "Claude Desktop")
        print(f"✓ Registered SprutHub MCP server in Claude Desktop ({reg})")
        print(f"  (Backup saved to {claude_cfg.name}.bak)")

    if args.client in ("cursor", "all"):
        reg = register_mcp_server(cursor_cfg, host, token, "Cursor")
        print(f"✓ Registered SprutHub MCP server in Cursor ({reg})")

    print("\nMCP configuration updated successfully! Please restart your MCP client (Claude Desktop / Cursor).")


class _JsonArgumentParser(argparse.ArgumentParser):
    """Emit structured JSON errors on stderr when JSON mode is active or stdout is not a TTY."""

    def error(self, message: str) -> None:
        if "--json" in sys.argv[1:] or ("--text" not in sys.argv[1:] and not sys.stdout.isatty()):
            _emit_error("validation_error", 2, message, True)
            sys.exit(2)
        super().error(message)


def build_parser() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    fmt_group = parent.add_mutually_exclusive_group()
    fmt_group.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="Output machine-readable JSON")
    fmt_group.add_argument("--text", action="store_true", default=argparse.SUPPRESS, help="Force human-readable text output")
    parent.add_argument(
        "--fields",
        type=str,
        default=argparse.SUPPRESS,
        help="Comma-separated dot-path fields to project in JSON output",
    )

    parser = _JsonArgumentParser(
        prog="spruttool",
        description="SprutHub Smart Home CLI (SprutTool)",
        parents=[parent],
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # diag (alias: doctor)
    p_diag = subparsers.add_parser(
        "diag",
        aliases=["doctor"],
        help="Run single-pass hub diagnostics",
        description="Run single-pass hub diagnostics",
        parents=[parent],
    )
    p_diag.add_argument("--quiet", "-q", action="store_true", help="Empty stdout on ok; compact issues on warn/crit")
    p_diag.add_argument("--log-count", type=int, default=50, help="Number of recent log entries to inspect (default 50)")
    p_diag.add_argument("--log-window-minutes", type=int, default=60, help="Time window in minutes for ERROR logs (default 60)")
    p_diag.set_defaults(func=cmd_diag)

    # schema
    p_schema = subparsers.add_parser("schema", help="Emit CLI command schema as JSON", description="Emit CLI command schema as JSON", parents=[parent])
    p_schema.set_defaults(func=None)

    # skill
    p_skill = subparsers.add_parser("skill", help="Show or install agent SKILL.md", description="Show or install agent SKILL.md", parents=[parent])
    skill_sub = p_skill.add_subparsers(dest="skill_action", required=True)
    p_sk_show = skill_sub.add_parser("show", help="Print SKILL.md content", description="Print SKILL.md content", parents=[parent])
    p_sk_show.set_defaults(func=cmd_skill_show)
    p_sk_inst = skill_sub.add_parser("install", help="Install SKILL.md into agent directories", description="Install SKILL.md into agent directories", parents=[parent])
    p_sk_inst.set_defaults(func=cmd_skill_install)

    # install
    p_inst = subparsers.add_parser("install", help="Self-install SprutHub skill and configure credentials", description="Self-install SprutHub skill and configure credentials", parents=[parent])
    p_inst.add_argument("--host", help="SprutHub IP or hostname (e.g. 192.168.1.100)")
    p_inst.add_argument("--token", help="SprutHub local password / token")
    p_inst.add_argument("--mcp", action="store_true", help="Also register MCP server in Claude Desktop / Cursor")
    p_inst.set_defaults(func=cmd_install)

    # install-mcp
    p_mcp = subparsers.add_parser("install-mcp", help="Register SprutHub MCP server in Claude Desktop / Cursor", description="Register SprutHub MCP server in Claude Desktop / Cursor", parents=[parent])
    p_mcp.add_argument("--host", help="SprutHub IP or hostname (e.g. 192.168.1.100)")
    p_mcp.add_argument("--token", help="SprutHub local password / token")
    p_mcp.add_argument("--client", choices=["claude", "cursor", "all"], default="all", help="Target client")
    p_mcp.set_defaults(func=cmd_install_mcp)

    # info
    p_info = subparsers.add_parser("info", help="Get SprutHub info", description="Get SprutHub info", parents=[parent])
    p_info.set_defaults(func=cmd_info)

    # summary
    p_summary = subparsers.add_parser("summary", help="Get comprehensive smart home dashboard summary", description="Get comprehensive smart home dashboard summary", parents=[parent])
    p_summary.set_defaults(func=cmd_summary)

    # rooms
    p_rooms = subparsers.add_parser("rooms", help="List rooms", description="List rooms", parents=[parent])
    p_rooms.set_defaults(func=cmd_rooms)

    # devices
    p_devices = subparsers.add_parser("devices", help="List controllable accessories", description="List controllable accessories", parents=[parent])
    p_devices.add_argument("--room", type=int, default=None, help="Filter by room ID")
    p_devices.add_argument("--search", "-s", type=str, default=None, help="Search by name")
    p_devices.set_defaults(func=cmd_devices)

    # device
    p_device = subparsers.add_parser("device", help="Get complete accessory details", description="Get complete accessory details", parents=[parent])
    p_device.add_argument("accessory_id", type=int, help="Accessory ID")
    p_device.set_defaults(func=cmd_device)

    # switch
    p_switch = subparsers.add_parser("switch", help="Turn switch, light, or outlet ON or OFF", description="Turn switch, light, or outlet ON or OFF", parents=[parent])
    p_switch.add_argument("accessory_id", type=int, help="Accessory ID")
    p_switch.add_argument("state", choices=["on", "off", "true", "false", "1", "0"], help="Target state")
    p_switch.add_argument("--service", type=int, default=None, help="Service ID (if multiple)")
    p_switch.set_defaults(func=cmd_switch)

    # set
    p_set = subparsers.add_parser("set", help="Set specific characteristic value", description="Set specific characteristic value", parents=[parent])
    p_set.add_argument("accessory_id", type=int, help="Accessory ID")
    p_set.add_argument("service_id", type=int, help="Service ID (sId)")
    p_set.add_argument("characteristic_id", type=int, help="Characteristic ID (cId)")
    p_set.add_argument("value", help="Value to set")
    p_set.set_defaults(func=cmd_set)

    # history
    p_hist = subparsers.add_parser("history", help="Get historical sensor/telemetry data", description="Get historical sensor/telemetry data", parents=[parent])
    p_hist.add_argument("accessory_id", type=int, help="Accessory ID")
    p_hist.add_argument(
        "characteristic",
        nargs="?",
        default=None,
        help="Characteristic name (e.g. DIFF, Temperature) or cId or sId.cId",
    )
    p_hist.add_argument("--service", "-s", type=int, default=None, help="Service ID (sId)")
    p_hist.add_argument("--days", "-d", type=float, default=None, help="History window in days (e.g. 7)")
    p_hist.add_argument("--hours", "-H", type=float, default=None, help="History window in hours (e.g. 24)")
    p_hist.add_argument(
        "--limit",
        "-l",
        type=int,
        default=None,
        help="Max records limit (default: 500 without range, 10000 with --days/--hours)",
    )
    p_hist.set_defaults(func=cmd_history)

    # scenarios
    p_scenarios = subparsers.add_parser("scenarios", help="List automation scenarios", description="List automation scenarios", parents=[parent])
    p_scenarios.add_argument("--search", "-s", type=str, default=None, help="Filter scenarios by name")
    p_scenarios.set_defaults(func=cmd_scenarios)

    # scenario
    p_scenario = subparsers.add_parser("scenario", help="Control automation scenario", description="Control automation scenario", parents=[parent])
    sc_sub = p_scenario.add_subparsers(dest="scenario_action", required=True)
    p_sc_run = sc_sub.add_parser("run", help="Run scenario by name or index", description="Run scenario by name or index", parents=[parent])
    p_sc_run.add_argument("scenario", help="Scenario index or name")
    p_sc_run.set_defaults(func=cmd_scenario_run)

    # logs
    p_logs = subparsers.add_parser("logs", help="View recent hub logs and errors", description="View recent hub logs and errors", parents=[parent])
    p_logs.add_argument("--count", "-n", type=int, default=50, help="Number of log entries (default 50)")
    p_logs.add_argument("--level", help="Filter by level (e.g. ERROR, WARN, INFO)")
    p_logs.add_argument("--search", "-s", help="Filter logs by message or path")
    p_logs.set_defaults(func=cmd_logs)

    # extensions
    p_exts = subparsers.add_parser("extensions", help="List installed protocols and extensions (Zigbee, BLE, etc.)", description="List installed protocols and extensions (Zigbee, BLE, etc.)", parents=[parent])
    p_exts.set_defaults(func=cmd_extensions)

    # restart
    p_restart = subparsers.add_parser("restart", help="Restart SprutHub controller", description="Restart SprutHub controller", parents=[parent])
    p_restart.add_argument("--yes", "-y", action="store_true", help="Skip confirmation prompt")
    p_restart.set_defaults(func=cmd_restart)

    # room
    p_room = subparsers.add_parser("room", help="Manage rooms (create, rename, delete)", description="Manage rooms (create, rename, delete)", parents=[parent])
    room_sub = p_room.add_subparsers(dest="room_action", required=True)

    p_r_create = room_sub.add_parser("create", help="Create a new room", description="Create a new room", parents=[parent])
    p_r_create.add_argument("name", help="Room name")
    p_r_create.set_defaults(func=cmd_room_create)

    p_r_rename = room_sub.add_parser("rename", help="Rename an existing room", description="Rename an existing room", parents=[parent])
    p_r_rename.add_argument("room", help="Room ID or current name")
    p_r_rename.add_argument("new_name", help="New room name")
    p_r_rename.set_defaults(func=cmd_room_rename)

    p_r_delete = room_sub.add_parser("delete", help="Delete a room", description="Delete a room", parents=[parent])
    p_r_delete.add_argument("room", help="Room ID or name to delete")
    p_r_delete.add_argument("--yes", "-y", action="store_true", help="Skip confirmation prompt")
    p_r_delete.set_defaults(func=cmd_room_delete)

    # catalog
    p_cat = subparsers.add_parser("catalog", help="Inspect device templates and catalog", description="Inspect device templates and catalog", parents=[parent])
    cat_sub = p_cat.add_subparsers(dest="catalog_action", required=True)

    p_cat_list = cat_sub.add_parser("list", help="List device templates in catalog", description="List device templates in catalog", parents=[parent])
    p_cat_list.add_argument("--search", "-s", help="Search by model or manufacturer (e.g. Aubess)")
    p_cat_list.add_argument("--limit", "-l", type=int, default=50, help="Max results (default 50)")
    p_cat_list.set_defaults(func=cmd_catalog_list)

    p_cat_get = cat_sub.add_parser("get", help="Get device template details", description="Get device template details", parents=[parent])
    p_cat_get.add_argument("file", help="Template file path or model name")
    p_cat_get.add_argument("--store", default=None, help="Catalog store (e.g. MAIN)")
    p_cat_get.add_argument("--controller", default=None, help="Controller type (e.g. zigbee)")
    p_cat_get.set_defaults(func=cmd_catalog_get)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    json_mode = _resolve_json_mode(args)
    cmd_key = _get_command_key(args)
    mutates = cmd_key in MUTATING_COMMANDS
    is_local = cmd_key in LOCAL_COMMANDS

    try:
        if getattr(args, "text", False) and getattr(args, "fields", None) is not None:
            raise CliError("validation_error", 2, "--fields cannot be combined with --text.")
        if getattr(args, "fields", None) is not None:
            _parse_fields(args.fields)

        if cmd_key == "schema":
            _emit_json(build_schema(parser), args)
            return

        coro = args.func(args)
        if not is_local:
            coro = asyncio.wait_for(coro, timeout=DEFAULT_TIMEOUT)
        asyncio.run(coro)
        if cmd_key not in ("skill show", "schema"):
            _maybe_emit_skill_hint()
    except SystemExit:
        raise
    except BaseException as exc:
        code, exit_code, message = classify_error(exc, mutates=mutates)
        _emit_error(code, exit_code, message, json_mode)
        sys.exit(exit_code)


if __name__ == "__main__":
    main()
