# Проверки, схема `issues` и exit-коды для `diag` / `doctor`

- **Type:** `wayfinder:grilling`
- **Status:** closed
- **Assignee:** agent (session de23226f)
- **Blocked by:** `02-exit-codes-and-output-contract`

## Question

Какие точные решения нужны для однопроходной команды `diag` (алиас `doctor`, §2.2, §2.5, §2.6, §2.7 манифеста):

1. Минимальный список проверок за один быстрый прогон (конфиг/токен, соединение, `hub.list`, `extension.list`, `accessory.list`, последние `ERROR` в `log.list` — какие именно считаем `crit`, какие `warn`)?
2. Точная схема объекта `issue` и группировка по `(code, component, severity, actionable_fix)` с лимитом примеров `targets` (например, первые 5 + `and N more`).
3. Точные exit-коды `diag` и `diag --quiet`:
   - `ok` → `exit 0` и пустой `stdout` при `--quiet`;
   - `warn` / `crit` → какие коды возвращаем (например, `1` vs `12` для недоступного хаба/устройств, `3` для конфига, `4` для auth)?
4. Честная телеметрия (§2.6): при недоступности хаба какие поля строго получают `null` (JSON) / `N/A` (текст)?
5. Порог для логов (`--log-count` / окно по времени), чтобы старые `ERROR` не будили агента вечно.

## Resolution

Приняты все 5 рекомендаций:

1. **Минимальный набор проверок `diag` (алиас `doctor`):** однопроходный запуск без опроса `rooms`/`scenarios` и без `mute`/TTL/`--hot`:
   - локальная проверка конфига и токена (до подключения);
   - `hub.list` (через `client.get_hub_info()`) → `HUB_OFFLINE` (`crit`), если список пуст или `online is False`;
   - параллельно через `asyncio.gather` (общий таймаут 30s):
     - `extension.list`: только `enabled: True` и (`state != "LOADED"` или `online is False`) → `crit` для `bundleType == "CONTROLLER"`, `warn` для остальных (`BRIDGE`/`NOTIFICATION`/`PLUGIN`);
     - `accessory.list`: `online is False` → `warn`, а при 100% офлайн-устройств (`total > 0`) → `crit`;
     - `log.list`: свежие `ERROR` в заданном временном окне → `warn`.
2. **Схема `issue` и группировка:**
   - Группировка по `(code, component, severity, actionable_fix)`.
   - Плоская структура элемента `issues`: `code`, `component`, `severity`, `count`, `targets` (первые `5` примеров), `targets_truncated` (остаток `N - 5`; в тексте `... and N more (total)`), `cause`, `actionable_fix`.
   - Верхнеуровневый JSON-конверт: `{"status": "ok"|"warn"|"crit", "hub": {...}, "counts": {...}, "issues": [...]}`. Здоровые сущности в `issues` не попадают (exception-only).
3. **Exit-коды `diag` и поведение `--quiet`:**
   - Ошибки доступа/конфига наследуют матрицу из тикета [02-exit-codes-and-output-contract.md](02-exit-codes-and-output-contract.md): `3` (нет токена/битый конфиг), `4` (auth), `9` (timeout), `10` (network), `11` (RPC), `13` (invalid JSON).
   - При успешном опросе хаба:
     - `ok` → `exit 0`; с `--quiet` — полностью пустой `stdout` (0 байт);
     - `warn` → `exit 1`; с `--quiet` — компактные `issues`;
     - `crit` → `exit 12` (`provider_unavailable`); с `--quiet` — компактные `issues`.
4. **Честная телеметрия (§2.6):** все отсутствующие/неполученные поля и счётчики (`version`, `model`, `serial`, `accessories_*`, `extensions_degraded`, `recent_errors`) строго сериализуются как `null` в JSON и `N/A` в тексте (без подставных `0`, `""`, `"Unknown"`). При сбое отдельного параллельного запроса его счётчик остаётся `null`/`N/A`.
5. **Порог для логов:** флаги `--log-count` (default `50`) и `--log-window-minutes` (default `60`). Фильтр по полю `time` (мс epoch): учитываются только записи с `ERROR` в `level`, где `time > 0` и возраст `<= log_window_minutes`. Записи без `time` или старше окна игнорируются; свежие ошибки группируются по `path` (один `issue` на источник).
