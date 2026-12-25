# Instructions for AI Coding Assistants and Agents

This repository provides high-level SprutHub smart home integration for AI agents (Antigravity, Claude Code, Cursor, Cline, etc.) and MCP clients (Claude Desktop).

## 🚀 How to Install and Set Up

If the user asks you to **install**, **connect**, or **set up** this project from GitHub:

### 1. Required Credentials
To communicate with SprutHub, you need two values:
1. **Host/IP**: The local IP address or hostname of the SprutHub controller (e.g. `192.168.1.100` or `spruthub.local`).
2. **Token**: The local password / token (from SprutHub Web UI -> Settings -> Users -> Owner -> "Local password").

If the user did not provide them, ask the user for their SprutHub IP and local password.

### 2. Run the Installer
Once you have the host and token, execute:

```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl install --host <HOST> --token <TOKEN>
```

*(Add `--mcp` if the user also requested MCP integration for Claude Desktop or Cursor).*

### What the installer does automatically:
- Saves credentials to `~/.config/spruthubctl/config.json` with permissions `600` (and syncs to `~/.config/spruthub/`).
- Installs the Agent Skill to `~/.gemini/config/skills/spruthub/SKILL.md` (Antigravity) and `~/.claude/skills/spruthub/SKILL.md` (Claude Code).
- Verifies live connectivity with the SprutHub controller.
- (Optional) Registers the MCP server in Claude Desktop and Cursor.

## 🛠️ Everyday Smart Home Control (On-Demand CLI)

After installation, interact with SprutHub on-demand via `spruthubctl` (fast, 0 background daemon RAM):

```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruthubctl <command> [args]
```

*(Alias `sprut` is also available when installed locally).*

### Essential Commands:
- **Dashboard overview**: `spruthubctl summary`
- **List rooms & current sensors**: `spruthubctl rooms`
- **List devices in room**: `spruthubctl devices --room <room_id>`
- **Find device by name**: `spruthubctl devices --search "люстра"`
- **Turn ON/OFF switch/light/outlet**: `spruthubctl switch <accessory_id> on` / `off`
- **Set characteristic**: `spruthubctl set <aId> <sId> <cId> <value>`
- **Telemetry history**: `spruthubctl history <aId> <cId> --days 7`
- **Scenarios**: `spruthubctl scenarios` / `spruthubctl scenario run <idx>`
- **Logs**: `spruthubctl logs --count 50`
