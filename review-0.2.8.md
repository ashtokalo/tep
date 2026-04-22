# tep 0.2.8 — анализ, оценка, проблемные стороны

Состояние на 2026-04-22. Версия `0.2.8` — крупнейшее обновление с момента `0.2.5`: полная переработка архитектуры команд, i18n, GPG, фоновая загрузка, авто-обнаружение серверов, контакты, помощь, управление кешем и начальная поддержка тредов. Фактически это два major-релиза в одном.

## 1. Что изменилось с 0.2.5 (сводка)

| Категория | Было в 0.2.5 | Стало в 0.2.8 |
|-----------|--------------|---------------|
| Архитектура команд | handle_command в каждом экране, alias_map дублируется 4 раза | unified command system, 24 модуля в `screens/commands/`, общий dispatch |
| Структура файлов | messages.py 1389 LoC (3 класса), settings.py 1067 LoC (9 классов) | one class per file, settings/ subpackage, max файл 1100 LoC |
| CLI | cli.py 1038 LoC (плоский) | cli/ package, one file per command |
| Локализация | весь текст русский в коде | i18n с `_()`, 505 ключей в `locale/ru/strings.json`, English base |
| Помощь | нет | `h` / `:help` / `:help topic`, 15 файлов помощи на en + ru, Markdown-рендер |
| GPG/PGP-MIME | нет | подпись, шифрование, верификация, управление ключами, keyserver |
| Контакты | нет | пассивный сбор, Tab-автодополнение, CLI export/import (json+vcard) |
| Автообнаружение | KNOWN_PROVIDERS таблица | DNS SRV → Autoconfig → ISPDB → Autodiscover → MX |
| Сеть | блокирующий запуск | bg_fetch, cache-first, фоновые подключения, proactive sync |
| Кеш | нет тел, нет UIDs | message_bodies, folder_uids, linked_messages, encryption, prune |
| Папки | только просмотр | mkdir, delete, rename (IMAP + CLI) |
| Треды | нет | linked messages: поиск, кеш, просмотр |
| Move/copy | одинарный, без подтверждения | cross-account, FolderPicker, confirmation flow |
| Объём кода | ~8 900 LoC, 143 теста | ~13 400 LoC (86 файлов), 283 теста |

## 2. Архитектура

### Зрелые решения

- **Unified command system** — главное архитектурное достижение версии. 24 команды в `screens/commands/`, каждая — модуль с `run(ctx, cmd, args)`. `CommandContext` даёт screen-independent доступ к connections/cache/config. `dispatch_command()` в base `Screen.handle_command()` — нет ни одного override. `resolve_indices()` транслирует экранные индексы в full paths перед dispatch. Это ликвидировало ~1500 LoC дублирования и 4 копии alias maps.

- **One class per file** — больше нет файлов на 1300+ LoC с тремя классами. Самый большой модуль — `imap_client.py` (1100 LoC), что адекватно его функции. `settings/` — subpackage с 5 модулями. `cli/` — package с 12+ файлами.

- **Background fetch manager** (`bg_fetch.py`) — ThreadPoolExecutor + self-pipe notification. Экраны рендерят из кеша мгновенно, bg-задачи заполняют данные → invalidate → re-render. Proactive sync через отдельное IMAP-соединение. Atexit cleanup предотвращает зависание.

- **Cache-first rendering** — все экраны (accounts, folders, messages, reader) отрисовываются из SQLite сразу. Пользователь никогда не ждёт IMAP для начальной отрисовки. Три новые таблицы: `folder_uids`, `message_bodies`, `linked_messages`.

- **i18n** — `_()` function, JSON locale files, Markdown help rendering. English — base language, русский — 505 ключей. Locale aliases (`alias:delete`, `alias:move` etc.) дают локализованные имена команд. Архитектура готова к добавлению новых языков.

- **GPG/PGP-MIME** — полный цикл: sign, verify, encrypt, decrypt, key management, keyserver ops. CRLF-каноникализация для совместимости с Evolution/Thunderbird. Inline PGP detection. Интеграция в compose flow (тоглы), reader (статус), attachments (импорт ключей).

- **`_static_uids` pattern** — элегантное решение для списков с предустановленными UIDs (linked messages, потенциально — search results, starred, etc.). Блокирует bg refresh, invalidate_full сохраняет UIDs, on_bg_result игнорирует чужие результаты.

