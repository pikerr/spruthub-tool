# SprutHub Tool (`spruttool` / `spruthubctl`)

[![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)

🌐 **English** | [Русский](README.ru.md)

High-level **SprutHub** smart home integration for LLM assistants (Antigravity, Claude Desktop, Cursor, Claude Code, Cline, etc.) and system administrators.

Provides two operating modes in a single package:
1. **On-Demand CLI (`spruttool`, aliases `spruthubctl` / `sprut` / `spruthub-cli`) + Skill** — ultra-lightweight on-demand execution for terminal and AI agents (Antigravity, Claude Code) with zero idle RAM and zero context window overhead (~80 ms per request, 0 bytes RAM when idle).
2. **MCP Server (`spruthub-mcp`)** — standard Model Context Protocol server (for clients without terminal access, such as Claude Desktop).

---

## Key Features

* ⚡ **Direct Local WebSocket:** connects directly to the hub on your local network (`ws://<IP>/spruthub`), sub-5 ms latency, 100% local without cloud dependency.
* 🧠 **Semantic Facade over Raw RPC:** normalizes payloads, filters protocol noise, and resolves services so LLMs can act in a single step.
* 🛡️ **Automatic Type Normalization:** wraps standard types (`bool`, `int`, `float`, `str`) into SprutHub value objects (`boolValue`, `intValue`, etc.).
* 💡 **Smart Switching (`switch`):** no need to know exact `service_id` or `characteristic_id` — automatically locates the target `Switch`/`Lightbulb`/`Outlet` service, even by device name.
* 🔒 **Secure Authentication:** uses the local hub password (token) without storing your cloud account master password.
* 🚀 **Zero Overhead (Hybrid Architecture):** works both as a background MCP server and as a fast on-demand CLI.

---

## ⚡ Quick Install (Prompt-ready)

### If you use an AI agent (Antigravity, Claude Code, Cursor, Cline):
Just send your assistant a message with the repository link:
> "Install https://github.com/pikerr/spruthub-tool. My host is `192.168.1.100`, local password: `YOUR_PASSWORD`"

The agent will read [AGENTS.md](AGENTS.md) and set everything up in one step.

### Manual terminal install:
```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruttool install --host 192.168.1.100 --token YOUR_PASSWORD
```
*(Add `--mcp` to also register the MCP server in Claude Desktop / Cursor)*.

The command automatically:
1. Saves configuration to `~/.config/spruthubctl/config.json` (`0600`) and syncs legacy `~/.config/spruthub/config.json` if the directory exists.
2. Installs the ready-to-use `spruttool` Agent Skill into `~/.gemini/config/skills/spruttool/`, as well as `~/.claude/skills/spruttool/` and `~/.agents/skills/spruttool/` (if those directories exist).
3. Verifies connectivity to your SprutHub controller.

---

## Architecture: Dual Interface (CLI + MCP)

```mermaid
flowchart TD
    subgraph Clients["Clients & Assistants"]
        Claude["Claude Desktop / Cursor<br/>(no-terminal clients)"]
        Terminal["Antigravity / Claude Code / Terminal<br/>(on-demand agents)"]
    end

    subgraph Package["Package spruthubctl"]
        CLI["CLI & Skill (cli.py)<br/>spruttool (spruthubctl / sprut)<br/>On-Demand (80ms, 0 RAM)"]
        MCP["MCP Server (server.py)<br/>spruthub-mcp<br/>Stdio JSON-RPC daemon"]
        Core["SprutHubClient + spruthub_domain<br/>Semantic facade, domain logic & WS transport"]
    end

    Hub[("SprutHub Controller<br/>ws://IP/spruthub")]

    Terminal -->|uvx / CLI| CLI
    Claude -->|MCP Protocol| MCP
    CLI --> Core
    MCP --> Core
    Core -->|Local WebSocket| Hub
```

---

## Commands & MCP Tools

*(Primary command: `spruttool`; aliases: `spruthubctl`, `sprut`, `spruthub-cli`. Global flags: `--json`, `--text`, `--fields a,b.c`, `--profile NAME`, `--dry-run`; JSON mode is enabled automatically when stdout is not a TTY).*

| Category | CLI Command | MCP Tool | Description |
|---|---|---|---|
| **Hub & System** | `spruttool summary` | `sprut_get_summary` | Comprehensive dashboard: hub status, account, rooms with devices, extensions, stats. |
| | `spruttool info` | `sprut_get_hub_info` | Brief controller info (name, model, serial, firmware version, online status). |
| | `spruttool restart [--yes]` | `sprut_restart_hub` | Restart the SprutHub controller service. |
| **Rooms** | `spruttool rooms` | `sprut_list_rooms` | List rooms with real-time sensor summaries. |
| | `spruttool room create <name>` | `sprut_create_room` | Create a new room. |
| | `spruttool room rename <id> <name>` | `sprut_update_room` | Rename an existing room. |
| | `spruttool room delete <id> [--yes]` | `sprut_delete_room` | Delete a room (with confirmation). |
| | `spruttool room switch <room> <on/off>` | — | Batch switch all controllable devices in a room ON or OFF. |
| **Devices** | `spruttool devices [--room ID] [-s query]` | `sprut_list_devices` | List devices and current states (with room filter, search, and `fields` projection). |
| | `spruttool device <ID>` | `sprut_get_device` | Full accessory structure (services, characteristics, metadata). |
| | `spruttool switch <ID_or_name> <on/off>` | `sprut_set_switch` | Turn any relay, switch, outlet, or light ON/OFF (by ID or name). |
| | `spruttool set <ID_or_name> <sId> <cId> <val>` | `sprut_set_characteristic` | Set any characteristic value (brightness, temperature, mode). |
| **History & Events** | `spruttool history <ID_or_name> [char] [--days N] [--format csv\|jsonl]` | `sprut_get_history` | Fetch time-series telemetry, compute analytics (min/max/avg/delta), and export CSV/JSONL. |
| | `spruttool watch [-n count] [-s query]` | — | Stream live SprutHub events in real time. |
| **Scenarios** | `spruttool scenarios [-s query]` | `sprut_list_scenarios` | List automation scenarios and their active status. |
| | `spruttool scenario run <name_or_idx>` | `sprut_run_scenario` | Trigger an automation scenario by name or index. |
| **Diagnostics** | `spruttool diag [--quiet]` *(alias `doctor`)* | `sprut_diag` | Single-pass diagnostics for hub, extensions, offline devices, and recent `ERROR` logs (`ok`→`0`, `warn`→`1`, `crit`→`12`). |
| | `spruttool logs [--count N] [--level LVL]` | `sprut_get_logs` | View controller system logs and driver errors. |
| | `spruttool extensions` | `sprut_list_extensions` | Status of installed protocol extensions (Zigbee, BLE, HomeKit, MQTT, etc.). |
| **Template Catalog** | `spruttool catalog list [-s query]` | `sprut_list_catalog` | Search and browse supported device templates in the catalog. |
| | `spruttool catalog get <model_or_file>` | `sprut_get_catalog_template` | Inspect schema and service mapping of a specific device template. |
| **CLI / Skill** | `spruttool schema --json` | — | Machine-readable schema of all commands, flags, `mutates`, and `projection_fields`. |
| | `spruttool skill show\|install` | — | Print or install `skills/spruttool/SKILL.md`. |
| | `spruttool completion bash\|zsh` | — | Generate shell completion script for `bash` or `zsh`. |

> ✨ **Product Feature Overview & Use Cases:** [docs/FEATURES.md](docs/FEATURES.md) ([Русский](docs/FEATURES.ru.md))  
> 📖 **Low-Level Protocol Reference:** [docs/SPRUTHUB_API.md](docs/SPRUTHUB_API.md) — map of all 18 modules and 62 RPC methods of the SprutHub core.

---

## Where to Find Your Token (Local Password)?

It takes 10 seconds in the SprutHub web UI:

1. Open the hub web interface in your browser (`http://<HUB_IP>`).
2. Go to **Settings** → **Users** → open your user card (Owner).
3. Copy the value from the **Local Password** field (generate a new one if needed).

---

## Configuration

Only two parameters are required: **hub IP/host** and **local password (token)**.

Configuration is resolved in priority order (highest to lowest):
1. Environment variables (`SPRUTHUBCTL_*` / `SPRUTHUB_*`: `HOST`/`IP`/`WS_URL`, `TOKEN`, plus optional `SERIAL`, `CID`, `TIMEOUT`, `PROFILE`).
2. Local `./config.json` in the working directory.
3. System config file:
   * Linux / macOS: `~/.config/spruthubctl/config.json` (or `~/.config/spruthub/config.json`)
   * Windows: `%APPDATA%\spruthubctl\config.json` (or `%APPDATA%\spruthub\config.json`)

Example `config.json`:
```json
{
  "host": "192.168.1.100",
  "token": "YOUR_LOCAL_PASSWORD"
}
```
*(Also supports `"ws_url"`, `"serial"`, `"cid"`, `"timeout"` in seconds (default `20.0`), and `"profiles"` / `"default_profile"` for multiple hubs).*

---

## Usage Modes

### Mode 1: Skill for Antigravity / Claude Code (Recommended)

Ideal mode: **0 bytes idle RAM, 0 extra context tokens**.

No manual copying needed:
```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruttool install --host 192.168.1.100 --token YOUR_PASSWORD
```
This automatically saves credentials (`0600`), installs the `spruttool` skill into detected agent directories, and verifies hub connectivity.

---

### Mode 2: MCP Server (for Claude Desktop / Cursor)

#### Automatic registration (Recommended):
Registers the server in Claude Desktop and/or Cursor in one command (creating a `.bak` backup of the existing config):
```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruttool install-mcp --host 192.168.1.100 --token YOUR_PASSWORD
```
*(Or pass `--mcp` during initial install: `spruttool install --mcp`).*

#### Manual configuration:
Add to `claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "spruthub": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/pikerr/spruthub-tool[mcp]", "spruthub-mcp"],
      "env": {
        "SPRUTHUB_HOST": "192.168.1.100",
        "SPRUTHUB_TOKEN": "YOUR_LOCAL_PASSWORD"
      }
    }
  }
}
```

---

## License

[MIT](LICENSE)
