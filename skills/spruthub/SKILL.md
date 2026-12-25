---
name: spruthub
description: Control and monitor SprutHub smart home (lights, switches, rooms, sensors, temperature, history, scenarios, logs, catalog) on-demand via lightweight CLI without background daemon overhead.
---

# SprutHub Smart Home Skill (SprutHubCTL)

Use this skill whenever the user asks to inspect, monitor, or control devices in their **SprutHub** smart home (e.g. "включи свет в спальне", "какая температура в кабинете", "история разницы напряжений за неделю", "запусти сценарий вечер", "создай комнату", "покажи логи").

## Execution Mode

Always execute commands via `uvx` (or local `spruthubctl` / `sprut`) using `spruthubctl`. This executes on-demand without keeping any background daemon or eating RAM.

### Command Format & Session-First Refresh Policy

1. **Первый запуск в диалоговой сессии (ОБЯЗАТЕЛЬНО):**
   При **САМОМ ПЕРВОМ** вызове `spruthubctl` в рамках текущей сессии ВСЕГДА используй флаг `--refresh`, чтобы гарантированно подтянуть актуальный код с GitHub:
   ```bash
   uvx --refresh --from git+https://github.com/pikerr/spruthub-tool spruthubctl <command> [args]
   ```

2. **Все последующие вызовы в этой же сессии:**
   Выполняй команду **БЕЗ** флага `--refresh`, работая из мгновенного локального кэша (~70-80 мс без обращения к сети):
   ```bash
   uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl <command> [args]
   ```

3. **Явный запрос пользователя:**
   Если пользователь прямо просит обновиться («обнови код», «проверь апдейт», «сделай refresh») — используй `--refresh`.


## Quick Reference

### 1. Hub Status & Rooms
* **Comprehensive summary dashboard:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl summary`
* **Hub info:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl info`
* **List all rooms (with sensor readings):**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl rooms`
* **Create room:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl room create <name>`
* **Rename room:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl room rename <id_or_name> <new_name>`
* **Delete room:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl room delete <id_or_name> --yes`

### 2. Finding & Inspecting Devices
* **List controllable devices in a specific room:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl devices --room <room_id>`
* **Search devices by name:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl devices --search "свет"`
* **Inspect full device characteristics:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl device <accessory_id>`

### 3. Historical Telemetry & Sensors
* **List available characteristics for device:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl history <accessory_id>`
* **Get history for last 7 days:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl history <accessory_id> <name_or_cId> --days 7`
* **Get history for last 24 hours:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl history <accessory_id> <name_or_cId> --hours 24`

### 4. Scenarios & Automations
* **List scenarios:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl scenarios`
* **Run scenario:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl scenario run <name_or_index>`

### 5. Diagnostics, Logs & Extensions
* **View recent logs:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl logs --count 50`
* **Filter logs by error or keyword:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl logs --level ERROR --search "zigbee"`
* **List extensions and protocols:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl extensions`
* **Restart hub controller:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl restart --yes`

### 6. Templates & Device Catalog
* **Search catalog templates:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl catalog list --search "Aubess"`
* **Inspect device template:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl catalog get <model_or_file>`

### 7. Controlling Switches, Lights & Outlets
* **Turn ON:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl switch <accessory_id> on`
* **Turn OFF:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl switch <accessory_id> off`

### 8. Setting Characteristics (Brightness, Target Temp, Modes)
* **Set specific value:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl set <accessory_id> <service_id> <characteristic_id> <value>`

### 9. Setup & Installation
* **Install or update credentials & skills:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl install --host <host> --token <token>`
* **Register MCP in Claude Desktop / Cursor:**
  `uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl install-mcp --host <host> --token <token>`

## Guidelines for the Agent
1. If the user asks about a room (e.g., "что включено в кабинете?"), run `spruthubctl rooms` to get the `room_id`, then `spruthubctl devices --room <id>` to see the exact state.
2. If turning a switch on/off, use `spruthubctl switch <id> on/off`. It automatically detects the correct Switch/Lightbulb/Outlet service without needing `sId` or `cId`.
3. If the user asks to install or configure SprutHub, run `spruthubctl install --host <host> --token <token>`. If host or token are missing, ask the user for them.
4. Never delete user rooms or devices without explicit confirmation.
5. Provide a clear, concise confirmation to the user in Russian.
6. Strictly adhere to the **Session-First Refresh Policy**: the very first invocation in a conversation uses `--refresh`, while all subsequent commands in the same conversation omit `--refresh` for sub-100ms instant execution.
