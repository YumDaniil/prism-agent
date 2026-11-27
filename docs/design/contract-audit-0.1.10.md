# Аудит контрактов клиент ↔ ядро (0.1.10)

Обновлено: 19 ноября 2026.
Клиент: `apps/flutter/prism_agent/` (0.1.10+267). Ядро: `tui_gateway/contracts/` (`Params`, `extra="forbid"`).

**Статус: только аудит.** Код Dart и Python не изменялся, приложение не запускалось.
Проверялись только params клиент → ядро; result-, event- и server→client-контракты вне рамок.

## 1. Итог

| Показатель | Значение |
|---|---|
| RPC-методов, которые вызывает клиент | **40** (38 статических имён + 2 значения динамического `method`) |
| Вариантов payload (разные ветки параметров) | **49** |
| Всего контрактов в реестре ядра | 241 |
| **Критичных расхождений** | **4** (3 — живой вызов получает 4000; 1 — контракта нет вовсе) |
| Средних | 1 |
| Методов без расхождений | 35 |

Критичные (все — клиент шлёт ключ, которого нет в схеме, либо схемы нет вовсе):

1. `tools.list` — лишний `include_disabled` → 4000 на каждой загрузке списка инструментов.
2. `prism.provider.save_key` — лишние `activate` и `model` → 4000, сохранение ключа не работает.
3. `prism.model.catalog` — лишний `provider` в ветке настроек → 4000 после сохранения ключа.
4. `prism.route.get` — контракта нет вообще; метод работает без валидации, а `test_catalog_covers_the_whole_wire` красный.

## 2. Метод аудита

1. Из `lib/` извлечены все 52 точки `gateway.call(...)`. Одноимённые вызовы схлопнуты: 38 статических имён; `chat_controller.dart:2127` выбирает `session.title` / `prism.session.title` через переменную — учтены оба.
2. Для каждого вызова собран точный набор ключей с учётом условных полей (`if (...) 'key': ...`) и builder'ов: `PrismExecuteRequest.toParams()`, `PrismClientSettings.toSetParams()`, `PrismMailConfig.toSetParams()`, `ToolCatalog.setEnabled()`.
3. Каждый payload прогнан через настоящую Pydantic-модель: `registry.METHODS[method].params.model_validate(payload)`. Это ловит `extra_forbidden`, `missing`, `min_length`, `le` и алиасы — не «на глаз».
4. Отдельно запущен контрактный тест ядра на полноту реестра.

## 3. Критичные расхождения

### 3.1. `tools.list` — лишний `include_disabled`

- Клиент: `{'include_disabled': true}` — `lib/core/tool_catalog.dart:111-113`.
- Схема: `_SessionScoped` — только `session_id: str | None` (`tui_gateway/contracts/tools_mcp_plugins.py:43`).
- Ответ ядра: `4000 invalid params for tools.list: include_disabled: Extra inputs are not permitted`.
- Последствие: `ToolCatalog.load()` ловит `GatewayRpcException` и выставляет `tools.error.list_failed`; раздел «Инструменты» не показывает ни одного toolset. Ошибка воспроизводится при каждом открытии.
- Важно: обработчик `tools.list` **не читает** `include_disabled` вообще — `_toolset_rows()` (`tui_gateway/methods_tools.py:197-210`) возвращает все toolsets с флагом `enabled`, фильтрации нет. То есть ключ не просто лишний, он ещё и ничего не делает.
- Минимальное исправление: убрать ключ у клиента (поведение не изменится). Добавлять поле в схему и реализовывать фильтрацию — дороже и без пользовательской выгоды.

### 3.2. `prism.provider.save_key` — лишние `activate`, `model`

- Клиент: `{'provider': ..., 'api_key': ..., 'activate': true, 'model': ...}` — `lib/core/settings_controller.dart:760-768`.
- Схема: `PrismProviderSaveKeyParams` — только `provider`, `api_key` (`tui_gateway/contracts/prism.py:226-228`).
- Ответ ядра: `4000 ... activate: Extra inputs are not permitted` (с `model` — оба ключа).
- Последствие: сохранение ключа провайдера из «Настроек» **не работает полностью**. Фолбэк `_saveKeyWithLegacyMethod()` срабатывает только на `-32601` (`isMethodNotFound`), а не на 4000, поэтому и он не спасает.
- Причина: схема отстала от обработчика. `methods_prism.py:1171-1172` явно читает `activate` и `model`, а docstring обработчика говорит «the settings window always sends it».
- Минимальное исправление: добавить в `PrismProviderSaveKeyParams` поля `activate: bool = False` и `model: str | None = None`. Это core-only правка, клиент менять не нужно.

