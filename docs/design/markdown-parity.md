# Markdown ответа: паритет с macOS-клиентом

Версия: 0.1.10.8 (build 246). Источник истины для чисел —
`apps/macos/Sources/PrismMacOS/PrismMarkdown.swift` и
`PrismSelectableMessageText.swift`; перенос живёт в
`lib/ui/markdown/` и `lib/ui/swiftui/prism_metrics.dart`.

## Как устроен эталон

В SwiftUI-клиенте ответ ассистента — не набор `Text`, а один `NSTextView`
(`PrismSelectableMessageText`, `PrismSelectableMessageText.swift:511-586`),
поэтому выделение мышью работает через абзацы, списки и код. Блоки разбирает
`PrismMarkdownParser` (`PrismMarkdown.swift:22-323`), а атрибуты собирает
`PrismMessageTextRenderer.markdown` (`PrismSelectableMessageText.swift:46-77`).

`PrismTranscriptPresentation.contentKind` (`Service.swift:187-194`) отдаёт
`.markdown` только для роли assistant; пользовательский текст рисуется как
plain text. Это же правило повторено в `MessageBubble`.

`PrismMarkdownView` (`PrismMarkdown.swift:325-501`) в текущем клиенте не
вызывается ни разу: живой путь идёт через `NSTextView`. Но именно в нём
заданы скругления и заливки блоков кода и таблиц, которых у текстового
рендера нет. Поэтому Flutter-вид берёт типографику и inline-правила из
`PrismSelectableMessageText`, а каркас блоков (radius 7, 4.5 %/8 % у кода,
2.5 %/10 % у таблицы) — из `PrismMarkdownView`. Это осознанная гибридизация,
а не число, выдуманное на глаз. Таблица в живом `NSTextView` — моноширинный
ASCII-грид; Flutter повторяет widget-грид `PrismMarkdownView`
(пропорциональный текст, рамки, выравнивание), потому что требование про
рамки и выравнивание относится именно к нему.

## Поддержанные элементы

| Элемент | Эталон | Flutter | Числа |
|---|---|---|---|
| Заголовки 1–6 | `PrismMarkdown.swift:81-86, 344-348` | `MarkdownHeading` | размер = body × 1.55 / 1.35 / 1.2 / 1.1 / 1.0 (`PrismMarkdown.swift:492-499`), semibold, `textStrong` |
| Абзац | `:349-353` | `MarkdownParagraph` | body size, lineSpacing 3 (`PrismSelectableMessageText.swift:383-400`) |
| Маркированный список | `:354-362` | `MarkdownUnorderedItem` | «•» semibold muted, gap 8, leading 7, lineSpacing 2, paragraphSpacing 3 |
| Нумерованный список | `:363-371` | `MarkdownOrderedItem` | маркер `1.`/`1)` monospaced medium muted, gap 8, leading 7 |
| Цитата | `:372-381` | `MarkdownQuote` | полоса 2 pt, radius 1, white 24 %, gap 9; текст muted |
| Блок кода | `:382-391` | `MarkdownCodeBlock` | mono `max(10, size − 1)`, padding 10, radius 7, fill white 4.5 %, stroke white 8 %; lineSpacing 1 |
| Таблица | `:392-462` | `MarkdownTable` | header semibold / body `max(10, size − 0.5)`, cell padding 9×6, min width 64/52, header fill 5 %, header rule 12 %, row rule 7 %, outer border 10 %, radius 7 |
| Разделитель | `:394-395` | `MarkdownDivider` | 1 pt, white 12 %, vertical padding 3 |
| Жирный / курсив / зачёркнутый | inline intent (`PrismSelectableMessageText.swift:340-365`) | `MarkdownInlineMark.bold/italic/strikethrough` | bold w700, italic, lineThrough |
| Встроенный код | `:344-358` | `MarkdownInlineMark.code` | mono `max(10, size − 1)`, фон `surfaceRaised` |
| Ссылки `[текст](url)` | `PrismMarkdown.swift:123-135` | `MarkdownInlineMark.link` | см. раздел «Ссылки» |

