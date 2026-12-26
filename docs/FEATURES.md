# Product Features of `spruthub-tool`

🌐 **English** | [Русский](FEATURES.ru.md)

`spruthub-tool` (`spruttool` / `spruthub-mcp`) is a unified smart home interface for SprutHub designed for both humans in the terminal and AI agents (Antigravity, Claude Desktop, Cursor, Claude Code).

Below are the key product capabilities that make smart home control faster, safer, and more token-efficient for LLMs.

---

## 1. Natural Control Without Memorizing IDs

### Device & Scenario Resolution by Name
No more running `devices` or `scenarios` first just to look up a numeric `accessory_id`. Devices and scenarios can be referenced by name (or unique substring):

```bash
spruttool switch "Kitchen Light" off
spruttool history "Bedroom Sensor" Temperature --days 7
spruttool scenario run "Leave Home"
```

The same resolution works in the `sprut_run_scenario` MCP tool: agents can pass either an index or a scenario name.

### Batch Room Control (`room switch`)
The most common smart home action — turning everything in a room on or off — now takes a single command. The tool automatically discovers all controllable relays, lights, and outlets in the room:

```bash
spruttool room switch "Kitchen" off
spruttool room switch 3 on
```

---

## 2. Safety for AI Agents & Automations

### Simulation Mode (`--dry-run`)
Any mutating command (`switch`, `set`, `room create|rename|delete|switch`, `scenario run`, `restart`) accepts `--dry-run`. It executes full name resolution and validation **without sending any mutating RPC to the hub**, returning the exact planned action in JSON or text:

```bash
spruttool --dry-run room switch "Living Room" off --json
spruttool --dry-run restart --yes
```

### Disconnect Resilience Without Double-Toggling
In long-lived MCP sessions or unstable Wi-Fi networks, WebSocket connections can drop:
- **Read-only calls (`*.get`, `*.list`)** automatically reconnect and retry once.
- **Mutating calls (`switch`, `set`, `restart`, `room.*`, `scenario.run`)** are never blindly retried — instead, they fail explicitly with `outcome_unknown` (exit code `14`) so an agent never accidentally toggles a relay twice.

---

## 3. CLI ↔ MCP Parity & LLM Context Efficiency

### Unified Diagnostics in CLI and MCP (`diag` / `sprut_diag`)
Single-pass smart home health diagnostics are available identically in both CLI and MCP:
- controller status and firmware version;
- degraded protocol extensions (Zigbee, BLE, HomeKit, MQTT);
- offline accessories grouped with compact target lists;
- recent `ERROR` log entries within a configurable time window.

### Filtering & Field Projection (`search` and `fields`)
To avoid flooding an AI assistant's context window with tens of kilobytes of JSON:
- `sprut_list_devices` supports `search` (case-insensitive name filter) and `room_id`.
- `sprut_list_devices`, `sprut_get_summary`, `sprut_get_history` (MCP) and all CLI commands support `fields` projection (`--fields hub.name,stats.accessories_offline`), returning only the requested fields.

---

## 4. Telemetry, Monitoring & Data Export

### Real-Time Event Streaming (`watch`)
Subscribe to live SprutHub events directly from the terminal to debug sensors, buttons, and automations:

```bash
spruttool watch --search "Kitchen" --count 10
spruttool watch --json
```

### History Export to CSV and JSONL
Export sensor telemetry (temperature, humidity, power usage) into standard formats for Excel, Python/pandas, or shell pipelines:

```bash
spruttool history "Power Meter" Power --days 30 --format csv > power.csv
spruttool history 1155 Temperature --hours 24 --format jsonl
```

---

## 5. Multi-Home Support & Terminal DX

### Multi-Profile Configuration (`--profile`)
Manage multiple SprutHub controllers (e.g., home and cabin) in a single `config.json` under `"profiles"` and switch with `--profile` or `SPRUTHUBCTL_PROFILE`:

```json
{
  "default_profile": "home",
  "profiles": {
    "home": { "host": "192.168.1.100", "token": "..." },
    "cabin": { "host": "10.8.0.15", "token": "..." }
  }
}
```

```bash
spruttool --profile cabin summary
```

### Shell Completion (`zsh` & `bash`)
Generate shell completion scripts in one line:

```bash
# zsh
eval "$(spruttool completion zsh)"

# bash
eval "$(spruttool completion bash)"
```

---

## 6. Single Shared Core

All domain logic (dashboard `summary` aggregation, device categorization, history statistics, diagnostics evaluation, name resolution, and field projection) lives in the pure in-process module [`spruthub_domain.py`](../spruthub_domain.py). Both CLI (`cli.py`) and MCP (`server.py`) run on the exact same engine, guaranteeing consistent behavior and fast offline testability.