### 3.3. `prism.model.catalog` — лишний `provider` (ветка настроек)

- Клиент: `{'refresh': refresh, 'provider': provider}` — `lib/core/settings_controller.dart:346-353`; значение приходит из `_loadCatalog(provider: route.provider)` на строке 797.
- Схема: `ModelOptionsParams` — `profile`, `session_id`, `explicit_only`, `include_unconfigured`, `refresh` (`tui_gateway/contracts/config_free_tier_control.py`). Поля `provider` нет.
- Ответ ядра: `4000 ... provider: Extra inputs are not permitted`.
- Последствие: после успешного сохранения ключа каталог моделей выбранного провайдера не обновляется, клиент уходит в `_fallbackCatalog()`. Сейчас путь заблокирован ещё раньше — пунктом 3.2, — но это самостоятельный латентный дефект.
- Причина та же: обработчик читает `provider` (`methods_prism.py:915`) и документирует этот сценарий («The settings window asks for the provider the person just picked»).
- Минимальное исправление: либо добавить `provider: str | None = None` в `ModelOptionsParams` (модель общая с `model.options` — проверить, что это допустимо), либо завести отдельный `PrismModelCatalogParams(ModelOptionsParams)` и указать его в `method(...)`.
- Вызов без `provider` (`chat_controller.dart:1497`) проходит и работает корректно.

### 3.4. `prism.route.get` — контракта нет

- Клиент: `{'include_models': true}` — `lib/core/chat_controller.dart:991-993`. Это основной путь чтения маршрута; при `-32601` есть фолбэк на `config.get`.
- В `tui_gateway/contracts/` метода **нет**: `rg "prism.route.get" tui_gateway/contracts/` пуст. Обработчик при этом существует — `tui_gateway/methods_prism.py:968-982` (читает `refresh` и `include_models`).
- Последствие: `server.py:919-921` валидирует params только если `contract is not None`; для этого метода валидация молча пропускается. Метод отсутствует и в сгенерированных `apps/shared/src/gateway-contract.*`.
- Контрактный тест ядра сейчас **красный**:

  ```
  tui_gateway.contracts.registry.ContractViolation: tui_gateway/contracts is incomplete:
    methods without a contract: ['prism.route.get']
  ```

  (`tests/tui_gateway/contracts/test_generated.py::test_catalog_covers_the_whole_wire`)
- Это не 4000 для пользователя, а дыра в реестре: целостность контрактов не проверяется, тест-страж не может быть зелёным.
- Минимальное исправление: объявить `PrismRouteGetParams {refresh?: bool, include_models?: bool}` и result-модель, зарегистрировать `method("prism.route.get", ...)`.

## 4. Среднее: `prism.search.messages`

- Клиент: `{'query': needle, 'limit': limit}` — `lib/core/chat_controller.dart:1827-1837`. Клиент обрезает query до 200 символов, но **не проверяет минимум**.
- Схема: `PrismMessageSearchParams.query: str = Field(min_length=2, max_length=200, strict=True)` (`tui_gateway/contracts/prism.py:604-606`).
- Сейчас живого сбоя нет: единственный вызывающий — `SessionSearchController` с `minimumQueryLength = 2` (`lib/core/session_search.dart:172`, проверка `isActive` на строке 191). Но публичный метод `ChatController.searchMessages()` сам не защищён: любой новый вызов с одним символом получит 4000.
- Рекомендация: либо `assert(query.trim().length >= 2)` в методе, либо явно документировать предусловие. Не критично для текущего UI.

## 5. Полная таблица

Сортировка: сначала критичные, затем среднее, затем OK (по алфавиту). `*` — обязательное поле. В таблице 41 строка: `prism.model.catalog` показан дважды — чистая ветка (`chat_controller.dart:1497`) и сломанная (`settings_controller.dart:346`); методов при этом 40.