Промежуток между блоками — 7 pt (`PrismMarkdown.swift:332`).

## Блок кода: язык и копирование

Эталон **теряет** info string: `openingFence` возвращает только символ
(`PrismMarkdown.swift:310-314`), а `.code(String)` не хранит язык
(`:17`). Кнопки копирования у кода тоже нет — копируется всё сообщение
кнопкой в футере (`Views.swift:1836-1850`).

Flutter-клиент по требованию задачи хранит язык и добавляет панель блока:
высота 26, label 9 pt mono, кнопка «Копировать» 9 pt. Подтверждение —
«Скопировано» с галочкой на 1500 мс (`Views.swift:1949-1951`). Это
единственное сознательное расширение эталона; числа панели помечены в
`prism_metrics.dart` как собственные.

## Ссылки

Эталон намеренно удаляет атрибут ссылки
(`PrismSelectableMessageText.swift:339`) и не даёт кликабельных ссылок:
комментарий в тесте — «must not bypass Prism's navigation approval path».
Текст ссылки остаётся, цвет и подчёркивание не задаются.

Flutter-клиент сохраняет такую же безопасность (никакого открытия), но
красит ссылку в акцент темы и подчёркивает её, чтобы адресат был виден.
Открытие внешних ссылок — **TODO**: в клиенте нет ни `url_launcher`, ни
другого механизма; когда появится approval-путь, `MarkdownInlineRun.href`
уже содержит проверенный `http/https/mailto`.

## Безопасность

* HTML не исполняется: `<b>`, `<script>`, `<img onerror=…>` остаются
  текстовыми run’ами. WebView не используется.
* `javascript:`, `file:`, `data:` не становятся ссылками
  (`_safeHref` в `markdown_parser.dart`).
* Глубина inline-разбора ограничена 8, чтобы `**`-мусор не уходил в рекурсию.
* Изображения `![alt](url)` не поддерживаются: эталон отключает графику
  (`importsGraphics = false`, `PrismSelectableMessageText.swift:483`);
  показывается alt-текст.

## Поток и производительность

`MarkdownBody` парсит текст в `didUpdateWidget` не чаще одного раза на кадр
(`MarkdownFrameParser.submitSync`). Всплеск дельт внутри одного кадра
откладывает вторую и последующие версии до следующего кадра; предыдущие
блоки остаются на экране, поэтому текст не «мигает». Незакрытый fence —
это тот же `MarkdownCodeBlock` с `closed: false`, а не абзац с обратными
кавычками; таблица растёт строками, пока не встретит пустую строку,
заголовок, разделитель или fence.

Тесты: `test/markdown_test.dart` (разбор и время: 12 000+ символов,
среднее < 50 мс; 60 префиксов потока < 1 с) и
`test/markdown_view_test.dart` (рендер, копирование, таблица, ссылка,
HTML, коалесинг, 10 000+ символов).

## Чего нет

* Reference links `[text][id]`, сноски, definition lists.
* Вложенные списки: эталон тоже рисует каждый пункт отдельным блоком без
  уровня вложенности (`PrismMarkdown.swift:277-295`).
* Подсветка синтаксиса, нумерация строк, выбор языка.
* Картинки и HTML-блоки.
* Интерактивные ссылки (см. выше).
* Заголовки Setext (`===`/`---`): эталон поддерживает только ATX.
* Таблицы без ведущего/замыкающего `|` с одной колонкой: как и в эталоне,
  нужен разделитель с `|` (`PrismMarkdown.swift:148-180`).

## Golden

* `test/goldens/markdown_answer.png` — заголовок, абзац с inline-стилями,
  списки, цитата, разделитель, код с языком и копированием, таблица.
* `test/goldens/markdown_streaming_code.png` — ответ в потоке с незакрытым
  fence: блок сохраняет вид кода и кнопку копирования, хотя закрывающая
  кавычка ещё не пришла.
