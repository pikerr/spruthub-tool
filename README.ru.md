# SprutHub Tool (`spruttool` / `spruthubctl`)

[![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)

🌐 [English](README.md) | **Русский**

Высокоуровневая интеграция **SprutHub** для LLM-ассистентов (Antigravity, Claude Desktop, Cursor, Claude Code, Cline и др.) и системных администраторов.

Предоставляет два формата работы в одном пакете:
1. **On-Demand CLI (`spruttool`, алиасы `spruthubctl` / `sprut` / `spruthub-cli`) + Skill** — ультралегковесный запуск по требованию для терминала и AI-агентов (Antigravity, Claude Code) с нулевым оверхедом по RAM и контекстному окну (~80 мс на запрос, 0 байт RAM в простое).
2. **MCP Server (`spruthub-mcp`)** — стандартный сервер Model Context Protocol (для клиентов без доступа к терминалу, например Claude Desktop).

---

## Ключевые особенности

* ⚡ **Прямой локальный WebSocket:** прямое подключение к хабу в локальной сети (`ws://<IP>/spruthub`), нулевые задержки (< 5 мс), полная автономность без зависимости от облака.
* 🧠 **Семантический фасад вместо сырого RPC:** сервер берет на себя нормализацию данных, фильтрацию служебного мусора и разрешение сервисов, позволяя LLM работать за 1 шаг.
* 🛡️ **Автоматическая нормализация типов:** упаковка базовых типов (`bool`, `int`, `float`, `str`) в структуры SprutHub (`boolValue`, `intValue` и др.).
* 💡 **Умное переключение (`switch`):** вам не нужно знать точный `service_id` или `characteristic_id` реле — система автоматически найдёт целевую службу `Switch`/`Lightbulb`/`Outlet`, в том числе по имени устройства.
* 🔒 **Безопасная аутентификация:** работа по локальному паролю (токену) без необходимости хранить мастер-пароль от аккаунта.
* 🚀 **Нулевой оверхед (Hybrid Architecture):** поддержка работы как в виде фонового MCP-сервера, так и через легковесный CLI.

---

## ⚡ Быстрая установка (Prompt-ready)

### Если вы используете AI-агента (Antigravity, Claude Code, Cursor, Cline):
Просто отправьте вашему ассистенту сообщение со ссылкой на репозиторий:
> «Установи https://github.com/pikerr/spruthub-tool. Мой хост: `192.168.1.100`, локальный пароль: `ВАШ_ПАРОЛЬ`»

Агент прочитает [AGENTS.md](AGENTS.md) и выполнит всё сам за один шаг.

### Установка вручную в терминале:
```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruttool install --host 192.168.1.100 --token ВАШ_ПАРОЛЬ
```
*(Для регистрации MCP-сервера в Claude Desktop / Cursor добавьте флаг `--mcp`)*.

Команда автоматически:
1. Сохраняет конфигурацию в `~/.config/spruthubctl/config.json` (`0600`) и синхронизирует legacy `~/.config/spruthub/config.json`, если каталог существует.
2. Устанавливает готовый Agent Skill `spruttool` в `~/.gemini/config/skills/spruttool/`, а также в `~/.claude/skills/spruttool/` и `~/.agents/skills/spruttool/` (если эти каталоги существуют).
3. Проверяет связь с вашим контроллером SprutHub.

---

## Архитектура: Двойной интерфейс (CLI + MCP)

```mermaid
flowchart TD
    subgraph Clients["Клиенты и Ассистенты"]
        Claude["Claude Desktop / Cursor<br/>(клиенты без терминала)"]
        Terminal["Antigravity / Claude Code / Терминал<br/>(on-demand агенты)"]
    end

    subgraph Package["Пакет spruthubctl"]
        CLI["CLI & Skill (cli.py)<br/>spruttool (spruthubctl / sprut)<br/>On-Demand (80ms, 0 RAM)"]
        MCP["MCP Server (server.py)<br/>spruthub-mcp<br/>Stdio JSON-RPC daemon"]
        Core["SprutHubClient + spruthub_domain<br/>Семантический фасад, доменная логика и WS-транспорт"]
    end

    Hub[("SprutHub Controller<br/>ws://IP/spruthub")]

    Terminal -->|uvx / CLI| CLI
    Claude -->|MCP Protocol| MCP
    CLI --> Core
    MCP --> Core
    Core -->|Локальный WebSocket| Hub
```

---

## Инструменты и команды

*(Основная команда — `spruttool`; также доступны алиасы `spruthubctl`, `sprut` и `spruthub-cli`. Глобальные флаги: `--json`, `--text`, `--fields a,b.c`, `--profile NAME`, `--dry-run`; при `!isTTY` автоматически включается JSON).*

| Категория | Команда CLI | MCP Tool | Описание |
|---|---|---|---|
| **Хаб и система** | `spruttool summary` | `sprut_get_summary` | Комплексная сводка: статус хаба, аккаунт, комнаты с устройствами, расширения, статистика. |
| | `spruttool info` | `sprut_get_hub_info` | Краткая информация о контроллере (имя, модель, серийник, версия ПО, онлайн-статус). |
| | `spruttool restart [--yes]` | `sprut_restart_hub` | Перезагрузка контроллера / службы SprutHub. |
| **Комнаты** | `spruttool rooms` | `sprut_list_rooms` | Список комнат со сводкой датчиков в реальном времени. |
| | `spruttool room create <name>` | `sprut_create_room` | Создание новой комнаты. |
| | `spruttool room rename <id> <name>` | `sprut_update_room` | Переименование существующей комнаты. |
| | `spruttool room delete <id> [--yes]`| `sprut_delete_room` | Удаление комнаты (с подтверждением). |
| | `spruttool room switch <room> <on/off>` | — | Пакетное включение/выключение всех управляемых устройств в комнате. |
| **Устройства** | `spruttool devices [--room ID] [-s query]` | `sprut_list_devices` | Список устройств и их текущих состояний (с фильтрацией по комнате, поиском и проекцией `fields`). |
| | `spruttool device <ID>` | `sprut_get_device` | Полная развернутая структура аксессуара (сервисы, характеристики, метаданные). |
| | `spruttool switch <ID_or_name> <on/off>` | `sprut_set_switch` | Быстрое включение/выключение реле, выключателя, розетки или лампы (по ID или имени). |
| | `spruttool set <ID_or_name> <sId> <cId> <val>` | `sprut_set_characteristic` | Установка любого значения характеристики (яркость, температура, режим). |
| **История и события** | `spruttool history <ID_or_name> [char] [--days N] [--format csv\|jsonl]` | `sprut_get_history` | Выгрузка временных рядов, аналитика (min/max/avg/delta) и экспорт в CSV/JSONL. |
| | `spruttool watch [-n count] [-s query]` | — | Стриминг событий SprutHub в реальном времени. |
| **Сценарии** | `spruttool scenarios [-s query]` | `sprut_list_scenarios` | Список настроенных сценариев автоматизации и их статус. |
| | `spruttool scenario run <name_or_idx>` | `sprut_run_scenario` | Запуск сценария автоматизации по имени или индексу. |
| **Диагностика** | `spruttool diag [--quiet]` *(алиас `doctor`)* | `sprut_diag` | Однопроходная диагностика хаба, расширений, устройств и свежих `ERROR` в логах (`ok`→`0`, `warn`→`1`, `crit`→`12`). |
| | `spruttool logs [--count N] [--level LVL]` | `sprut_get_logs` | Просмотр системных логов контроллера и ошибок драйверов. |
| | `spruttool extensions` | `sprut_list_extensions` | Статус всех протокольных расширений (Zigbee, BLE, HomeKit, MQTT и др.). |
| **Каталог шаблонов**| `spruttool catalog list [-s query]` | `sprut_list_catalog` | Поиск и просмотр шаблонов поддерживаемых устройств в каталоге. |
| | `spruttool catalog get <model_or_file>` | `sprut_get_catalog_template` | Получение схемы и маппинга сервисов конкретного шаблона оборудования. |
| **CLI / Skill** | `spruttool schema --json` | — | Машиночитаемая схема всех команд, флагов, `mutates` и `projection_fields`. |
| | `spruttool skill show\|install` | — | Показать или установить `skills/spruttool/SKILL.md`. |
| | `spruttool completion bash\|zsh` | — | Генерация скрипта автодополнения для терминала. |

> ✨ **Продуктовый обзор возможностей и сценариев использования:** [docs/FEATURES.ru.md](docs/FEATURES.ru.md) ([English](docs/FEATURES.md))  
> 📖 **Полная документация низкоуровневого протокола:** [docs/SPRUTHUB_API.md](docs/SPRUTHUB_API.md) — карта всех 18 модулей и 62 RPC-методов ядра SprutHub.

---

## Где взять токен (локальный пароль)?

Всё настраивается за 10 секунд прямо из веб-интерфейса SprutHub:

1. В браузере откройте веб-интерфейс хаба (`http://<IP_ХАБА>`).
2. Перейдите в **Настройки** → **Пользователи** → откройте карточку вашего пользователя (Владелец).
3. Скопируйте значение из поля **«Локальный пароль»** (при необходимости можно сгенерировать новый кнопкой *«Сгенерировать новый пароль»*).

---

## Конфигурация

Для работы требуется всего два параметра: **IP-адрес (или хост) хаба** и **локальный пароль**.

Конфигурация автоматически определяется по цепочке (от высшего приоритета к низшему):
1. Переменные окружения (`SPRUTHUBCTL_*` / `SPRUTHUB_*`: `HOST`/`IP`/`WS_URL`, `TOKEN`, а также опциональные `SERIAL`, `CID`, `TIMEOUT`, `PROFILE`).
2. Локальный файл `./config.json` в рабочей директории.
3. Системный файл конфигурации:
   * Linux / macOS: `~/.config/spruthubctl/config.json` (или `~/.config/spruthub/config.json`)
   * Windows: `%APPDATA%\spruthubctl\config.json` (или `%APPDATA%\spruthub\config.json`)

Пример `config.json`:
```json
{
  "host": "192.168.1.100",
  "token": "ВАШ_ЛОКАЛЬНЫЙ_ПАРОЛЬ"
}
```
*(Также поддерживаются `"ws_url"`, `"serial"`, `"cid"`, `"timeout"` в секундах (по умолчанию `20.0`), а также `"profiles"` / `"default_profile"` для нескольких хабов).*

---

## Варианты использования

### Режим 1: Skill для Antigravity / Claude Code (Рекомендуется)

Идеальный режим: **0 байт RAM в простое, 0 лишних токенов в контексте**.

Ничего вручную копировать не нужно:
```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruttool install --host 192.168.1.100 --token ВАШ_ПАРОЛЬ
```
Команда автоматически сохранит данные (`0600`), установит скилл в найденные каталоги агентов и проверит соединение с хабом.

---

### Режим 2: MCP Server (для Claude Desktop / Cursor)

#### Автоматическая регистрация (Рекомендуется):
Одной командой зарегистрирует сервер в Claude Desktop и/или Cursor (с сохранением резервной копии старого конфига):
```bash
uvx --from git+https://github.com/pikerr/spruthub-tool spruttool install-mcp --host 192.168.1.100 --token ВАШ_ПАРОЛЬ
```
*(Либо передайте флаг `--mcp` при первой установке: `spruttool install --mcp`)*.

#### Ручная настройка:
Если вы предпочитаете прописать конфиг вручную в `claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "spruthub": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/pikerr/spruthub-tool[mcp]", "spruthub-mcp"],
      "env": {
        "SPRUTHUB_HOST": "192.168.1.100",
        "SPRUTHUB_TOKEN": "ВАШ_ЛОКАЛЬНЫЙ_ПАРОЛЬ"
      }
    }
  }
}
```

---

## Лицензия

[MIT](LICENSE)
