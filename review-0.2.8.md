# tep 0.2.8 — анализ, оценка, проблемные стороны

Состояние на 2026-04-23. Версия `0.2.8` — крупнейшее обновление с момента `0.2.5`: полная переработка архитектуры команд, i18n, GPG, фоновая загрузка, авто-обнаружение серверов, контакты, помощь, управление кешем, поддержка тредов и per-account IMAP очередь. Фактически три major-релиза в одном.

## 1. Что изменилось с 0.2.5 (сводка)

| Категория | Было в 0.2.5 | Стало в 0.2.8 |
|-----------|--------------|---------------|
| Архитектура команд | handle_command в каждом экране, alias_map ×4 | unified command system, 27 модулей в `screens/commands/` |
| Структура файлов | messages.py 1389 LoC (3 класса) | one class per file, max файл 1100 LoC |
| CLI | cli.py 1038 LoC (плоский) | cli/ package, one file per command |
| Локализация | весь текст русский в коде | i18n с `_()`, 510+ ключей, English base |
| Помощь | нет | `h`/`:help`/`:help topic`, 15×2 файлов, Markdown-рендер |
| GPG/PGP-MIME | нет | sign, verify, encrypt, decrypt, key management, keyserver |
| Контакты | нет | пассивный сбор, Tab-autocomplete, CLI tools |
| Автообнаружение | KNOWN_PROVIDERS таблица | DNS SRV → Autoconfig → ISPDB → Autodiscover → MX |
| Сеть | блокирующий | per-account IMAP очередь, cache-first, bg fetch |
| Кеш | нет тел, нет UIDs | bodies, folder_uids, linked_messages, encryption, prune |
| Папки | только просмотр | mkdir, delete, rename (IMAP + CLI) |
| Треды | нет | cross-folder linked messages, THREAD REFERENCES, 3 режима |
| Move/copy | одинарный | cross-account, FolderPicker, confirmation flow |
| Threading headers | нет | In-Reply-To + References в исходящих reply/forward |
| Новые письма (/0) | синхронная загрузка | cache-first, per-account bg fetch, delete/move |
| Индикатор загрузки | текст "(загрузка...)" | `[N|M%]` в prompt — очередь + прогресс |
| Объём кода | ~8 900 LoC, 143 теста | ~14 300 LoC (87 файлов), 283 теста |

## 2. Архитектура

### Зрелые решения

- **Per-account IMAP task queue** — главное инфраструктурное достижение. `submit_imap(key, account_id, fn, urgent=)` гарантирует: одно соединение = одна операция. Очередь в deque, не в thread pool → worker'ы никогда не блокируются. Urgent задачи (текущая страница, тело письма) в начало очереди, prefetch/linked search — в конец. `cancel_prefix` чистит устаревшие задачи при навигации.

- **Unified command system** — 27 команд, каждая в своём модуле. `dispatch_command()` в base Screen. `resolve_indices()` транслирует экранные индексы в full paths. Zero дублирования.

- **Cache-first everywhere** — все экраны рисуются из SQLite мгновенно. IMAP-операции только в bg. NewMessagesScreen: кеш → рендер → per-account bg fetch → инкрементальное обновление.

- **Cross-folder linked search** — INBOX → Sent → Archive → текущая (quick) или все папки (full). IMAP THREAD REFERENCES с fallback на OR HEADER query, затем на individual queries. Трёхуровневая отказоустойчивость.

- **Threading headers** (RFC 2822) — In-Reply-To + References в каждом reply/forward. Проброс через compose → send → SMTP. Обеспечивает будущую корректность linked search для своих писем.

### Незакрытые архитектурные долги

- **Синхронный IMAP в `_show_linked`** — `fetch_headers` из main thread при нажатии `l`. Для 2-10 сообщений быстро, но может конфликтовать с bg задачами (нет lock). Потенциальный race condition.
- **Синхронный IMAP в actions.py** — delete/move/mark выполняются синхронно. Блокируют UI на время операции. Для пользовательских действий приемлемо, но при batch-операциях на десятки писем может тормозить.
- **IDLE на приватном API imaplib** — `_new_tag()`, `readline()`, `send()`.
- **`_folder_cache` в `_path.py`** — module-level dict без TTL. Правильно для одной сессии, но не инвалидируется при создании/удалении папок.

## 3. Функциональные возможности

### Закрытые пробелы из review 0.2.5

| Пробел | Статус |
|--------|--------|
| Threading / conversations | ✓ Full — cross-folder, IMAP THREAD, 3 режима, cache |
| Адресная книга | ✓ Full — passive + Tab-autocomplete |
| GPG / S/MIME | ✓ Full — PGP/MIME sign/verify/encrypt/decrypt |
| Иерархия папок | ~ Partial — operations work, display flat |
| OAuth2 | ✗ Не сделано |
| Hint-line перегружен | ✓ Fixed |
| Cache без prune | ✓ Fixed — auto-prune + cache command |
| `fetch_extra_info` per-UID | ~ Partial — OR query вместо N×3 |
| Большие файлы | ✓ Fixed — split to packages |

### По-прежнему отсутствует

#### Серьёзные
1. **OAuth2** — единственный оставшийся «must-have» для массовых провайдеров.

#### Заметные
2. **Плоский список папок** — delimiter парсится, но отображение flat.
3. **HTML compose** — только plain text исходящего.

## 4. UX