### Незакрытые архитектурные долги

- **IDLE на приватном API imaplib** — `_new_tag()`, `readline()`, `send()`. Работает, но может сломаться при обновлении Python. Единственный оставшийся долг из `issues.md`.
- **`fetch_extra_info` per-UID** — отдельный FETCH на каждый UID для BODYSTRUCTURE + priority. Для страницы из 10 — 10 round-trips. Можно объединить.
- **Threading ограничен HEADER search** — `search_thread()` делает до 3×N IMAP SEARCH запросов (N = число Message-ID в заголовках). Для глубоких тредов (30+ сообщений) это может быть медленно. IMAP THREAD extension не используется.

## 3. Функциональные возможности

### Закрытые пробелы из 0.2.5 review

| Пробел (из review 0.2.5) | Статус |
|---------------------------|--------|
| Threading / conversations | ✓ Partial — linked messages (search by headers, cache, UI) |
| Адресная книга | ✓ Full — пассивный сбор, Tab-autocomplete, CLI tools |
| GPG / S/MIME | ✓ Full — PGP/MIME sign/verify/encrypt/decrypt, key management |
| Иерархия папок | ✓ Partial — delimiter parsed, mkdir/rename/delete, flat display |
| OAuth2 | ✗ Не сделано |
| Hint-line перегружен | ✓ Fixed — screen-specific hints |
| Cache без prune | ✓ Fixed — auto-prune, cache command, settings UI |
| Дублирование alias_map | ✓ Fixed — unified command system |
| `fetch_extra_info` per-UID | ✗ Не оптимизировано |
| messages.py 1389 LoC | ✓ Fixed — split to 3 files, max 319 LoC |
| cli.py 1038 LoC | ✓ Fixed — split to cli/ package |

### Новое (не было в review 0.2.5)

- **i18n** — полная интернационализация с английской базой и русскими переводами
- **Help system** — 15 файлов помощи × 2 языка, Markdown-рендер, per-command help
- **Auto-discovery** — DNS SRV / Autoconfig / ISPDB / Autodiscover / MX chain
- **Folder management** — mkdir, delete, rename через TUI и CLI
- **Cross-account move/copy** — fetch+APPEND через разные IMAP-соединения
- **Cache encryption** — Fernet для bodies и previews, per-row encrypted flag
- **Contacts CLI** — export/import (json + vcard), search, clear
- **Storage settings** — лимит, тела, шифрование в Settings UI

### По-прежнему отсутствует

#### Серьёзные
1. **OAuth2** — единственный оставшийся «блокер» для массовых провайдеров. Gmail/Office365 без него ненадёжны.
2. **Иерархия папок в UI** — delimiter парсится для операций, но отображение плоское. Gmail labels с вложенностью показываются как длинные строки.
3. **HTML compose** — только plain text исходящего.

#### Заметные
4. **IMAP THREAD extension** — linked search работает, но через N×HEADER запросов. RFC 5256 THREAD/REFERENCES был бы эффективнее.
5. **Per-attachment cache** — повторный просмотр вложения = повторное скачивание.
6. **Сортировка** — только newest-first.
7. **Оффлайн-очередь** — нет SMTP queue для отложенной отправки.

## 4. UX

### Что стало хорошо

- **Мгновенный запуск** — cache-first rendering + фоновые подключения. Переход между папками/аккаунтами не блокирует. Это самое заметное UX-улучшение за всю историю проекта.
- **Tab-автодополнение адресов** — сокращает набор в 3-5 раз. Shift+Tab для обратного цикла. Escape отмены.
- **Confirmation flow для move/copy** — пользователь видит полную команду перед выполнением. Менее неожиданных перемещений.
- **GPG в compose** — тоглы Sign/Encrypt/Attach key прямо в preview menu. Intuitive.
- **Help per-command** — `:help delete` показывает детали конкретной команды.
- **Linked messages** — увидеть контекст переписки нажав `l` — естественно.
- **Loading indicator** в breadcrumb — ненавязчивый, исчезает когда данные готовы.

### Шероховатости

- **Linked messages — только по папке** — `search_thread` ищет только в текущей папке. Если ответ ушёл в Sent, а оригинал в Inbox — связь не видна. Cross-folder thread search был бы идеалом.
- **Settings → Security submenu** — 3 уровня вложенности для включения GPG signing. Power-users справятся, новички могут не найти.
- **Flat folder display** — для аккаунтов с 50+ папками (Gmail с labels) список неудобно длинный.

