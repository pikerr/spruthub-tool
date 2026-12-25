# Changelog

Все изменения версионируются по SemVer.

## 0.2.0 — 2026-12-06

- Добавлены необязательные `cid` и настраиваемые WebSocket timeouts для обоих env-префиксов.
- Добавлен `ScenarioService` с dry-run, SHA-256 fingerprint, защитой от lost update и read-back.
- Добавлены MCP-инструменты `sprut_get_scenario`, `sprut_create_scenario`, `sprut_update_scenario`, `sprut_delete_scenario`.
- Создание ограничено неактивными сценариями без запуска при старте; удаление требует точного имени.
- Добавлены unit и in-process MCP contract-тесты; MCP exposes 22 инструмента.

## 0.1.0 — 2026-12-06

- Создан приватный mirror `pikerr/spruthubctl` на commit `5a0795ad6c0cfb9a60fceb7c7f161504de6d3e34`.
- Зафиксирован read-only контракт Sprut.hub 1.12.8 без учётных данных и внутренних адресов.
- Добавлены процедуры upstream merge и публикации отдельных публичных патчей.
- Baseline MCP подтверждён: 18 исходных инструментов, без подключения к хабу.
