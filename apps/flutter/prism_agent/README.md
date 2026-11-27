# Prism Agent — Flutter-клиент

Кроссплатформенный графический клиент Prism Agent. macOS-версия на SwiftUI
(`apps/macos`) остаётся эталоном и не изменяется.

## Запуск

```bash
cd apps/flutter/prism_agent
flutter run -d macos
```

Клиент ищет checkout, поднимаясь от текущего каталога и от пути исполняемого
файла до `prism_cli/main.py`, и запускает настоящий шлюз — ту же команду, что и
macOS-приложение (`apps/macos/Sources/PrismMacOS/GatewayRuntime.swift`):

```
<python> -m prism_cli.main serve --host 127.0.0.1 --port <свободный порт> \
         --skip-build --isolated
```

Порт выбирается bind-ом на `127.0.0.1:0`. Клиент ждёт, пока HTTP-сервер ответит
на `http://127.0.0.1:<port>/` (до 30 с), затем подключается к
`ws://127.0.0.1:<port>/api/ws?token=<одноразовый токен>` и говорит построчным
JSON-RPC (тот же формат, что stdio). Токен генерируется на запуск и передаётся
ядру через `HERMES_DASHBOARD_SESSION_TOKEN`.

Пути можно задать явно:

```bash
PRISM_CHECKOUT="/path/to/Prism" \
PRISM_PYTHON="/path/to/Prism/.venv/bin/python" \
flutter run -d macos
```

или на этапе сборки:

```bash
flutter build macos --debug \
  --dart-define=PRISM_PROJECT_ROOT="/path/to/Prism" \
  --dart-define=PRISM_PYTHON="/path/to/Prism/.venv/bin/python"
```

Каждый запуск использует один и тот же изолированный runtime home в
`<checkout>/.prism-build-scratch/flutter-prism-home/profile/`. Именно поэтому
история чатов из ядра переживает перезапуск: `state.db`, транскрипты и логи
остаются на месте. Удалите этот каталог, чтобы начать с чистого профиля.
Тесты работают только с временными профилями в `/tmp`. `~/.hermes` и
`~/Library/Application Support/Prism Agent` не используются, ключи провайдеров
из окружения терминала в ядро не передаются.

## Структура

```
lib/
  core/
    gateway_client.dart   запуск prism_cli.main serve, HTTP-готовность, JSON-RPC поверх WebSocket
    chat_controller.dart  состояние чатов, handshake, prism.execute, разбор delta/reasoning/tool
    prism_contract.dart   параметры prism.execute + перечень нереализованных полей
    debug_log.dart        ограниченный журнал для отладочной панели
  ui/
    chat_screen.dart      окно: список чатов, лента, composer, статус
    theme.dart            тёмная палитра
    widgets/              sidebar, bubbles, composer, status bar, debug panel
test/                     парсинг WS-фреймов, gateway.ready, id, таймаут, смерть процесса, виджеты
tool/gateway_smoke.dart   живой прогон клиента против настоящего ядра (dart run)
```

## Отправка сообщения

`prism.execute` вызывается с `mode_id`, `input`, `session_id` (stored),
`runtime_session_id`, `execution_id`, `capabilities: []`, `workspace: {}`.
Сессия создаётся через `session.create`. Ответ модели приходит уведомлениями
`prism.execution.delta` / `prism.execution.reasoning` / `prism.execution.tool` и
финализируется результатом RPC. Локального эха нет: если ядро не может
запустить модель (например, в изолированном профиле нет ключа провайдера), в
ленте показывается ошибка ядра (`provider_error` и его `error`-уведомление), а
не выдуманный ответ.

Кнопка «Повторить подключение» в баннере ошибки перезапускает шлюз: старый
процесс завершается, выбирается новый порт, поднимается новый `serve`.

## Черновики

«Новый чат» не создаёт сеанс в ядре: он открывает локальную вкладку-черновик
(в сайдбаре — «Новый чат» / «Черновик»). Пока в неё не отправлено первое
сообщение, `session.create` не вызывается и строка не появляется в
`session.list`. Повторное нажатие «Новый чат» на пустом черновике возвращает
к нему же, а не открывает второй. Введённый, но не отправленный текст хранится
за каждой вкладкой и возвращается при переключении. Закрытие черновика —
чисто локальное: диалога удаления и обращений к ядру нет.

Первое отправленное сообщение превращает черновик в обычный чат: создаётся
сеанс ядра, заголовок берётся из первого сообщения, дальше работают
переименование, удаление и история. Отличить черновик в коде можно по
`ChatSession.isDraft` (`storedId == null`), обычный чат — по `isStored`.

## Подтверждения

Опасное действие Prism Core приходит как server→client запрос `approval`
(`tui_gateway/contracts/server_requests.py`). Клиент показывает карточку прямо в
ленте: что будет выполнено (`command`), причина (`description`), инструмент и
кнопки «Разрешить» / «Запретить» (плюс «на сессию» / «всегда», если ядро их
предложило). Ответ уходит методом `approval.respond` с `request_id`; на старом
ядре без этого метода — кадром-ответом на исходный `approval`.

- Несколько запросов подряд дают несколько карточек, каждая со своим решением.
- Карточка меняет состояние на месте: «Ожидает ответа» → «Одобрено» /
  «Запрещено» / «Истекло» / «Отозвано»; новых сообщений в ленте не появляется.
- Срок берётся из `timeout_seconds` ядра (180 с для действий Prism, иначе
  `approvals.timeout`). По истечении карточка честно говорит «Истекло» и шлёт
  безопасный `deny`, чтобы поток агента не ждал.
- Если ядро сообщает `prism.approvals.get_auto_approve` = `enabled`, над лентой
  висит красный баннер «Все действия выполняются без подтверждения» с кнопками
  «Выключить» и «Настройки…».
- Клавиатура: `Cmd+Enter` — разрешить старейший запрос,
  `Cmd+Shift+Backspace` — запретить. В SwiftUI-эталоне отдельных хоткеев для
  карточки нет.

## Ограничения

Не реализовано и помечено TODO в `prism_contract.dart`:

- каталог режимов/действий (`action_id`, `prism.actions.catalog`);
- сохранение и загрузка истории чатов (сейчас список локальный, in-memory).

## Проверки

```bash
flutter analyze
flutter test
flutter build macos --debug

# живой прогон транспорта против настоящего ядра:
dart run tool/gateway_smoke.dart
```

Linux/Windows сборки в этом этапе не проверялись: на машине нет их тулчейнов.