| Метод | Параметры клиента | Схема (Params) | Вердикт | Файл:строка |
|---|---|---|---|---|
| `tools.list` | `include_disabled` | `_SessionScoped {session_id?}` | ❌ **4000**: лишний `include_disabled` | `lib/core/tool_catalog.dart:111` |
| `prism.provider.save_key` | `provider, api_key, activate, model?` | `PrismProviderSaveKeyParams {provider*, api_key*}` | ❌ **4000**: лишние `activate`, `model` | `lib/core/settings_controller.dart:760` |
| `prism.model.catalog` | `refresh, provider?` | `ModelOptionsParams {profile?, session_id?, explicit_only?, include_unconfigured?, refresh?}` | ❌ **4000**: лишний `provider` (ветка :797) | `lib/core/settings_controller.dart:346` |
| `prism.route.get` | `include_models` | **контракта нет** | ❌ **нет схемы**: метод вне реестра, completeness-тест красный | `lib/core/chat_controller.dart:991` |
| `prism.search.messages` | `query, limit` | `PrismMessageSearchParams {query* 2..200, limit? 1..50}` | ⚠️ 4000 при query из 1 символа; прикрыто UI (`minimumQueryLength=2`) | `lib/core/chat_controller.dart:1834` |
| `approval.respond` | `session_id, request_id, choice` | `ApprovalRespondParams {session_id*, profile?, choice?, all?, request_id?}` | ✅ | `lib/core/chat_controller.dart:2822, 2888` |
| `config.get` | `key` | `ConfigGetParams {profile?, key*, cwd?, session_id?}` | ✅ | `lib/core/chat_controller.dart:999`; `settings_controller.dart:416` |
| `config.set` | `key, value, scope` | `ConfigSetParams {profile?, key*, value?, session_id?, scope?, confirm_expensive_model?}` | ✅ | `lib/core/chat_controller.dart:1594`; `settings_controller.dart:900` |
| `gateway.capabilities` | — | `PingParams {}` | ✅ | `lib/core/chat_controller.dart:954`; `settings_controller.dart:637` |
| `model.save_key` | `slug, api_key` | `ModelSaveKeyParams {slug*, api_key*, session_id?}` | ✅ | `lib/core/settings_controller.dart:821` |
| `prism.about.get` | — | `PrismAboutGetParams {}` | ✅ | `lib/core/settings_controller.dart:595`; `lib/ui/widgets/settings_about.dart:211` |
| `prism.actions.catalog` | `mode` | `PrismActionCatalogParams {mode*}` | ✅ | `lib/core/chat_controller.dart:1433`; `settings_controller.dart:540` |
| `prism.approvals.get_auto_approve` | — | `PrismAutoApproveGetParams {}` | ✅ | `lib/core/chat_controller.dart:1051` |
| `prism.approvals.set_auto_approve` | `enabled, irreversible` | `PrismAutoApproveSetParams {enabled*, irreversible?}` | ✅ | `lib/core/chat_controller.dart:1088` |
| `prism.capabilities.list` | — | `PrismCapabilityCatalogParams {}` | ✅ | `lib/core/chat_controller.dart:1145`; `settings_controller.dart:531` |
| `prism.execute` | `mode_id, input, session_id, runtime_session_id, execution_id, capabilities, workspace, attachments [, action_id, reasoning_level]` | `PrismExecuteParams` (13 полей; `input*`, `session_id*`) | ✅ | `lib/core/chat_controller.dart:2472`; `lib/core/prism_contract.dart:76-98` |
| `prism.mail.get_config` | — | `PrismMailConfigParams {}` | ✅ | `lib/core/settings_controller.dart:449` |
| `prism.mail.set_config` | `host, port, username, smtp_host, smtp_port, from, mailbox, password?` | `PrismMailSetParams`; `from` — alias поля `from_address` | ✅ | `lib/core/settings_controller.dart:474` |
| `prism.mail.test` | те же | `PrismMailTestParams`; `from` — alias | ✅ | `lib/core/settings_controller.dart:503` |
| `prism.memory.clear` | `confirm` | `PrismMemoryClearParams {confirm*}` | ✅ | `lib/core/chat_memory.dart:278` |
| `prism.memory.delete` | `id` | `PrismMemoryDeleteParams {id*}` | ✅ | `lib/core/chat_memory.dart:252` |
| `prism.memory.pin` | `id, pinned` | `PrismMemoryPinParams {id*, pinned*}` | ✅ | `lib/core/chat_memory.dart:232` |
| `prism.memory.snapshot` | `query, limit` | `PrismMemorySnapshotParams {query?, limit?}` | ✅ | `lib/core/chat_memory.dart:187` |
| `prism.model.catalog` | `refresh` (без `provider`) | `ModelOptionsParams` | ✅ | `lib/core/chat_controller.dart:1497` |
| `prism.model.select` | `provider, model` | `PrismModelSelectParams {provider*, model*}` | ✅ | `lib/core/chat_controller.dart:1540`; `settings_controller.dart:894` |
| `prism.provider.check` | `provider` | `PrismProviderCheckParams {provider*, api_key?}` | ✅ | `lib/core/settings_controller.dart:671` |
| `prism.rpc.list` | — | `PrismRpcListParams {}` | ✅ | `lib/core/settings_controller.dart:606` |
| `prism.session.title` | `session_id, title` | `PrismSessionTitleParams {session_id*, title?}` | ✅ | `lib/core/chat_controller.dart:2136` |
| `prism.settings.get` | `include_providers: false` / — | `PrismSettingsGetParams {include_providers? = true}` | ✅ | `lib/core/chat_controller.dart:1029`; `settings_controller.dart:317` |
| `prism.settings.set` | 9 ключей (см. §7) | `PrismSettingsSetParams` (10 необязательных) | ✅ | `lib/core/settings_controller.dart:721` |
| `prism.usage.get` | — | `PrismUsageGetParams {}` | ✅ | `lib/core/settings_controller.dart:572` |
| `session.close` | `session_id` | `SessionCloseParams {session_id*, profile?}` | ✅ | `lib/core/chat_controller.dart:2197` |
| `session.create` | `title` | `SessionCreateParams` (15 полей, `title?`) | ✅ | `lib/core/chat_controller.dart:2552` |
| `session.delete` | `session_id` | `SessionDeleteParams {session_id*, profile?}` | ✅ | `lib/core/chat_controller.dart:2220` |
| `session.history` | `session_id` | `SessionHistoryParams {session_id*, profile?}` | ✅ | `lib/core/chat_controller.dart:2019` |
| `session.interrupt` | `session_id, expected_prism_execution_id` | `SessionInterruptParams {session_id*, profile?, expected_hosted_task_id?, expected_prism_execution_id?}` | ✅ | `lib/core/chat_controller.dart:1661` |
| `session.list` | `limit: 200` | `SessionListParams {profile?, title?, limit?, include_hidden?}` | ✅ | `lib/core/chat_controller.dart:1879` |
| `session.resume` | `session_id, defer_history, omit_messages` | `SessionResumeParams {session_id*, profile?, cols?, source?, lazy?, defer_history?, omit_messages?, eager_build?, close_on_disconnect?}` | ✅ | `lib/core/chat_controller.dart:2028, 2528` |
| `session.title` | `session_id, title` | `SessionTitleParams {session_id*, profile?, title?}` | ✅ | `lib/core/chat_controller.dart:2127` |
| `skills.manage` | `action: catalog` / `action: read, name` | `SkillsManageParams {profile?, action?=list, query?, name?, page?, page_size?}` | ✅ (`catalog` и `read` — валидные значения enum) | `lib/core/skill_catalog.dart:137, 182` |
| `tools.configure` | `action, names [, session_id]` | `ToolsConfigureParams {action*, names*, session_id?, profile?}` | ✅ | `lib/core/tool_catalog.dart:158` |

