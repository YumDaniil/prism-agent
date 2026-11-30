# Prism Agent — распаковали архив. Что дальше

В архиве уже лежит всё для запуска: приложение Prism Agent, ядро на Python и
вложенный Python 3.11 — устанавливать Python и что-либо ещё не нужно.
Нужны только интернет при первом запуске и API-ключ вашего провайдера.

## 1. Распакуйте архив полностью

Распаковывайте целиком, не перетаскивайте отдельные файлы: приложение запускает
ядро через `.venv`, а `.venv` создаётся рядом с вложенным Python.

## 2. Первая настройка (один раз, ~3–10 минут)

Зависимости ядра скачиваются при первом запуске и остаются в папке `.venv`
рядом с ядром. Откройте терминал в папке с приложением.

**Windows** (PowerShell):

```powershell
prism-core\python\python.exe prism-core\scripts\first_run.py
```

**macOS** (Terminal; папка `Prism Agent.app` лежит рядом с `prism-core`):

```bash
./prism-core/python/bin/python3 prism-core/scripts/first_run.py
```

**Linux**:

```bash
./prism-core/python/bin/python3 prism-core/scripts/first_run.py
# если ругается на отсутствующий libpython/tkinter:
sudo apt-get install -y libbz2-1.0 libexpat1 libffi8 liblzma5 libncursesw6 libreadline8 libsqlite3-0 libssl3 zlib1g
```

Если вложенный Python почему-то не запускается, укажите любой установленный
Python 3.11–3.13: `... first_run.py --python /путь/к/python`. Без интернета
сначала подготовьте папку с колёсами (`pip download -r prism-core/requirements-runtime.txt -d wheels`)
и запустите с `--offline wheels`.

## 3. Запустите приложение и вставьте API-ключ

1. Откройте **Prism Agent**.
2. Если спрашивает папку ядра — выберите папку `prism-core` рядом с приложением.
3. В окне настройки вставьте API-ключ (например, OpenRouter или OpenAI),
   выберите провайдера и нажмите «Проверить».

Без окна настройки то же делает команда `setup` у Python ядра
(`prism-core/.venv/bin/python -m prism_cli.main setup`, на Windows
`prism-core\.venv\Scripts\python.exe -m prism_cli.main setup`).

## Что внутри

```
Prism Agent …            — приложение
prism-core/              — ядро Prism
  python/                — вложенный Python 3.11 (устанавливать не надо)
  requirements-runtime.txt — точные версии зависимостей
  scripts/first_run.py   — эта первая настройка
  prism_cli/, tui_gateway/, agent/, tools/, … — код ядра
  .venv/                 — появится после шага 2
```

Ключей и личных данных в архиве нет: настройки и ключ хранятся на вашем
компьютере, в папке профиля Prism.

## Если что-то не запускается

- «нет доступа к интернету» — шаг 2 требует сети; подключитесь и повторите.
- «python не найден» — архив распакован не полностью, распакуйте заново.
- Ядро не находится — укажите папку `prism-core` вручную в окне приложения.
- Сломалась прошлая настройка — запустите `first_run.py --recreate`.
