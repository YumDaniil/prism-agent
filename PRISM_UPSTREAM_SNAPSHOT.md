# Prism upstream snapshot manifest

**Назначение:** фиксирует безопасную рабочую копию Hermes, в которой будет развиваться Prism.

- **Оригинальный read-only upstream:** `/Users/YumDaniil/.hermes/hermes-agent`
- **Рабочая копия Prism:** `/Users/YumDaniil/Documents/Проект Prism Agent/Prism/`
- **Upstream branch/ref:** `main`
- **Upstream commit:** `bf1c28b4800c1456c4964e241d175284fd4b9970`
- **Дата и время копирования/фиксации manifest:** 19 сентября 2026 года, 19:45:28 MSK (UTC+03:00)
- **Метод копирования:** локальный `rsync -a` из upstream в отдельный каталог
- **Git metadata:** `.git` сохранён в копии; наличие/состояние remote требует отдельной проверки, потому что системные Git-команды могут быть заблокированы лицензией Xcode.

## Правило работы

Исходный Hermes не изменять. Все изменения кода, branding, package, CLI, runtime paths и эксперименты этапа 4 выполнять только внутри рабочей копии Prism.

## Исключённые из копии данные

Не переносились:

- `.env` и `.envrc`;
- `auth.json`;
- `state.db`, `*.db`, `*.sqlite`, `*.sqlite3`;
- пользовательские `sessions/`, `logs/`, `cache/`, `profiles/`, `credentials/`, `secrets/`;
- `SOUL.md`;
- `venv/`, `node_modules/`, `__pycache__/`, `*.pyc`;
- `hermes_agent.egg-info/`;
- `.hermes-bootstrap-complete`;
- `.install_method`;
- `.bytecode-fingerprint`.

Безопасные шаблоны вроде `.env.example` оставлены как часть исходной документации; они не содержат credentials.

## Проверка копии

- `.git`, `LICENSE`, `README.md` и `pyproject.toml` присутствуют;
- контрольные байты совпадают для `LICENSE`, `README.md`, `pyproject.toml`, `run_agent.py`, `agent/conversation_loop.py`, `agent/turn_context.py`, `tools/registry.py`, `tools/approval.py` и `hermes_state.py`;
- source checkout не изменялся операцией копирования;
- target содержит только копию исходников и историю, без перечисленных пользовательских секретов и runtime-данных.

Этот manifest не является доказательством юридической чистоты названия Prism и не заменяет проверку лицензий зависимостей.