## 5. Безопасность

### Сильные стороны
- **GPG из коробки** — sign, verify, encrypt, decrypt без внешних плагинов. PGP/MIME (RFC 3156) с корректной CRLF-каноникализацией.
- **Encrypted cache** — bodies и previews шифруются Fernet. Утечка cache.db без machine-id бесполезна.
- **Password backends** — Fernet (default) или `password_cmd` (`pass`/`bw`/`op`/`secret-tool`).
- **Sanitize** — ANSI injection, control chars, bidi overrides фильтруются на всех email-derived строках.

### Остаётся
- **machine-id world-readable** — шифрование паролей/кеша защищает от утечки файла, не от локального атакующего с тем же UID.
- **No OAuth2** — app passwords менее безопасны, чем scoped tokens.
- **Editor temp files** — черновики в `/tmp` могут утечь при крэше.
- **GPG passphrase в памяти** — gpg-agent управляет, но subprocess args видны в /proc.

## 6. Производительность

### Заметные улучшения
- **Cache-first rendering** — все экраны рисуются из SQLite за O(page_size) без IMAP.
- **Background fetch** — IMAP-операции не блокируют UI. ThreadPoolExecutor(3 workers).
- **Per-UID cache** — повторные визиты страниц мгновенны.
- **Proactive sync** — фоновая синхронизация каждые 60s через отдельное соединение.
- **Linked UIDs cache** — повторное открытие любого письма из треда мгновенно.
- **Auto-prune** — кеш не растёт бесконтрольно, удаляет oldest bodies.

### Остаются узкие места
- **`fetch_extra_info` per-UID** — 10 round-trips на страницу. Объединение в один FETCH дало бы 10x ускорение.
- **`search_thread` — N×3 HEADER search** — для глубоких тредов медленно. IMAP THREAD extension или локальный индекс были бы лучше.
- **Cross-folder operations** — move/copy между аккаунтами = fetch bytes + APPEND. Для пакетных операций — O(N) round-trips.

## 7. Тестирование

283 теста в 16 модулях. Покрытие:

| Модуль | Тесты | Что покрыто |
|--------|-------|-------------|
| test_bg_fetch | 7 | submit, poll, cancel, shutdown |
| test_bodystructure | 19 | MIME part detection, attachment parsing |
| test_cache_extended | 27 | folder_uids, message_bodies, contacts, stats, prune, encryption |
| test_command_path | 17 | path parsing, resolve_indices |
| test_compose | 32 | validation, reply/forward, drafts |
| test_discover | 23 | DNS SRV, Autoconfig, Autodiscover, MX |
| test_encoding | 24 | charset decoding, fallback chains |
| test_folders | 9 | cache roundtrip, conversion |
| test_gpg | 21 | sign/verify/encrypt/decrypt, key ops |
| test_messages | 7 | pagination, fetch |
| test_mime_pgp | 18 | PGP/MIME detection, inline PGP |
| test_resolve | 16 | path resolution, edge cases |
| test_resolve_indices | 11 | index → path translation |
| test_sanitize | 36 | ANSI, bidi, control chars |
| test_vcard | 18 | vCard parse/export |

Тесты покрывают service layer и utilities. Не покрыты: экраны (TUI), CLI dispatch, imap_client (требует mock сервер или live IMAP). Для 13.4k LoC — адекватное покрытие ключевых путей.

## 8. Сравнение с mutt и Evolution

| Аспект | mutt | Evolution | tep 0.2.8 |
|--------|:----:|:---------:|:---------:|
| Threading | ✓ | ✓ | ~ (linked, by-header) |
| GPG sign/encrypt | ✓ | ✓ | ✓ |
| Address book | ✓ (abook/aliases) | ✓ (EDS) | ✓ (passive + Tab) |
| OAuth2 | ✓ (xoauth2) | ✓ | ✗ |
| i18n | ✓ | ✓ | ✓ (en+ru) |
| Server-side search | ~ (IMAP search) | ✓ | ✓ |
| Nested search | ✗ | ✗ | ✓ |
| Folder management | ~ | ✓ | ✓ |
| Auto-discovery | ✗ | ✓ | ✓ |
| CLI JSON API | ✗ | ✗ | ✓ |
| Cache encryption | ✗ | ~ (GNOME Keyring) | ✓ |
| Password backend | ✓ | ✓ (GNOME Keyring) | ✓ |
| HTML compose | ✗ | ✓ | ✗ |
| Folder hierarchy | ✓ | ✓ | ~ (flat display) |
| Startup speed (cache) | ✓ | ~ | ✓ |
| Memory footprint | ✓ (~10 MB) | ✗ (~200 MB) | ✓ (~20 MB) |

