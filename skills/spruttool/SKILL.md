---
name: spruttool
description: Control and diagnose SprutHub smart home (lights, switches, rooms, sensors, history, scenarios, logs, extensions, catalog) on-demand via CLI. Use for "включи свет", "выключи розетку", "какая температура", "история датчика", "запусти сценарий", "покажи логи", "проверь хаб", "diag", "создай комнату".
metadata:
  version: "__VERSION__"
---

# SprutTool — SprutHub CLI

On-demand CLI (`spruttool`, aliases `spruthubctl` / `sprut`). No background daemon.

## Execution

```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruttool <command> --json
```

First invocation in a session may use `uvx --refresh`; omit `--refresh` for subsequent calls.

## Auth Resolution

1. ENV: `SPRUTHUBCTL_HOST`/`SPRUTHUBCTL_TOKEN` or `SPRUTHUB_HOST`/`SPRUTHUB_TOKEN`
2. Config: `~/.config/spruthubctl/config.json` (`0600`), fallback `~/.config/spruthub/config.json`

## Required Protocol

1. **Diagnose first:** `spruttool diag --json` (`--quiet` returns empty stdout on `ok` / exit `0`, `1` on `warn`, `12` on `crit`).
2. **Inspect schema:** `spruttool schema --json` for exact commands, flags, `mutates`, and `projection_fields`.
3. **Project payloads:** always pass `--json` and narrow output with `--fields a,b.c`.

## Core Commands

- Read: `info`, `summary`, `rooms`, `devices`, `device`, `history`, `scenarios`, `logs`, `extensions`, `catalog list|get`, `diag` (`doctor`).
- Mutate: `switch`, `set`, `scenario run`, `room create|rename|delete`, `restart`.
- Local: `skill show|install`, `schema`, `install`, `install-mcp`.

Use `spruttool schema --json` for exact arguments, flags, `mutates`, and `projection_fields`.

## Stop Rules

- **Exit `7` (`confirmation_required`):** destructive command (`restart`, `room delete`) needs explicit human confirmation before retrying with `--yes`.
- **Exit `14` (`outcome_unknown`):** timeout or connection drop during a mutation. **Do NOT blindly retry** — inspect current state first.
- **Exit `3` (`configuration_error`) / `4` (`authentication_error`):** stop and ask the user for valid host/token or run `spruttool install`.

## References

- Command contract: `spruttool schema --json`
- API reference: `docs/SPRUTHUB_API.md`
