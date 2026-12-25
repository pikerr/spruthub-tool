# Wayfinder Map: SprutHub Tool → Agentic Tool Manifest v2

- **Branch:** `feat/manifest-v2` (from `main` `c5907c7`)
- **Label:** `wayfinder:map`
- **Tracker:** local markdown (`docs/wayfinder/`)

## Destination

Привести CLI-контур `spruthub-tool` в ветке `feat/manifest-v2` к базовому ядру `~/src/agentic-tool-manifest/AGENTIC_TOOL_MANIFEST.md` (бинарник `spruttool` с алиасами `spruthubctl`/`sprut`, единый Protocol-First `SKILL.md` + `skill show`/`install`, закрытая матрица exit-кодов `0..14`/`130` и auto-JSON при `!isTTY`, `diag`/`doctor` с `--quiet` и exception-only `issues`, `--fields` проекция и `schema --json`) — без конфликтов с открытыми PR `#1` и `#2`.

## Notes

- **Reference manifest:** `~/src/agentic-tool-manifest/AGENTIC_TOOL_MANIFEST.md`
- **Skills for resolving tickets:** `ponytail`, `grilling`, `domain-modeling`
- **Hard constraints:**
  - Python через `uv` / `.venv`, без новых runtime-зависимостей (только stdlib + существующий `websockets`).
  - Не трогаем `spruthub_client.py` (PR `#1`), `server.py` (PR `#1` и PR `#2`), `version` в `pyproject.toml` (PR `#2`).
  - В `[project.scripts]` добавляем `spruttool = "cli:main"`, сохраняя `spruthubctl`, `sprut`, `spruthub-cli`, `spruthub-mcp`.
  - Внешние репо `shady2k/spruthub-client` без лицензии — заимствуем только идеи, не код.

## Decisions so far

- **Scope & Destination (Q1):** Ядро manifest-v2 только для CLI-контура в `feat/manifest-v2`; тяжёлые разделы манифеста (keyring, профили, host-first, MCP-автогенерация) — в `Out of scope`.
- **Tracker (Q2):** Локальные markdown-файлы в `docs/wayfinder/`, чтобы не засорять GitHub Issues при открытых PR `#1` и `#2`.
- **Skill name (Q3):** Переименовываем скилл в `spruttool` (`skills/spruttool/SKILL.md`, установка в `~/.*/skills/spruttool/SKILL.md`), алиасы `spruthubctl`/`sprut` остаются только в CLI.
- **Open PR boundary (Q4):** `spruthub_client.py`, `server.py` и `version` в `pyproject.toml` заморожены; классификация ошибок (`TimeoutError` → `9`/`14`, `RuntimeError`/`OSError` → `10`/`11`/`4`, `JSONDecodeError` → `13`) живёт в `cli.py`.
- **Config & ENV (Q5):** Сохраняем `~/.config/spruthubctl/config.json` (fallback `~/.config/spruthub/config.json`) и префиксы `SPRUTHUBCTL_*` / `SPRUTHUB_*` без добавления `SPRUTTOOL_*`.
- **Diag scope (Q6):** Однопроходный `diag` (алиас `doctor`) без `mute`/TTL/`suppressions.json` и без `--hot`/cold.
- **[Контракт единого `SKILL.md` (`skill show` / `skill install`)](tickets/01-skill-protocol-first-contract.md):** Protocol-First `skills/spruttool/SKILL.md` (~45–55 строк, 1-строчный `uvx --refresh`), чтение с диска без дубля в `cli.py`, `skill install` для Gemini/Claude/Agents + warning на старый `spruthub/SKILL.md`, `metadata.version` из `importlib.metadata` и минимальный `skillHint` (1/сутки в `stderr`).
- **[Матрица exit-кодов `0..14` и контракт `stdout`/`stderr`/auto-JSON](tickets/02-exit-codes-and-output-contract.md):** общий `parent`-парсер (`--json`/`--text`, `SUPPRESS`), auto-JSON при `!isTTY`, плоский `{"ok": true, "action": ...}` для мутаций, классификатор ошибок `0..14`/`130` с `mutates: bool` и `exit 14` при таймауте/обрыве мутации, JSON-ошибка в `stderr` при JSON-режиме, `chmod 0o600` для legacy-конфига.
- **[Проверки, схема `issues` и exit-коды для `diag` / `doctor`](tickets/03-diag-checks-and-issue-schema.md):** однопроходный `diag` (`config` → `hub.list` → `extension.list`/`accessory.list`/`log.list`), exception-only `issues` с группировкой и лимитом `targets` 5, `ok`→`0` (тишина при `--quiet`), `warn`→`1`, `crit`→`12`, честные `null`/`N/A`, фильтр логов `--log-count 50` / `--log-window-minutes 60`.
- **[Контракт `--fields` проекции и `schema --json`](tickets/04-fields-projection-and-schema-json.md):** глобальный `--fields` в `parent`-парсере (`--text --fields` → `exit 2`), поэлементная проекция `list` и dot-пути для `dict` (`parent-winner`, пропуск отсутствующих, запрет `__proto__`/`prototype`/`constructor` → `exit 2`), `schema --json` из `argparse` с `MUTATING_COMMANDS`/`LOCAL_COMMANDS`/`global_options` и `PROJECTION_FIELDS` для 7 read-команд.

## Open Tickets

- **Frontier (unblocked):** none
- **Blocked:** none

## Not yet specified

- **Raw passthrough (`spruttool call <method> [json]`)** по §3.4 манифеста — идея из `shady2k/spruthub-mcp-server` (`spruthub_call_method`), но обязательно с защитными барьерами для мутирующих методов (а не слепой доступ ко всему JSON-RPC).
- **Расширенные фильтры `devices`** (`--online` / `--offline`, `--service-type`, фильтр по имени комнаты вместо двухшагового `rooms` → `devices --room <id>`) — идея из `accessory.search` в `shady2k/spruthub-client` (§2.4 манифеста).
- **Сверка JSON-RPC полей** (`hub`, `accessory`, `scenario`, `room`, `log`) с нашим `docs/SPRUTHUB_API.md` при уточнении контрактов CLI (используя `shady2k/spruthub-client` только как справочник, без копирования кода).
- **Пост-мержевый рефакторинг после PR `#1` и `#2`**: заменить парсинг префиксов `RuntimeError` в `cli.py` на типизированные исключения из `spruthub_client.py` и убрать дублирование логики `summary`/`switch` между `cli.py` и `server.py`.

## Out of scope

- Изменения `server.py`, `spruttool mcp serve` и автогенерация MCP из `argparse` (§5.5) — конфликтует с открытым PR `#2`.
- Каскад секретов keyring / Bitwarden / KeePassXC (§5.6) — лишние зависимости и объём для текущей итерации.
- Профили/`@alias`, `mute` с TTL, `suppressions.json` и Two-Speed Sentry (`--hot`/cold) (§2.8–2.9, §4) — избыточно для одного домашнего хаба.
- Host-first адресация `<target>/<subscope>` (§6.3) — ломает обратную совместимость CLI.
- `log-watcher` / потоковый стриминг логов и очередь запросов (из `shady2k/spruthub-client`) — не нужно для on-demand CLI.