### Что стало хорошо

- **Мгновенный запуск и навигация** — cache-first + per-account IMAP queue. Ни один экран не блокируется на IMAP.
- **`[3|50%]` индикатор** — пользователь видит: сколько задач в очереди + прогресс текущей. Не "зависло", а "работает".
- **Linked messages с прогрессом** — "проверка 25%" → "5 писем (l для просмотра)" → "нет". Три режима: off/quick/full.
- **Tab-автодополнение адресов**, **GPG тоглы в compose**, **per-command help**.
- **Папка в строке письма** — `/Inbox`, `/Личное/Sent` — видна в linked list, search, new messages.
- **Новые письма** — кеш мгновенно, bg-обновление per-account, правильная сортировка по дате.

### Шероховатости

- **`_show_linked` синхронный** — нажатие `l` блокирует на 1-2 секунды (fetch headers). Для 2-10 сообщений незаметно, для 30+ будет ощутимо.
- **Flat folder display** — для Gmail labels с вложенностью неудобно.

## 5. Безопасность

### Сильные стороны
- **GPG из коробки**, **encrypted cache**, **password backends**, **sanitize**.
- **Threading headers** — корректная цепочка ответов для GPG-подписанных тредов.

### Остаётся
- **machine-id world-readable**, **no OAuth2**, **editor temp files**.

## 6. Производительность

### Заметные улучшения
- **Per-account IMAP queue** — никогда не блокирует worker threads. Urgent задачи обгоняют prefetch.
- **Cache-first rendering** — все экраны из SQLite за O(1).
- **OR HEADER query** — один round-trip на папку вместо N×3.
- **IMAP THREAD REFERENCES** — один round-trip если сервер поддерживает.
- **`cancel_prefix`** при смене страницы — очередь не забивается при быстром пролистывании.
- **`_folder_cache`** — batch-операции (delete 1 2 3 4 5 6) не делают N×`get_folders()`.

### Остаются узкие места
- **Sync IMAP в actions.py** — delete/move блокирует UI.
- **`_show_linked` sync fetch** — блокирует на fetch headers.
- **Cross-folder linked search** — N round-trips (один на папку). Для 35 папок в full mode ~5-10 секунд.

## 7. Тестирование

283 теста в 16 модулях. Покрытие сервисного слоя и утилит. Не покрыты: экраны (TUI), CLI dispatch, imap_client (требует mock).

## 8. Код: количественные метрики

```
14 308  LoC Python (87 файлов)
   510+ ключей перевода (ru)
    30  файлов locale (strings + help × 2 языка)
   283  unit-тестов
    27  модулей команд (screens/commands/)
    12  CLI-команд (cli/)
     5  service-модулей
```

## 9. Сравнение с mutt

| Аспект | mutt | tep 0.2.8 |
|--------|:----:|:---------:|
| Threading | ✓ (full) | ✓ (cross-folder, by-header) |
| GPG | ✓ | ✓ |
| Address book | ✓ | ✓ |
| OAuth2 | ✓ | ✗ |
| i18n | ✓ | ✓ |
| Server-side search | ~ | ✓ |
| Nested search | ✗ | ✓ |
| Non-blocking UI | ~ | ✓ (IMAP queue + cache-first) |
| CLI JSON API | ✗ | ✓ |
| Auto-discovery | ✗ | ✓ |

tep 0.2.8 сравнялся с mutt по feature coverage. Отставания: OAuth2, threading depth (mutt использует локальный Maildir индекс). Преимущества: non-blocking UI, auto-discovery, nested search, CLI JSON API.

## 10. Сводная оценка

### Сильные стороны
1. **Per-account IMAP queue** — чистая архитектура async I/O без блокировок
2. **Cache-first + urgent priorities** — мгновенная навигация
3. **Cross-folder linked messages** — с IMAP THREAD, 3 режима, cache, прогресс
4. **Threading headers** — корректные In-Reply-To/References в исходящих
5. **Двойной интерфейс TUI+CLI** с общим service layer
6. **GPG из коробки** + encrypted cache + password backends
7. **Unified command system** — 27 команд, zero дублирования

### Слабые стороны

#### Серьёзные
1. **Нет OAuth2** — единственный оставшийся блокер.

#### Заметные
2. **Плоский список папок** — для Gmail labels неудобно.
3. **HTML compose** — нельзя ответить rich-formatted.
4. **Sync IMAP в user actions** — delete/move/mark блокируют UI.

### Что закрыто из review 0.2.5

Из 5 оставшихся крупных пробелов:
- ✓ **Threading** — full (cross-folder, IMAP THREAD, cache, 3 modes)
- ✓ **Адресная книга** — full
- ✓ **GPG** — full
- ~ **Иерархия папок** — partial
- ✗ **OAuth2** — не сделано

## 11. Итог

tep 0.2.8 — **feature-complete daily driver** с non-blocking архитектурой. Per-account IMAP queue решила главную инфраструктурную проблему (concurrent access + blocked workers). Cross-folder linked messages с тремя режимами и кешем — полноценная альтернатива threading в mutt.

Единственный серьёзный пробел — **OAuth2**. Всё остальное — polish и оптимизации.

Прогресс:
- **0.2.4** — «зрелый MVP»
- **0.2.5** — «daily driver для ниши»
- **0.2.8** — «feature-complete, non-blocking, production-quality для IMAP с app passwords»