## 6. Проверка методов из задания

| Метод(ы) | Вердикт |
|---|---|
| `tools.list` | ❌ критично (§3.1) |
| `prism.execute` | ✅ 13 полей схемы; клиент шлёт 8–10, `provider`/`model` отсутствуют — регрессия 0.1.10.27 закрыта |
| `session.list` | ✅ |
| `session.resume` | ✅ (обе ветки: `omit_messages: false` и `true`) |
| `session.history` | ✅ |
| `session.create` | ✅ |
| `session.title` / `prism.session.title` | ✅ обе схемы |
| `prism.settings.get` / `prism.settings.set` | ✅ |
| `prism.model.catalog` | ❌ ветка с `provider` (§3.3); без `provider` — ✅ |
| `prism.model.select` | ✅ |
| `prism.provider.save_key` | ❌ критично (§3.2) |
| `prism.provider.check` | ✅ |
| `prism.memory.snapshot` / `pin` / `delete` / `clear` | ✅ все четыре |
| `prism.usage.get` | ✅ |
| `prism.about.get` | ✅ |
| `prism.mail.get_config` / `set_config` / `test` | ✅ (`from` — документированный alias) |
| `prism.capabilities.list` | ✅ |
| `prism.actions.catalog` | ✅ |
| `skills.manage` | ✅ |
| `approval.respond` | ✅ (`choice` — свободная строка; значения клиента `once/session/always/deny` совпадают с комментарием контракта) |
| `prism.approvals.get_auto_approve` / `set_auto_approve` | ✅ |
| `prism.route.get` | ❌ нет контракта (§3.4) |

