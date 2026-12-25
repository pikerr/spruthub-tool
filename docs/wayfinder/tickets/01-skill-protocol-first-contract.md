# Контракт единого `SKILL.md` (`skill show` / `skill install`)

- **Type:** `wayfinder:grilling`
- **Status:** closed
- **Assignee:** agent (session d5e1e3e5)
- **Blocked by:** none

## Question

Какие точные решения нужны для единого источника правды `skills/spruttool/SKILL.md` (§5.4, §5.4.1, §6.1 манифеста):

1. Какие разделы и триггерные фразы входят в Protocol-First `SKILL.md` (<70 строк), и убираем ли полностью `Session-First Refresh Policy` (или оставляем одной строкой)?
2. Как именно `cli.py` загружает `SKILL.md` (чтение файла `Path(__file__).resolve().parent / "skills/spruttool/SKILL.md"` — проверить поведение из editable/wheel установки)?
3. В какие директории пишет `skill install` (`~/.gemini/config/skills/spruttool/SKILL.md`, `~/.claude/skills/spruttool/SKILL.md`, `~/.agents/skills/spruttool/SKILL.md` — создавать все или только если родительский каталог агента существует)?
4. Как прописывается `metadata.version` (из `importlib.metadata.version("spruthubctl")` с fallback) и нужен ли пассивный `skillHint` на `stderr` (при `AI_AGENT=1`, не чаще 1 раза в сутки)?
5. Что выводит `skill show` при `--json` (`{"name": "spruttool", "version": "...", "content": "..."}`) и оставляем ли старую копию `~/.*/skills/spruthub/SKILL.md` или выводим warning/удаляем?

## Resolution

Приняты все 5 рекомендаций:

1. **Структура `skills/spruttool/SKILL.md` (~45–55 строк, Protocol-First §5.4.1):** frontmatter (`name: spruttool`, `description` с триггерами `Use for...`, `metadata.version`), порядок auth (`SPRUTHUBCTL_*`/`SPRUTHUB_*` → `~/.config/spruthubctl/config.json` `0600`, фоллбек `~/.config/spruthub/config.json`), обязательный протокол (`spruttool diag --json` → `spruttool schema --json` → `--fields`), стоп-правила (`exit 7` → `--yes` после подтверждения человека; `exit 14` → запрет слепого ретрая), ссылка на `docs/SPRUTHUB_API.md` / `spruttool schema --json`. `Session-First Refresh Policy` для `uvx` сжата до 1 строки в разделе Execution.
2. **Single Source of Truth:** встроенная константа `SKILL_MARKDOWN` удаляется из `cli.py`; файл читается с диска через `Path(__file__).resolve().parent / "skills" / "spruttool" / "SKILL.md"` (`packages = ["."]` в `pyproject.toml`). При отсутствии файла — `exit 3` (`configuration_error`).
3. **Цели `skill install`:** `~/.gemini/config/skills/spruttool/SKILL.md` (по умолчанию/если есть `~/.gemini`), `~/.claude/skills/spruttool/SKILL.md` (если есть `~/.claude`), `~/.agents/skills/spruttool/SKILL.md` (если есть `~/.agents`). `cmd_install` переиспользует ту же функцию `install_skill()`.
4. **Версия и `skillHint`:** `metadata.version` берётся из `importlib.metadata.version("spruthubctl")` (fallback `"0.0.0"`). Пассивный `skillHint` (~12 строк) при `AI_AGENT=1` пишет одну строку в `stderr` не чаще 1 раза в сутки; метка времени в `~/.config/spruthubctl/.skill-hint-ts` (ошибки записи игнорируются).
5. **Контракт `skill show` и старые копии:** без `--json` — сырой markdown с подставленной версией; с `--json` — `{"name": "spruttool", "version": "...", "content": "..."}`. Старую копию `~/.*/skills/spruthub/SKILL.md` не удаляем молча, а выводим warning в `stderr`.