tep 0.2.8 по feature coverage приблизился к mutt. Главные отставания: threading (у mutt полноценный, у tep — by-header linked), OAuth2 (у mutt через xoauth2 wrapper). По UX для нового пользователя tep проще: не нужен `.mstrrc`, автообнаружение серверов, visual compose flow.

Vs Evolution: разрыв по фичам сократился значительно (GPG, contacts, i18n, auto-discovery — всё есть). Остаётся HTML compose, полноценные треды, OAuth2, Calendar. Но tep занимает другую нишу: terminal/SSH/lightweight.

## 9. Код: количественные метрики

```
13 418  LoC Python (86 файлов)
   505  ключей перевода (ru)
    30  файлов locale (strings + help × 2 языка)
   283  unit-тестов
    24  модуля команд
    12  CLI-команд
     5  service-модулей
```

Распределение по подсистемам:
```
 3 470  screens/ (12 модулей + settings/ + commands/)
 1 960  services/ + crypto + cache
 1 350  imap_client + smtp_client + idle
 1 130  cli/ (12 модулей)
   903  app.py (main loop)
   600  mime_handler
   545  display + input + line_editor + utils
   460  config + commands + i18n + bg_fetch
```

## 10. Сводная оценка

### Сильные стороны
1. **Unified command system** — чистая архитектура, zero duplication, extensible
2. **Cache-first + background fetch** — instant UX на любом соединении
3. **GPG из коробки** — sign/verify/encrypt/decrypt + key management
4. **Двойной интерфейс TUI+CLI** с общим service layer и JSON API
5. **i18n** — готовность к многоязычности
6. **Contacts с autocomplete** — passive collection + Tab cycling
7. **Auto-discovery** — 5-step chain для настройки «из коробки»
8. **Nested search** — уникальная фича в сегменте
9. **Cache encryption** — Fernet для bodies + previews

### Слабые стороны

#### Серьёзные (блокеры широкой адопции)
1. **Нет OAuth2** — единственный оставшийся «must-have». Gmail/Office365 без него = проблема.

#### Заметные
2. **Плоский список папок** — для Gmail labels с вложенностью неудобно.
3. **Threading только by-header** — не IMAP THREAD, cross-folder не работает.
4. **HTML compose** — нельзя ответить rich-formatted.

#### Мелкие
5. **`fetch_extra_info` per-UID** — оптимизация ещё не сделана.
6. **IDLE на приватном API** — может сломаться.
7. **Editor temp files** — потенциальная утечка.

### Что закрыто из review 0.2.5

Из 5 оставшихся крупных пробелов:
- ✓ **Threading** — partial (linked messages)
- ✓ **Адресная книга** — full
- ✓ **GPG** — full
- ~ **Иерархия папок** — partial (operations work, display flat)
- ✗ **OAuth2** — не сделано

Дополнительно закрыто 7 «заметных/мелких» пунктов из предыдущего review.

## 11. Итог

tep 0.2.8 — это **feature-complete daily driver** для пользователей с IMAP-аккаунтами на провайдерах, поддерживающих app passwords. По объёму функциональности (GPG, contacts, i18n, auto-discovery, folder management, threading, cache encryption) приложение вышло за рамки «MVP» и находится на уровне зрелого специализированного клиента.

Единственный серьёзный оставшийся пробел — **OAuth2**. Это одновременно и самая важная фича для расширения аудитории (Gmail/Office365), и самая технически сложная (redirect URI, token refresh, platform keyring integration). Всё остальное — оптимизации и polish.

Прогресс от версии к версии:
- **0.2.4** — «зрелый MVP»
- **0.2.5** — «useful daily driver для своей ниши»
- **0.2.8** — «feature-complete daily driver, отстаёт от mutt только по OAuth2 и threading depth»

Следующий логичный шаг — **OAuth2** (0.3.0) и **иерархия папок в UI**. После этого tep будет production-ready для массового использования.
