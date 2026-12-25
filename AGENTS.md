# Instructions for AI Coding Assistants and Agents

This repository provides on-demand SprutHub smart home integration via `spruttool` (CLI aliases: `spruthubctl`, `sprut`) and an optional MCP server (`spruthub-mcp`).

## Key Paths

- Active agent skill: `skills/spruttool/SKILL.md` (`skills/spruthub/SKILL.md` is legacy — do not edit)
- CLI entrypoint & command contract: `cli.py` (live schema: `spruttool schema --json`)
- Manifest v2 roadmap & constraints: `docs/wayfinder/MAP.md`
- Tests: `tests/test_manifest_v2.py`

## Setup & Daily Usage

```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruttool install --host <HOST> --token <TOKEN>
```

Add `--mcp` to register the MCP server in Claude Desktop / Cursor. Credentials are saved to `~/.config/spruthubctl/config.json` (`0600`) and synced to legacy `~/.config/spruthub/config.json` if present.

For commands, flags, exit codes, and stop rules, read `skills/spruttool/SKILL.md` or run `spruttool schema --json`.

## Verification

Run unit tests via `uv` (creates/uses `.venv` automatically):

```bash
~/.local/bin/uv run python -m unittest -v tests/test_manifest_v2.py
```

Do not call `.venv/bin/python` directly on a fresh checkout before `uv run` has created `.venv`.