## 7. Необязательные поля, которые клиент не использует

Ни одно из них не является ошибкой: у всех есть дефолт. Список — чтобы при следующем изменении схемы не гадать, что клиент реально шлёт.

| Метод | Не используются клиентом | Комментарий |
|---|---|---|
| `prism.execute` | `mode_version`, `plan_context`, `generation_settings` | ядро подставляет дефолты; `capabilities: []` и `workspace: {}` шлются всегда |
| `session.create` | 14 из 15 полей, включая `profile`, `cwd`, `provider`, `model`, `messages` | клиент создаёт пустую сессию только с `title`; маршрут выбирается отдельно |
| `session.list` | `profile`, `title`, `include_hidden` | `include_hidden` понадобится, если в UI появятся скрытые сессии |
| `session.resume` | `profile`, `cols`, `source`, `lazy`, `eager_build`, `close_on_disconnect` | все с безопасными дефолтами |
| `session.interrupt` | `profile`, `expected_hosted_task_id` | `expected_prism_execution_id` используется для точной отмены |
| `session.title` | `profile` | — |
| `approval.respond` | `profile`, `all` | `all` — «разрешить все», в UI нет такой кнопки |
| `prism.settings.get` | `include_providers` не передаётся в вызове `settings_controller.dart:317` | дефолт `true` тянет список провайдеров — лишний payload, не ошибка |
| `prism.settings.set` | `language` | клиент всегда работает на `ru` |
| `prism.model.catalog` | `profile`, `session_id`, `explicit_only`, `include_unconfigured` | — |
| `prism.mail.set_config` | `clear_password` | удаления пароля в UI нет |
| `prism.mail.test` | `timeout` | — |
| `prism.provider.check` | `api_key` | проверяется сохранённый ключ; дефолт `""` |
| `config.get` | `profile`, `cwd`, `session_id` | — |
| `config.set` | `profile`, `session_id`, `confirm_expensive_model` | — |
| `skills.manage` | `profile`, `query`, `page`, `page_size` | используются только действия `catalog` и `read` |
| `tools.configure` | `profile` | — |
| `prism.memory.*` | — | все поля используются |

## 8. Защита от повторения

Корень проблемы: контракт живёт в Python, вызовы — в Dart, а единственный барьер между ними — 4000 в рантайме. Тесты клиента на `FakeGateway` проверяют только `prism.execute`: в `test/support/fake_gateway.dart:79-95` есть набор `_prismExecuteParamKeys`, и неизвестный ключ даёт 4000 (строки 1117-1128). Для остальных 39 методов фейк принимает любой набор ключей. Проверено: `flutter test` на текущем дереве даёт **441/441 passed** — при трёх вызовах, которые в реальном ядре получают 4000.

Предлагаю минимальную схему из двух частей, без правок production-кода.

### 8.1. Один сгенерированный список ключей на все методы

`apps/flutter/prism_agent/test/fixtures/gateway_param_keys.json`:

