# Матрица exit-кодов `0..14` и контракт `stdout`/`stderr`/auto-JSON

- **Type:** `wayfinder:grilling`
- **Status:** closed
- **Assignee:** agent (session ca328a24)
- **Blocked by:** none

## Question

Какие точные решения нужны для POSIX-рантайма и закрытой модели exit-кодов (§5.1, §5.2 манифеста) без правок `spruthub_client.py`:

1. Как фиксируем баг с `--json` в `argparse` (чтобы `--json` одинаково работал и до, и после любой подкоманды)?
2. Подтверждаем ли правило `auto-JSON`: если `!sys.stdout.isatty()` и не указан явный формат — автоматически отдаём JSON; нужна ли обратная страховка (например, `--pretty` / `--text`)?
3. Какой единый JSON-формат возвращают мутирующие команды (`switch`, `set`, `scenario run`, `room create/rename/delete`, `restart`), а также `history` без указанной характеристики?
4. Как точно маппим ошибки в `cli.py` на `0..14` + `130`:
   - `2` validation / ambiguity, `3` config / missing token, `4` auth, `6` not found, `7` confirmation_required (неинтерактивный `restart`/`room delete` без `--yes`),
   - `9` timeout (read), `10` network (read), `11` provider/RPC error, `13` invalid JSON response,
   - `14` outcome_unknown (timeout или обрыв соединения **во время мутирующей команды**),
   - `130` KeyboardInterrupt.
5. Формат ошибок в `stderr`: plain text или структурированный JSON в JSON-режиме (или только сообщение в `stderr`, без засорения `stdout`)?
6. Нужен ли `chmod 0o600` для legacy-копии `~/.config/spruthub/config.json` в `cmd_install`?

## Resolution

Приняты все 6 рекомендаций:

1. **Исправление `--json` в `argparse`:** глобальные флаги формата (`--json`, `--text`) выносятся в общий `parent`-парсер с `default=argparse.SUPPRESS` + `parser.set_defaults(json=False, text=False)` на корневом парсере; дубль `--json` из `p_summary` удаляется; `parent` подключается ко всем подкомандам (включая вложенные `room *`, `scenario *`, `catalog *`), чтобы флаг работал одинаково до и после подкоманды.
2. **Правило `auto-JSON`:** если ни `--json`, ни `--text` не переданы и `not sys.stdout.isatty()`, автоматически включается JSON-вывод. Флаг `--text` (взаимоисключающий с `--json`) служит явным оверрайдом обратно на человекочитаемый текст. В `SKILL.md` всегда указываем явный `--json`.
3. **JSON-формат мутаций и `history`:**
   - Мутирующие команды (`switch`, `set`, `scenario run`, `room create/rename/delete`, `restart`) в JSON-режиме возвращают плоский компактный объект `{"ok": true, "action": "<cmd>", ...}` с ключевыми полями результата (`accessory_id`, `service_id`, `characteristic_id`, `value`, `room_id`, `name`, `scenario_index`).
   - `history <accessory_id>` без указанной характеристики в JSON-режиме возвращает `{"accessory_id": ..., "name": ..., "characteristics": [...]}`.
4. **Матрица exit-кодов `0..14` + `130` в `cli.py` (без правок `spruthub_client.py`):**
   - Единый классификатор ошибок с параметром `mutates: bool` и дефолтным таймаутом `asyncio.wait_for(..., timeout=30)`:
   - `0` `success`, `1` `generic_failure`,
   - `2` `validation_error` (ошибки аргументов `argparse`, пустое имя комнаты, неоднозначный матч сценария/характеристики),
   - `3` `configuration_error` (отсутствует токен/`--host`, отсутствует `SKILL.md`, битый `config.json`),
   - `4` `authentication_error` (RPC-ошибка с маркером auth/token/unauthorized/forbidden/invalid password),
   - `6` `not_found` (комната, сценарий, характеристика, переключатель, шаблон каталога),
   - `7` `confirmation_required` (`restart` и `room delete` без `--yes`, когда `not sys.stdin.isatty()`),
   - `9` `timeout` (`TimeoutError` / `asyncio.TimeoutError` при read-команде),
   - `10` `network_error` (`RuntimeError("SprutHub connection lost: ...")` или `OSError` при read-команде),
   - `11` `provider_error` (`RuntimeError("SprutHub RPC Error: ...")` и прочие логические ошибки хаба, не попавшие в `4`),
   - `13` `invalid_response` (`json.JSONDecodeError` / невалидная структура ответа),
   - `14` `outcome_unknown` (`TimeoutError` или обрыв соединения / `OSError` **во время мутирующей команды** — слепой ретрай запрещён),
   - `130` `cancelled` (`KeyboardInterrupt`).
5. **Формат ошибок в `stderr`:** `stdout` при ошибке всегда пуст. В `stderr` при JSON-режиме пишется одна строка JSON: `{"error": {"code": "<symbolic>", "exit_code": <int>, "message": "<text>"}}`; в текстовом режиме — `Error: <text>`.
6. **Права legacy-копии конфига:** в `cmd_install` для `legacy_dir / "config.json"` также вызывается `chmod(0o600)` (в `try/except`).
