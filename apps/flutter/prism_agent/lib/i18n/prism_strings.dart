import 'prism_i18n.dart';

/// Every user-visible interface string, in Russian and English.
///
/// This file is the only place in `lib/` where Russian UI text may live; the
/// `i18n_literal_guard_test` scans the rest of the tree and fails on a visible
/// Cyrillic literal. Model names, file paths and protocol identifiers are not
/// translated and are exempted there by name.
abstract final class PrismStrings {
  static String? lookup(String key, PrismLanguage language) {
    final entry = _values[key];
    if (entry == null) {
      return null;
    }
    return language == PrismLanguage.english ? entry.en : entry.ru;
  }

  static Iterable<String> get keys => _values.keys;

  static const Map<String, ({String ru, String en})>
  _values = <String, ({String ru, String en})>{
    // ── Shared ────────────────────────────────────────────────────────
    'common.cancel': (ru: 'Отмена', en: 'Cancel'),
    'common.save': (ru: 'Сохранить', en: 'Save'),
    'common.delete': (ru: 'Удалить', en: 'Delete'),
    'common.retry': (ru: 'Повторить', en: 'Retry'),
    'common.close': (ru: 'Закрыть', en: 'Close'),
    'common.open': (ru: 'Открыть', en: 'Open'),
    'common.refresh': (ru: 'Обновить', en: 'Refresh'),
    'common.refreshing': (ru: 'Обновление…', en: 'Refreshing…'),
    'common.reading': (ru: 'Читаем…', en: 'Reading…'),
    'common.saved': (ru: 'Сохранено.', en: 'Saved.'),
    'common.unknown_error': (ru: 'неизвестная ошибка', en: 'unknown error'),
    'common.not_reported_f': (ru: 'не сообщена', en: 'not reported'),
    'common.not_reported_m': (ru: 'не сообщён', en: 'not reported'),
    'common.not_selected': (ru: 'не выбран', en: 'not selected'),
    'common.present': (ru: 'есть', en: 'present'),
    'common.absent': (ru: 'нет', en: 'absent'),
    'common.unchecked': (ru: 'не проверен', en: 'not checked'),
    'common.copy': (ru: 'Копировать', en: 'Copy'),
    'common.copied': (ru: 'Скопировано', en: 'Copied'),
    'common.select_all': (ru: 'Выделить всё', en: 'Select All'),
    'common.edit': (ru: 'Изменить', en: 'Edit'),
    'common.done': (ru: 'Готово', en: 'Done'),
    'common.search': (ru: 'Поиск', en: 'Search'),

    // ── Application menu ──────────────────────────────────────────────
    'app.menu.about': (ru: 'О Prism Agent', en: 'About Prism Agent'),
    'app.menu.settings': (ru: 'Настройки…', en: 'Settings…'),
    'app.menu.file': (ru: 'Файл', en: 'File'),
    'app.menu.new_chat': (ru: 'Новый чат', en: 'New Chat'),
    'app.menu.new_tab': (ru: 'Новая вкладка', en: 'New Tab'),
    'tabs.new_tab': (ru: 'Новая вкладка', en: 'New tab'),
    'tabs.close': (ru: 'Закрыть вкладку', en: 'Close tab'),
    'app.menu.export_chat': (ru: 'Экспорт чата…', en: 'Export Chat…'),
    'app.menu.export_txt': (ru: 'Экспорт в TXT…', en: 'Export as TXT…'),
    'app.menu.export_json': (ru: 'Экспорт в JSON…', en: 'Export as JSON…'),
    'app.menu.edit': (ru: 'Правка', en: 'Edit'),
    'app.menu.copy': (ru: 'Копировать', en: 'Copy'),
    'app.menu.paste': (ru: 'Вставить', en: 'Paste'),
    'app.menu.select_all': (ru: 'Выделить всё', en: 'Select All'),
    'app.menu.command_center': (ru: 'Командный центр', en: 'Command Center'),
    'app.menu.training': (ru: 'Обучение', en: 'Getting Started'),
    'app.menu.view': (ru: 'Вид', en: 'View'),
    'app.menu.zoom_in': (ru: 'Увеличить интерфейс', en: 'Zoom In'),
    'app.menu.zoom_out': (ru: 'Уменьшить интерфейс', en: 'Zoom Out'),
    'app.menu.actual_size': (ru: 'Реальный размер', en: 'Actual Size'),
    'app.menu.show_sidebar': (ru: 'Показать сайдбар', en: 'Show Sidebar'),
    'app.menu.hide_sidebar': (ru: 'Скрыть сайдбар', en: 'Hide Sidebar'),
    'app.menu.focus_composer': (
      ru: 'Фокус в поле ввода',
      en: 'Focus Input Field',
    ),
    'app.menu.window': (ru: 'Окно', en: 'Window'),
    'app.menu.close_window': (ru: 'Закрыть окно', en: 'Close Window'),
    'app.menu.close_tab': (ru: 'Закрыть вкладку', en: 'Close Tab'),
    'app.menu.help': (ru: 'Справка', en: 'Help'),
    'app.menu.feedback': (
      ru: 'Обратная связь: {email}',
      en: 'Feedback: {email}',
    ),
    'app.menu.footer': (
      ru: 'Клиент Prism Agent · {platform}',
      en: 'Prism Agent client · {platform}',
    ),

    // ── Header ────────────────────────────────────────────────────────
    'header.core_connected': (ru: 'Core подключен', en: 'Core connected'),
    'header.connecting': (ru: 'Подключение…', en: 'Connecting…'),
    'header.core_disconnected': (
      ru: 'Core не подключен',
      en: 'Core disconnected',
    ),
    'header.key_present': (ru: 'Ключ есть', en: 'Key present'),
    'header.key_present_no_models': (
      ru: 'Ключ есть · моделей нет',
      en: 'Key present · no models',
    ),
    'header.key_present_models': (
      ru: 'Ключ есть · моделей: {count}',
      en: 'Key present · models: {count}',
    ),
    'header.key_present_tooltip': (
      ru: 'Провайдер авторизован в профиле ядра.',
      en: 'Provider is authorized in the core profile.',
    ),
    'header.key_missing': (ru: 'Ключа нет', en: 'No key'),
    'header.key_missing_hint': (
      ru: 'Ключ провайдера не настроен.',
      en: 'Provider key is not configured.',
    ),
    'header.key_unchecked': (ru: 'Ключ не проверен', en: 'Key not verified'),
    'header.key_unchecked_hint': (
      ru: 'Ядро ещё не сообщило состояние ключа.',
      en: 'The core has not reported the key state yet.',
    ),
    'header.key_status_semantics': (
      ru: 'Ключ провайдера: {status}',
      en: 'Provider key: {status}',
    ),
    'header.core_status_semantics': (
      ru: 'Состояние Core: {status}',
      en: 'Core status: {status}',
    ),
    'header.hide_sidebar': (ru: 'Скрыть список чатов', en: 'Hide chat list'),
    'header.show_sidebar': (ru: 'Показать список чатов', en: 'Show chat list'),
    'header.search_tooltip': (
      ru: 'Поиск по чатам и сообщениям (⌘F)',
      en: 'Search chats and messages (⌘F)',
    ),
    'header.debug_tooltip': (ru: 'Диагностика ядра', en: 'Core diagnostics'),
    'header.settings_tooltip': (ru: 'Настройки', en: 'Settings'),

    // ── Sidebar ───────────────────────────────────────────────────────
    'sidebar.session_gone': (
      ru: 'Чат с этим сообщением больше не существует.',
      en: 'The chat containing this message no longer exists.',
    ),
    'sidebar.rename': (ru: 'Переименовать', en: 'Rename'),
    'sidebar.delete_menu': (ru: 'Удалить чат…', en: 'Delete Chat…'),
    'sidebar.close_draft': (ru: 'Закрыть черновик', en: 'Close Draft'),
    'sidebar.delete_title': (
      ru: 'Удалить этот чат и его сохранённую переписку?',
      en: 'Delete this chat and its saved history?',
    ),
    'sidebar.delete_body': (
      ru: 'Чат «{title}» будет удалён из хранилища ядра. Это действие нельзя отменить.',
      en: '“{title}” will be deleted from core storage. This cannot be undone.',
    ),
    'sidebar.delete': (ru: 'Удалить чат', en: 'Delete Chat'),
    'sidebar.action_failed': (
      ru: 'Не удалось изменить сеанс.',
      en: 'Could not update the session.',
    ),
    'sidebar.load_failed': (
      ru: 'Не удалось загрузить сеансы: {error}',
      en: 'Could not load sessions: {error}',
    ),
    'sidebar.loading': (ru: 'Загрузка сеансов…', en: 'Loading sessions…'),
    'sidebar.no_sessions': (
      ru: 'Нет сохранённых сеансов',
      en: 'No saved sessions',
    ),
    'sidebar.group_chats': (ru: 'Чаты', en: 'Chats'),
    'sidebar.group_messages': (ru: 'Сообщения', en: 'Messages'),
    'sidebar.searching': (ru: 'Ищем в сообщениях…', en: 'Searching messages…'),
    'sidebar.search_error': (
      ru: 'Поиск по сообщениям: {error}',
      en: 'Message search: {error}',
    ),
    'sidebar.nothing_found': (ru: 'Ничего не найдено', en: 'Nothing found'),
    'sidebar.results': (ru: 'РЕЗУЛЬТАТЫ', en: 'RESULTS'),
    'sidebar.chats': (ru: 'ЧАТЫ', en: 'CHATS'),
    'sidebar.refresh_sessions': (
      ru: 'Обновить список сеансов',
      en: 'Refresh session list',
    ),
    'sidebar.command_center': (ru: 'Командный центр', en: 'Command Center'),
    'sidebar.settings': (ru: 'Настройки', en: 'Settings'),
    'sidebar.rename_title': (ru: 'Переименовать чат', en: 'Rename Chat'),
    'sidebar.rename_hint': (ru: 'Название чата', en: 'Chat name'),
    'sidebar.workspace': (ru: 'рабочее пространство', en: 'workspace'),
    'sidebar.new_chat': (ru: 'Новый чат', en: 'New Chat'),
    'sidebar.search_hint': (
      ru: 'Поиск по чатам и сообщениям…',
      en: 'Search chats and messages…',
    ),
    'sidebar.search_label': (
      ru: 'Поиск по чатам и сообщениям',
      en: 'Search chats and messages',
    ),
    'sidebar.chat_row_semantics': (
      ru: 'Чат: {title}, {date}',
      en: 'Chat: {title}, {date}',
    ),
    'sidebar.hit_semantics': (
      ru: 'Сообщение в чате {title}{date}: {snippet}',
      en: 'Message in {title}{date}: {snippet}',
    ),
    'sidebar.chat_actions': (ru: 'Действия с чатом', en: 'Chat actions'),

    // ── Composer ──────────────────────────────────────────────────────
    'composer.no_model': (ru: 'Модель не выбрана', en: 'No model selected'),
    'composer.hint': (ru: 'Сообщение для Prism…', en: 'Message Prism…'),
    'composer.picking_files': (ru: 'Выбор файлов…', en: 'Choosing files…'),
    'composer.add_attachments': (
      ru: 'Добавить вложения',
      en: 'Add attachments',
    ),
    'composer.stopping': (ru: 'Останавливаем…', en: 'Stopping…'),
    'composer.stop': (ru: 'Остановить генерацию', en: 'Stop generating'),
    'composer.stop_unavailable': (
      ru: 'Остановка станет доступна, когда ядро начнёт ответ',
      en: 'Stop becomes available when the core starts responding',
    ),
    'composer.send_hint': (ru: 'Отправить (Enter)', en: 'Send (Enter)'),
    'composer.send': (ru: 'Отправить сообщение', en: 'Send message'),
    'composer.send_disabled': (
      ru: 'Введите текст, чтобы отправить',
      en: 'Type a message to send',
    ),
    'composer.input_label': (
      ru: 'Сообщение для Prism',
      en: 'Message for Prism',
    ),

    // ── Messages ──────────────────────────────────────────────────────
    'message.you': (ru: 'Вы', en: 'You'),
    'message.stopped': (ru: 'Prism · остановлено', en: 'Prism · stopped'),
    'message.streaming': (
      ru: 'Prism · ответ поступает',
      en: 'Prism · responding',
    ),
    'message.tools': (ru: 'Инструменты · {count}', en: 'Tools · {count}'),
    'message.copy_short': (ru: 'Скопировать', en: 'Copy'),
    'message.edit_resend': (
      ru: 'Изменить и отправить заново',
      en: 'Edit and resend',
    ),
    'message.actions': (ru: 'Действия', en: 'Actions'),
    'message.semantics_user': (ru: 'Ваше сообщение', en: 'Your message'),
    'message.semantics_assistant': (ru: 'Ответ Prism', en: 'Prism answer'),
    'message.semantics_streaming': (
      ru: 'Ответ Prism, идёт генерация',
      en: 'Prism answer, generating',
    ),
    'message.semantics_stopped': (
      ru: 'Ответ Prism, остановлен',
      en: 'Prism answer, stopped',
    ),
    'message.semantics_error': (
      ru: 'Ошибка ответа Prism',
      en: 'Prism answer error',
    ),
    'message.preparing': (
      ru: 'Prism готовит ответ…',
      en: 'Prism is preparing a response…',
    ),

    // ── Process section ──────────────────────────────────────────────
    'process.tooltip': (
      ru: 'Процесс размышления, выполненные команды и использованные навыки и инструменты',
      en: 'Reasoning, executed commands, and the skills and tools used',
    ),
    'process.error': (ru: 'Ошибка', en: 'Error'),
    'process.result': (ru: 'Результат', en: 'Result'),
    'process.from_history': (ru: 'Из истории', en: 'From history'),
    'process.running': (ru: 'Выполняется', en: 'Running'),
    'process.tool_semantics': (
      ru: 'Инструмент {name}, {status}',
      en: 'Tool {name}, {status}',
    ),
    'process.done': (ru: 'Готово', en: 'Done'),
    'process.ms': (ru: '{value} мс', en: '{value} ms'),
    'process.seconds': (ru: '{value} с', en: '{value} s'),
    'process.minutes_seconds': (
      ru: '{minutes} мин {seconds} с',
      en: '{minutes} min {seconds} s',
    ),

    // ── Approvals ─────────────────────────────────────────────────────
    'approval.choice.once': (ru: 'Разрешить', en: 'Allow'),
    'approval.choice.session': (
      ru: 'Разрешить на сессию',
      en: 'Allow for session',
    ),
    'approval.choice.always': (ru: 'Разрешить всегда', en: 'Always allow'),
    'approval.choice.deny': (ru: 'Запретить', en: 'Deny'),
    'approval.status.pending': (ru: 'Ожидает ответа', en: 'Awaiting response'),
    'approval.status.sending': (ru: 'Отправка…', en: 'Sending…'),
    'approval.status.session': (
      ru: 'Разрешено на сессию',
      en: 'Allowed for session',
    ),
    'approval.status.always': (ru: 'Разрешено всегда', en: 'Always allowed'),
    'approval.status.approved': (ru: 'Одобрено', en: 'Approved'),
    'approval.status.denied': (ru: 'Запрещено', en: 'Denied'),
    'approval.status.expired': (ru: 'Истекло', en: 'Expired'),
    'approval.status.withdrawn': (ru: 'Отозвано', en: 'Withdrawn'),
    'approval.note.approved': (
      ru: 'Решение отправлено в Prism Core. Действие разрешено.',
      en: 'Decision sent to Prism Core. The action was allowed.',
    ),
    'approval.note.denied': (
      ru: 'Решение отправлено в Prism Core. Действие не выполнено.',
      en: 'Decision sent to Prism Core. The action was not performed.',
    ),
    'approval.note.expired': (
      ru: 'Время подтверждения истекло. Решение по этому запросу больше не отправляется, действие не выполнено.',
      en: 'The confirmation window expired. This request can no longer be answered and the action was not performed.',
    ),
    'approval.note.withdrawn': (
      ru: 'Запрос снят: решение по нему больше не отправляется, действие не выполнено.',
      en: 'The request was withdrawn: it can no longer be answered and the action was not performed.',
    ),
    'approval.replayed': (
      ru: 'Запрос восстановлен после переподключения.',
      en: 'Request restored after reconnecting.',
    ),
    'approval.send_failed': (
      ru: 'Не удалось отправить решение: {error}',
      en: 'Could not send the decision: {error}',
    ),
    'approval.keyboard_hint': (
      ru: 'Выбор отправляется Prism Core для этого запроса. Cmd+Enter — разрешить, Cmd+Shift+Backspace — запретить.',
      en: 'The choice is sent to Prism Core for this request. Cmd+Enter allows, Cmd+Shift+Backspace denies.',
    ),
    'approval.hide': (ru: 'Скрыть', en: 'Hide'),
    'approval.unknown_tool': (ru: 'инструмент', en: 'tool'),
    'approval.card_semantics': (
      ru: 'Запрос подтверждения. Инструмент: {tool}. {description}',
      en: 'Confirmation request. Tool: {tool}. {description}',
    ),
    'approval.allow_semantics': (
      ru: 'Разрешить действие',
      en: 'Allow the action',
    ),
    'approval.deny_semantics': (
      ru: 'Запретить действие',
      en: 'Deny the action',
    ),

    // ── Attachments ───────────────────────────────────────────────────
    'attachments.remove': (ru: 'Убрать вложение', en: 'Remove attachment'),
    'attachments.remove_named': (
      ru: 'Убрать вложение {name}',
      en: 'Remove attachment {name}',
    ),

    // ── Settings navigation ───────────────────────────────────────────
    // ── Getting started («Обучение») ──────────────────────────────────
    'training.intro': (
      ru: 'Короткая карта основных действий. Ничего не запускается само: каждый пункт — то, что можно сделать прямо сейчас.',
      en: 'A short map of the main actions. Nothing runs by itself: every item is something you can do right now.',
    ),
    'training.tip.chat.title': (ru: 'Начните чат', en: 'Start a chat'),
    'training.tip.chat.body': (
      ru: 'Напишите задачу в поле ввода и нажмите Enter. Новый чат — ⌘N.',
      en: 'Type a task in the composer and press Enter. New chat — ⌘N.',
    ),
    'training.tip.key.title': (
      ru: 'Добавьте ключ провайдера',
      en: 'Add a provider key',
    ),
    'training.tip.key.body': (
      ru: 'Настройки → Провайдеры: выберите провайдера, вставьте ключ и сохраните. Клиент показывает только маску.',
      en: 'Settings → Providers: pick a provider, paste the key and save. The client only shows a mask.',
    ),
    'training.tip.model.title': (ru: 'Выберите модель', en: 'Pick a model'),
    'training.tip.model.body': (
      ru: 'Чип модели в поле ввода открывает каталог ядра. Обновление списка не меняет сохранённый ключ.',
      en: 'The model chip in the composer opens the core catalog. Refreshing the list never changes the saved key.',
    ),
    'training.tip.modes.title': (
      ru: 'Режимы и действия',
      en: 'Modes and actions',
    ),
    'training.tip.modes.body': (
      ru: 'Режим задаёт набор возможностей, действие — один шаг внутри режима. Оба списка приходят из ядра.',
      en: 'A mode sets the capability surface; an action is one step inside it. Both lists come from the core.',
    ),
    'training.tip.command.title': (ru: 'Командный центр', en: 'Command Center'),
    'training.tip.command.body': (
      ru: 'Сессии, действия, память, состояние ядра и расход — ⌘. или кнопка в сайдбаре.',
      en: 'Sessions, actions, memory, core state and usage — ⌘. or the sidebar button.',
    ),
    'training.open_settings': (ru: 'Открыть настройки', en: 'Open settings'),
    'training.open_command_center': (
      ru: 'Командный центр',
      en: 'Command Center',
    ),
    'training.done': (ru: 'Готово', en: 'Done'),

    'settings.nav.general.title': (ru: 'Общие', en: 'General'),
    'settings.nav.general.description': (
      ru: 'Язык, режим по умолчанию, модель для новых чатов, лимиты и пресеты.',
      en: 'Language, default mode, model for new chats, limits and presets.',
    ),
    'settings.nav.sessions.title': (ru: 'Сеансы', en: 'Sessions'),
    'settings.nav.sessions.description': (
      ru: 'Список чатов этого клиента и действия с ними.',
      en: 'This client’s chat list and actions on it.',
    ),
    'settings.nav.messages.title': (ru: 'Сообщения', en: 'Messages'),
    'settings.nav.messages.description': (
      ru: 'Сообщения инструментов, время, поток ответа и плотность ленты.',
      en: 'Tool messages, timestamps, live output and feed density.',
    ),
    'settings.nav.mail.title': (ru: 'Почта', en: 'Mail'),
    'settings.nav.mail.description': (
      ru: 'Учётная запись для инструмента «Почта»: IMAP, SMTP и пароль.',
      en: 'Account for the Mail tool: IMAP, SMTP and password.',
    ),
    'settings.nav.appearance.title': (ru: 'Внешний вид', en: 'Appearance'),
    'settings.nav.appearance.description': (
      ru: 'Тема, размер текста сообщений и акцент интерфейса.',
      en: 'Theme, message text size and interface accent.',
    ),
    'settings.nav.modes.title': (ru: 'Режимы Core', en: 'Core Modes'),
    'settings.nav.modes.description': (
      ru: 'Пять режимов, поддерживаемых Prism Core. Coder Max — отдельное приложение.',
      en: 'The five modes supported by Prism Core. Coder Max is a separate app.',
    ),
    'settings.nav.tools.title': (ru: 'Инструменты', en: 'Tools'),
    'settings.nav.tools.description': (
      ru: 'Инструменты и наборы, которые отдаёт ядро.',
      en: 'Tools and toolsets exposed by the core.',
    ),
    'settings.nav.skills.title': (ru: 'Навыки', en: 'Skills'),
    'settings.nav.skills.description': (
      ru: 'Установленные навыки профиля: поиск, описание и текст инструкции.',
      en: 'Installed profile skills: search, description and instruction text.',
    ),
    'settings.nav.providers.title': (ru: 'Провайдеры', en: 'Providers'),
    'settings.nav.providers.description': (
      ru: 'Список провайдеров ядра и состояние их ключей.',
      en: 'Core providers and the state of their keys.',
    ),
    'settings.nav.models.title': (ru: 'Модели', en: 'Models'),
    'settings.nav.models.description': (
      ru: 'Текущий маршрут модели и состояние каталога.',
      en: 'The current model route and catalog state.',
    ),
    'settings.nav.generation.title': (ru: 'Генерация', en: 'Generation'),
    'settings.nav.generation.description': (
      ru: 'Уровень размышления, предел ответа и шаги инструментов.',
      en: 'Reasoning effort, response limit and tool steps.',
    ),
    'settings.nav.costs.title': (ru: 'Расход', en: 'Usage'),
    'settings.nav.costs.description': (
      ru: 'Счётчики текущей сессии, ваши цены за 1 млн токенов и лимит.',
      en: 'Current-session counters, your prices per 1M tokens, and the limit.',
    ),
    'settings.nav.diagnostics.title': (ru: 'Диагностика', en: 'Diagnostics'),
    'settings.nav.diagnostics.description': (
      ru: 'Соединение с ядром, версия, журнал и отчёт без секретов.',
      en: 'Core connection, version, log and a secret-free report.',
    ),
    'settings.nav.shortcuts.title': (
      ru: 'Сочетания клавиш',
      en: 'Keyboard Shortcuts',
    ),
    'settings.nav.shortcuts.description': (
      ru: 'Сочетания клавиш, подключённые в текущем интерфейсе.',
      en: 'Keyboard shortcuts wired in this interface.',
    ),
    'settings.nav.about.title': (ru: 'О программе', en: 'About'),
    'settings.nav.about.description': (
      ru: 'Сведения о текущей сборке Prism.',
      en: 'Information about this Prism build.',
    ),
    'settings.nav.core.title': (ru: 'Prism Core', en: 'Prism Core'),
    'settings.nav.core.description': (
      ru: 'Сведения о Core, профиле и доступных вызовах.',
      en: 'Core, profile and available calls.',
    ),

    // ── Settings: general ─────────────────────────────────────────────
    'settings.general.language_card': (
      ru: 'Язык интерфейса',
      en: 'Interface language',
    ),
    'settings.general.language': (ru: 'Язык', en: 'Language'),
    'settings.general.language_description': (
      ru: 'Применяется ко всему интерфейсу.',
      en: 'Applies throughout the interface.',
    ),
    'settings.general.language_ru': (ru: 'Русский', en: 'Russian'),
    'settings.general.language_en': (ru: 'English', en: 'English'),
    'settings.general.behavior_card': (
      ru: 'Запуск и поведение',
      en: 'Startup and behavior',
    ),
    'settings.general.default_mode': (
      ru: 'Режим по умолчанию',
      en: 'Default mode',
    ),
    'settings.general.default_mode_description': (
      ru: 'Применяется к новой сессии.',
      en: 'Used for new sessions.',
    ),
    'settings.general.default_mode_hint': (
      ru: 'Нет данных ядра',
      en: 'No core data',
    ),
    'settings.general.refresh_sessions': (
      ru: 'Обновлять сессии при запуске',
      en: 'Refresh sessions on launch',
    ),
    'settings.general.refresh_sessions_description': (
      ru: 'Запрашивать список у Prism Gateway при старте.',
      en: 'Request the session list from Prism Gateway at startup.',
    ),
    'settings.general.default_chat_card': (
      ru: 'Модель для новых чатов',
      en: 'Model for new chats',
    ),
    'settings.general.default_chat_description': (
      ru: 'Модель, с которой начинается новый чат.',
      en: 'The model a new chat starts with.',
    ),
    'settings.general.default_model': (
      ru: 'Модель по умолчанию',
      en: 'Default model',
    ),
    'settings.general.default_chat_empty': (
      ru: 'Сначала загрузите список моделей в разделе «Модели».',
      en: 'Load the model list in the Models section first.',
    ),
    'settings.general.default_reasoning_description': (
      ru: 'Уровень рассуждений для новых чатов.',
      en: 'Reasoning effort for new chats.',
    ),
    'settings.general.default_chat_note': (
      ru: 'Настройка применяется только к новым чатам. Уже открытые и сохранённые чаты сохраняют выбранную в них модель и уровень.',
      en: 'This setting applies only to new chats. Open and saved chats keep the model and level chosen in them.',
    ),
    'settings.general.presets_card': (
      ru: 'Пресеты настроек',
      en: 'Settings presets',
    ),
    'settings.general.preset_name': (ru: 'Название', en: 'Name'),
    'settings.general.preset_description': (
      ru: 'Сохранит модель, уровень и лимиты из этого блока под указанным именем.',
      en: 'Saves the model, level and limits from this block under the given name.',
    ),
    'settings.general.preset_hint': (
      ru: 'Например, Работа',
      en: 'For example, Work',
    ),
    'settings.general.preset_save': (ru: 'Сохранить', en: 'Save'),
    'settings.general.presets_empty': (
      ru: 'Пресетов пока нет.',
      en: 'No presets yet.',
    ),
    'settings.general.preset_apply': (ru: 'Применить', en: 'Apply'),
    'settings.general.preset_delete': (ru: 'Удалить', en: 'Delete'),
    'settings.general.preset_saved': (
      ru: 'Пресет «{name}» сохранён.',
      en: 'Preset “{name}” saved.',
    ),
    'settings.general.preset_applied': (
      ru: 'Пресет «{name}» применён.',
      en: 'Preset “{name}” applied.',
    ),
    'settings.general.preset_deleted': (
      ru: 'Пресет «{name}» удалён.',
      en: 'Preset “{name}” deleted.',
    ),
    'settings.general.preset_name_required': (
      ru: 'Введите название пресета.',
      en: 'Enter a preset name.',
    ),
    'settings.general.preset_no_model': (
      ru: 'Модель не задана',
      en: 'No model set',
    ),
    'settings.general.saving': (ru: 'Сохранение', en: 'Saving'),
    'settings.general.pending_changes': (
      ru: 'Изменения применяются после сохранения.',
      en: 'Changes apply after saving.',
    ),

    // ── Settings search keywords (invisible, matched live) ───────────
    'settings.nav.general.keywords': (
      ru: 'общие general язык language english русский запуск launch поведение behavior режим mode модель model лимиты limits пресеты presets',
      en: 'general language english russian startup launch behavior mode model limits presets',
    ),
    'settings.nav.sessions.keywords': (
      ru: 'сеансы sessions сессии список list чат chat переименовать rename очистить clear удалить delete',
      en: 'sessions list chat rename clear delete',
    ),
    'settings.nav.messages.keywords': (
      ru: 'сообщения messages время timestamp компактные compact инструменты tools поток stream ответ response плотность density',
      en: 'messages timestamp compact tools stream live response density',
    ),
    'settings.nav.mail.keywords': (
      ru: 'почта mail email imap smtp сервер host порт port логин пароль',
      en: 'mail email imap smtp server host port login password',
    ),
    'settings.nav.appearance.keywords': (
      ru: 'внешний вид appearance тема theme тёмная dark светлая light шрифт font размер size акцент accent цвет color',
      en: 'appearance theme dark light font size accent color',
    ),
    'settings.nav.modes.keywords': (
      ru: 'режимы modes universal coder research automation documents',
      en: 'modes universal coder research automation documents',
    ),
    'settings.nav.tools.keywords': (
      ru: 'инструменты tools доступ access наборы toolsets поиск search включён выключен',
      en: 'tools access toolsets search enabled disabled',
    ),
    'settings.nav.skills.keywords': (
      ru: 'навыки skills скиллы навык skill инструкция instruction текст поиск search категория category включён выключен enabled',
      en: 'skills skill instruction text search category enabled disabled',
    ),
    'settings.nav.providers.keywords': (
      ru: 'провайдеры providers api ключ key credentials провайдер',
      en: 'providers api key credentials provider',
    ),
    'settings.nav.models.keywords': (
      ru: 'модели models каталог catalog выбор select модель по умолчанию',
      en: 'models catalog select default model',
    ),
    'settings.nav.generation.keywords': (
      ru: 'генерация generation рассуждения reasoning effort токены tokens шаги steps',
      en: 'generation reasoning effort tokens steps',
    ),
    'settings.nav.costs.keywords': (
      ru: 'расход стоимость cost spend лимит limit бюджет budget',
      en: 'usage cost spend limit budget',
    ),
    'settings.nav.diagnostics.keywords': (
      ru: 'диагностика diagnostics ошибки errors журнал log отчёт report соединение connection',
      en: 'diagnostics errors log report connection',
    ),
    'settings.nav.shortcuts.keywords': (
      ru: 'клавиши shortcuts keyboard command',
      en: 'shortcuts keyboard command',
    ),
    'settings.nav.about.keywords': (
      ru: 'программа about версия version сборка build prism',
      en: 'about version build prism',
    ),
    'settings.nav.core.keywords': (
      ru: 'prism core gateway подключение connection статус status rpc методы профиль profile',
      en: 'prism core gateway connection status rpc methods profile',
    ),

    // ── Settings: stabilization 0.1.10.52 ────────────────────────────
    'settings.general.launch_command_center': (
      ru: 'Открывать командный центр при запуске',
      en: 'Open the command center on launch',
    ),
    'settings.general.launch_command_center_desc': (
      ru: 'Один раз после первого успешного подключения к ядру.',
      en: 'Once, after the first successful core handshake.',
    ),
    'settings.general.refresh_catalog': (
      ru: 'Обновлять каталог моделей при запуске',
      en: 'Refresh the model catalog on launch',
    ),
    'settings.general.refresh_catalog_desc': (
      ru: 'Перечитывать список моделей у провайдера при старте.',
      en: 'Re-read the provider model list at startup.',
    ),
    'settings.general.save_failed': (
      ru: 'Не удалось сохранить: {error}',
      en: 'Could not save: {error}',
    ),
    'settings.sessions.empty': (
      ru: 'Сохранённых сеансов пока нет. Они появятся после первого чата.',
      en: 'No saved sessions yet. They appear after the first chat.',
    ),
    'settings.sessions.retry_title': (
      ru: 'Повторить чтение списка',
      en: 'Retry the session list',
    ),
    'settings.sessions.retry_desc': (
      ru: 'Запросить session.list ещё раз, не закрывая настройки.',
      en: 'Request session.list again without closing settings.',
    ),
    'settings.usage.reasoning': (
      ru: 'Токены рассуждений',
      en: 'Reasoning tokens',
    ),
    'settings.usage.reasoning_desc': (
      ru: 'Часть выходных токенов, потраченная моделью на рассуждения.',
      en: 'The part of output tokens the model spent on reasoning.',
    ),
    'settings.search.results': (
      ru: 'Найдено по запросу «{query}»',
      en: 'Matches for "{query}"',
    ),
    'settings.search.more': (
      ru: 'Ещё {count} — уточните запрос.',
      en: '{count} more — refine the query.',
    ),
    'settings.search.parameter': (ru: 'Параметр', en: 'Parameter'),

    // ── Settings search: one hidden keyword row per painted parameter ──
    'settings.search.general.language': (
      ru: 'язык интерфейса русский английский language russian english locale',
      en: 'interface language russian english locale',
    ),
    'settings.search.general.default_mode': (
      ru: 'режим по умолчанию новая сессия default mode',
      en: 'default mode new session',
    ),
    'settings.search.general.refresh_sessions': (
      ru: 'обновлять сессии при запуске список сеансов refresh sessions launch',
      en: 'refresh sessions launch session list',
    ),
    'settings.search.general.launch_command_center': (
      ru: 'командный центр при запуске открывать command center launch',
      en: 'command center launch open',
    ),
    'settings.search.general.refresh_catalog': (
      ru: 'обновлять каталог моделей при запуске refresh catalog models launch',
      en: 'refresh model catalog launch',
    ),
    'settings.search.general.default_model': (
      ru: 'модель по умолчанию новые чаты default model new chats',
      en: 'default model new chats',
    ),
    'settings.search.general.reasoning': (
      ru: 'рассуждения уровень размышления reasoning effort level',
      en: 'reasoning effort level',
    ),
    'settings.search.general.max_steps': (
      ru: 'максимум шагов инструментов шаги лимит max steps tools',
      en: 'max tool steps limit',
    ),
    'settings.search.general.max_tokens': (
      ru: 'предел ответа токены лимит max response tokens limit',
      en: 'max response tokens limit',
    ),
    'settings.search.general.notify_threshold': (
      ru: 'порог уведомления секунды долгая задача notify threshold seconds',
      en: 'notify threshold seconds long task',
    ),
    'settings.search.general.presets': (
      ru: 'пресеты сохранить применить удалить настройки presets save apply delete',
      en: 'presets save apply delete',
    ),
    'settings.search.sessions.show_sidebar': (
      ru: 'боковая панель при запуске скрыть sidebar launch',
      en: 'sidebar launch visible',
    ),
    'settings.search.sessions.autoscroll': (
      ru: 'автопрокрутка прокрутка вниз auto scroll latest',
      en: 'auto scroll latest',
    ),
    'settings.search.sessions.list': (
      ru: 'список сеансов чаты сессии list sessions chats',
      en: 'session list chats',
    ),
    'settings.search.sessions.refresh': (
      ru: 'обновить сеансы перечитать refresh sessions',
      en: 'refresh sessions',
    ),
    'settings.search.sessions.actions': (
      ru: 'переименовать очистить удалить историю rename clear delete history',
      en: 'rename clear delete history',
    ),
    'settings.search.messages.show_tools': (
      ru: 'показывать инструменты карточки tools messages cards',
      en: 'show tool messages cards',
    ),
    'settings.search.messages.timestamps': (
      ru: 'время сообщений отметки времени timestamp',
      en: 'message timestamps time',
    ),
    'settings.search.messages.live': (
      ru: 'ответ по мере поступления поток stream live response',
      en: 'live response stream',
    ),
    'settings.search.messages.compact': (
      ru: 'компактные сообщения плотность compact density',
      en: 'compact messages density',
    ),
    'settings.search.messages.save': (
      ru: 'сохранить отображение сообщений save display',
      en: 'save message display',
    ),
    'settings.search.mail.account': (
      ru: 'почта аккаунт учётная запись mail account',
      en: 'mail account',
    ),
    'settings.search.mail.imap': (
      ru: 'сервер imap хост порт входящая host port incoming',
      en: 'imap server host port',
    ),
    'settings.search.mail.smtp': (
      ru: 'smtp сервер отправка исходящая host port outgoing',
      en: 'smtp server host port',
    ),
    'settings.search.mail.login': (
      ru: 'логин почтовый ящик username mailbox',
      en: 'login username mailbox',
    ),
    'settings.search.mail.password': (
      ru: 'пароль приложения app password',
      en: 'app password',
    ),
    'settings.search.mail.folder': (
      ru: 'папка inbox по умолчанию folder default',
      en: 'folder inbox default',
    ),
    'settings.search.mail.from': (
      ru: 'адрес отправителя from address sender',
      en: 'from address sender',
    ),
    'settings.search.mail.test': (
      ru: 'проверить подключение почты тест test connection',
      en: 'test connection check',
    ),
    'settings.search.appearance.theme': (
      ru: 'тема тёмная светлая системная theme dark light system',
      en: 'theme dark light system',
    ),
    'settings.search.appearance.compact_window': (
      ru: 'компактное окно compact window',
      en: 'compact window',
    ),
    'settings.search.appearance.chat_view': (
      ru: 'вид чата обычный расширенный chat view expanded',
      en: 'chat view expanded',
    ),
    'settings.search.appearance.scale': (
      ru: 'масштаб интерфейса увеличение zoom scale percent',
      en: 'interface scale zoom',
    ),
    'settings.search.appearance.accent': (
      ru: 'акцент цвет подсветка accent color',
      en: 'accent color',
    ),
    'settings.search.appearance.controls': (
      ru: 'стиль элементов управления кнопки переключатели controls style buttons',
      en: 'controls style buttons switches',
    ),
    'settings.search.appearance.font_size': (
      ru: 'размер текста шрифт сообщений font size text',
      en: 'message text font size',
    ),
    'settings.search.appearance.composer_lines': (
      ru: 'максимум строк поле ввода composer lines',
      en: 'composer maximum lines',
    ),
    'settings.search.appearance.core_section': (
      ru: 'видимость раздела prism core скрыть раздел section visibility',
      en: 'prism core section visibility',
    ),
    'settings.search.modes.list': (
      ru: 'режимы core список modes list',
      en: 'core modes list',
    ),
    'settings.search.modes.default_model': (
      ru: 'модель по умолчанию режима default model mode',
      en: 'mode default model',
    ),
    'settings.search.modes.actions': (
      ru: 'действия режима каталог действий actions catalog',
      en: 'mode actions catalog',
    ),
    'settings.search.modes.storage': (
      ru: 'хранение режимов клиент ядро storage client core',
      en: 'mode storage client core',
    ),
    'settings.search.tools.toolsets': (
      ru: 'инструменты наборы доступ toolsets tools access',
      en: 'toolsets tools access',
    ),
    'settings.search.tools.auto_all': (
      ru: 'автоодобрение автоматическое одобрение все действия auto approve all',
      en: 'auto approve all actions',
    ),
    'settings.search.tools.auto_irreversible': (
      ru: 'автоодобрение необратимые действия irreversible auto approve',
      en: 'auto approve irreversible',
    ),
    'settings.search.tools.permissions': (
      ru: 'разрешения режима права доступа permissions mode capabilities',
      en: 'mode permissions capabilities',
    ),
    'settings.search.tools.capabilities': (
      ru: 'возможности инструментов список capabilities tools',
      en: 'tool capabilities list',
    ),
    'settings.search.tools.reset': (
      ru: 'сбросить разрешения вернуть по умолчанию reset permissions defaults',
      en: 'reset permissions defaults',
    ),
    'settings.search.skills.catalog': (
      ru: 'навыки каталог скиллы skills catalog',
      en: 'skills catalog',
    ),
    'settings.search.skills.search': (
      ru: 'поиск навыков найти skill search',
      en: 'skill search find',
    ),
    'settings.search.skills.read_only': (
      ru: 'только чтение включить выключить навык read only enable',
      en: 'skill read only enable',
    ),
    'settings.search.skills.open': (
      ru: 'открыть навык инструкция open skill instruction',
      en: 'open skill instruction',
    ),
    'settings.search.providers.list': (
      ru: 'провайдеры список провайдер providers list',
      en: 'providers list',
    ),
    'settings.search.providers.key': (
      ru: 'api ключ ключ доступа api key credentials',
      en: 'api key credentials',
    ),
    'settings.search.providers.save_key': (
      ru: 'сохранить ключ активировать провайдера save key activate',
      en: 'save key activate provider',
    ),
    'settings.search.providers.check': (
      ru: 'проверить ключ проверка ключа check key test',
      en: 'check key test',
    ),
    'settings.search.models.route': (
      ru: 'маршрут провайдер модель route provider model',
      en: 'route provider model',
    ),
    'settings.search.models.catalog': (
      ru: 'каталог моделей список моделей catalog models list',
      en: 'model catalog list',
    ),
    'settings.search.models.refresh': (
      ru: 'обновить каталог применить модель refresh catalog apply model',
      en: 'refresh catalog apply model',
    ),
    'settings.search.models.reasoning': (
      ru: 'рассуждения уровень reasoning level',
      en: 'reasoning level',
    ),
    'settings.search.generation.reasoning': (
      ru: 'рассуждения уровень размышления reasoning effort',
      en: 'reasoning effort',
    ),
    'settings.search.generation.max_tokens': (
      ru: 'предел ответа токены max response tokens',
      en: 'max response tokens',
    ),
    'settings.search.generation.max_steps': (
      ru: 'максимум шагов инструментов max tool steps',
      en: 'max tool steps',
    ),
    'settings.search.costs.limit': (
      ru: 'лимит расход доллары usd limit spend',
      en: 'spend limit usd',
    ),
    'settings.search.costs.warning': (
      ru: 'предупреждение 80 процентов лимита warning percent',
      en: 'warning 80 percent limit',
    ),
    'settings.search.costs.prices': (
      ru: 'цены стоимость тариф за миллион токенов prices cost rate',
      en: 'prices cost rate per million tokens',
    ),
    'settings.search.costs.profile': (
      ru: 'расход профиля счётчики сеансы запросы токены usage profile counters sessions requests tokens',
      en: 'usage profile counters sessions requests tokens',
    ),
    'settings.search.costs.session': (
      ru: 'текущая сессия счётчик запросов session usage counter',
      en: 'current session usage counter',
    ),
    'settings.search.costs.refresh': (
      ru: 'обновить счётчик сессии refresh usage',
      en: 'refresh usage counter',
    ),
    'settings.search.diagnostics.connection': (
      ru: 'проверить соединение канал gateway connection check channel',
      en: 'connection check channel gateway',
    ),
    'settings.search.diagnostics.version': (
      ru: 'версия ядра core version',
      en: 'core version',
    ),
    'settings.search.diagnostics.check_all': (
      ru: 'проверить всё диагностика отчёт check all report',
      en: 'check all diagnostics report',
    ),
    'settings.search.diagnostics.errors': (
      ru: 'журнал ошибок список ошибок errors log journal',
      en: 'errors log journal',
    ),
    'settings.search.diagnostics.kinds': (
      ru: 'описание ошибок типы ошибок kinds errors',
      en: 'error kinds descriptions',
    ),
    'settings.search.diagnostics.copy': (
      ru: 'копировать отчёт диагностики copy report',
      en: 'copy diagnostics report',
    ),
    'settings.search.shortcuts.table': (
      ru: 'сочетания клавиш таблица shortcuts keyboard table',
      en: 'shortcuts keyboard table',
    ),
    'settings.search.shortcuts.hotkey': (
      ru: 'глобальная клавиша горячая клавиша global hotkey shortcut',
      en: 'global hotkey shortcut',
    ),
    'settings.search.shortcuts.chord': (
      ru: 'текущее сочетание комбинация клавиш chord combination',
      en: 'current chord combination',
    ),
    'settings.search.shortcuts.record': (
      ru: 'записать сочетание запись клавиши record chord',
      en: 'record chord keys',
    ),
    'settings.search.about.version': (
      ru: 'версия обновление проверить версию version update check',
      en: 'version update check',
    ),
    'settings.search.about.build': (
      ru: 'сборка номер сборки build number',
      en: 'build number',
    ),
    'settings.search.about.whats_new': (
      ru: 'что нового релиз заметки whats new release notes',
      en: 'what\'s new release notes',
    ),
    'settings.search.about.feedback': (
      ru: 'обратная связь проблемы пожелания feedback issues',
      en: 'feedback issues',
    ),
    'settings.search.about.core_connection': (
      ru: 'подключение к ядру core connection',
      en: 'core connection',
    ),
    'settings.search.about.profile': (
      ru: 'профиль папка данных profile data folder',
      en: 'profile data folder',
    ),
    'settings.search.core.version': (
      ru: 'версия ядра prism core version',
      en: 'core version',
    ),
    'settings.search.core.route': (
      ru: 'маршрут провайдера provider route',
      en: 'provider route',
    ),
    'settings.search.core.model': (ru: 'модель core model', en: 'core model'),
    'settings.search.core.level': (
      ru: 'уровень рассуждений reasoning level',
      en: 'reasoning level',
    ),
    'settings.search.core.profile': (
      ru: 'профиль папка данных profile home',
      en: 'profile home',
    ),
    'settings.search.core.check': (
      ru: 'проверить соединение задержка connection check latency',
      en: 'connection check latency',
    ),
    'settings.search.core.usage': (
      ru: 'счётчик использования сессия cost usage session',
      en: 'usage counter session cost',
    ),
    'settings.search.core.rpc': (
      ru: 'методы rpc список вызовов rpc methods calls',
      en: 'rpc methods calls',
    ),

    // ── Settings shell ────────────────────────────────────────────────
    'settings.title': (ru: 'Настройки', en: 'Settings'),
    'settings.search_hint': (ru: 'Поиск в настройках…', en: 'Search settings…'),
    'settings.search_label': (ru: 'Поиск по настройкам', en: 'Search settings'),
    'settings.footer_title': (ru: 'Настройки Prism', en: 'Prism Settings'),
    'settings.loading': (
      ru: 'Читаем настройки из ядра…',
      en: 'Reading settings from the core…',
    ),
    'settings.unavailable': (
      ru: 'Настройки недоступны',
      en: 'Settings unavailable',
    ),
    'settings.no_matches': (
      ru: 'Совпадений в этом разделе нет.',
      en: 'No matches in this section.',
    ),
    'settings.footer.sessions': (
      ru: 'Список чатов хранится в памяти клиента',
      en: 'Chat list lives in client memory',
    ),
    'settings.footer.tools': (
      ru: 'Инструменты читаются из ядра',
      en: 'Tools are read from the core',
    ),
    'settings.footer.skills': (
      ru: 'Навыки читаются из профиля ядра',
      en: 'Skills are read from the core profile',
    ),
    'settings.footer.about': (
      ru: 'Сведения о сборке и профиле',
      en: 'Build and profile information',
    ),
    'settings.footer.mail': (
      ru: 'Почта: ядро и Связка ключей',
      en: 'Mail: core and Keychain',
    ),
    'settings.footer.modes': (
      ru: 'Режимы читаются из ядра',
      en: 'Modes are read from the core',
    ),
    'settings.footer.costs': (
      ru: 'Счётчики читаются из профиля ядра',
      en: 'Counters are read from the core profile',
    ),
    'settings.footer.diagnostics': (
      ru: 'Только реальные ответы ядра',
      en: 'Only real core responses',
    ),
    'settings.footer.core': (
      ru: 'Данные prism.about.get, prism.settings.get, prism.usage.snapshot и prism.rpc.list',
      en: 'Data from prism.about.get, prism.settings.get, prism.usage.snapshot and prism.rpc.list',
    ),
    'settings.footer.default': (
      ru: 'Значения сохраняются в профиле ядра',
      en: 'Values are saved in the core profile',
    ),

    // ── Settings: providers ───────────────────────────────────────────
    'settings.providers.card': (ru: 'Провайдер и ключ', en: 'Provider and key'),
    'settings.providers.models_card': (
      ru: 'Провайдеры моделей',
      en: 'Model providers',
    ),
    'settings.providers.models_desc': (
      ru: 'Ключ хранится в Связке ключей. После сохранения загружается список моделей; запрос для проверки ответа модели не отправляется.',
      en: 'Keys stay in Keychain. Saving requests the model list; no model-generation request is sent to verify the key.',
    ),
    'settings.providers.status_no_key': (
      ru: 'Ключ API ещё не сохранён.',
      en: 'No API key has been saved.',
    ),
    'settings.providers.status_key_saved': (
      ru: 'Ключ сохранён; провайдер не выбран.',
      en: 'API key saved; provider is not active.',
    ),
    'settings.providers.status_active_unverified': (
      ru: 'Провайдер выбран; реальный запрос к модели не выполнялся.',
      en: 'Provider is active; no live model request has verified it.',
    ),
    'settings.providers.loading': (
      ru: 'Загружаем список провайдеров…',
      en: 'Loading the provider list…',
    ),
    'settings.providers.load_failed': (
      ru: 'Не удалось получить список провайдеров из ядра.',
      en: 'Could not read the provider list from Core.',
    ),
    'settings.providers.expand_list': (
      ru: 'Развернуть список провайдеров',
      en: 'Expand the provider list',
    ),
    'settings.providers.collapse_list': (
      ru: 'Свернуть список провайдеров',
      en: 'Collapse the provider list',
    ),
    'settings.providers.check': (ru: 'Проверить ключ', en: 'Check key'),
    'settings.providers.checking': (ru: 'Проверяем ключ…', en: 'Checking key…'),
    'settings.providers.check_key': (ru: 'Проверить ключ', en: 'Check key'),
    'settings.providers.check_desc': (
      ru: 'Отправить пробный запрос провайдеру с сохранённым ключом.',
      en: 'Send a test request to the provider with the saved key.',
    ),
    'settings.providers.check_ok': (ru: 'Ключ работает', en: 'Key works'),
    'settings.providers.check_no_key': (
      ru: 'Сначала сохраните ключ',
      en: 'Save a key first',
    ),
    'settings.providers.check_unauthorized': (
      ru: 'Ключ отклонён провайдером',
      en: 'Provider rejected the key',
    ),
    'settings.providers.check_empty': (
      ru: 'Провайдер ответил пусто, попробуйте ещё раз',
      en: 'Provider returned an empty response, try again',
    ),
    'settings.providers.check_unsupported': (
      ru: 'Проверка ключа недоступна',
      en: 'Key check unavailable',
    ),
    'settings.providers.check_unreachable': (
      ru: 'Провайдер недоступен',
      en: 'Provider unreachable',
    ),
    'settings.providers.provider': (ru: 'Провайдер', en: 'Provider'),
    'settings.providers.provider_desc': (
      ru: 'Поставщик, для которого сохраняется ключ.',
      en: 'The provider this key is saved for.',
    ),
    'settings.providers.provider_hint': (
      ru: 'Выберите провайдера',
      en: 'Select a provider',
    ),
    'settings.providers.key': (ru: 'Ключ провайдера', en: 'Provider key'),
    'settings.providers.key_desc': (
      ru: 'Показывается только признак и последние четыре символа; сам ключ клиент не получает.',
      en: 'Only the status and the last four characters are shown; the client never receives the key itself.',
    ),
    'settings.providers.new_key': (ru: 'Новый ключ', en: 'New key'),
    'settings.providers.new_key_desc': (
      ru: 'Сохраняется в профиле ядра. После сохранения поле очищается, значение больше не показывается.',
      en: 'Saved in the core profile. After saving, the field is cleared and the value is never shown again.',
    ),
    'settings.providers.read_only_desc': (
      ru: 'Ядро не сохраняет ключ этого провайдера здесь: OAuth-вход или профиль только для чтения.',
      en: 'The core does not store this provider’s key here: OAuth sign-in or a read-only profile.',
    ),
    'settings.providers.key_hint': (ru: 'Вставьте ключ', en: 'Paste the key'),
    'settings.providers.key_save_desc': (
      ru: 'Ключ записывает ядро, не клиент.',
      en: 'The core writes the key, not the client.',
    ),
    'settings.providers.save_key': (ru: 'Сохранить ключ', en: 'Save key'),
    'settings.providers.empty': (
      ru: 'Ядро не сообщило ни одного провайдера. Список появится после того, как ядро прочитает каталог провайдеров.',
      en: 'The core reported no providers. The list appears once the core reads its provider catalog.',
    ),
    'settings.providers.not_configured': (
      ru: 'Провайдер не настроен',
      en: 'No provider configured',
    ),
    'settings.providers.not_configured_desc': (
      ru: 'Ядро запущено, но ни один ключ не сохранён в его профиле. Пока ключа нет, запросы к модели отправлять некуда — выберите провайдера ниже и вставьте его API-ключ.',
      en: 'Core is running, but no key is stored in its profile. Without a key there is nowhere to send model requests — choose a provider below and paste its API key.',
    ),
    'settings.providers.not_configured_available': (
      ru: 'Доступные провайдеры: {list}.',
      en: 'Available providers: {list}.',
    ),
    'settings.providers.not_configured_none': (
      ru: 'Ядро не вернуло каталог провайдеров: ключ можно сохранить после того, как ядро прочитает каталог.',
      en: 'Core returned no provider catalog: a key can be saved once the core reads its catalog.',
    ),
    'settings.providers.add_key': (ru: 'Добавить ключ', en: 'Add key'),
    'settings.providers.status_not_configured': (
      ru: 'не настроен',
      en: 'not configured',
    ),
    'settings.providers.key_saved': (ru: 'Ключ сохранён.', en: 'Key saved.'),
    'settings.providers.key_present_hint': (
      ru: 'есть · {hint}',
      en: 'present · {hint}',
    ),
    'settings.providers.all_providers': (
      ru: 'Все провайдеры',
      en: 'All Providers',
    ),
    'settings.providers.custom_endpoint': (
      ru: 'Кастомный эндпоинт',
      en: 'Custom Endpoint',
    ),
    'settings.providers.all_providers_desc': (
      ru: 'Стандартные провайдеры из каталога ядра.',
      en: 'Standard providers from the core catalog.',
    ),
    'settings.providers.custom_endpoint_desc': (
      ru: 'Пользовательский OpenAI-совместимый эндпоинт.',
      en: 'Custom OpenAI-compatible endpoint.',
    ),

    // ── Settings: default model ───────────────────────────────────────
    'settings.models.default_card': (
      ru: 'Модель по умолчанию',
      en: 'Default model',
    ),
    'settings.models.provider': (ru: 'Провайдер', en: 'Provider'),
    'settings.models.provider_desc': (
      ru: 'Провайдер из каталога ядра.',
      en: 'A provider from the core catalog.',
    ),
    'settings.models.no_providers': (ru: 'Нет провайдеров', en: 'No providers'),
    'settings.models.model': (ru: 'Модель', en: 'Model'),
    'settings.models.catalog_empty': (
      ru: 'Каталог этого провайдера пуст: ядро не вернуло моделей.',
      en: 'This provider’s catalog is empty: the core returned no models.',
    ),
    'settings.models.model_desc': (
      ru: 'Модель, которая будет применяться к новым запросам.',
      en: 'The model applied to new requests.',
    ),
    'settings.models.no_models': (ru: 'Нет моделей', en: 'No models'),
    'settings.models.reasoning': (
      ru: 'Уровень размышления',
      en: 'Reasoning level',
    ),
    'settings.models.reasoning_desc': (
      ru: 'Уровень по умолчанию для новых запросов. Выбранный в чате уровень важнее.',
      en: 'The default level for new requests. A level chosen in a chat takes precedence.',
    ),
    'settings.models.reasoning_hint': (ru: 'Уровень', en: 'Level'),
    'settings.models.apply_card': (ru: 'Применение', en: 'Apply'),
    'settings.models.dirty': (
      ru: 'Выбор ещё не применён: новые чаты откроются с прежними значениями.',
      en: 'The selection is not applied yet: new chats still open with the previous values.',
    ),
    'settings.models.applied': (
      ru: 'Сохранённые значения действуют для новых чатов.',
      en: 'Saved values are used for new chats.',
    ),
    'settings.models.revert': (ru: 'Отменить', en: 'Revert'),
    'settings.models.apply': (ru: 'Применить', en: 'Apply'),
    'settings.models.catalog_card': (
      ru: 'Каталог моделей',
      en: 'Model catalog',
    ),
    'settings.models.route_card': (ru: 'Текущий маршрут', en: 'Current route'),
    'settings.models.route_provider_desc': (
      ru: 'Маршрут, который ядро применяет сейчас.',
      en: 'The route the core currently applies.',
    ),
    'settings.models.route_model_desc': (
      ru: 'Текущая модель из конфигурации профиля.',
      en: 'The current model from the profile configuration.',
    ),
    'settings.models.route_level_desc': (
      ru: 'Эффективное значение из ядра.',
      en: 'The effective value reported by the core.',
    ),
    'settings.models.applied_status': (ru: 'Применено.', en: 'Applied.'),

    // ── Settings: limits ──────────────────────────────────────────────
    'settings.limits.card': (
      ru: 'Ограничения и уведомления',
      en: 'Limits and notifications',
    ),
    'settings.limits.max_steps': (
      ru: 'Максимум шагов инструментов',
      en: 'Maximum tool steps',
    ),
    'settings.limits.max_steps_desc': (
      ru: 'Необязательный предел; пустое поле означает отсутствие ограничения.',
      en: 'Optional limit; an empty field means no limit.',
    ),
    'settings.limits.no_limit': (ru: 'Без ограничения', en: 'No limit'),
    'settings.limits.reset': (ru: 'Сбросить', en: 'Reset'),
    'settings.limits.max_tokens': (
      ru: 'Максимум токенов ответа',
      en: 'Maximum response tokens',
    ),
    'settings.limits.max_tokens_desc': (
      ru: 'Необязательный предел; пустое поле означает отсутствие ограничения.',
      en: 'Optional limit; an empty field means no limit.',
    ),
    'settings.limits.notify_threshold': (
      ru: 'Порог уведомления о долгой задаче',
      en: 'Long-task notification threshold',
    ),
    'settings.limits.notify_threshold_desc': (
      ru: 'Значение в секундах. Уведомление приходит, если задача выполняется дольше указанного времени.',
      en: 'Value in seconds. A notification arrives when a task runs longer than this.',
    ),
    'settings.limits.seconds': (ru: 'Секунды', en: 'Seconds'),
    'settings.limits.pending': (
      ru: 'Пределы применяются к новым запросам.',
      en: 'Limits apply to new requests.',
    ),
    'settings.limits.how_card': (
      ru: 'Как это применяется',
      en: 'How this applies',
    ),
    'settings.limits.how_desc': (
      ru: 'Лимиты и уровень размышления задаются в разделе «Общие». Ядро записывает пределы в профиль и подставляет их в следующий запрос, если клиент не передал собственные.',
      en: 'Limits and reasoning effort are set in General. The core writes the limits to the profile and applies them to the next request unless the client sends its own.',
    ),

    // ── Settings: generation ──────────────────────────────────────────
    'settings.generation.card': (
      ru: 'Параметры генерации',
      en: 'Generation settings',
    ),
    'settings.generation.reasoning': (
      ru: 'Уровень рассуждений',
      en: 'Reasoning effort',
    ),
    'settings.generation.reasoning_desc': (
      ru: 'Уровень по умолчанию для чатов; выбранный в чате уровень важнее.',
      en: 'Default for chats; a level chosen in a chat wins.',
    ),
    'settings.generation.max_tokens': (
      ru: 'Предел ответа',
      en: 'Response token limit',
    ),
    'settings.generation.max_tokens_desc': (
      ru: 'Необязательный предел; без него действует настройка поставщика.',
      en: 'Optional limit; without it, the provider default is used.',
    ),
    'settings.generation.max_steps': (
      ru: 'Максимум шагов инструментов',
      en: 'Maximum tool steps',
    ),
    'settings.generation.max_steps_desc': (
      ru: 'Необязательный предел для выполнения инструментов Core.',
      en: 'Optional limit for Core tool execution.',
    ),
    'settings.generation.no_limit': (ru: 'Без ограничения', en: 'No limit'),
    'settings.generation.save_failed': (
      ru: 'Не удалось сохранить: {error}',
      en: 'Could not save: {error}',
    ),
    'settings.limits.steps_short': (ru: 'Максимум шагов', en: 'Maximum steps'),
    'settings.limits.tokens_short': (
      ru: 'Максимум токенов',
      en: 'Maximum tokens',
    ),
    'settings.limits.threshold_short': (
      ru: 'Порог уведомления',
      en: 'Notification threshold',
    ),
    'settings.limits.threshold_required': (
      ru: 'Порог уведомления обязателен.',
      en: 'The notification threshold is required.',
    ),
    'settings.limits.integer_error': (
      ru: '{label}: введите целое число.',
      en: '{label}: enter a whole number.',
    ),
    'settings.limits.range_error': (
      ru: '{label}: допустимо от {min} до {max}.',
      en: '{label}: must be between {min} and {max}.',
    ),

    // ── Reasoning labels ──────────────────────────────────────────────
    'settings.reasoning.off_option': (ru: 'Выключено', en: 'Off'),
    'settings.reasoning.off': (ru: 'выключен', en: 'off'),
    'settings.reasoning.low': (ru: 'низкий', en: 'low'),
    'settings.reasoning.medium': (ru: 'средний', en: 'medium'),
    'settings.reasoning.high': (ru: 'высокий', en: 'high'),
    'settings.reasoning.xhigh': (ru: 'очень высокий', en: 'very high'),
    'settings.reasoning.max': (ru: 'максимум', en: 'maximum'),

    // ── Settings: mail ────────────────────────────────────────────────
    'settings.mail.loading': (
      ru: 'Читаем настройки почты из ядра…',
      en: 'Reading mail settings from the core…',
    ),
    'settings.mail.unavailable': (
      ru: 'Настройки почты недоступны',
      en: 'Mail settings unavailable',
    ),
    'settings.mail.account_card': (ru: 'Учётная запись', en: 'Account'),
    'settings.mail.state': (ru: 'Состояние', en: 'Status'),
    'settings.mail.state_ok_desc': (
      ru: 'Ядро подтверждает сервер, ящик и сохранённый пароль.',
      en: 'The core confirms the server, mailbox and saved password.',
    ),
    'settings.mail.state_missing_desc': (
      ru: 'Ядро не подтверждает учётную запись: проверка почты в этом состоянии возвращает config_missing, пока не заданы сервер, ящик и пароль.',
      en: 'The core does not confirm the account: a mail check in this state returns config_missing until the server, mailbox and password are set.',
    ),
    'settings.mail.configured': (ru: 'Настроено', en: 'Configured'),
    'settings.mail.not_configured': (ru: 'Не настроено', en: 'Not configured'),
    'settings.mail.imap_server': (ru: 'Сервер IMAP', en: 'IMAP server'),
    'settings.mail.port_from_core': (
      ru: 'Порт {port}; значения пришли из ядра.',
      en: 'Port {port}; values came from the core.',
    ),
    'settings.mail.mailbox': (ru: 'Ящик', en: 'Mailbox'),
    'settings.mail.mailbox_desc': (
      ru: 'Логин, под которым ядро входит на сервер.',
      en: 'The login the core uses to sign in.',
    ),
    'settings.mail.smtp_server': (ru: 'Сервер SMTP', en: 'SMTP server'),
    'settings.mail.smtp_desc': (
      ru: 'Исходящая почта; порт {port}.',
      en: 'Outgoing mail; port {port}.',
    ),
    'settings.mail.from': (ru: 'Отправитель', en: 'Sender'),
    'settings.mail.from_desc': (
      ru: 'Адрес, который подставляет инструмент «Почта».',
      en: 'The address the Mail tool fills in.',
    ),
    'settings.mail.default_folder': (
      ru: 'Папка по умолчанию',
      en: 'Default folder',
    ),
    'settings.mail.folder_desc': (
      ru: 'С неё начинаются список и поиск писем.',
      en: 'The list and message search start here.',
    ),
    'settings.mail.password': (ru: 'Пароль', en: 'Password'),
    'settings.mail.password_saved_desc': (
      ru: 'Сохранён в Связке ключей. Клиент видит только признак, само значение не передаётся.',
      en: 'Saved in Keychain. The client only sees the status; the value is never sent.',
    ),
    'settings.mail.password_missing_desc': (
      ru: 'Не сохранён. Его можно задать при редактировании; в config.yaml пароль не пишется.',
      en: 'Not saved. It can be set while editing; the password is never written to config.yaml.',
    ),
    'settings.mail.password_saved': (ru: 'Сохранён', en: 'Saved'),
    'settings.mail.password_not_saved': (ru: 'Не сохранён', en: 'Not saved'),
    'settings.mail.why_no_fields': (
      ru: 'Почему нет полей',
      en: 'Why there are no fields',
    ),
    'settings.mail.config_missing_note': (
      ru: 'Ядро сообщает config_missing: в профиле нет сервера и ящика, поэтому пустые поля не рисуются. Нажмите «Настроить», чтобы заполнить их; значения запишет ядро.',
      en: 'The core reports config_missing: the profile has no server or mailbox, so empty fields are not drawn. Choose Configure to fill them in; the core writes the values.',
    ),
    'settings.mail.change_card': (ru: 'Изменение', en: 'Change'),
    'settings.mail.edit_account': (
      ru: 'Изменить учётную запись',
      en: 'Edit account',
    ),
    'settings.mail.configure_account': (
      ru: 'Настроить учётную запись',
      en: 'Configure account',
    ),
    'settings.mail.write_desc': (
      ru: 'Запись выполняет ядро через prism.mail.set_config; пароль уходит в Связку ключей и не возвращается.',
      en: 'The core writes through prism.mail.set_config; the password goes to Keychain and is never returned.',
    ),
    'settings.mail.edit': (ru: 'Изменить', en: 'Edit'),
    'settings.mail.configure': (ru: 'Настроить', en: 'Configure'),
    'settings.mail.test_card': (
      ru: 'Проверка подключения',
      en: 'Connection test',
    ),
    'settings.mail.test_desc': (
      ru: 'Ядро выполняет вход и запрашивает список папок. Письма не читаются и не отправляются.',
      en: 'The core signs in and requests the folder list. Messages are neither read nor sent.',
    ),
    'settings.mail.testing': (ru: 'Проверяем…', en: 'Testing…'),
    'settings.mail.test': (ru: 'Проверить', en: 'Test'),
    'settings.mail.read_only_card': (ru: 'Только чтение', en: 'Read-only'),
    'settings.mail.read_only_note': (
      ru: 'Ядро не поддерживает сохранение почты (prism.mail.set_config). Раздел показывает только то, что ядро уже хранит; полей ввода нет, чтобы не имитировать запись.',
      en: 'The core does not support saving mail settings (prism.mail.set_config). This section only shows what the core already stores; there are no input fields that would imitate writing.',
    ),
    'settings.mail.test_ok': (
      ru: 'Подключение установлено. Папок доступно: {count}.',
      en: 'Connected. Folders available: {count}.',
    ),
    'settings.mail.test_config_missing': (
      ru: 'Ядро вернуло config_missing: укажите сервер, логин и пароль.',
      en: 'The core returned config_missing: provide the server, login and password.',
    ),
    'settings.mail.test_auth_failed': (
      ru: 'Сервер отклонил вход. Проверьте логин и пароль приложения.',
      en: 'The server rejected the login. Check the login and app password.',
    ),
    'settings.mail.test_connection_failed': (
      ru: 'Не удалось подключиться. Проверьте сервер и порт.',
      en: 'Could not connect. Check the server and port.',
    ),
    'settings.mail.test_tls_required': (
      ru: 'Не удалось установить защищённое соединение. Проверьте порт и TLS.',
      en: 'Could not establish a secure connection. Check the port and TLS.',
    ),
    'settings.mail.test_keychain_denied': (
      ru: 'macOS не разрешила доступ к Связке ключей.',
      en: 'macOS denied access to Keychain.',
    ),
    'settings.mail.test_keychain_timeout': (
      ru: 'Связка ключей не ответила вовремя.',
      en: 'Keychain did not respond in time.',
    ),
    'settings.mail.test_unsupported': (
      ru: 'Ядро не поддерживает проверку почты.',
      en: 'The core does not support mail checks.',
    ),
    'settings.mail.test_failed_detail': (
      ru: 'Проверка не удалась: {detail}',
      en: 'The check failed: {detail}',
    ),
    'settings.mail.test_failed': (
      ru: 'Проверка не удалась.',
      en: 'The check failed.',
    ),

    // ── Settings: modes ───────────────────────────────────────────────
    'settings.modes.title': (ru: 'Режимы Prism Core', en: 'Prism Core modes'),
    'settings.modes.loading': (
      ru: 'Читаем режимы из ядра…',
      en: 'Reading modes from the core…',
    ),
    'settings.modes.empty': (
      ru: 'Ядро не сообщило ни одного режима.',
      en: 'The core reported no modes.',
    ),
    'settings.modes.in_catalog': (
      ru: 'В каталоге ядра',
      en: 'In the core catalog',
    ),
    'settings.modes.actions_card': (
      ru: 'Действия режима {mode}',
      en: 'Actions for the {mode} mode',
    ),
    'settings.modes.actions_empty': (
      ru: 'Ядро не сообщило действий для {mode}.',
      en: 'The core reported no actions for {mode}.',
    ),
    'settings.modes.read_only': (ru: 'Только чтение', en: 'Read-only'),
    'settings.modes.switching_card': (ru: 'Переключение', en: 'Switching'),
    'settings.modes.switching_note': (
      ru: 'Режим выбирается чипом в шапке чата и уходит в prism.execute как mode_id. Список режимов — ответ prism.capabilities.list этого ядра; действия режима — prism.actions.catalog. Здесь они только для чтения.',
      en: 'The mode is chosen with the chip in the chat header and sent to prism.execute as mode_id. The mode list is this core’s prism.capabilities.list answer; mode actions come from prism.actions.catalog. They are read-only here.',
    ),
    'settings.modes.capabilities_none': (
      ru: 'возможности не перечислены',
      en: 'capabilities not listed',
    ),
    'settings.modes.capabilities_count': (
      ru: 'возможностей: {count}',
      en: 'capabilities: {count}',
    ),
    'settings.modes.name.universal': (ru: 'Universal', en: 'Universal'),
    'settings.modes.name.coder': (ru: 'Coder Mini', en: 'Coder Mini'),
    'settings.modes.name.research': (ru: 'Research', en: 'Research'),
    'settings.modes.name.automation': (ru: 'Automation', en: 'Automation'),
    'settings.modes.name.documents': (ru: 'Documents', en: 'Documents'),
    'settings.modes.desc.universal': (
      ru: 'Общие вопросы и планирование',
      en: 'General questions and planning',
    ),
    'settings.modes.desc.coder': (
      ru: 'Работа с кодом',
      en: 'Working with code',
    ),
    'settings.modes.desc.research': (
      ru: 'Исследования по источникам',
      en: 'Research from sources',
    ),
    'settings.modes.desc.automation': (
      ru: 'Планирование действий',
      en: 'Planning actions',
    ),
    'settings.modes.desc.documents': (
      ru: 'Работа с документами',
      en: 'Working with documents',
    ),
    'settings.modes.current_session': (
      ru: 'Текущая сессия',
      en: 'Current session',
    ),
    'settings.modes.select': (ru: 'Выбрать', en: 'Select'),
    'settings.modes.default_model': (
      ru: 'Модель по умолчанию',
      en: 'Default model',
    ),
    'settings.modes.not_set': (ru: 'Не задана', en: 'Not set'),
    'settings.modes.not_in_list': (ru: 'нет в списке', en: 'not in list'),
    'settings.modes.default_model_hint_unset': (
      ru: 'Новые чаты «{mode}» используют модель из предыдущего выбора.',
      en: 'New “{mode}” chats use the model from the previous choice.',
    ),
    'settings.modes.default_model_hint_set': (
      ru: 'Новые чаты «{mode}» начнутся с {model}.',
      en: 'New “{mode}” chats start with {model}.',
    ),
    'settings.modes.default_model_empty': (
      ru: 'Список моделей текущего провайдера не загружен. Обновите его в разделе «Модели».',
      en: 'The current provider’s model list is not loaded. Refresh it in the Models section.',
    ),
    'settings.modes.capabilities_line': (
      ru: 'Возможности: {count} · {list}',
      en: 'Capabilities: {count} · {list}',
    ),
    'settings.modes.capabilities_empty_line': (
      ru: 'Возможности: не перечислены',
      en: 'Capabilities: not listed',
    ),
    'settings.modes.coder_max': (ru: 'Coder Max', en: 'Coder Max'),
    'settings.modes.coder_max_note': (
      ru: 'Отдельное приложение; не входит в режимы Prism Core.',
      en: 'Separate app; not a Prism Core mode.',
    ),
    'settings.modes.in_development': (ru: 'В разработке', en: 'In development'),
    'settings.modes.stored_in_client': (
      ru: 'Это ядро не поддерживает хранение моделей по режимам: выбор хранится в этом клиенте и применяется только здесь.',
      en: 'This core does not store per-mode models: the choice is kept by this client and applies only here.',
    ),
    'settings.modes.storage_error': (
      ru: 'Не удалось сохранить модель режима: {error}',
      en: 'The mode’s default model could not be saved: {error}',
    ),

    // ── Settings: usage ───────────────────────────────────────────────
    'settings.usage.title': (ru: 'Расход', en: 'Usage'),
    'settings.usage.loading': (
      ru: 'Читаем счётчики профиля из ядра…',
      en: 'Reading profile counters from the core…',
    ),
    'settings.usage.no_data': (ru: 'Нет данных', en: 'No data'),
    'settings.usage.no_chart': (
      ru: 'Ядро не сообщило измеренных счётчиков, поэтому графиков и нулевых столбцов здесь нет. Значения появятся после ответов модели в этом профиле.',
      en: 'The core reported no measured counters, so there are no charts or zero columns. Values appear after model responses in this profile.',
    ),
    'settings.usage.counters_card': (
      ru: 'Счётчики профиля',
      en: 'Profile counters',
    ),
    'settings.usage.requests': (
      ru: 'Запросы к провайдеру',
      en: 'Provider requests',
    ),
    'settings.usage.requests_desc': (
      ru: 'Сумма вызовов API по сеансам профиля.',
      en: 'Total API calls across profile sessions.',
    ),
    'settings.usage.input': (ru: 'Входящие токены', en: 'Input tokens'),
    'settings.usage.input_desc': (
      ru: 'Входная часть запросов.',
      en: 'The input part of requests.',
    ),
    'settings.usage.output': (ru: 'Исходящие токены', en: 'Output tokens'),
    'settings.usage.output_desc': (
      ru: 'Выходная часть ответов.',
      en: 'The output part of responses.',
    ),
    'settings.usage.total': (ru: 'Всего токенов', en: 'Total tokens'),
    'settings.usage.total_desc': (
      ru: 'Сумма, которую сохранило локальное хранилище.',
      en: 'The sum stored locally.',
    ),
    'settings.usage.cost': (ru: 'Стоимость', en: 'Cost'),
    'settings.usage.cost_recorded_desc': (
      ru: 'Записанная стоимость из истории профиля.',
      en: 'Recorded cost from profile history.',
    ),
    'settings.usage.cost_estimated_desc': (
      ru: 'Оценка стоимости по тарифу модели; не счёт провайдера.',
      en: 'Cost estimate from the model rate; not a provider invoice.',
    ),
    'settings.usage.cost_unknown_desc': (
      ru: 'Ядро не рассчитало стоимость для этого маршрута.',
      en: 'The core did not calculate a cost for this route.',
    ),
    'settings.usage.cost_not_calculated': (
      ru: 'не рассчитана',
      en: 'not calculated',
    ),
    'settings.usage.sessions': (ru: 'Сеансы', en: 'Sessions'),
    'settings.usage.sessions_desc': (
      ru: 'Сеансы с сообщениями, учтённые в счётчиках.',
      en: 'Sessions with messages counted in the totals.',
    ),
    'settings.usage.source_card': (ru: 'Источник', en: 'Source'),
    'settings.usage.source_note': (
      ru: 'Значения читает prism.usage.get из локального хранилища профиля. Баланс у провайдера не запрашивается; графиков по дням нет, потому что ядро не хранит такую разбивку.',
      en: 'prism.usage.get reads these values from the local profile store. The provider balance is not requested; there is no daily chart because the core does not keep that breakdown.',
    ),
    'settings.usage.reason.state_store': (
      ru: 'Хранилище профиля недоступно, поэтому счётчики нельзя прочитать.',
      en: 'The profile store is unavailable, so counters cannot be read.',
    ),
    'settings.usage.reason.no_sessions': (
      ru: 'В профиле ещё нет сеансов с сообщениями.',
      en: 'The profile has no sessions with messages yet.',
    ),
    'settings.usage.reason.no_usage': (
      ru: 'Сеансы есть, но ядро не записало ни одного вызова провайдера.',
      en: 'Sessions exist, but the core recorded no provider calls.',
    ),
    'settings.usage.reason.unknown': (
      ru: 'Ядро не сообщило данных о расходе.',
      en: 'The core reported no usage data.',
    ),

    // «Расход» 0.1.10.42: user prices, session limit and the live snapshot.
    'settings.usage.limit_card': (ru: 'Лимит за сессию', en: 'Session limit'),
    'settings.usage.limit_title': (ru: 'Лимит, USD', en: 'Limit, USD'),
    'settings.usage.limit_desc': (
      ru: 'Пустое поле выключает предупреждение. Стоимость считается по вашим ценам.',
      en: 'An empty field disables the warning. Cost uses your prices.',
    ),
    'settings.usage.limit_hint': (ru: 'Например, 5', en: 'For example, 5'),
    'settings.usage.apply': (ru: 'Применить', en: 'Apply'),
    'settings.usage.warning_title': (
      ru: 'Предупреждать на 80% лимита',
      en: 'Warn at 80% of the limit',
    ),
    'settings.usage.warning_desc': (
      ru: 'Строка появится при 80% лимита и станет заметнее после превышения.',
      en: 'A line appears at 80% of the limit and becomes stronger once it is exceeded.',
    ),
    'settings.usage.limit_saved': (
      ru: 'Лимит сохранён.',
      en: 'The limit was saved.',
    ),
    'settings.usage.limit_cleared': (
      ru: 'Лимит убран; предупреждение выключено.',
      en: 'The limit was cleared; the warning is off.',
    ),
    'settings.usage.limit_invalid': (
      ru: 'Лимит должен быть числом от 0 до 1 000 000.',
      en: 'The limit must be a number from 0 to 1,000,000.',
    ),
    'settings.usage.prices_card': (
      ru: 'Цены для расчёта',
      en: 'Prices for the estimate',
    ),
    'settings.usage.prices_note': (
      ru: 'Стоимость считается по вашим ценам и помечается как оценка. Цены задаются за 1 млн токенов; кэш показывается без цены.',
      en: 'Cost is calculated from your prices and marked as an estimate. Prices are per one million tokens; cache traffic is shown without a price.',
    ),
    'settings.usage.prices_loading': (
      ru: 'Читаем ваши цены из ядра…',
      en: 'Reading your prices from the core…',
    ),
    'settings.usage.prices_empty': (
      ru: 'Нет моделей с расходом. Цены появятся здесь после первого ответа модели в этом профиле.',
      en: 'No models with usage yet. Prices appear here after the first model response in this profile.',
    ),
    'settings.usage.price_input_label': (
      ru: 'за 1 млн входных',
      en: 'per 1M input',
    ),
    'settings.usage.price_output_label': (
      ru: 'за 1 млн выходных',
      en: 'per 1M output',
    ),
    'settings.usage.provider_unknown': (
      ru: 'провайдер не указан',
      en: 'provider not reported',
    ),
    'settings.usage.saving': (ru: 'Сохраняем…', en: 'Saving…'),
    'settings.usage.prices_invalid': (
      ru: 'Цены должны быть числами от 0 до 1 000 000.',
      en: 'Prices must be numbers from 0 to 1,000,000.',
    ),
    'settings.usage.current_card': (
      ru: 'Текущая сессия',
      en: 'Current session',
    ),
    'settings.usage.session_missing': (
      ru: 'Сессия ещё не создана: счётчиков нет. Они появятся после первого ответа модели.',
      en: 'The session has not been created yet: there are no counters. They appear after the first model response.',
    ),
    'settings.usage.cache': (ru: 'Кэш', en: 'Cache'),
    'settings.usage.cache_desc': (
      ru: 'Чтение и запись кэша; показывается числом, без цены.',
      en: 'Cache reads and writes, shown as counts without a price.',
    ),
    'settings.usage.cache_value': (
      ru: '{read} / {write}',
      en: '{read} / {write}',
    ),
    'settings.usage.cost_user_desc': (
      ru: 'Оценка по вашим ценам, не счёт провайдера.',
      en: 'An estimate from your prices, not a provider invoice.',
    ),
    'settings.usage.cost_tariff': (ru: 'По тарифу', en: 'Provider rate'),
    'settings.usage.cost_tariff_desc': (
      ru: 'Оценка ядра по тарифу провайдера; ваша цена важнее.',
      en: 'The core estimate from the provider rate; your price wins.',
    ),
    'settings.usage.cost_no_price_desc': (
      ru: 'Цена для этой модели не задана.',
      en: 'No price is set for this model.',
    ),
    'settings.usage.price_not_set': (ru: 'цена не задана', en: 'price not set'),
    'settings.usage.refresh_title': (
      ru: 'Обновить счётчики',
      en: 'Refresh counters',
    ),
    'settings.usage.refresh_desc': (
      ru: 'Перечитать текущую сессию из ядра.',
      en: 'Re-read the current session from the core.',
    ),
    'settings.usage.refresh': (ru: 'Обновить', en: 'Refresh'),
    'settings.usage.refreshing': (ru: 'Обновляем…', en: 'Refreshing…'),
    'settings.usage.retry_title': (ru: 'Повторить', en: 'Retry'),
    'settings.usage.retry_desc': (
      ru: 'Перечитать расход из ядра.',
      en: 'Re-read usage from the core.',
    ),
    'settings.usage.retry': (ru: 'Повторить', en: 'Retry'),
    'settings.usage.warning_approaching': (
      ru: 'Расход {cost} приближается к лимиту {limit} (80%).',
      en: 'Session spend {cost} is approaching the {limit} limit (80%).',
    ),
    'settings.usage.warning_exceeded': (
      ru: 'Расход {cost} превысил лимит {limit}.',
      en: 'Session spend {cost} exceeded the {limit} limit.',
    ),

    // ── Settings: diagnostics ─────────────────────────────────────────
    'settings.diagnostics.connection_card': (
      ru: 'Соединение',
      en: 'Connection',
    ),
    'settings.diagnostics.channel_state': (
      ru: 'Состояние текущего канала этого окна.',
      en: 'The state of this window’s current channel.',
    ),
    'settings.diagnostics.check': (
      ru: 'Проверить соединение',
      en: 'Check connection',
    ),
    'settings.diagnostics.check_desc': (
      ru: 'Запрос gateway.capabilities: только к ядру, без обращения к модели.',
      en: 'A gateway.capabilities request: core only, with no model call.',
    ),
    'settings.diagnostics.checking': (ru: 'Проверяем…', en: 'Checking…'),
    'settings.diagnostics.check_button': (ru: 'Проверить', en: 'Check'),
    'settings.diagnostics.core_version': (
      ru: 'Версия ядра',
      en: 'Core version',
    ),
    'settings.diagnostics.not_yet': (
      ru: 'Сведения ещё не получены.',
      en: 'Information has not arrived yet.',
    ),
    'settings.diagnostics.from_about': (
      ru: 'Значение из prism.about.get.',
      en: 'Value from prism.about.get.',
    ),
    'settings.diagnostics.log_card': (
      ru: 'Журнал и отчёт',
      en: 'Log and report',
    ),
    'settings.diagnostics.log_path': (ru: 'Путь к журналу', en: 'Log path'),
    'settings.diagnostics.log_desc': (
      ru: 'stderr процесса ядра, который запустил этот клиент.',
      en: 'stderr of the core process this client started.',
    ),
    'settings.diagnostics.profile': (ru: 'Профиль', en: 'Profile'),
    'settings.diagnostics.profile_desc': (
      ru: 'Каталог, в котором работает это ядро.',
      en: 'The directory this core runs in.',
    ),
    'settings.diagnostics.copy_card': (
      ru: 'Копировать отчёт',
      en: 'Copy report',
    ),
    'settings.diagnostics.copy_desc': (
      ru: 'Версия клиента и ядра, состояние канала, профиль и журнал. Ключи, пароли и маски ключей в отчёт не попадают.',
      en: 'Client and core versions, channel state, profile and log. Keys, passwords and key masks never enter the report.',
    ),
    'settings.diagnostics.copy_button': (
      ru: 'Скопировать отчёт',
      en: 'Copy report',
    ),
    'settings.diagnostics.report_copied': (
      ru: 'Отчёт скопирован.',
      en: 'Report copied.',
    ),
    'settings.diagnostics.not_run': (ru: 'не выполнялась', en: 'not run'),
    'settings.diagnostics.unavailable': (
      ru: 'сведения недоступны',
      en: 'information unavailable',
    ),
    'settings.diagnostics.report_core': (
      ru: 'Ядро: {value}',
      en: 'Core: {value}',
    ),
    'settings.diagnostics.report_channel': (
      ru: 'Состояние канала: {value}',
      en: 'Channel state: {value}',
    ),
    'settings.diagnostics.report_check': (
      ru: 'Проверка соединения: {value}',
      en: 'Connection check: {value}',
    ),
    'settings.diagnostics.report_provider': (
      ru: 'Провайдер: {value}',
      en: 'Provider: {value}',
    ),
    'settings.diagnostics.report_model': (
      ru: 'Модель: {value}',
      en: 'Model: {value}',
    ),
    'settings.diagnostics.report_level': (
      ru: 'Уровень: {value}',
      en: 'Level: {value}',
    ),
    'settings.diagnostics.report_profile': (
      ru: 'Профиль: {value}',
      en: 'Profile: {value}',
    ),
    'settings.diagnostics.report_log': (
      ru: 'Журнал: {value}',
      en: 'Log: {value}',
    ),
    'settings.diagnostics.report_rpc': (
      ru: 'RPC: {count} методов',
      en: 'RPC: {count} methods',
    ),

    // «Проверить всё» — Core, the data folder and the active provider key.
    'settings.diagnostics.card': (ru: 'Диагностика', en: 'Diagnostics'),
    'settings.diagnostics.check_all': (
      ru: 'Проверить всё',
      en: 'Check everything',
    ),
    'settings.diagnostics.check_all_desc': (
      ru: 'Проверить Core, папку данных и ключ активного провайдера. Запрос к модели не отправляется.',
      en: 'Check Core, the data folder, and the active provider key. No model request is sent.',
    ),
    'settings.diagnostics.check_all_button': (
      ru: 'Проверить всё',
      en: 'Check everything',
    ),
    'settings.diagnostics.check_all_waiting': (
      ru: 'Отчёт появится после проверки.',
      en: 'The report appears after the check.',
    ),
    'settings.diagnostics.check_all_summary_ok': (
      ru: 'Всё в порядке: {passed} из {total} проверок пройдены.',
      en: 'All good: {passed} of {total} checks passed.',
    ),
    'settings.diagnostics.check_all_summary_fail': (
      ru: 'Есть отказ: пройдено {passed} из {total}.',
      en: 'A check failed: {passed} of {total} passed.',
    ),
    'settings.diagnostics.check_all_failed': (
      ru: 'Проверку не удалось выполнить: {value}',
      en: 'The check could not run: {value}',
    ),
    'settings.diagnostics.check_all_unsupported': (
      ru: 'Это ядро не умеет выполнять общую проверку.',
      en: 'This core cannot run the full check.',
    ),
    'settings.diagnostics.copy_check_report': (
      ru: 'Скопировать отчёт',
      en: 'Copy report',
    ),
    'settings.diagnostics.check_report_copied': (
      ru: 'Отчёт проверки скопирован.',
      en: 'Check report copied.',
    ),
    'settings.diagnostics.state.ok': (ru: 'В порядке', en: 'Passed'),
    'settings.diagnostics.state.fail': (ru: 'Ошибка', en: 'Failed'),
    'settings.diagnostics.check.item.core': (
      ru: 'Prism Core',
      en: 'Prism Core',
    ),
    'settings.diagnostics.check.item.data_folder': (
      ru: 'Папка данных',
      en: 'Data folder',
    ),
    'settings.diagnostics.check.item.provider_key': (
      ru: 'Ключ активного провайдера',
      en: 'Active provider key',
    ),
    'settings.diagnostics.report_title': (
      ru: 'Проверка Prism: {time}',
      en: 'Prism check: {time}',
    ),
    'settings.diagnostics.report_passed': (
      ru: 'Пройдено проверок: {passed} / {total}',
      en: 'Checks passed: {passed} / {total}',
    ),

    // «Список ошибок».
    'settings.diagnostics.errors.title': (
      ru: 'Список ошибок',
      en: 'Error list',
    ),
    'settings.diagnostics.errors.empty': (ru: 'Ошибок нет', en: 'No errors'),
    'settings.diagnostics.errors.loading': (
      ru: 'Читаем журнал…',
      en: 'Reading the log…',
    ),
    'settings.diagnostics.errors.retry': (ru: 'Повторить', en: 'Retry'),
    'settings.diagnostics.errors.unsupported': (
      ru: 'Это ядро не умеет читать журнал ошибок.',
      en: 'This core cannot read the error journal.',
    ),
    'settings.diagnostics.errors.no_chat': (ru: 'Без чата', en: 'No chat'),
    'settings.diagnostics.errors.open_description': (
      ru: 'Показать описание ошибки {code}',
      en: 'Show the description of error {code}',
    ),
    'settings.diagnostics.period.all': (ru: 'За всё время', en: 'All time'),
    'settings.diagnostics.period.week': (ru: 'За 7 дней', en: 'Last 7 days'),
    'settings.diagnostics.period.day': (ru: 'За 24 часа', en: 'Last 24 hours'),

    // «Описание ошибок» — the twelve kinds from PrismDiagnostics.swift:31–105.
    'settings.diagnostics.kinds.title': (
      ru: 'Описание ошибок',
      en: 'Error descriptions',
    ),
    'settings.diagnostics.kinds.search': (
      ru: 'Поиск по описаниям',
      en: 'Search descriptions',
    ),
    'settings.diagnostics.kinds.empty': (
      ru: 'Ничего не найдено.',
      en: 'Nothing found.',
    ),
    'settings.diagnostics.kind.unauthorized.title': (
      ru: 'Ключ не принят',
      en: 'Key not accepted',
    ),
    'settings.diagnostics.kind.unauthorized.hint': (
      ru: 'Сервер не принял ключ доступа. Проверьте ключ в разделе «Провайдеры».',
      en: 'The server rejected the access key. Check it in «Providers».',
    ),
    'settings.diagnostics.kind.forbidden.title': (
      ru: 'Доступ заблокирован',
      en: 'Access blocked',
    ),
    'settings.diagnostics.kind.forbidden.hint': (
      ru: 'Сервер отклонил запрос: часто это ограничение по стране или сети. Попробуйте другое подключение или VPN.',
      en: 'The server refused the request, often a country or network restriction. Try another connection or a VPN.',
    ),
    'settings.diagnostics.kind.not_found.title': (
      ru: 'Адрес или модель не найдены',
      en: 'Address or model not found',
    ),
    'settings.diagnostics.kind.not_found.hint': (
      ru: 'Проверьте название модели и адрес сервера провайдера.',
      en: 'Check the model name and the provider server address.',
    ),
    'settings.diagnostics.kind.rate_limit.title': (
      ru: 'Превышен лимит запросов',
      en: 'Request limit exceeded',
    ),
    'settings.diagnostics.kind.rate_limit.hint': (
      ru: 'Сервер ограничил частоту или суточный лимит. Подождите или смените модель.',
      en: 'The server limited the rate or the daily quota. Wait or switch models.',
    ),
    'settings.diagnostics.kind.server_error.title': (
      ru: 'Сбой на стороне провайдера',
      en: 'Provider-side failure',
    ),
    'settings.diagnostics.kind.server_error.hint': (
      ru: 'Сервер провайдера временно не работает. Повторите позже или выберите другую модель.',
      en: 'The provider server is temporarily down. Retry later or pick another model.',
    ),
    'settings.diagnostics.kind.timeout.title': (
      ru: 'Сервер не ответил вовремя',
      en: 'The server did not answer in time',
    ),
    'settings.diagnostics.kind.timeout.hint': (
      ru: 'Проверьте подключение к сети и повторите запрос.',
      en: 'Check the network connection and retry the request.',
    ),
    'settings.diagnostics.kind.network.title': (
      ru: 'Нет связи с сервером',
      en: 'No connection to the server',
    ),
    'settings.diagnostics.kind.network.hint': (
      ru: 'Похоже, интернет недоступен или адрес сервера не отвечает.',
      en: 'The internet seems unavailable, or the server address does not answer.',
    ),
    'settings.diagnostics.kind.missing_key.title': (
      ru: 'Нет ключа доступа',
      en: 'No access key',
    ),
    'settings.diagnostics.kind.missing_key.hint': (
      ru: 'Для выбранного провайдера не сохранён ключ. Добавьте его в разделе «Провайдеры».',
      en: 'No key is saved for the selected provider. Add it in «Providers».',
    ),
    'settings.diagnostics.kind.keychain.title': (
      ru: 'Не удалось сохранить ключ',
      en: 'Could not save the key',
    ),
    'settings.diagnostics.kind.keychain.hint': (
      ru: 'Система не дала записать ключ в связку ключей. Попробуйте ещё раз.',
      en: 'The system did not allow writing the key to the keychain. Try again.',
    ),
    'settings.diagnostics.kind.core.title': (
      ru: 'Prism Core не запустился',
      en: 'Prism Core did not start',
    ),
    'settings.diagnostics.kind.core.hint': (
      ru: 'Внутренний движок приложения не стартовал. Перезапустите приложение.',
      en: 'The app’s internal engine did not start. Restart the app.',
    ),
    'settings.diagnostics.kind.file_access.title': (
      ru: 'Система запретила доступ к файлам',
      en: 'The system denied file access',
    ),
    'settings.diagnostics.kind.file_access.hint': (
      ru: 'Приложению не разрешено читать или записывать свои файлы. Перенесите его в /Applications или разрешите доступ в настройках системы.',
      en: 'The app may not read or write its own files. Move it to /Applications or grant access in system settings.',
    ),
    'settings.diagnostics.kind.catalog.title': (
      ru: 'Список моделей недоступен',
      en: 'Model list unavailable',
    ),
    'settings.diagnostics.kind.catalog.hint': (
      ru: 'Сервер не вернул список моделей. Проверьте ключ и связь с провайдером.',
      en: 'The server did not return a model list. Check the key and the provider connection.',
    ),
    'settings.status.connected_lower': (ru: 'подключено', en: 'connected'),
    'settings.status.connecting_lower': (ru: 'подключаемся', en: 'connecting'),
    'settings.status.disconnected_lower': (
      ru: 'не подключено',
      en: 'disconnected',
    ),
    'settings.status.connected': (ru: 'Подключено', en: 'Connected'),
    'settings.status.connecting': (ru: 'Подключаемся', en: 'Connecting'),
    'settings.status.disconnected': (ru: 'Не подключено', en: 'Disconnected'),

    // ── Settings: Prism Core ──────────────────────────────────────────
    'settings.core.info_card': (ru: 'Сведения о Core', en: 'Core details'),
    'settings.core.loading': (
      ru: 'Читаем сведения о ядре…',
      en: 'Reading core information…',
    ),
    'settings.core.empty': (
      ru: 'Ядро не сообщило сведений о себе.',
      en: 'The core reported no information about itself.',
    ),
    'settings.core.version': (ru: 'Версия', en: 'Version'),
    'settings.core.version_desc': (
      ru: 'Сборка Prism Core, обслуживающая этот профиль.',
      en: 'The Prism Core build serving this profile.',
    ),
    'settings.core.provider_route': (
      ru: 'Маршрут провайдера',
      en: 'Provider route',
    ),
    'settings.core.provider_route_desc': (
      ru: 'Провайдер из prism.settings.get; не из локального кэша.',
      en: 'The provider from prism.settings.get, not from a local cache.',
    ),
    'settings.core.model': (ru: 'Модель', en: 'Model'),
    'settings.core.model_desc': (
      ru: 'Модель, которую ядро применяет сейчас.',
      en: 'The model the core currently applies.',
    ),
    'settings.core.model_route_desc': (
      ru: 'Модель из того же ответа ядра, что и маршрут.',
      en: 'The model from the same core answer as the route.',
    ),
    'settings.core.level': (ru: 'Уровень', en: 'Level'),
    'settings.core.level_desc': (
      ru: 'Эффективный уровень размышления.',
      en: 'The effective reasoning level.',
    ),
    'settings.core.profile': (ru: 'Профиль', en: 'Profile'),
    'settings.core.profile_desc': (
      ru: 'Каталог, в котором работает это ядро.',
      en: 'The directory this core runs in.',
    ),
    'settings.core.no_key': (ru: 'ключ не задан', en: 'key not set'),
    'settings.core.no_key_note': (
      ru: 'Ядро не нашло сохранённого ключа для этого маршрута. Сохраните ключ провайдера, и маршрут появится здесь.',
      en: 'The core found no saved key for this route. Save a provider key and the route will appear here.',
    ),
    'settings.core.route_unsupported': (
      ru: 'Это ядро не сообщает маршрут (prism.settings.get).',
      en: 'This core does not report the route (prism.settings.get).',
    ),
    'settings.core.link_card': (
      ru: 'Связь с Prism Core',
      en: 'Prism Core connection',
    ),
    'settings.core.link_state': (
      ru: 'Состояние канала этого окна и последней проверки.',
      en: 'This window’s channel state and the last check.',
    ),
    'settings.core.check': (ru: 'Проверить', en: 'Check'),
    'settings.core.check_desc': (
      ru: 'Запрос gateway.capabilities: только к ядру, без обращения к модели.',
      en: 'A gateway.capabilities request: core only, with no model call.',
    ),
    'settings.core.checking': (ru: 'Проверяем…', en: 'Checking…'),
    'settings.core.check_ms': (
      ru: 'Ответ за {ms} мс.',
      en: 'Answered in {ms} ms.',
    ),
    'settings.core.check_failed': (
      ru: 'Проверка не удалась.',
      en: 'The check failed.',
    ),
    'settings.core.usage_card': (
      ru: 'Счётчик использования',
      en: 'Usage counters',
    ),
    'settings.core.usage_cost': (ru: 'Стоимость сессии', en: 'Session cost'),
    'settings.core.usage_cost_desc': (
      ru: 'Оценка ядра по тарифу провайдера; баланс у провайдера не запрашивается.',
      en: 'The core estimate from the provider rate; the provider balance is not requested.',
    ),
    'settings.core.usage_requests': (ru: 'Запросы', en: 'Requests'),
    'settings.core.usage_requests_desc': (
      ru: 'Вызовы API в текущей сессии.',
      en: 'API calls in the current session.',
    ),
    'settings.core.usage_no_cost': (
      ru: 'Ядро не рассчитало стоимость: для модели нет тарифной цены.',
      en: 'The core did not calculate a cost: the model has no provider price.',
    ),
    'settings.core.usage_refresh_title': (
      ru: 'Обновить счётчик',
      en: 'Refresh counters',
    ),
    'settings.core.usage_refresh_desc': (
      ru: 'Читаются локальные данные текущей сессии; баланс у провайдера не запрашивается.',
      en: 'Reads this session’s local data; the provider balance is not requested.',
    ),
    'settings.core.usage_refresh': (ru: 'Обновить', en: 'Refresh'),
    'settings.core.usage_retry_title': (
      ru: 'Повторить загрузку',
      en: 'Retry loading',
    ),
    'settings.core.usage_retry_desc': (
      ru: 'Ещё раз запросить счётчики текущей сессии у ядра.',
      en: 'Ask the core for this session’s counters again.',
    ),
    'settings.core.usage_retry': (ru: 'Повторить', en: 'Retry'),
    'settings.core.rpc_card': (ru: 'Доступные вызовы', en: 'Available calls'),
    'settings.core.rpc_methods': (ru: 'Методы ядра', en: 'Core methods'),
    'settings.core.rpc_list_desc': (
      ru: 'Список из prism.rpc.list: только зарегистрированные методы.',
      en: 'The prism.rpc.list answer: registered methods only.',
    ),
    'settings.core.rpc_loading': (
      ru: 'Читаем список методов…',
      en: 'Reading the method list…',
    ),
    'settings.core.rpc_search_hint': (
      ru: 'Поиск по методам',
      en: 'Search methods',
    ),
    'settings.core.rpc_search_empty': (
      ru: 'Ничего не найдено.',
      en: 'Nothing found.',
    ),
    'settings.core.rpc_retry_title': (
      ru: 'Повторить загрузку',
      en: 'Retry loading',
    ),
    'settings.core.rpc_retry_desc': (
      ru: 'Ещё раз запросить у ядра сведения и список методов.',
      en: 'Ask the core for its details and method list again.',
    ),
    'settings.core.rpc_retry': (ru: 'Повторить', en: 'Retry'),

    // ── Settings: mail editor ─────────────────────────────────────────
    'settings.mail.edit_card': (
      ru: 'Почтовая учётная запись',
      en: 'Mail account',
    ),
    'settings.mail.imap_host': (ru: 'Сервер IMAP', en: 'IMAP server'),
    'settings.mail.imap_host_desc': (
      ru: 'Только имя сервера, например imap.example.com.',
      en: 'Server name only, for example imap.example.com.',
    ),
    'settings.mail.imap_port': (ru: 'Порт IMAP', en: 'IMAP port'),
    'settings.mail.imap_port_desc': (
      ru: '993 — SSL, 143 — STARTTLS.',
      en: '993 — SSL, 143 — STARTTLS.',
    ),
    'settings.mail.login': (ru: 'Логин', en: 'Login'),
    'settings.mail.login_desc': (
      ru: 'Обычно полный адрес почты.',
      en: 'Usually the full email address.',
    ),
    'settings.mail.smtp_host': (ru: 'Сервер SMTP', en: 'SMTP server'),
    'settings.mail.smtp_host_empty': (
      ru: 'Пусто — используется сервер IMAP.',
      en: 'Empty — the IMAP server is used.',
    ),
    'settings.mail.smtp_port': (ru: 'Порт SMTP', en: 'SMTP port'),
    'settings.mail.smtp_port_desc': (
      ru: '465 — SSL, 587 — STARTTLS.',
      en: '465 — SSL, 587 — STARTTLS.',
    ),
    'settings.mail.from_address': (
      ru: 'Адрес отправителя',
      en: 'Sender address',
    ),
    'settings.mail.from_empty': (
      ru: 'Пусто — используется логин.',
      en: 'Empty — the login is used.',
    ),
    'settings.mail.app_password': (ru: 'Пароль приложения', en: 'App password'),
    'settings.mail.app_password_desc': (
      ru: 'Пустое поле сохраняет текущий пароль. Значение не показывается и не пишется в config.yaml.',
      en: 'An empty field keeps the current password. The value is never shown or written to config.yaml.',
    ),
    'settings.mail.new_password': (ru: 'Новый пароль', en: 'New password'),
    'settings.mail.write': (ru: 'Запись', en: 'Write'),
    'settings.mail.write_save_desc': (
      ru: 'Сохраняет ядро; после ответа клиент перечитывает признак «настроено».',
      en: 'The core saves it; after the answer the client re-reads the “configured” flag.',
    ),
    'settings.mail.saving': (ru: 'Сохраняем…', en: 'Saving…'),
    'settings.mail.imap_card': (
      ru: 'Входящая почта (IMAP)',
      en: 'Incoming mail (IMAP)',
    ),
    'settings.mail.smtp_card': (
      ru: 'Исходящая почта (SMTP)',
      en: 'Outgoing mail (SMTP)',
    ),
    'settings.mail.password_card': (ru: 'Пароль', en: 'Password'),
    'settings.mail.password_saved_hint': (
      ru: 'Сохранён в Связке ключей. Значение не показывается.',
      en: 'Saved in Keychain. Its value is never shown.',
    ),
    'settings.mail.password_not_saved_hint': (
      ru: 'Ещё не сохранён. Введите пароль приложения.',
      en: 'Not saved yet. Enter an app password.',
    ),
    'settings.mail.keychain_note': (
      ru: 'Пароль сохраняется только в Связке ключей macOS и никогда не записывается в config.yaml, не возвращается в интерфейс и не попадает в журналы. Пустое поле сохраняет текущий пароль.',
      en: 'The password is stored only in the macOS Keychain. It is never written to config.yaml, returned to the interface, or logged. An empty field keeps the current password.',
    ),
    'settings.mail.check': (
      ru: 'Проверить подключение',
      en: 'Check connection',
    ),
    'settings.mail.refresh': (ru: 'Обновить', en: 'Refresh'),
    'settings.mail.refreshing': (ru: 'Обновляем…', en: 'Refreshing…'),
    'settings.mail.test_note': (
      ru: 'Проверка выполняет вход по IMAP и запрашивает список папок. Письма не читаются и не отправляются.',
      en: 'The check logs in over IMAP and requests the folder list. No message is read or sent.',
    ),
    'settings.mail.error_prefix': (
      ru: 'Ошибка: {detail}',
      en: 'Error: {detail}',
    ),
    'settings.mail.validation.host_required': (
      ru: 'Укажите сервер IMAP.',
      en: 'Enter the IMAP host.',
    ),
    'settings.mail.validation.host_format': (
      ru: 'Укажите только имя сервера, например imap.example.com.',
      en: 'Enter the server name only, for example imap.example.com.',
    ),
    'settings.mail.validation.username_required': (
      ru: 'Укажите логин.',
      en: 'Enter the login.',
    ),
    'settings.mail.validation.imap_port': (
      ru: 'Порт IMAP должен быть от 1 до 65535.',
      en: 'The IMAP port must be between 1 and 65535.',
    ),
    'settings.mail.validation.smtp_port': (
      ru: 'Порт SMTP должен быть от 1 до 65535.',
      en: 'The SMTP port must be between 1 and 65535.',
    ),
    'settings.mail.validation.smtp_host_format': (
      ru: 'Укажите только имя SMTP-сервера, например smtp.example.com.',
      en: 'Enter the SMTP server name only, for example smtp.example.com.',
    ),
    'settings.mail.clear_card': (ru: 'Очистка поля', en: 'Clear field'),
    'settings.mail.clear_confirm': (
      ru: 'Очистить «{fields}»? Сохранённое значение будет заменено значением по умолчанию.',
      en: 'Clear “{fields}”? The saved value will be replaced by the default.',
    ),
    'settings.mail.clear_yes': (ru: 'Очистить', en: 'Clear'),
    'settings.mail.clear_no': (ru: 'Отмена', en: 'Cancel'),

    // ── Settings: sessions ────────────────────────────────────────────
    'settings.sessions.display_card': (
      ru: 'Отображение сессий',
      en: 'Session display',
    ),
    'settings.sessions.show_sidebar': (
      ru: 'Показывать боковую панель при запуске',
      en: 'Show sidebar on launch',
    ),
    'settings.sessions.show_sidebar_desc': (
      ru: 'Список сессий останется свёрнутым, если выключить.',
      en: 'The session list starts collapsed when this is off.',
    ),
    'settings.sessions.show_sidebar_label': (
      ru: 'Показывать боковую панель',
      en: 'Show sidebar',
    ),
    'settings.sessions.autoscroll': (
      ru: 'Автопрокрутка к последнему сообщению',
      en: 'Auto-scroll to the latest message',
    ),
    'settings.sessions.autoscroll_desc': (
      ru: 'При выключении новые фрагменты ответа не меняют позицию прокрутки.',
      en: 'When off, arriving response chunks do not move the scroll position.',
    ),
    'settings.sessions.autoscroll_label': (
      ru: 'Автопрокрутка',
      en: 'Auto-scroll',
    ),
    'settings.sessions.list_card': (ru: 'Список чатов', en: 'Chat list'),
    'settings.sessions.loaded': (
      ru: 'Загружено сеансов',
      en: 'Sessions loaded',
    ),
    'settings.sessions.loaded_desc': (
      ru: 'Число записей в текущем списке приложения. Список читается из ядра (`session.list`) при запуске и после каждого хода; черновики без первого запроса живут только в этом клиенте.',
      en: 'Entries currently loaded in the app. The list is read from the core (`session.list`) at startup and after each turn; drafts without a first request live only in this client.',
    ),
    'settings.sessions.refresh': (
      ru: 'Обновить список сейчас',
      en: 'Refresh the list now',
    ),
    'settings.sessions.refresh_desc': (
      ru: 'Запросить актуальные сессии у Gateway.',
      en: 'Request current sessions from Gateway.',
    ),
    'settings.sessions.changed_card': (ru: 'Что меняется', en: 'What changes'),
    'settings.sessions.changed_desc': (
      ru: 'Переименование сохраняется в ядре (`session.title` для открытого чата, `prism.session.title` для закрытого). Удаление закрывает живой сеанс и удаляет сохранённую переписку из хранилища ядра. Черновик без первого запроса живёт только в этом клиенте.',
      en: 'A rename is saved in the core (`session.title` for an open chat, `prism.session.title` for a closed one). Deletion closes the live session and removes the saved history from core storage. A draft without a first request lives only in this client.',
    ),
    'settings.sessions.renamed': (
      ru: 'Чат переименован в ядре.',
      en: 'Chat renamed in the core.',
    ),
    'settings.sessions.empty_name': (
      ru: 'Название не может быть пустым.',
      en: 'The name cannot be empty.',
    ),
    'settings.sessions.clear_title': (
      ru: 'Очистить историю?',
      en: 'Clear history?',
    ),
    'settings.sessions.clear_body': (
      ru: 'Лента чата «{title}» будет очищена, а сессия ядра — забыта. Следующий запрос создаст новую. Это действие нельзя отменить.',
      en: 'The transcript of “{title}” will be cleared and the core session forgotten. The next request creates a new one. This cannot be undone.',
    ),
    'settings.sessions.clear': (ru: 'Очистить', en: 'Clear'),
    'settings.sessions.cleared': (ru: 'Черновик очищен.', en: 'Draft cleared.'),
    'settings.sessions.clear_busy': (
      ru: 'Нельзя очистить активный чат во время ответа.',
      en: 'The active chat cannot be cleared while a response is running.',
    ),
    'settings.sessions.delete_title': (ru: 'Удалить чат?', en: 'Delete chat?'),
    'settings.sessions.delete_body': (
      ru: 'Чат «{title}» будет удалён вместе с сохранённой перепиской в хранилище ядра. Это действие нельзя отменить.',
      en: '“{title}” will be deleted together with its saved history in core storage. This cannot be undone.',
    ),
    'settings.sessions.deleted': (ru: 'Чат удалён.', en: 'Chat deleted.'),
    'settings.sessions.delete_busy': (
      ru: 'Нельзя удалить активный чат во время ответа.',
      en: 'The active chat cannot be deleted while a response is running.',
    ),
    'settings.sessions.message_count': (
      ru: '{count} сообщ.',
      en: '{count} msgs',
    ),
    'settings.sessions.active': (ru: 'Открыт', en: 'Open'),
    'settings.sessions.rename': (ru: 'Переименовать', en: 'Rename'),

    // ── Settings: appearance ──────────────────────────────────────────
    'settings.appearance.theme_card': (
      ru: 'Тема и окно',
      en: 'Theme and window',
    ),
    'settings.appearance.theme': (ru: 'Тема оформления', en: 'Color theme'),
    'settings.appearance.theme_desc': (
      ru: '«Как в системе» следует оформлению macOS, включая светлую тему.',
      en: '“Match system” follows the macOS appearance, including Light.',
    ),
    'settings.appearance.mode.system': (
      ru: 'Как в системе',
      en: 'Match system',
    ),
    'settings.appearance.mode.light': (ru: 'Светлая', en: 'Light'),
    'settings.appearance.mode.dark': (ru: 'Тёмная', en: 'Dark'),
    'settings.appearance.compact_window': (
      ru: 'Компактный режим окна',
      en: 'Compact window mode',
    ),
    'settings.appearance.compact_window_desc': (
      ru: 'Скрывает список чатов и уменьшает отступы рабочей области. ⌘Ж.',
      en: 'Hides the chat list and tightens the workspace spacing. ⌘Ж.',
    ),
    'settings.appearance.workspace_card': (
      ru: 'Рабочая область',
      en: 'Chat workspace',
    ),
    'settings.appearance.chat_view': (ru: 'Вид чата', en: 'Chat view'),
    'settings.appearance.chat_view.chat': (ru: 'Чат', en: 'Chat'),
    'settings.appearance.chat_view.expanded': (
      ru: 'Развёрнутый',
      en: 'Expanded',
    ),
    'settings.appearance.chat_view.chat_desc': (
      ru: 'Лента занимает всю рабочую область с полями 30 pt.',
      en: 'The transcript spans the workspace with 30 pt side insets.',
    ),
    'settings.appearance.chat_view.expanded_desc': (
      ru: 'Лента занимает всю рабочую область с полями 24 pt. Ширина ленты, настроек и командного центра всегда на всю зону.',
      en: 'The transcript spans the workspace with 24 pt side insets. The transcript, settings and command centre always use the full width.',
    ),
    'settings.appearance.scale_card': (
      ru: 'Масштаб интерфейса',
      en: 'Interface scale',
    ),
    'settings.appearance.scale': (ru: 'Размер элементов', en: 'Interface size'),
    'settings.appearance.scale_desc': (
      ru: 'Отдельно меняет размеры текста, отступов и элементов.',
      en: 'Adjusts text, spacing and control sizes together.',
    ),
    'settings.appearance.zoom_in': (ru: 'Увеличить интерфейс', en: 'Zoom in'),
    'settings.appearance.zoom_out': (ru: 'Уменьшить интерфейс', en: 'Zoom out'),
    'settings.appearance.reset': (ru: 'Сбросить', en: 'Reset'),
    'settings.appearance.text_size_card': (
      ru: 'Размер текста',
      en: 'Text size',
    ),
    'settings.appearance.message_text': (
      ru: 'Текст сообщений',
      en: 'Message text',
    ),
    'settings.appearance.message_text_desc': (
      ru: 'Размер текста в истории: от 12 до 18 пунктов. Сохраняется в профиле ядра и применяется к ленте.',
      en: 'Transcript text size: 12 to 18 points. Saved in the core profile and applied to the feed.',
    ),
    'settings.appearance.composer_lines': (
      ru: 'Максимум строк в поле сообщения',
      en: 'Maximum composer lines',
    ),
    'settings.appearance.composer_lines_desc': (
      ru: 'Поле расширяется по мере ввода, но не выше заданного предела.',
      en: 'The composer grows while typing, up to this limit.',
    ),
    'settings.appearance.composer_lines_value': (
      ru: '{count} стр.',
      en: '{count} lines',
    ),
    'settings.appearance.density_card': (
      ru: 'Плотность ленты',
      en: 'Feed density',
    ),
    'settings.appearance.density_desc': (
      ru: 'Компактные сообщения уменьшают отступы блока и расстояние между сообщениями. Тот же переключатель есть в разделе «Сообщения».',
      en: 'Compact messages reduce block padding and the gap between messages. The same toggle is in the Messages section.',
    ),
    'settings.appearance.saving_card': (ru: 'Сохранение', en: 'Saving'),
    'settings.appearance.saving_hint': (
      ru: 'Размер текста применится к ленте после сохранения.',
      en: 'The text size applies to the feed after saving.',
    ),
    'settings.appearance.accent_card': (ru: 'Цвет акцента', en: 'Accent color'),
    'settings.appearance.accent_desc': (
      ru: 'Акцент применяется сразу ко всему интерфейсу и сохраняется.',
      en: 'The accent applies to the whole interface immediately and is remembered.',
    ),
    'settings.appearance.accent_presets': (
      ru: 'Готовые оттенки',
      en: 'Preset colors',
    ),
    'settings.appearance.accent_custom': (
      ru: 'Свой цвет · HEX',
      en: 'Custom color · HEX',
    ),
    'settings.appearance.accent_apply': (ru: 'Применить', en: 'Apply'),
    'settings.appearance.accent_invalid': (
      ru: 'Введите цвет в формате #AABBCC.',
      en: 'Enter a color in #AABBCC format.',
    ),
    'settings.appearance.accent.monochrome': (ru: 'Монохром', en: 'Monochrome'),
    'settings.appearance.accent.red': (ru: 'Красный', en: 'Red'),
    'settings.appearance.accent.orange': (ru: 'Оранжевый', en: 'Orange'),
    'settings.appearance.accent.amber': (ru: 'Янтарный', en: 'Amber'),
    'settings.appearance.accent.yellow': (ru: 'Жёлтый', en: 'Yellow'),
    'settings.appearance.accent.lime': (ru: 'Лаймовый', en: 'Lime'),
    'settings.appearance.accent.green': (ru: 'Зелёный', en: 'Green'),
    'settings.appearance.accent.mint': (ru: 'Мятный', en: 'Mint'),
    'settings.appearance.accent.teal': (ru: 'Бирюзовый', en: 'Teal'),
    'settings.appearance.accent.cyan': (ru: 'Голубой', en: 'Cyan'),
    'settings.appearance.accent.blue': (ru: 'Синий', en: 'Blue'),
    'settings.appearance.accent.indigo': (ru: 'Индиго', en: 'Indigo'),
    'settings.appearance.accent.violet': (ru: 'Фиолетовый', en: 'Violet'),
    'settings.appearance.accent.magenta': (ru: 'Пурпурный', en: 'Magenta'),
    'settings.appearance.accent.pink': (ru: 'Розовый', en: 'Pink'),
    'settings.appearance.controls_card': (
      ru: 'Кнопки и переключатели',
      en: 'Buttons and switches',
    ),
    'settings.appearance.controls': (
      ru: 'Стиль кнопок и переключателей',
      en: 'Button and switch style',
    ),
    'settings.appearance.controls_desc': (
      ru: 'Системные сохраняют компактный вид Prism, стандартные используют крупные скруглённые элементы.',
      en: 'System keeps Prism’s compact chrome; Standard uses larger rounded controls.',
    ),
    'settings.appearance.controls.system': (ru: 'Системные', en: 'System'),
    'settings.appearance.controls.standard': (
      ru: 'Стандартные',
      en: 'Standard',
    ),
    'settings.appearance.sections_card': (
      ru: 'Разделы настроек',
      en: 'Settings sections',
    ),
    'settings.appearance.core_section': (
      ru: 'Раздел настроек «Prism Core»',
      en: 'Prism Core settings section',
    ),
    'settings.appearance.core_section_desc': (
      ru: 'Показывать раздел Prism Core в списке настроек.',
      en: 'Show the Prism Core section in the settings list.',
    ),

    // ── Settings: messages ────────────────────────────────────────────
    'settings.messages.show_card': (
      ru: 'Показ сообщений',
      en: 'Message display',
    ),
    'settings.messages.show_tools': (
      ru: 'Показывать сообщения инструментов',
      en: 'Show tool messages',
    ),
    'settings.messages.show_tools_desc': (
      ru: 'Включает строки активности инструментов и выполненных команд.',
      en: 'Includes tool activity and executed-command rows.',
    ),
    'settings.messages.show_time': (
      ru: 'Показывать время сообщений',
      en: 'Show message timestamps',
    ),
    'settings.messages.show_time_desc': (
      ru: 'Время берётся из истории сеанса и показывается в нижней строке сообщения (Views.swift:1817–1894).',
      en: 'The time comes from session history and appears in the message footer (Views.swift:1817–1894).',
    ),
    'settings.messages.compact': (
      ru: 'Компактные сообщения',
      en: 'Compact messages',
    ),
    'settings.messages.live_response': (
      ru: 'Показывать ответ по мере поступления',
      en: 'Show live response',
    ),
    'settings.messages.live_response_desc': (
      ru: 'При выключении текст появляется только после завершения ответа.',
      en: 'When off, text appears only after the response completes.',
    ),
    'settings.messages.compact_desc': (
      ru: 'Уменьшает отступы блока и расстояние между сообщениями. Размер и цвет текста не меняются.',
      en: 'Reduces block padding and the gap between messages. Text size and color stay the same.',
    ),
    'settings.messages.saving_card': (ru: 'Сохранение', en: 'Saving'),
    'settings.messages.saving_hint': (
      ru: 'Настройки хранятся в профиле ядра и действуют сразу после сохранения.',
      en: 'Settings live in the core profile and apply immediately after saving.',
    ),
    'settings.messages.how_card': (
      ru: 'Как это применяется',
      en: 'How this applies',
    ),
    'settings.messages.how_desc': (
      ru: 'Клиент читает эти значения из prism.settings.get и перерисовывает ленту. Запись выполняет ядро через prism.settings.set; локальных копий настроек нет.',
      en: 'The client reads these values from prism.settings.get and redraws the feed. The core writes through prism.settings.set; there are no local copies of these settings.',
    ),

    // ── Command center ────────────────────────────────────────────────
    'command.tab.sessions': (ru: 'Сеансы', en: 'Sessions'),
    'command.tab.actions': (ru: 'Действия', en: 'Actions'),
    'command.tab.memory': (ru: 'Память', en: 'Memory'),
    'command.tab.system': (ru: 'Система', en: 'System'),
    'command.tab.usage': (ru: 'Использование', en: 'Usage'),
    'command.keywords.actions': (
      ru: 'действия actions быстро quick новый чат new chat экспорт export настройки settings модели models',
      en: 'actions quick new chat export settings models',
    ),
    'command.keywords.system': (
      ru: 'система system prism core gateway подключение connection status модель model провайдер provider',
      en: 'system prism core gateway connection status model provider',
    ),
    'command.keywords.usage': (
      ru: 'использование usage статистика счётчики counters токены tokens стоимость cost',
      en: 'usage statistics counters tokens cost',
    ),
    'command.saved_prefix': (ru: 'Сохранено', en: 'Saved'),
    'command.saved': (
      ru: 'Сохранено ({format}): {path}',
      en: 'Saved ({format}): {path}',
    ),
    'command.save_failed': (
      ru: 'Не удалось сохранить: {error}',
      en: 'Could not save: {error}',
    ),
    'command.title': (ru: 'Командный центр', en: 'Command Center'),
    'command.search_hint': (
      ru: 'Поиск в текущем разделе…',
      en: 'Search the current section…',
    ),
    'command.search_label': (
      ru: 'Поиск по командному центру',
      en: 'Search the command center',
    ),
    'command.core_state': (
      ru: 'Prism Core · состояние из текущего процесса',
      en: 'Prism Core · state from the current process',
    ),
    'command.no_demo': (
      ru: 'Неизвестные данные не подменяются демо-значениями',
      en: 'Unknown data is not replaced with demo values',
    ),
    'command.section_desc.sessions': (
      ru: 'Список сеансов, загруженных или созданных в этом приложении.',
      en: 'Sessions loaded or created in this app.',
    ),
    'command.section_desc.actions': (
      ru: 'Быстрые действия: новый чат, экспорт, модели и настройки.',
      en: 'Quick actions: new chat, export, models and settings.',
    ),
    'command.section_desc.memory': (
      ru: 'Записи памяти чата: сколько сохранено, поиск и удаление.',
      en: 'Chat memory entries: how many are saved, search and deletion.',
    ),
    'command.section_desc.system': (
      ru: 'Состояние подключения Prism Core/Gateway и текущая модель.',
      en: 'Prism Core/Gateway connection state and the current model.',
    ),
    'command.section_desc.usage': (
      ru: 'Счётчики сессии: только те, которые клиент действительно получает.',
      en: 'Session counters: only those the client actually receives.',
    ),
    'command.sessions_card': (ru: 'Сессии', en: 'Sessions'),
    'command.empty_chat': (ru: 'Пустой чат', en: 'Empty chat'),
    'command.message_count': (
      ru: 'Сообщений: {count}',
      en: 'Messages: {count}',
    ),
    'command.open': (ru: 'Открыть', en: 'Open'),
    'command.quick_actions_card': (ru: 'Быстрые действия', en: 'Quick actions'),
    'command.new_chat_desc': (
      ru: 'Чистый чат с моделью по умолчанию.',
      en: 'A clean chat with the default model.',
    ),
    'command.create': (ru: 'Создать', en: 'Create'),
    'command.export_title': (
      ru: 'Экспорт текущего чата',
      en: 'Export current chat',
    ),
    'command.export_desc': (
      ru: 'Сохранить переписку в Markdown, TXT или JSON.',
      en: 'Save the conversation as Markdown, TXT or JSON.',
    ),
    'command.export': (ru: 'Экспорт', en: 'Export'),
    'command.models_desc': (
      ru: 'Список моделей провайдера и текущая модель.',
      en: 'The provider model list and the current model.',
    ),
    'command.settings_desc': (
      ru: 'Подключение, модель и ключ провайдера.',
      en: 'Connection, model and provider key.',
    ),
    'command.components_card': (
      ru: 'Состояние компонентов',
      en: 'Component status',
    ),
    'command.model_route_desc': (
      ru: 'Маршрут, который ядро применяет к новым запросам.',
      en: 'The route the core applies to new requests.',
    ),
    'command.provider_desc': (
      ru: 'Активный поставщик из конфигурации ядра.',
      en: 'The active provider from the core configuration.',
    ),
    'command.key_title': (ru: 'Ключ провайдера', en: 'Provider key'),
    'command.key_desc': (
      ru: 'Проверяется только по ответу ядра, не по файлам.',
      en: 'Verified only from the core answer, never from files.',
    ),
    'command.catalog_desc': (
      ru: 'Сколько моделей ядро вернуло для текущего провайдера.',
      en: 'How many models the core returned for the current provider.',
    ),
    'command.local_sessions': (ru: 'Локальные сессии', en: 'Local sessions'),
    'command.local_sessions_desc': (
      ru: 'Сеансы, созданные в этом окне.',
      en: 'Sessions created in this window.',
    ),
    'command.core_card': (ru: 'Ядро', en: 'Core'),
    'command.core_desc': (
      ru: 'Последнее состояние, полученное при подключении.',
      en: 'The last state received during the handshake.',
    ),
    'command.tokens_card': (ru: 'Токены и стоимость', en: 'Tokens and cost'),
    'command.tokens_note': (
      ru: 'Счётчики текущей сессии читаются в разделе «Расход» настроек (prism.usage.snapshot) и не подменяются нулями или оценками.',
      en: 'Current-session counters are read in Settings → Usage (prism.usage.snapshot) and are never replaced with zeros or estimates.',
    ),
    'command.core_not_reported': (
      ru: 'ядро не сообщило',
      en: 'not reported by the core',
    ),
    'session.new_chat': (ru: 'Новый чат', en: 'New Chat'),
    'session.no_messages': (ru: 'Без сообщений', en: 'No messages'),
    'session.draft': (ru: 'Черновик', en: 'Draft'),
    'approval.requested': (
      ru: 'Prism Core запросил подтверждение',
      en: 'Prism Core requested confirmation',
    ),

    // ── Auto-approval banner ─────────────────────────────────────────
    'banner.auto_all_delete': (
      ru: 'Все действия, включая удаление, выполняются без подтверждения',
      en: 'All actions, including deletion, run without confirmation',
    ),
    'banner.auto_all': (
      ru: 'Все действия выполняются без подтверждения',
      en: 'All actions run without confirmation',
    ),
    'banner.desc_full': (
      ru: 'Карточки подтверждений не появляются: в том числе удаление файлов, rm -rf, kill процессов и откат git выполняются сразу.',
      en: 'Confirmation cards do not appear: file deletion, rm -rf, killing processes and git rollback all run immediately.',
    ),
    'banner.desc_normal': (
      ru: 'Карточки подтверждений не появляются: файлы, команды терминала, навыки, память и браузер выполняются сразу.',
      en: 'Confirmation cards do not appear: files, terminal commands, skills, memory and the browser all run immediately.',
    ),
    'banner.warning_full': (
      ru: '⚠️ Полное автоодобрение: удаление, kill и откат git выполняются без подтверждения и не могут быть отменены. Каждое автоодобрение записывается в журнал Prism Core.',
      en: '⚠️ Full auto-approval: deletion, kill and git rollback run without confirmation and cannot be undone. Every auto-approval is written to the Prism Core log.',
    ),
    'banner.warning_normal': (
      ru: '⚠️ Это снижает безопасность: модель может менять файлы и выполнять команды без вашего контроля. Каждое автоодобрение записывается в журнал Prism Core.',
      en: '⚠️ This lowers security: the model can change files and run commands without your control. Every auto-approval is written to the Prism Core log.',
    ),
    'banner.disable': (ru: 'Выключить', en: 'Disable'),
    'banner.settings': (ru: 'Настройки…', en: 'Settings…'),

    // ── Workspace ─────────────────────────────────────────────────────
    'chat.saved': (
      ru: 'Чат сохранён ({format}): {path}',
      en: 'Chat saved ({format}): {path}',
    ),
    'chat.save_failed': (
      ru: 'Не удалось сохранить чат: {error}',
      en: 'Could not save the chat: {error}',
    ),
    'chat.long_task': (
      ru: 'Задача выполняется дольше {seconds} с.',
      en: 'The task has been running for more than {seconds} s.',
    ),
    'chat.loading_history': (ru: 'Загрузка истории…', en: 'Loading history…'),
    'debug.title': (ru: 'Отладка', en: 'Debug'),
    'debug.clear': (ru: 'Очистить', en: 'Clear'),
    'debug.empty': (ru: 'Журнал пуст.', en: 'The log is empty.'),

    // ── Settings: tools ───────────────────────────────────────────────
    'settings.tools.search_card': (
      ru: 'Поиск и состояние',
      en: 'Search and status',
    ),
    'settings.tools.search_hint': (
      ru: 'Поиск по названию инструмента…',
      en: 'Search by tool name…',
    ),
    'settings.tools.read_card': (
      ru: 'Прочитано из ядра',
      en: 'Read from the core',
    ),
    'settings.tools.read_desc': (
      ru: 'Наборов: {toolsets} · инструментов: {tools}. Список приходит из tools.list.',
      en: 'Toolsets: {toolsets} · tools: {tools}. The list comes from tools.list.',
    ),
    'settings.tools.loading': (
      ru: 'Читаем список инструментов из ядра…',
      en: 'Reading the tool list from the core…',
    ),
    'settings.tools.unavailable': (
      ru: 'Инструменты недоступны',
      en: 'Tools unavailable',
    ),
    'settings.tools.unavailable_note': (
      ru: 'Пока ядро не отдаёт список, раздел остаётся только справочным: переключатели не показываются, чтобы не имитировать управление.',
      en: 'Until the core exposes the list, this section stays informational: no toggles are drawn that would imitate control.',
    ),
    'settings.tools.nothing_found': (
      ru: 'Ничего не найдено',
      en: 'Nothing found',
    ),
    'settings.tools.empty': (
      ru: 'Ядро вернуло пустой список наборов инструментов.',
      en: 'The core returned an empty toolset list.',
    ),
    'settings.tools.no_match': (
      ru: 'По запросу «{query}» совпадений нет.',
      en: 'No matches for “{query}”.',
    ),
    'settings.tools.how_card': (ru: 'Как это работает', en: 'How this works'),
    'settings.tools.how_desc': (
      ru: 'Ядро включает и выключает набор целиком через tools.configure; отдельные инструменты внутри набора показаны только для чтения. Переключатели не трогают разрешения режимов.',
      en: 'The core enables and disables a whole toolset through tools.configure; individual tools inside it are read-only. The toggles do not touch mode permissions.',
    ),
    'settings.tools.busy': (
      ru: 'Дождитесь окончания ответа: ядро пересобирает сессию при смене набора.',
      en: 'Wait for the response to finish: the core rebuilds the session when the toolset changes.',
    ),
    'settings.tools.toggled': (
      ru: 'Набор «{name}» {state}.',
      en: 'Toolset “{name}” {state}.',
    ),
    'settings.tools.enabled': (ru: 'включён', en: 'enabled'),
    'settings.tools.disabled': (ru: 'выключен', en: 'disabled'),

    // Automatic approval («Доступ к инструментам»). Copy follows
    // `PrismAutoApproveCopy` (`PrismAutoApproveBanner.swift:8–118`).
    'settings.tools.access_card': (
      ru: 'Доступ к инструментам',
      en: 'Tool access',
    ),
    'settings.tools.auto_all_title': (
      ru: 'Автоматически одобрять все действия модели',
      en: 'Automatically approve all model actions',
    ),
    'settings.tools.auto_all_desc': (
      ru: 'Все подтверждения — файлы, навыки, память, терминал и браузер — будут одобряться без спроса. Это снижает безопасность: модель сможет менять файлы и выполнять команды без вашего контроля.',
      en: 'All confirmations — files, skills, memory, terminal, and browser — will be approved without asking. This lowers security: the model can change files and run commands without your control.',
    ),
    'settings.tools.auto_irreversible_title': (
      ru: 'Автоодобрять и необратимые действия (удаление, kill, откат)',
      en: 'Also auto-approve irreversible actions (deletion, kill, rollback)',
    ),
    'settings.tools.auto_irreversible_desc': (
      ru: 'Действует только вместе с автоодобрением выше. Удаление файлов, kill процессов и откат git будут выполняться без карточки подтверждения.',
      en: 'Works only together with automatic approval above. Deleting files, killing processes, and git rollback will run without a confirmation card.',
    ),
    'settings.tools.auto_irreversible_warning': (
      ru: '⚠️ Удаление файлов, kill процессов и откат git будут выполняться без подтверждения. Эти действия нельзя отменить.',
      en: '⚠️ Deleting files, killing processes, and git rollback will run without confirmation. These actions cannot be undone.',
    ),
    'settings.tools.auto_disabled_title': (
      ru: 'Автоодобрение выключено: подтверждения снова появляются',
      en: 'Automatic approval is off: confirmation cards are back',
    ),
    'settings.tools.auto_disabled_warning': (
      ru: '⚠️ Включение автоодобрения снизит безопасность: модель сможет менять файлы и выполнять команды без вашего контроля.',
      en: '⚠️ Turning automatic approval on will lower security: the model will be able to change files and run commands without your control.',
    ),
    'settings.tools.auto_on_title': (
      ru: 'Все действия выполняются без подтверждения',
      en: 'Every action runs without confirmation',
    ),
    'settings.tools.auto_on_detail': (
      ru: 'Карточки подтверждений не появляются: файлы, команды терминала, навыки, память и браузер выполняются сразу.',
      en: 'Confirmation cards never appear: file changes, terminal commands, skills, memory, and browser actions run immediately.',
    ),
    'settings.tools.auto_on_warning': (
      ru: '⚠️ Это снижает безопасность: модель может менять файлы и выполнять команды без вашего контроля. Каждое автоодобрение записывается в журнал Prism Core.',
      en: '⚠️ This lowers security: the model can change files and run commands without your control. Every automatic approval is written to the Prism Core journal.',
    ),
    'settings.tools.auto_full_title': (
      ru: 'Все действия, включая удаление, выполняются без подтверждения',
      en: 'Every action, including deletion, runs without confirmation',
    ),
    'settings.tools.auto_full_detail': (
      ru: 'Карточки подтверждений не появляются: в том числе удаление файлов, rm -rf, kill процессов и откат git выполняются сразу.',
      en: 'Confirmation cards never appear: deleting files, rm -rf, killing processes, and git rollback also run immediately.',
    ),
    'settings.tools.auto_full_warning': (
      ru: '⚠️ Полное автоодобрение: удаление, kill и откат git выполняются без подтверждения и не могут быть отменены. Каждое автоодобрение записывается в журнал Prism Core.',
      en: '⚠️ Full automatic approval: deletion, kill, and git rollback run without confirmation and cannot be undone. Every automatic approval is written to the Prism Core journal.',
    ),
    'settings.tools.auto_unsupported': (
      ru: 'Ядро не поддерживает настройку автоодобрения (prism.approvals). Переключатели недоступны.',
      en: 'This core does not support automatic approval (prism.approvals). The switches are unavailable.',
    ),
    'settings.tools.auto_unknown': (
      ru: 'Ядро не сообщило состояние автоодобрения. Обновите раздел.',
      en: 'The core did not report the automatic-approval state. Refresh this section.',
    ),
    'settings.tools.auto_failed': (
      ru: 'Не удалось изменить автоодобрение: {error}',
      en: 'Could not change automatic approval: {error}',
    ),
    'settings.tools.auto_not_applied': (
      ru: 'Ядро не применило настройку автоодобрения.',
      en: 'Prism Core did not apply the automatic-approval setting.',
    ),
    'settings.tools.auto_enabled_status': (
      ru: 'Автоодобрение включено.',
      en: 'Automatic approval is on.',
    ),
    'settings.tools.auto_disabled_status': (
      ru: 'Автоодобрение выключено.',
      en: 'Automatic approval is off.',
    ),
    'settings.tools.root_note': (
      ru: 'Локальные инструменты используют корень устройства в пределах разрешений macOS. Для защищённых данных может потребоваться включить полный доступ к диску в настройках «Конфиденциальность и безопасность». По умолчанию запись, удаление и команды терминала требуют вашего подтверждения.',
      en: 'Local tools use the device root within macOS permissions. Protected files may require enabling Full Disk Access in Privacy & Security. By default, writing, deleting, and terminal commands require your approval.',
    ),

    // Per-mode permissions.
    'settings.tools.mode_card': (ru: 'Режим', en: 'Mode'),
    'settings.tools.mode_row_title': (ru: 'Режим', en: 'Mode'),
    'settings.tools.mode_row_desc': (
      ru: 'Разрешения задаются отдельно для каждого режима.',
      en: 'Permissions are configured separately for each mode.',
    ),
    'settings.tools.mode_empty': (
      ru: 'Ядро не вернуло список режимов. Разрешения недоступны.',
      en: 'The core returned no modes. Permissions are unavailable.',
    ),
    'settings.tools.capabilities_card': (
      ru: 'Список возможностей Core',
      en: 'Core capability list',
    ),
    'settings.tools.capabilities_row_title': (
      ru: 'Список возможностей',
      en: 'Capability list',
    ),
    'settings.tools.capabilities_desc': (
      ru: 'Запросить, какие инструменты поддерживает текущий Core.',
      en: 'Ask the current Core which tools it supports.',
    ),
    'settings.tools.capabilities_loading': (
      ru: 'Читаем возможности ядра…',
      en: 'Reading core capabilities…',
    ),
    'settings.tools.capabilities_refreshed': (
      ru: 'Список возможностей обновлён: режим «{mode}».',
      en: 'Capability list refreshed: “{mode}” mode.',
    ),
    'settings.tools.capabilities_failed': (
      ru: 'Не удалось обновить список: {error}',
      en: 'Could not refresh the list: {error}',
    ),
    'settings.tools.capability_declared': (
      ru: 'Возможность объявлена текущим Core.',
      en: 'Reported by the current Core.',
    ),
    'settings.tools.capability_opt_in': (
      ru: 'Возможность объявлена текущим Core. Ядро включает её только по явному разрешению.',
      en: 'Reported by the current Core. Core enables it only when explicitly allowed.',
    ),
    'settings.tools.capability_not_declared': (
      ru: 'Текущий Core не сообщил эту возможность.',
      en: 'Not reported by the current Core.',
    ),
    'settings.tools.capability_refresh_hint': (
      ru: 'Обновите список, чтобы проверить поддержку Core.',
      en: 'Refresh the list to check Core support.',
    ),
    'settings.tools.capability_empty': (
      ru: 'Ядро не сообщило возможности для этого режима.',
      en: 'The core reported no capabilities for this mode.',
    ),
    'settings.tools.capability_read_only': (
      ru: 'Ядро не поддерживает список возможностей (prism.capabilities.list). Раздел показан только для чтения.',
      en: 'This core does not support the capability list (prism.capabilities.list). This section is read-only.',
    ),
    'settings.tools.capability_mode_unknown': (
      ru: 'Режим больше не объявлен ядром.',
      en: 'The core no longer declares this mode.',
    ),
    'settings.tools.capability_last': (
      ru: 'Нельзя отключить последнюю возможность режима: пустой список ядро заменит набором по умолчанию.',
      en: 'The last capability cannot be turned off: Core replaces an empty list with the mode defaults.',
    ),
    'settings.tools.reset_card': (
      ru: 'Вернуть исходные разрешения',
      en: 'Restore default permissions',
    ),
    'settings.tools.reset_row_title': (
      ru: 'Исходные разрешения',
      en: 'Default permissions',
    ),
    'settings.tools.reset_desc': (
      ru: 'Сбросить изменения только для выбранного режима.',
      en: 'Reset changes for the selected mode only.',
    ),
    'settings.tools.reset_button': (ru: 'Сбросить', en: 'Reset'),
    'settings.tools.reset_done': (
      ru: 'Разрешения режима «{mode}» возвращены к исходным.',
      en: 'Permissions for “{mode}” are back to their defaults.',
    ),
    'settings.tools.permissions_note': (
      ru: 'Переключатели сохраняют разрешения только в Prism и сами не обращаются к сайтам. Чтобы проверить интернет-доступ, отправьте сообщение в чате с включённым веб-инструментом.',
      en: 'These switches only save Prism permissions and do not contact websites. To test Internet access, send a chat message with a web tool enabled.',
    ),
    'settings.tools.permissions_applied': (
      ru: 'Выбранные разрешения применяются к новым ответам этого режима.',
      en: 'The selected permissions apply to new responses in this mode.',
    ),
    'settings.tools.capability.file_read': (
      ru: 'Чтение файлов',
      en: 'Read files',
    ),
    'settings.tools.capability.file_write': (
      ru: 'Запись файлов',
      en: 'Write files',
    ),
    'settings.tools.capability.file_delete': (
      ru: 'Удаление файлов',
      en: 'Delete files',
    ),
    'settings.tools.capability.terminal_execute': (
      ru: 'Выполнение команд',
      en: 'Run commands',
    ),
    'settings.tools.capability.web_search': (
      ru: 'Поиск в интернете',
      en: 'Search the web',
    ),
    'settings.tools.capability.web_extract': (
      ru: 'Чтение страниц по запросу',
      en: 'Extract web pages',
    ),
    'settings.tools.capability.browser': (
      ru: 'Управление браузером',
      en: 'Browser control',
    ),
    'settings.tools.capability.memory_read': (
      ru: 'Чтение памяти режима',
      en: 'Read mode memory',
    ),
    'settings.tools.capability.memory_write': (
      ru: 'Запись памяти режима',
      en: 'Write mode memory',
    ),
    'settings.tools.capability.session_state_read': (
      ru: 'Поиск по сессиям',
      en: 'Search sessions',
    ),
    'settings.tools.capability.mcp_external': (
      ru: 'Внешние инструменты',
      en: 'External tools',
    ),
    'settings.tools.capability.network_write': (
      ru: 'Запись в сеть',
      en: 'Network writes',
    ),
    'settings.tools.capability.publish': (ru: 'Публикация', en: 'Publishing'),
    'settings.tools.capability.schedule': (
      ru: 'Планирование задач',
      en: 'Scheduling',
    ),
    'settings.tools.capability.document_read': (
      ru: 'Чтение документов',
      en: 'Read documents',
    ),
    'settings.tools.capability.document_write': (
      ru: 'Создание документов',
      en: 'Write documents',
    ),
    'settings.tools.capability.delegate': (ru: 'Субагенты', en: 'Subagents'),

    // ── Settings: skills ──────────────────────────────────────────────
    'settings.skills.search_hint': (
      ru: 'Поиск по названию или описанию…',
      en: 'Search by name or description…',
    ),
    'settings.skills.read_desc': (
      ru: 'Навыков: {total} · категорий: {categories}. Список приходит из skills.manage (action: catalog).',
      en: 'Skills: {total} · categories: {categories}. The list comes from skills.manage (action: catalog).',
    ),
    'settings.skills.toggle_card': (ru: 'Переключение', en: 'Toggling'),
    'settings.skills.toggle_supported': (
      ru: 'Ядро сообщило поддержку переключения навыков.',
      en: 'The core reports that skills can be toggled.',
    ),
    'settings.skills.toggle_read_only': (
      ru: 'skills.manage умеет только список и чтение. Включённость показана как есть, изменить её здесь нельзя.',
      en: 'skills.manage only lists and reads. The enabled state is shown as-is and cannot be changed here.',
    ),
    'settings.skills.read_only': (ru: 'Только чтение', en: 'Read-only'),
    'settings.skills.refresh_failed': (
      ru: 'Не удалось обновить список: {error}. Показан последний ответ ядра.',
      en: 'Could not refresh the list: {error}. The last core answer is shown.',
    ),
    'settings.skills.reading_card': (ru: 'Чтение', en: 'Reading'),
    'settings.skills.loading': (
      ru: 'Читаем список навыков из ядра…',
      en: 'Reading the skill list from the core…',
    ),
    'settings.skills.unavailable': (
      ru: 'Навыки недоступны',
      en: 'Skills unavailable',
    ),
    'settings.skills.none': (ru: 'Навыков нет', en: 'No skills'),
    'settings.skills.none_note': (
      ru: 'Ядро вернуло пустой список: в профиле этого запуска не установлено ни одного навыка. Это не ошибка — раздел показывает ровно то, что ответило ядро.',
      en: 'The core returned an empty list: this launch’s profile has no installed skills. That is not an error — the section shows exactly what the core answered.',
    ),
    'settings.skills.nothing_found': (
      ru: 'Ничего не найдено',
      en: 'Nothing found',
    ),
    'settings.skills.no_match': (
      ru: 'По запросу «{query}» нет совпадений по названию или описанию. Всего навыков: {total}.',
      en: 'No name or description matches “{query}”. Total skills: {total}.',
    ),
    'settings.skills.no_description': (
      ru: 'Без описания.',
      en: 'No description.',
    ),
    'settings.skills.enabled': (ru: 'включён', en: 'enabled'),
    'settings.skills.disabled': (ru: 'выключен', en: 'disabled'),
    'settings.skills.open': (ru: 'Открыть', en: 'Open'),
    'settings.skills.back': (ru: '← Все навыки', en: '← All skills'),
    'settings.skills.reading_instruction': (
      ru: 'Читаем текст инструкции…',
      en: 'Reading the instruction…',
    ),
    'settings.skills.read_only_note': (
      ru: 'Только чтение: ядро не предоставляет переключение навыков.',
      en: 'Read-only: the core does not expose skill toggling.',
    ),

    // ── Settings: shortcuts / about ───────────────────────────────────
    'settings.shortcuts.scope_card': (ru: 'Область действия', en: 'Scope'),
    'settings.shortcuts.scope_desc': (
      ru: 'Сочетания выше работают, когда окно Prism в фокусе. Пункты строки меню macOS вызывают те же действия. Глобальная горячая клавиша настраивается отдельным блоком и работает из любого приложения.',
      en: 'The shortcuts above work while the Prism window is focused. macOS menu bar items invoke the same actions. The global shortcut is configured in its own block and works from any application.',
    ),
    'settings.shortcuts.info_card': (ru: 'Информация', en: 'Information'),
    'settings.shortcuts.app': (ru: 'Приложение', en: 'Application'),
    'settings.shortcuts.build': (ru: 'Сборка', en: 'Build'),
    'settings.shortcuts.build_desc': (
      ru: 'Номер сборки Flutter-клиента.',
      en: 'The Flutter client build number.',
    ),
    'settings.about.feedback': (ru: 'Обратная связь', en: 'Feedback'),
    'settings.about.feedback_desc': (
      ru: 'Проблемы и пожелания по этой сборке.',
      en: 'Problems and suggestions for this build.',
    ),
    'settings.about.check_version': (
      ru: 'Проверить версию',
      en: 'Check version',
    ),
    'settings.about.whats_new': (ru: 'Что нового', en: 'What’s new'),
    'settings.about.version_idle': (
      ru: 'Сравним установленную сборку с последним релизом на GitHub.',
      en: 'Compares the installed build with the latest GitHub release.',
    ),
    'settings.about.version_checking': (
      ru: 'Проверяем наличие обновлений…',
      en: 'Checking for updates…',
    ),
    'settings.about.version_up_to_date': (
      ru: 'Установлена последняя (build {build})',
      en: 'The latest build is installed (build {build})',
    ),
    'settings.about.version_available': (
      ru: 'Доступна {version} (build {build})',
      en: 'Version {version} is available (build {build})',
    ),
    'settings.about.version_available_no_build': (
      ru: 'Доступна {version}',
      en: 'Version {version} is available',
    ),
    'settings.about.version_available_build_only': (
      ru: 'Доступна сборка {build}',
      en: 'Build {build} is available',
    ),
    'settings.about.version_installed_newer': (
      ru: 'Установлена сборка новее последнего релиза (build {build})',
      en: 'The installed build is newer than the latest release (build {build})',
    ),
    'settings.about.version_failed': (
      ru: 'Не удалось проверить: {reason}',
      en: 'Could not check: {reason}',
    ),
    'settings.about.reason_network': (ru: 'нет сети', en: 'no network'),
    'settings.about.reason_timeout': (
      ru: 'таймаут 5 с',
      en: 'timed out after 5 s',
    ),
    'settings.about.reason_rate_limited': (
      ru: 'GitHub ограничил частоту запросов — повторите позже',
      en: 'GitHub rate limit reached — try again later',
    ),
    'settings.about.reason_unexpected': (
      ru: 'неожиданный ответ GitHub',
      en: 'unexpected GitHub response',
    ),
    'settings.about.notes_card': (ru: 'Что нового', en: 'What’s new'),
    'settings.about.notes_loading': (
      ru: 'Загружаем заметки к релизу…',
      en: 'Loading release notes…',
    ),
    'settings.about.notes_empty': (
      ru: 'В этом релизе нет заметок.',
      en: 'This release has no notes.',
    ),
    'settings.about.notes_show_all': (ru: 'Показать целиком', en: 'Show all'),
    'settings.about.notes_truncated': (
      ru: 'Показаны первые {count} символов.',
      en: 'Showing the first {count} characters.',
    ),
    'settings.about.notes_error': (
      ru: 'Не удалось загрузить заметки: {reason}',
      en: 'Could not load the notes: {reason}',
    ),
    'settings.about.core_card': (
      ru: 'Подключение к ядру',
      en: 'Core connection',
    ),
    'settings.about.core_state': (ru: 'Состояние', en: 'State'),
    'settings.about.core_connected': (ru: 'Подключено', en: 'Connected'),
    'settings.about.core_disconnected': (ru: 'Нет связи', en: 'No connection'),
    'settings.about.core_connected_desc': (
      ru: 'Канал gateway отвечает на запросы.',
      en: 'The gateway channel answers requests.',
    ),
    'settings.about.core_disconnected_desc': (
      ru: 'Ядро не ответило на последнюю проверку.',
      en: 'The core did not answer the last check.',
    ),
    'settings.about.check_core': (ru: 'Проверить', en: 'Check'),
    'settings.about.core_checking': (ru: 'Проверяем…', en: 'Checking…'),
    'settings.about.core_latency': (
      ru: 'Ответ за {ms} мс',
      en: 'Answered in {ms} ms',
    ),
    'settings.about.core_check_failed': (
      ru: 'Проверка не удалась: {reason}',
      en: 'Check failed: {reason}',
    ),
    'settings.about.core_timeout': (
      ru: 'ядро не ответило за 5 с',
      en: 'the core did not answer within 5 s',
    ),
    'settings.about.core_error': (
      ru: 'ошибка ядра: {error}',
      en: 'core error: {error}',
    ),
    'settings.about.profile_card': (ru: 'Профиль', en: 'Profile'),
    'settings.shortcuts.core_connection': (
      ru: 'Подключение к Core',
      en: 'Core connection',
    ),
    'settings.shortcuts.core_connection_desc': (
      ru: 'Состояние берётся из текущего канала gateway.',
      en: 'The state comes from the current gateway channel.',
    ),
    'settings.shortcuts.core': (ru: 'Ядро', en: 'Core'),
    'settings.shortcuts.core_loading': (
      ru: 'Читаем сведения о ядре…',
      en: 'Reading core information…',
    ),
    'settings.shortcuts.core_version': (ru: 'Версия ядра', en: 'Core version'),
    'settings.shortcuts.core_version_missing': (
      ru: 'Ядро не сообщило версию.',
      en: 'The core reported no version.',
    ),
    'settings.shortcuts.provider_desc': (
      ru: 'Активный маршрут ядра для этого профиля.',
      en: 'The core’s active route for this profile.',
    ),
    'settings.shortcuts.profile_desc': (
      ru: 'Путь к профилю, в котором работает это ядро. Ключи и содержимое профиля здесь не показываются.',
      en: 'Path to the profile this core runs in. Keys and profile contents are not shown here.',
    ),
    'settings.shortcuts.about_unavailable': (
      ru: 'Ядро этой сборки не сообщает сведения о себе (prism.about.get).',
      en: 'This core build does not report information about itself (prism.about.get).',
    ),
    'settings.shortcuts.about_error': (
      ru: 'Сведения о ядре недоступны: {error}',
      en: 'Core information unavailable: {error}',
    ),
    'settings.shortcuts.command_center': (
      ru: 'Командный центр (открыть или закрыть)',
      en: 'Command Center (open or close)',
    ),
    'settings.shortcuts.command_center_search': (
      ru: 'Поиск в командном центре',
      en: 'Search the command center',
    ),
    'settings.shortcuts.chat_search': (
      ru: 'Поиск по чатам и сообщениям',
      en: 'Search chats and messages',
    ),
    'settings.shortcuts.new_chat': (ru: 'Новый чат', en: 'New Chat'),
    'settings.shortcuts.new_tab': (
      ru: 'Новая вкладка с новым чатом',
      en: 'New tab with a new chat',
    ),
    'settings.shortcuts.select_tab': (
      ru: 'Перейти на вкладку по номеру (1 — первая слева)',
      en: 'Switch to the tab by number (1 is the leftmost)',
    ),
    'settings.shortcuts.close_tab': (
      ru: 'Закрыть текущую вкладку (последнюю закрыть нельзя)',
      en: 'Close the current tab (the last one cannot be closed)',
    ),
    'settings.shortcuts.escape': (
      ru: 'Закрыть окно или оверлей',
      en: 'Close window or overlay',
    ),
    'settings.shortcuts.send': (ru: 'Отправить сообщение', en: 'Send message'),
    'settings.shortcuts.newline': (
      ru: 'Перенос строки в сообщении',
      en: 'New line in the message',
    ),
    'settings.shortcuts.send_legacy': (
      ru: 'Отправить сообщение (прежняя привязка)',
      en: 'Send message (previous binding)',
    ),
    'settings.shortcuts.open_settings': (
      ru: 'Настройки (открыть или закрыть)',
      en: 'Settings (open or close)',
    ),
    'settings.shortcuts.export_chat': (ru: 'Экспорт чата', en: 'Export chat'),
    'settings.shortcuts.column_action': (ru: 'ДЕЙСТВИЕ', en: 'ACTION'),
    'settings.shortcuts.column_state': (ru: 'СОСТОЯНИЕ', en: 'STATE'),
    'settings.shortcuts.works': (ru: 'Работает', en: 'Works'),
    'settings.shortcuts.hotkey_card': (
      ru: 'Глобальная горячая клавиша',
      en: 'Global shortcut',
    ),
    'settings.shortcuts.hotkey_toggle': (
      ru: 'Вызывать Prism из любого приложения',
      en: 'Bring Prism forward from any app',
    ),
    'settings.shortcuts.hotkey_toggle_desc': (
      ru: 'Срабатывает, когда Prism не в фокусе. На macOS разрешение «Универсальный доступ» не требуется; на Linux нужен сеанс X11 — Wayland не даёт приложениям перехватывать систему.',
      en: 'Fires while Prism is not focused. On macOS no Accessibility permission is required; on Linux it needs an X11 session — Wayland does not let apps grab the whole desktop.',
    ),
    'settings.shortcuts.hotkey_current': (
      ru: 'Текущее сочетание',
      en: 'Current shortcut',
    ),
    'settings.shortcuts.hotkey_new': (
      ru: 'Новое сочетание',
      en: 'New shortcut',
    ),
    'settings.shortcuts.hotkey_record_hint': (
      ru: 'Нажмите сочетание',
      en: 'Press a shortcut',
    ),
    'settings.shortcuts.hotkey_recording': (
      ru: 'Записываем…',
      en: 'Recording…',
    ),
    'settings.shortcuts.hotkey_reset': (ru: 'Сбросить', en: 'Reset'),
    'settings.shortcuts.hotkey_note': (
      ru: 'Нужен модификатор ⌃, ⌥ или ⌘ (на Linux — Ctrl, Alt или Super). ⌘Q зарезервировано системой; Esc отменяет запись.',
      en: 'The chord needs ⌃, ⌥ or ⌘ (on Linux Ctrl, Alt or Super). ⌘Q is reserved by the system; Esc cancels recording.',
    ),
    'settings.shortcuts.hotkey_status_off': (
      ru: 'Выключена — сочетание не занимается.',
      en: 'Off — no shortcut is claimed.',
    ),
    'settings.shortcuts.hotkey_status_active': (
      ru: 'Назначено: {spec}.',
      en: 'Assigned: {spec}.',
    ),
    'settings.shortcuts.hotkey_status_taken': (
      ru: 'Не удалось: занято другой программой.',
      en: 'Could not register: another app already uses it.',
    ),
    'settings.shortcuts.hotkey_status_taken_previous': (
      ru: 'Не удалось: занято другой программой. Прежнее сочетание продолжает работать.',
      en: 'Could not register: another app already uses it. The previous shortcut still works.',
    ),
    'settings.shortcuts.hotkey_status_failed': (
      ru: 'Не удалось зарегистрировать сочетание.',
      en: 'Could not register the shortcut.',
    ),
    'settings.shortcuts.hotkey_status_unsupported': (
      ru: 'Недоступно: на дисплее Wayland системные сочетания клавиш запрещены — запустите сеанс X11.',
      en: 'Unavailable: Wayland forbids global shortcuts — start an X11 session.',
    ),
    'settings.shortcuts.hotkey_error_missing_modifier': (
      ru: 'Нужен модификатор ⌘, ⌥ или ⌃.',
      en: 'Add ⌘, ⌥ or ⌃.',
    ),
    'settings.shortcuts.hotkey_error_reserved': (
      ru: '⌘Q зарезервировано системой.',
      en: '⌘Q is reserved by the system.',
    ),
    'settings.shortcuts.hotkey_error_unknown': (
      ru: 'Эту клавишу нельзя назначить.',
      en: 'That key cannot be assigned.',
    ),
    'settings.shortcuts.hotkey_error_capture': (
      ru: 'Не удалось временно отключить сочетания меню — запись не начата.',
      en: 'Could not suspend the menu shortcuts — recording did not start.',
    ),
    'settings.shortcuts.hotkey_status_recovered': (
      ru: 'Сохранённое сочетание было повреждено и заменено на {spec}.',
      en: 'The saved shortcut was unreadable and was replaced with {spec}.',
    ),
    'settings.shortcuts.hotkey_error_missing_key': (
      ru: 'Нажмите клавишу вместе с модификатором.',
      en: 'Press a key together with a modifier.',
    ),
    'settings.shortcuts.hotkey_error_empty': (
      ru: 'Сочетание не распознано.',
      en: 'The shortcut was not recognised.',
    ),

    // ── Memory ────────────────────────────────────────────────────────
    'memory.reading': (ru: 'Чтение памяти…', en: 'Reading memory…'),
    'memory.title': (ru: 'Память', en: 'Memory'),
    'memory.no_snapshot': (
      ru: 'Ядро не вернуло снимок памяти. Счётчики не показаны.',
      en: 'The core returned no memory snapshot. Counters are not shown.',
    ),
    'memory.unavailable': (ru: 'Память недоступна', en: 'Memory unavailable'),
    'memory.storage_card': (ru: 'Хранилище', en: 'Storage'),
    'memory.entries': (ru: 'Записей', en: 'Entries'),
    'memory.entries_desc': (
      ru: 'Сколько фрагментов сохранено в памяти.',
      en: 'How many fragments are stored in memory.',
    ),
    'memory.chats': (ru: 'Чатов', en: 'Chats'),
    'memory.chats_desc': (
      ru: 'Сколько разговоров оставили записи.',
      en: 'How many conversations left entries.',
    ),
    'memory.db_size': (ru: 'Размер базы', en: 'Database size'),
    'memory.file_exists': (
      ru: 'Файл памяти существует.',
      en: 'The memory file exists.',
    ),
    'memory.file_missing': (
      ru: 'Файл ещё не создан.',
      en: 'The file has not been created yet.',
    ),
    'memory.clear_all': (ru: 'Очистить всю память', en: 'Clear all memory'),
    'memory.clear_all_desc': (
      ru: 'Удаляет все записи без возможности отмены.',
      en: 'Deletes every entry with no undo.',
    ),
    'memory.entries_card': (ru: 'Записи', en: 'Entries'),
    'memory.empty': (
      ru: 'Память пока пуста. Записи появятся по мере разговоров.',
      en: 'Memory is empty. Entries appear as you talk.',
    ),
    'memory.no_match': (
      ru: 'По запросу «{query}» ничего не найдено.',
      en: 'No matches for “{query}”.',
    ),
    'memory.pin': (ru: 'закрепление', en: 'pinning'),
    'memory.delete': (ru: 'удаление', en: 'deletion'),
    'memory.clear': (ru: 'очистка', en: 'clearing'),
    'memory.read_only_all': (
      ru: 'Ядро не поддерживает закрепление, удаление и очистку. Память доступна только для чтения.',
      en: 'The core supports no pinning, deletion or clearing. Memory is read-only.',
    ),
    'memory.unsupported': (
      ru: 'Ядро не поддерживает: {actions}. Недоступные действия скрыты.',
      en: 'The core does not support: {actions}. Unavailable actions are hidden.',
    ),
    'memory.and': (ru: 'и', en: 'and'),
    'memory.delete_title': (ru: 'Удалить запись?', en: 'Delete entry?'),
    'memory.delete_body': (
      ru: '«{preview}»\n\nЗапись исчезнет из памяти ядра. Это действие нельзя отменить.',
      en: '“{preview}”\n\nThe entry will disappear from core memory. This cannot be undone.',
    ),
    'memory.deleted': (
      ru: 'Запись удалена из памяти.',
      en: 'Entry deleted from memory.',
    ),
    'memory.clear_title': (
      ru: 'Очистить всю память чата?',
      en: 'Clear all chat memory?',
    ),
    'memory.clear_body': (
      ru: 'Все записи памяти ({entries}) во всех чатах ({chats}) будут удалены. Это действие нельзя отменить, резервной копии нет.',
      en: 'All memory entries ({entries}) across all chats ({chats}) will be deleted. This cannot be undone; there is no backup.',
    ),
    'memory.continue': (ru: 'Продолжить', en: 'Continue'),
    'memory.confirm_clear': (
      ru: 'Подтвердите полную очистку',
      en: 'Confirm full clear',
    ),
    'memory.confirm_clear_desc': (
      ru: 'Подтвердите ещё раз: записи исчезнут из базы ядра, и Prism больше не сможет их вспомнить. Восстановить их будет нельзя.',
      en: 'Confirm again: the entries will disappear from the core database and Prism will no longer remember them. They cannot be restored.',
    ),
    'memory.delete_forever': (
      ru: 'Удалить всё безвозвратно',
      en: 'Delete everything permanently',
    ),
    'memory.cleared': (
      ru: 'Память очищена: удалено записей — {count}.',
      en: 'Memory cleared: entries deleted — {count}.',
    ),
    'memory.pinned': (ru: 'закреплено', en: 'pinned'),
    'memory.checkpoint': (ru: 'контрольная точка', en: 'checkpoint'),
    'memory.unpin': (ru: 'Открепить', en: 'Unpin'),
    'memory.pin_action': (ru: 'Закрепить', en: 'Pin'),

    // ── Model picker / manager ────────────────────────────────────────
    'model.select': (ru: 'Выбрать модель', en: 'Choose model'),
    'model.search_hint': (
      ru: 'Поиск моделей и провайдеров',
      en: 'Search models and providers',
    ),
    'model.clear_search': (
      ru: 'Очистить поиск моделей',
      en: 'Clear model search',
    ),
    'model.load_failed': (
      ru: 'Не удалось загрузить список моделей из Prism Core: {error}',
      en: 'Could not load the model list from Prism Core: {error}',
    ),
    'model.catalog_empty': (
      ru: 'Каталог моделей пуст: ядро не вернуло список. Настройте поставщика и обновите список.',
      en: 'The model catalog is empty: the core returned no list. Configure a provider and refresh the list.',
    ),
    'model.not_reported': (
      ru: 'Prism Core не сообщил список моделей. Обновите список или проверьте подключение.',
      en: 'Prism Core reported no model list. Refresh the list or check the connection.',
    ),
    'model.none_found': (
      ru: 'Модели и провайдеры не найдены.',
      en: 'No models or providers found.',
    ),
    'model.refresh_list': (ru: 'Обновить список', en: 'Refresh list'),
    'model.manage': (ru: 'Управление моделями', en: 'Manage models'),
    'model.provider_unspecified': (
      ru: 'Провайдер не указан',
      en: 'Provider not specified',
    ),
    'model.select_failed': (
      ru: 'Не удалось выбрать {model}: ядро отклонило запрос.',
      en: 'Could not select {model}: the core rejected the request.',
    ),
    'model.manager_title': (ru: 'Модели', en: 'Models'),
    'model.manager_desc': (
      ru: 'Список моделей провайдера. Текущая модель отмечена; выбор сохраняет ядро.',
      en: 'The provider’s model list. The current model is marked; the core saves the choice.',
    ),
    'model.manager_empty': (
      ru: 'Пока нет подключённых моделей. Проверьте провайдера и обновите список в поповере модели.',
      en: 'No connected models yet. Check the provider and refresh the list in the model popover.',
    ),
    'model.manager_error': (
      ru: 'Не удалось загрузить список моделей: {error}',
      en: 'Could not load the model list: {error}',
    ),
    'model.done': (ru: 'Готово', en: 'Done'),

    // ── Mode picker / actions ─────────────────────────────────────────
    'mode.select_tooltip': (
      ru: 'Выбрать режим Prism Core',
      en: 'Choose a Prism Core mode',
    ),
    'mode.locked_tooltip': (
      ru: 'Режим можно сменить после ответа ядра',
      en: 'The mode can change after the core finishes',
    ),
    'mode.chip_label': (ru: 'Режим Prism Core', en: 'Prism Core mode'),
    'mode.header': (
      ru: 'PRISM CORE · ВЫБОР РЕЖИМА',
      en: 'PRISM CORE · MODE SELECTION',
    ),
    'mode.note': (
      ru: 'Режим применяется к запросам этого чата. История и ответ, который уже печатается, не меняются.',
      en: 'The mode applies to this chat’s requests. History and a response already streaming do not change.',
    ),
    'mode.loading': (ru: 'Загрузка режимов…', en: 'Loading modes…'),
    'mode.empty': (
      ru: 'Ядро не сообщило ни одного режима.',
      en: 'The core reported no modes.',
    ),
    'mode.stale': (
      ru: 'Не удалось обновить список — показаны режимы из прошлого ответа ядра.',
      en: 'Could not refresh the list — modes from the previous core answer are shown.',
    ),
    'mode.action_fallback': (ru: 'Действия', en: 'Actions'),
    'mode.action_tooltip': (
      ru: 'Действие режима: {label}',
      en: 'Mode action: {label}',
    ),
    'mode.actions_tooltip': (
      ru: 'Действия режима Prism Core',
      en: 'Prism Core mode actions',
    ),
    'mode.actions_label': (ru: 'Действия режима', en: 'Mode actions'),
    'mode.clear_action': (
      ru: 'Снять выбранное действие',
      en: 'Clear selected action',
    ),
    'mode.actions_header': (
      ru: 'ДЕЙСТВИЯ РЕЖИМА · {mode}',
      en: 'MODE ACTIONS · {mode}',
    ),
    'mode.actions_note': (
      ru: 'Действие уходит в ядро отдельным указанием к запросу. Оно снимается после отправки и при смене режима.',
      en: 'The action goes to the core as a separate instruction with the request. It clears after sending and when the mode changes.',
    ),
    'mode.actions_loading': (ru: 'Загрузка действий…', en: 'Loading actions…'),
    'mode.actions_empty': (
      ru: 'У режима «{mode}» нет действий: ядро вернуло пустой каталог.',
      en: 'The “{mode}” mode has no actions: the core returned an empty catalog.',
    ),
    'mode.actions_stale': (
      ru: 'Не удалось обновить действия — показан прошлый список.',
      en: 'Could not refresh actions — the previous list is shown.',
    ),
    'mode.action_fallback_hint': (ru: 'Действие режима', en: 'Mode action'),

    // ── Reasoning ─────────────────────────────────────────────────────
    'reasoning.level_fallback': (ru: 'уровень', en: 'level'),
    'reasoning.level_label': (ru: 'Уровень размышления', en: 'Reasoning level'),
    'reasoning.depth': (ru: 'Глубина размышления', en: 'Reasoning depth'),
    'reasoning.current_model_note': (
      ru: 'Уровень этой модели в текущем чате.',
      en: 'This model’s level in the current chat.',
    ),
    'reasoning.title': (ru: 'Размышление', en: 'Reasoning'),
    'reasoning.ultra_note': (
      ru: '«ultra» ядро выполняет как «max»: отдельного состояния нет.',
      en: 'The core runs “ultra” as “max”: there is no separate state.',
    ),
    'reasoning.streaming': (ru: 'Размышляет…', en: 'Thinking…'),
    'reasoning.completed': (ru: 'Размышления', en: 'Reasoning'),

    // ── Markdown ──────────────────────────────────────────────────────
    'markdown.code': (ru: 'КОД', en: 'CODE'),
    'markdown.copy_code': (ru: 'Копировать код', en: 'Copy code'),
    'markdown.copy': (ru: 'Копировать', en: 'Copy'),

    // ── Core model labels ─────────────────────────────────────────────
    'process.kind.reasoning': (ru: 'Размышление', en: 'Reasoning'),
    'process.kind.command': (ru: 'Команда', en: 'Command'),
    'process.kind.skill': (ru: 'Навык', en: 'Skill'),
    'process.fragment': (ru: 'Фрагмент {index}', en: 'Fragment {index}'),
    'mode.label.universal': (ru: 'Универсальный', en: 'Universal'),
    'mode.label.coder': (ru: 'Кодер', en: 'Coder'),
    'mode.label.research': (ru: 'Исследование', en: 'Research'),
    'mode.label.automation': (ru: 'Автоматизация', en: 'Automation'),
    'mode.label.documents': (ru: 'Документы', en: 'Documents'),
    'mode.desc.universal': (
      ru: 'Общие вопросы, объяснения и планирование.',
      en: 'General questions, explanations and planning.',
    ),
    'mode.desc.coder': (
      ru: 'Планирование, реализация, тестирование и обзор кода.',
      en: 'Planning, implementation, testing and code review.',
    ),
    'mode.desc.research': (
      ru: 'Поиск по источникам и сверка фактов.',
      en: 'Source research and fact checking.',
    ),
    'mode.desc.automation': (
      ru: 'План, предпросмотр и подтверждение действий.',
      en: 'Plan, preview and confirm actions.',
    ),
    'mode.desc.documents': (
      ru: 'Извлечение содержания и сравнение документов.',
      en: 'Content extraction and document comparison.',
    ),
    'mode.error.actions_unavailable': (
      ru: 'Действия режима недоступны: эта версия Prism Core их не поддерживает.',
      en: 'Mode actions are unavailable: this Prism Core version does not support them.',
    ),
    'mode.error.timeout': (
      ru: 'Prism Core не ответил за 30 секунд. Действия не обновились.',
      en: 'Prism Core did not answer within 30 seconds. Actions were not refreshed.',
    ),
    'mode.error.actions_failed': (
      ru: 'Не удалось получить действия режима из Prism Core.',
      en: 'Could not get mode actions from Prism Core.',
    ),
    'session.date.today': (ru: 'Сегодня', en: 'Today'),
    'session.date.yesterday': (ru: 'Вчера', en: 'Yesterday'),
    'session.date.earlier': (ru: 'Ранее', en: 'Earlier'),
    'session.untitled': (ru: 'Без названия', en: 'Untitled'),
    'session.search_unsupported': (
      ru: 'ядро не поддерживает поиск по сообщениям',
      en: 'the core does not support message search',
    ),
    'session.search_unavailable': (
      ru: 'Поиск по сообщениям недоступен.',
      en: 'Message search is unavailable.',
    ),

    // ── Export ────────────────────────────────────────────────────────
    'export.exported_at': (
      ru: '- Экспортировано: {date}',
      en: '- Exported: {date}',
    ),
    'export.message_count': (
      ru: '- Сообщений: {count}',
      en: '- Messages: {count}',
    ),
    'export.role.user': (ru: 'Пользователь', en: 'User'),
    'export.reasoning_header': (ru: '> Рассуждение', en: '> Reasoning'),
    'export.error_note': (
      ru: '_Ответ завершился ошибкой._',
      en: '_The response ended with an error._',
    ),
    'export.title': (
      ru: 'Prism Agent — экспорт чата',
      en: 'Prism Agent — chat export',
    ),
    'export.name': (ru: 'Название: {title}', en: 'Name: {title}'),
    'export.exported': (ru: 'Экспортировано: {date}', en: 'Exported: {date}'),
    'export.messages': (ru: 'Сообщений: {count}', en: 'Messages: {count}'),
    'export.reasoning_label': (ru: 'Рассуждение:', en: 'Reasoning:'),
    'export.attachments_label': (ru: 'Вложения:', en: 'Attachments:'),
    'export.attachment_line': (
      ru: '({mime}, {bytes} байт)',
      en: '({mime}, {bytes} bytes)',
    ),
    'export.error_answer': (
      ru: 'Ответ завершился ошибкой.',
      en: 'The response ended with an error.',
    ),
    'export.stopped': (
      ru: 'Генерация остановлена пользователем.',
      en: 'Generation stopped by the user.',
    ),

    // ── Attachments ───────────────────────────────────────────────────
    'attach.error.too_many': (
      ru: 'Можно прикрепить не более 8 файлов.',
      en: 'You can attach at most 8 files.',
    ),
    'attach.error.image_large': (
      ru: 'Размер изображения превышает предел 8 МиБ.',
      en: 'The image exceeds the 8 MiB limit.',
    ),
    'attach.error.text_large': (
      ru: 'Размер текстового документа превышает предел 2 МиБ.',
      en: 'The text document exceeds the 2 MiB limit.',
    ),
    'attach.error.total_large': (
      ru: 'Общий размер вложений превышает предел 16 МиБ.',
      en: 'The total attachment size exceeds the 16 MiB limit.',
    ),
    'attach.error.unsupported': (
      ru: 'Формат вложения не поддерживается. Используйте PNG, JPEG, GIF, WebP или текстовый документ UTF-8.',
      en: 'Unsupported attachment format. Use PNG, JPEG, GIF, WebP or a UTF-8 text document.',
    ),
    'attach.error.empty': (
      ru: 'Выбранное изображение или текстовый документ пуст или содержит недопустимые данные.',
      en: 'The selected image or text document is empty or contains invalid data.',
    ),
    'attach.error.filename': (
      ru: 'Недопустимое имя вложения.',
      en: 'Invalid attachment name.',
    ),
    'attach.error.unreadable': (
      ru: 'Не удалось прочитать выбранное вложение.',
      en: 'Could not read the selected attachment.',
    ),
    'attach.error.picker_unavailable': (
      ru: 'Выбор файлов недоступен в этой сборке.',
      en: 'File picking is unavailable in this build.',
    ),
    'attach.error.picker_failed': (
      ru: 'Не удалось открыть выбор файлов.',
      en: 'Could not open the file picker.',
    ),
    'attach.bytes': (ru: '{bytes} Б', en: '{bytes} B'),
    'attach.kb': (ru: '{value} КБ', en: '{value} KB'),
    'attach.mb': (ru: '{value} МБ', en: '{value} MB'),

    // ── Client runtime messages ───────────────────────────────────────
    'core.provider_key_missing': (
      ru: 'ключ провайдера не настроен',
      en: 'the provider key is not configured',
    ),
    'core.provider_key_named': (
      ru: 'нет ключа провайдера «{provider}»',
      en: 'no key for the “{provider}” provider',
    ),
    'core.approvals_restarted': (
      ru: 'Соединение с ядром перезапущено — решение не отправлено.',
      en: 'The core connection restarted — the decision was not sent.',
    ),
    'core.connect_failed': (
      ru: 'Не удалось подключиться к ядру: {error}',
      en: 'Could not connect to the core: {error}',
    ),
    'core.no_modes': (
      ru: 'Ядро не сообщило ни одного режима.',
      en: 'The core reported no modes.',
    ),
    'core.modes_unsupported': (
      ru: 'Ядро этой сборки не сообщает режимы (prism.capabilities.list).',
      en: 'This core build does not report modes (prism.capabilities.list).',
    ),
    'core.model_catalog_unsupported': (
      ru: 'ядро не поддерживает prism.model.catalog',
      en: 'the core does not support prism.model.catalog',
    ),
    'core.model_select_unsupported': (
      ru: 'Ядро не поддерживает prism.model.select; модель {model} применена только в этом клиенте.',
      en: 'The core does not support prism.model.select; the {model} model is applied only in this client.',
    ),
    'core.reasoning_unsupported': (
      ru: 'Ядро не поддерживает config.set reasoning; уровень {level} применён к следующему запросу.',
      en: 'The core does not support config.set reasoning; the {level} level is applied to the next request.',
    ),
    'core.no_connection': (
      ru: 'Нет соединения с ядром.',
      en: 'No connection to the core.',
    ),
    'core.session_list_shape': (
      ru: 'session.list не вернул список sessions.',
      en: 'session.list returned no sessions list.',
    ),
    'core.session_read_failed': (
      ru: 'Не удалось прочитать сеансы: {error}',
      en: 'Could not read sessions: {error}',
    ),
    'core.history_shape': (
      ru: 'session.history не вернул список messages.',
      en: 'session.history returned no messages list.',
    ),
    'core.resume_shape': (
      ru: 'session.resume не вернул список messages.',
      en: 'session.resume returned no messages list.',
    ),
    'core.open_chat_failed': (
      ru: 'Не удалось открыть чат: {error}',
      en: 'Could not open the chat: {error}',
    ),
    'core.read_history_failed': (
      ru: 'Не удалось прочитать историю: {error}',
      en: 'Could not read the history: {error}',
    ),
    'core.empty_name': (
      ru: 'Название не может быть пустым.',
      en: 'The name cannot be empty.',
    ),
    'core.rename_unconfirmed': (
      ru: 'Ядро не подтвердило новое название.',
      en: 'The core did not confirm the new name.',
    ),
    'core.rename_failed': (
      ru: 'Не удалось переименовать чат: {error}',
      en: 'Could not rename the chat: {error}',
    ),
    'core.clear_stored': (
      ru: 'У сохранённого чата нельзя очистить историю — его можно только удалить.',
      en: 'A saved chat’s history cannot be cleared — it can only be deleted.',
    ),
    'core.close_before_delete': (
      ru: 'Не удалось закрыть сеанс перед удалением: {error}',
      en: 'Could not close the session before deletion: {error}',
    ),
    'core.delete_unconfirmed': (
      ru: 'Ядро не подтвердило удаление сеанса.',
      en: 'The core did not confirm the session deletion.',
    ),
    'core.delete_still_open': (
      ru: 'Сеанс ещё открыт в ядре — закройте его и повторите удаление.',
      en: 'The session is still open in the core — close it and delete again.',
    ),
    'core.delete_failed': (
      ru: 'Не удалось удалить чат: {error}',
      en: 'Could not delete the chat: {error}',
    ),
    'core.delete_still_listed': (
      ru: 'Ядро всё ещё показывает этот сеанс после удаления.',
      en: 'The core still lists this session after deletion.',
    ),
    'core.execute_missing': (
      ru: 'Шлюз не зарегистрировал prism.execute (JSON-RPC -32601). Это ошибка запущенной сборки ядра, а не ответ модели: метод регистрирует только `prism_cli.main serve`. Нажмите «Повторить подключение»; если не поможет — проверьте запуск шлюза.',
      en: 'The gateway did not register prism.execute (JSON-RPC -32601). This is a defect in the running core build, not a model answer: only `prism_cli.main serve` registers the method. Choose “Reconnect”; if that does not help, check how the gateway is launched.',
    ),
    'core.error_prefix': (
      ru: 'Ядро вернуло ошибку {code}: {message}',
      en: 'The core returned error {code}: {message}',
    ),
    'core.execute_failed': (
      ru: 'Не удалось выполнить запрос: {error}',
      en: 'Could not execute the request: {error}',
    ),
    'core.stopped': (ru: 'Генерация остановлена.', en: 'Generation stopped.'),
    'core.awaiting_approval': (
      ru: 'Ожидается подтверждение инструмента; карточка запроса не получена.',
      en: 'A tool confirmation is pending, but the request card did not arrive.',
    ),
    'core.empty_answer': (
      ru: 'Ядро вернуло пустой ответ (статус: {status}).',
      en: 'The core returned an empty answer (status: {status}).',
    ),
    'core.attach_too_large': (
      ru: 'Ядро не приняло вложение: файл превышает допустимый размер.',
      en: 'The core rejected the attachment: the file exceeds the allowed size.',
    ),
    'core.attach_unsupported': (
      ru: 'Ядро не приняло вложение: формат не поддерживается. Используйте PNG, JPEG, GIF, WebP или текстовый документ UTF-8.',
      en: 'The core rejected the attachment: unsupported format. Use PNG, JPEG, GIF, WebP or a UTF-8 text document.',
    ),
    'core.attach_unreadable': (
      ru: 'Ядро не смогло прочитать вложение. Проверьте, что файл существует и доступен для чтения.',
      en: 'The core could not read the attachment. Check that the file exists and is readable.',
    ),
    'core.provider_missing_key': (
      ru: 'Провайдер «{provider}» не авторизован в изолированном профиле: ключа нет.\n',
      en: 'The “{provider}” provider is not authorized in the isolated profile: no key.\n',
    ),
    'core.provider_error': (
      ru: 'Ядро не смогло запустить модель (provider_error).\n{missing}Ответа модели нет. Добавьте ключ провайдера в изолированный профиль или выберите доступную модель.',
      en: 'The core could not start the model (provider_error).\n{missing}There is no model answer. Add a provider key to the isolated profile or choose an available model.',
    ),
    'core.provider_error_detail': (
      ru: 'Ядро не смогло запустить модель.\n{missing}Причина: {detail}',
      en: 'The core could not start the model.\n{missing}Reason: {detail}',
    ),
    'core.error_joined': (
      ru: 'Ядро вернуло ошибку: {errors}',
      en: 'The core returned an error: {errors}',
    ),
    'core.connection_lost': (
      ru: 'Соединение с ядром потеряно.',
      en: 'The connection to the core was lost.',
    ),
    'core.connection_lost_decision': (
      ru: 'Соединение с ядром потеряно — решение не отправлено.',
      en: 'The connection to the core was lost — the decision was not sent.',
    ),
    'core.kernel_ready': (ru: 'ядро готово', en: 'core ready'),
    'core.history_unsupported': (
      ru: 'ядро не поддерживает {method}',
      en: 'the core does not support {method}',
    ),
    'core.session_list_unsupported': (
      ru: 'ядро не поддерживает session.list',
      en: 'the core does not support session.list',
    ),
    'core.error_without_description': (
      ru: 'Ядро сообщило об ошибке без описания: {params}',
      en: 'The core reported an error without a description: {params}',
    ),
    'core.resume_missing_ids': (
      ru: 'session.resume не вернул session_id и session_key.',
      en: 'session.resume returned no session_id and session_key.',
    ),
    'core.create_missing_ids': (
      ru: 'session.create не вернул session_id и stored_session_id.',
      en: 'session.create returned no session_id and stored_session_id.',
    ),

    // ── Tool display names ────────────────────────────────────────────
    'tool.name.terminal': (ru: 'Терминал', en: 'Terminal'),
    'tool.name.read_file': (ru: 'Чтение файла', en: 'Read file'),
    'tool.name.write_file': (ru: 'Запись файла', en: 'Write file'),
    'tool.name.delete_file': (ru: 'Удаление файла', en: 'Delete file'),
    'tool.name.web_search': (ru: 'Поиск в интернете', en: 'Web search'),
    'tool.name.read_page': (ru: 'Чтение страницы', en: 'Read page'),
    'tool.name.view_skill': (ru: 'Просмотр навыка', en: 'View skill'),
    'tool.name.manage_skill': (ru: 'Управление навыком', en: 'Manage skill'),
    'tool.name.memory': (ru: 'Память', en: 'Memory'),
    'tool.name.subagent': (ru: 'Субагент', en: 'Subagent'),

    // ── Chat memory errors ────────────────────────────────────────────
    'memory.error.invalid_record': (
      ru: 'Некорректная запись памяти от ядра.',
      en: 'Invalid memory record from the core.',
    ),
    'memory.error.incomplete_snapshot': (
      ru: 'Ядро вернуло неполный снимок памяти.',
      en: 'The core returned an incomplete memory snapshot.',
    ),
    'memory.error.unsupported': (
      ru: 'Ядро этой сборки не предоставляет память чата: метод prism.memory.snapshot не зарегистрирован. Счётчики не показаны, потому что их неоткуда взять.',
      en: 'This core build does not expose chat memory: prism.memory.snapshot is not registered. Counters are not shown because there is nowhere to get them.',
    ),
    'memory.error.read_failed': (
      ru: 'Не удалось прочитать память чата: {error}',
      en: 'Could not read chat memory: {error}',
    ),
    'memory.error.parse_failed': (
      ru: 'Не удалось разобрать ответ ядра: {error}',
      en: 'Could not parse the core answer: {error}',
    ),
    'memory.error.pin_unsupported': (
      ru: 'Ядро не поддерживает закрепление записей памяти.',
      en: 'The core does not support pinning memory entries.',
    ),
    'memory.error.pin_failed': (
      ru: 'Не удалось изменить закрепление: {error}',
      en: 'Could not change the pin: {error}',
    ),
    'memory.error.already_deleted': (
      ru: 'Запись уже удалена или не найдена.',
      en: 'The entry is already deleted or was not found.',
    ),
    'memory.error.delete_unsupported': (
      ru: 'Ядро не поддерживает удаление записей памяти.',
      en: 'The core does not support deleting memory entries.',
    ),
    'memory.error.delete_failed': (
      ru: 'Не удалось удалить запись: {error}',
      en: 'Could not delete the entry: {error}',
    ),
    'memory.error.clear_unsupported': (
      ru: 'Ядро не поддерживает полную очистку памяти.',
      en: 'The core does not support clearing all memory.',
    ),
    'memory.error.clear_failed': (
      ru: 'Не удалось очистить память: {error}',
      en: 'Could not clear memory: {error}',
    ),
    'memory.error.unreadable_file': (
      ru: 'Файл памяти существует, но ядро не смогло его прочитать. Счётчики не показаны, чтобы не подменять ошибку нулями.',
      en: 'The memory file exists, but the core could not read it. Counters are not shown so the error is not replaced with zeros.',
    ),
    'memory.error.provider_unavailable': (
      ru: 'Провайдер памяти чата недоступен в этом профиле ядра.',
      en: 'The chat memory provider is unavailable in this core profile.',
    ),
    'memory.error.unavailable_reason': (
      ru: 'Память чата недоступна: {reason}.',
      en: 'Chat memory is unavailable: {reason}.',
    ),
    'memory.error.no_reason': (
      ru: 'причина не сообщена',
      en: 'no reason reported',
    ),
    'memory.bytes': (ru: '{bytes} Б', en: '{bytes} B'),
    'memory.kb': (ru: 'КБ', en: 'KB'),
    'memory.mb': (ru: 'МБ', en: 'MB'),
    'memory.gb': (ru: 'ГБ', en: 'GB'),

    // ── Catalog / settings errors ─────────────────────────────────────
    'skills.error.unsupported': (
      ru: 'Ядро этой сборки не отдаёт навыки (skills.manage).',
      en: 'This core build does not expose skills (skills.manage).',
    ),
    'skills.error.list_failed': (
      ru: 'Список навыков недоступен: {error}',
      en: 'The skill list is unavailable: {error}',
    ),
    'skills.error.no_category': (ru: 'Без категории', en: 'Uncategorized'),
    'skills.error.empty_answer': (
      ru: 'Ядро вернуло пустой ответ для «{name}».',
      en: 'The core returned an empty answer for “{name}”.',
    ),
    'skills.error.no_instruction': (
      ru: 'У навыка «{name}» нет текста инструкции.',
      en: 'The “{name}” skill has no instruction text.',
    ),
    'skills.error.detail_unsupported': (
      ru: 'Ядро этой сборки не отдаёт текст навыка (skills.manage).',
      en: 'This core build does not expose skill text (skills.manage).',
    ),
    'skills.error.read_failed': (
      ru: 'Не удалось прочитать навык: {error}',
      en: 'Could not read the skill: {error}',
    ),
    'tools.error.unsupported': (
      ru: 'Ядро этой сборки не отдаёт список инструментов (tools.list).',
      en: 'This core build does not expose the tool list (tools.list).',
    ),
    'tools.error.list_failed': (
      ru: 'Список инструментов недоступен: {error}',
      en: 'The tool list is unavailable: {error}',
    ),
    'tools.error.toggle_busy': (
      ru: 'Переключение уже выполняется.',
      en: 'A toggle is already in progress.',
    ),
    'tools.error.toggle_unconfirmed': (
      ru: 'Ядро не подтвердило изменение набора «{name}».',
      en: 'The core did not confirm the change to the “{name}” toolset.',
    ),
    'tools.error.toggle_unsupported': (
      ru: 'Ядро не поддерживает переключение инструментов (tools.configure).',
      en: 'The core does not support tool toggling (tools.configure).',
    ),
    'settings.error.unsupported': (
      ru: 'Ядро этой сборки не поддерживает настройки профиля (prism.settings.get).',
      en: 'This core build does not support profile settings (prism.settings.get).',
    ),
    'settings.error.catalog_unsupported': (
      ru: 'Ядро не поддерживает каталог моделей (prism.model.catalog).',
      en: 'The core does not support the model catalog (prism.model.catalog).',
    ),
    'settings.error.mail_read_unsupported': (
      ru: 'Ядро этой сборки не отдаёт настройки почты (prism.mail.get_config). Раздел доступен только для чтения.',
      en: 'This core build does not expose mail settings (prism.mail.get_config). The section is read-only.',
    ),
    'settings.error.mail_write_unsupported': (
      ru: 'Ядро не поддерживает сохранение почты (prism.mail.set_config). Раздел доступен только для чтения.',
      en: 'The core does not support saving mail settings (prism.mail.set_config). The section is read-only.',
    ),
    'settings.error.no_modes': (
      ru: 'Ядро не сообщило ни одного режима.',
      en: 'The core reported no modes.',
    ),
    'settings.error.actions_unsupported': (
      ru: 'Ядро не сообщает действия режима (prism.actions.catalog).',
      en: 'The core does not report mode actions (prism.actions.catalog).',
    ),
    'settings.error.modes_unsupported': (
      ru: 'Ядро этой сборки не сообщает режимы (prism.capabilities.list).',
      en: 'This core build does not report modes (prism.capabilities.list).',
    ),
    'settings.error.usage_unsupported': (
      ru: 'Ядро не отдаёт счётчики расхода (prism.usage.get).',
      en: 'The core does not expose usage counters (prism.usage.get).',
    ),
    'settings.error.usage_prices_unsupported': (
      ru: 'Ядро не хранит цены расхода (prism.usage.prices.get).',
      en: 'The core does not store usage prices (prism.usage.prices.get).',
    ),
    'settings.error.usage_snapshot_unsupported': (
      ru: 'Ядро не отдаёт счётчики текущей сессии (prism.usage.snapshot).',
      en: 'The core does not expose current-session counters (prism.usage.snapshot).',
    ),
    'settings.error.about_unsupported': (
      ru: 'Ядро этой сборки не сообщает сведения о себе (prism.about.get).',
      en: 'This core build does not report information about itself (prism.about.get).',
    ),
    'settings.error.no_rpc': (
      ru: 'Ядро не сообщило список методов.',
      en: 'The core reported no method list.',
    ),
    'settings.error.rpc_unsupported': (
      ru: 'Ядро не сообщает список RPC (prism.rpc.list).',
      en: 'The core does not report the RPC list (prism.rpc.list).',
    ),
    'settings.error.check_ok': (
      ru: 'Ядро ответило на gateway.capabilities.',
      en: 'The core answered gateway.capabilities.',
    ),
    'settings.error.save_unsupported': (
      ru: 'Ядро этой сборки не сохраняет настройки профиля (prism.settings.set).',
      en: 'This core build does not save profile settings (prism.settings.set).',
    ),
    'settings.error.reasoning_invalid': (
      ru: 'Уровень размышления не выбран.',
      en: 'No reasoning level was chosen.',
    ),
    'settings.error.choose_provider_key': (
      ru: 'Выберите провайдера и введите ключ.',
      en: 'Select a provider and enter a key.',
    ),
    'settings.error.choose_provider_model': (
      ru: 'Выберите провайдера и модель.',
      en: 'Select a provider and a model.',
    ),
    'settings.error.model_level_partial': (
      ru: 'Модель применена, уровень размышления сохранить не удалось: {error}',
      en: 'The model was applied, but the reasoning level could not be saved: {error}',
    ),

    // ── Gateway errors ────────────────────────────────────────────────
    'gateway.start_failed': (
      ru: 'Не удалось запустить шлюз Prism.\nЖурнал: {log}',
      en: 'Could not start the Prism gateway.\nLog: {log}',
    ),
    'gateway.python_missing': (
      ru: 'Не удалось найти Prism Core. Укажите папку с ядром — в ней должны быть папки prism_cli и tui_gateway, а также окружение .venv.',
      en: 'Could not find Prism Core. Choose the core folder — it must contain the prism_cli and tui_gateway folders and a .venv environment.',
    ),
    'core_picker.title': (
      ru: 'Не найдено ядро Prism',
      en: 'Prism Core not found',
    ),
    'core_picker.explainer': (
      ru: 'Укажите папку, в которой лежит ядро Prism.',
      en: 'Choose the folder that contains Prism Core.',
    ),
    'core_picker.choose': (ru: 'Выбрать папку', en: 'Choose folder'),
    'core_picker.hint': (
      ru: 'Правильная папка выглядит так: в ней есть prism_cli/ (с файлом main.py), tui_gateway/ и .venv/ (с интерпретатором bin/python).',
      en: 'A correct folder contains prism_cli/ (with main.py), tui_gateway/ and .venv/ (with the bin/python interpreter).',
    ),
    'core_picker.chosen': (
      ru: 'Ядро найдено: {path}',
      en: 'Core found: {path}',
    ),
    'core_picker.retry': (ru: 'Повторить подключение', en: 'Reconnect'),
    'core_picker.not_a_core': (
      ru: 'В этой папке нет ядра Prism: нужны prism_cli/main.py, папка tui_gateway и окружение .venv.',
      en: 'This folder has no Prism Core: it needs prism_cli/main.py, a tui_gateway folder and a .venv environment.',
    ),
    'core_picker.failed': (
      ru: 'Не удалось выбрать папку: {error}',
      en: 'Could not pick the folder: {error}',
    ),
    'gateway.not_connected': (
      ru: 'Нет соединения с ядром Prism. Нажмите «Повторить подключение».',
      en: 'No connection to Prism Core. Choose “Reconnect”.',
    ),
    'gateway.send_failed': (
      ru: 'Не удалось отправить запрос ядру: {error}\nЖурнал: {log}',
      en: 'Could not send the request to the core: {error}\nLog: {log}',
    ),
    'gateway.unexpected_type': (
      ru: 'Ответ {method} имеет неожидаемый тип {type}; ожидался JSON-объект.',
      en: 'The {method} answer has unexpected type {type}; a JSON object was expected.',
    ),
    'gateway.closed': (
      ru: 'Соединение с ядром Prism закрыто{code}.\nЖурнал: {log}',
      en: 'The connection to Prism Core was closed{code}.\nLog: {log}',
    ),
    'gateway.closed_code': (
      ru: ' (процесс завершился с кодом {code})',
      en: ' (the process exited with code {code})',
    ),
    'gateway.exited': (
      ru: 'Ядро Prism завершилось (код {code}).\nЖурнал: {log}',
      en: 'Prism Core exited (code {code}).\nLog: {log}',
    ),
    'gateway.error_prefix': (ru: '[ошибка] ', en: '[error] '),
    'gateway.ms': (ru: '{value} мс', en: '{value} ms'),
    'gateway.seconds': (ru: '{value} с', en: '{value} s'),
    'gateway.stderr_tail': (
      ru: 'Хвост stderr ({path}):\n{text}',
      en: 'stderr tail ({path}):\n{text}',
    ),
    'gateway.core_log_tail': (
      ru: 'Хвост core.log ({path}):\n{text}',
      en: 'core.log tail ({path}):\n{text}',
    ),
    'gateway.port_failed': (
      ru: 'Не удалось поднять шлюз Prism на 127.0.0.1:{port}.\n{diagnostics}',
      en: 'Could not bring up the Prism gateway on 127.0.0.1:{port}.\n{diagnostics}',
    ),
    'gateway.logs_empty': (
      ru: 'Журналы пусты: {log}',
      en: 'The logs are empty: {log}',
    ),
    'gateway.exit_before_port': (
      ru: 'Процесс ядра завершился до открытия порта (код {code}).',
      en: 'The core process exited before opening the port (code {code}).',
    ),
    'gateway.port_timeout': (
      ru: 'Порт 127.0.0.1:{port} не открылся за {seconds} с.',
      en: 'Port 127.0.0.1:{port} did not open within {seconds} s.',
    ),
    'gateway.response_timeout': (
      ru: 'Ядро не ответило на {method} за {timeout}.',
      en: 'The core did not answer {method} within {timeout}.',
    ),
    'gateway.closed_before_answer': (
      ru: 'Соединение с ядром закрыто до ответа на {method}.',
      en: 'The core connection closed before answering {method}.',
    ),
  };
}
