# Контракт `--fields` проекции и `schema --json`

- **Type:** `wayfinder:grilling`
- **Status:** closed
- **Assignee:** agent (session a831a304)
- **Blocked by:** `02-exit-codes-and-output-contract`

## Question

Какие точные решения нужны для проекции полей `--fields` (§5.3) и интроспекции дерева команд `schema --json` (§5.5):

1. Точное поведение `--fields`:
   - работает глобально для любой команды в JSON-режиме (до и после подкоманды)?
   - как определяем «конверт» для сохранения (`total`, `stats`, `hub`, `items`/список в корне)?
   - `parent-winner` (`--fields hub,hub.name` оставляет `hub` целиком);
   - запрещённые ключи (`__proto__`, `prototype`, `constructor`) → `exit 2` (`validation_error`);
   - что делать, если запрошенное поле отсутствует (пропустить или `null`)?
2. Точная схема `schema --json` прямо из `argparse`:
   - поля команды (`name`, `aliases`, `description`, `mutates`, `local`, `arguments`, `options`, `subcommands`);
   - поля опции/аргумента (`flags`, `name`, `takesValue`, `mandatory`, `type`, `choices`, `default`, `help`);
   - явные списки `MUTATING_COMMANDS` и `LOCAL_COMMANDS` в одном месте `cli.py`.
3. Нужны ли `projection_fields` в `schema --json` (хотя бы для основных read-команд: `summary`, `rooms`, `devices`, `scenarios`, `logs`, `extensions`, `diag`), или оставляем минимальным на первом этапе?

## Resolution

Приняты все 5 рекомендаций:

1. **Глобальность и область действия `--fields`:** `--fields` (comma-separated dot-paths) добавляется в общий `parent`-парсер рядом с `--json`/`--text` (см. [02-exit-codes-and-output-contract.md](02-exit-codes-and-output-contract.md)), работает и до, и после любой подкоманды. Применяется только в JSON-режиме; явное сочетание `--text --fields` возвращает `exit 2` (`validation_error`).
2. **Проекция на списках и объектах (без магии пагинационного конверта):**
   - если в корне JSON-ответа `list` (`rooms`, `devices`, `scenarios`, `logs`, `extensions`, `catalog list`) — проецируется каждый элемент списка;
   - если в корне `dict` (`info`, `summary`, `device`, `history`, `diag`) — проецируется сам объект по dot-путям (с правилом `parent-winner`: `--fields hub,hub.name` оставляет `hub` целиком);
   - логику авто-обнаружения пагинационных конвертов (`total`/`page`/`hasMore`/`items`) не добавляем, пока в CLI нет пагинации.
3. **Валидация ключей и отсутствующие поля:**
   - любой сегмент пути из `{"__proto__", "prototype", "constructor"}` или пустой/пробельный `--fields` → `exit 2` (`validation_error`) до запроса к хабу;
   - отсутствующие поля пропускаются (без подстановки `null`, чтобы не смешивать с честными `null` телеметрии из [03-diag-checks-and-issue-schema.md](03-diag-checks-and-issue-schema.md));
   - рекурсивная проекция работает только по `dict` (без спуска внутрь вложенных массивов).
4. **Структура `schema --json` из `argparse`:** генерируется обходом `argparse.ArgumentParser` (`_SubParsersAction`) без ручного дублирования флагов:
   - команда (включая вложенные `room *`, `scenario *`, `catalog *`, `skill *`): `name`, `aliases`, `description`, `mutates`, `local`, `arguments`, `options`, `subcommands`;
   - опция/аргумент: `flags` (`[]` для позиционных), `name` (`dest`), `takesValue`, `mandatory`, `type` (`"str"|"int"|"float"|"bool"|null`), `choices`, `default`, `help`;
   - явные `frozenset` в одном месте `cli.py`: `MUTATING_COMMANDS` (`install`, `install-mcp`, `skill install`, `switch`, `set`, `scenario run`, `restart`, `room create/rename/delete`) и `LOCAL_COMMANDS` (`install`, `install-mcp`, `skill show`, `skill install`, `schema`);
   - глобальные флаги (`--json`, `--text`, `--fields`) отдаются один раз на корне в `global_options`.
5. **`projection_fields` в `schema --json`:** добавляем компактный словарь `PROJECTION_FIELDS` для 7 основных read-команд (`summary`, `rooms`, `devices`, `scenarios`, `logs`, `extensions`, `diag`); для остальных команд поле не выводим (или `null`).