```json
{
  "tools.list": ["session_id"],
  "prism.execute": ["mode_id", "mode_version", "input", "session_id", "action_id", "actionId",
                    "reasoning_level", "reasoningLevel", "capabilities", "workspace",
                    "plan_context", "generation_settings", "attachments",
                    "runtime_session_id", "execution_id"],
  "prism.model.catalog": ["profile", "session_id", "explicit_only", "include_unconfigured", "refresh"]
}
```

Генерируется из `registry.METHODS` (модели — в `contracts/*.py`): поля + `validation_alias`, иначе будут ложные срабатывания на `actionId`/`reasoningLevel`/`from`. В `FakeGateway.call()` заменить проверку только для `prism.execute` на общую:

```dart
final allowed = _paramKeys[method];
if (allowed != null) {
  final unknown = params.keys.where((k) => !allowed.contains(k)).toList()..sort();
  if (unknown.isNotEmpty) {
    throw GatewayRpcException(
      method: method, code: 4000,
      message: 'invalid params for $method: ${unknown.first}: Extra inputs are not permitted',
    );
  }
}
```

Этого одного шага достаточно, чтобы существующие тесты упали как минимум на `tools.list` (`settings_window_test.dart:539` открывает раздел «Инструменты») и `prism.provider.save_key` (`key_status_stability_test.dart:37`), то есть поймали бы 2 из 3 «4000»-расхождений без нового теста. Ветка `prism.model.catalog` с `provider` достижима только после успешного сохранения ключа, поэтому надёжнее закрыть её фикстурой §8.2.

### 8.2. Фикстура параметров на метод (как `prism_execute_params.json`)

Расширить существующий парный тест:

- `apps/flutter/prism_agent/test/fixtures/contracts/<method>.json` — `{"params": {...}}`, ровно то, что шлёт клиент.
- Dart: `test/gateway_params_contract_test.dart` — для каждого файла вызвать реальный builder (`PrismExecuteRequest.toParams()`, `PrismClientSettings.toSetParams()`, `PrismMailConfig.toSetParams()`, …) и сравнить с фикстурой. Ловит дрейф клиента.
- Python: `tests/tui_gateway/test_flutter_params_contract.py` — для каждого файла `validate_params(METHODS[method], params)` и `params == fixture["params"]`. Ловит дрейф схемы (новое обязательное поле, переименование).
- Python-тест также сверяет `gateway_param_keys.json` с `registry.METHODS` и падает, если файл устарел.

Это ровно тот механизм, что уже работает для `prism.execute` (`test/prism_contract_test.dart` + `tests/tui_gateway/test_prism_execute_client_contract.py`), просто распространённый на все методы.

### 8.3. Закрыть дыру с `prism.route.get`

Добавить контракт метода — после этого `test_catalog_covers_the_whole_wire` станет зелёным и будет ловить любой новый метод без схемы. Этот тест стоит держать в релизном гейте: сейчас он падает, и это единственный сигнал о пропущенном контракте.

## 9. Приложение: воспроизведение

```bash
cd "/Users/YumDaniil/Documents/Проект Prism Agent/Prism"

# 1. Механическая сверка всех payload'ов с Pydantic-схемами
.venv/bin/python -c '
import sys; sys.path.insert(0, ".")
from tui_gateway.contracts import registry
p = {"include_disabled": True}
print(registry.validate_params(registry.METHODS["tools.list"], p))'

# 2. Полнота реестра контрактов (сейчас падает на prism.route.get)
.venv/bin/python -m pytest \
  "tests/tui_gateway/contracts/test_generated.py::test_catalog_covers_the_whole_wire" -q
```

Фактический вывод теста на текущем рабочем дереве:

```
tui_gateway.contracts.registry.ContractViolation: tui_gateway/contracts is incomplete:
  methods without a contract: ['prism.route.get']
1 failed in 6.46s
```

Примечание: `tui_gateway/contracts/prism.py` и `tui_gateway/methods_prism.py` сейчас untracked в git — Prism-слой контрактов ещё не в истории репозитория. Это объясняет, почему completeness-тест не был частью зелёного CI, но не отменяет того, что на текущем дереве он красный.
