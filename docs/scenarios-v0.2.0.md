# Безопасное редактирование сценариев v0.2.0

MCP exposes четыре дополнительных инструмента. Все записывающие операции имеют `dry_run=true` по умолчанию.

## `sprut_get_scenario`

```json
{"index": "900"}
```

Возвращает полный `ScenarioMessage`, включая `data`, и SHA-256 `fingerprint` канонического JSON. Fingerprint нужен для optimistic concurrency.

## `sprut_create_scenario`

```json
{
  "definition": {
    "name": "MCP-TEST",
    "desc": "validation example",
    "active": false,
    "onStart": false,
    "sync": false,
    "type": "BLOCK",
    "data": "{\"blockId\":0,\"targets\":[]}"
  },
  "dry_run": true
}
```

Поддерживаются типы `BLOCK`, `LOGIC`, `GLOBAL`. `data` должен быть пустым или корректным JSON не более 1 MiB. Создание с `active=true` или `onStart=true` отклоняется.

## `sprut_update_scenario`

```json
{
  "index": "900",
  "expected_fingerprint": "64 lowercase hex characters",
  "definition": {
    "name": "MCP-TEST",
    "desc": "updated",
    "active": false,
    "onStart": false,
    "sync": false,
    "type": "BLOCK",
    "data": "{\"blockId\":0,\"targets\":[]}"
  },
  "dry_run": true
}
```

Перед обновлением читается текущее состояние. Несовпадение fingerprint вызывает `FingerprintMismatch` без записи. Реальное обновление всегда завершается повторным `scenario.get(expand="data")`.

## `sprut_delete_scenario`

Требует `index`, `expected_fingerprint` и `confirm_name`. Имя должно точно совпадать с текущим. Несовпадение fingerprint или имени отклоняет удаление. `dry_run=true` не вызывает RPC delete.

## Timeout и неизвестный результат

Если соединение оборвалось после отправки записи, результат считается неизвестным. Автоматический retry запрещён: сначала повторить `sprut_get_scenario` и сравнить состояние/fingerprint.

Аудит содержит только метаданные и не заменяет резервную копию полного сценария.
