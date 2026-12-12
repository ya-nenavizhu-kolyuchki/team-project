# Браузерная проверка · Issue #2

## Этап 1. Что работает

Пакет `browser_check` открывает игру по доверенному локальному HTTP URL в новом
контексте Chromium и возвращает заголовок документа. Это проверка запуска ядра.
Заголовок не подтверждает исправность игры или SDK.

По [общему контракту](https://github.com/ya-nenavizhu-kolyuchki/team-project/blob/main/docs/contracts.md)
Миша проверяет и распаковывает ZIP, запускает HTTP-сервер и передаёт URL.
Сервер должен работать до завершения вызова. Затем Миша останавливает его
и удаляет временные файлы в том числе при исключении. Ядро управляет временем
проверки, браузером, контекстом и страницей. Аня устанавливает наблюдатель SDK
в той же странице. Встроенный HTTP-сервер есть только в тестах.

| Файл от корня проекта | Назначение |
| --- | --- |
| `browser_check/__init__.py` | Публичная функция, сетевые правила и управление Chromium |
| `browser_check/requirements.txt` | Версии зависимостей браузерного модуля |
| `browser_check/tests/index.html` | Локальная страница с JavaScript и localStorage |
| `browser_check/tests/test_core.py` | Тесты и временные серверы на свободных портах |
| `docs/browser_check.md` | Эта инструкция |
| `.gitignore` | Исключения для окружений и кеша Python |

### Публичный интерфейс

```python
async def check_page(
    url: str,
    *,
    timeout: float = 15,
    before_load: Callable[[Page], Awaitable[None]] | None = None,
) -> str: ...
```

- `url` — HTTP URL с хостом `127.0.0.1`, `localhost` или `[::1]`, без учётных данных. Можно указать порт и путь к index.html.
- `timeout` — положительное конечное число секунд. Передаётся по имени.
- `before_load` — необязательная асинхронная функция. Получает `playwright.async_api.Page` до `page.goto()`. Её результат не используется.
- Результат — строка из `page.title()` после события `load`, возможно пустая. HTTP-статусы и ошибки скриптов пока не анализируются.
- Недопустимый origin или лимит вызывает `ValueError`, истечение общего лимита — `TimeoutError`. Ошибки Playwright и обработчика передаются вызывающему коду.

### Установка и повторный запуск

Проверено на Windows x64 с CPython 3.12.13, Playwright 1.65.0, greenlet 3.5.6
и Chromium Headless Shell 158.0.8127.18 (ревизия 1254). Для `asyncio.timeout`
нужен Python 3.11 или новее. Команды PowerShell выполняются из корня проекта
со стандартным Windows CPython 3.12 и Python Launcher. Если окружение уже готово,
достаточно последней команды.

```powershell
py -3.12 -m venv .venv-browser
.\.venv-browser\Scripts\python.exe -m pip install -r browser_check/requirements.txt
.\.venv-browser\Scripts\python.exe -m playwright install chromium --only-shell
.\.venv-browser\Scripts\python.exe -m pip check
.\.venv-browser\Scripts\python.exe -m unittest discover -s browser_check/tests -v
```

### Пример запуска и подключение наблюдателя

Для ручной проверки в отдельном терминале запустите сервер тестовой страницы.

```powershell
.\.venv-browser\Scripts\python.exe -m http.server 8000 --bind 127.0.0.1 --directory browser_check/tests
```

Запустите пример из корня проекта в том же виртуальном окружении.

```python
import asyncio
from playwright.async_api import Page
from browser_check import check_page

async def before_load(page: Page) -> None:
    await page.add_init_script(script="window.injected = 'hook'")

async def main():
    url = "http://127.0.0.1:8000/index.html"
    print(await check_page(url))  # OK:fresh
    print(await check_page(url, timeout=20, before_load=before_load))  # hook:fresh

asyncio.run(main())
```

Когда доступен модуль из ветки `anna/sdk-checker`, вместо демонстрационного
обработчика можно передать следующий. Это только установка наблюдателя.
Получение группы SDK пока отсутствует.

```python
from backend.sdk.report import OBSERVER

async def before_load(page: Page) -> None:
    await page.add_init_script(script=OBSERVER)
```

### Сеть и время

Каждый вызов запускает headless Chromium с включённой песочницей и свежим
контекстом без личного профиля. Разрешены HTTP-запросы к исходной комбинации
схемы, хоста и порта. Другой порт или замена 127.0.0.1 на localhost меняет origin.
Маршрутизация Playwright блокирует чужие адреса. Для редиректов Chromium
использует недоступный прокси с исключением для разрешённого origin.
WebSocket закрываются, Service Workers отключены. Внешний SDK недоступен.
Это не полная изоляция сети на уровне ОС. Тестировались только собственные страницы.

Лимит начинается после запуска драйвера Playwright и охватывает запуск Chromium,
создание контекста, обработчик, навигацию и получение заголовка.
В блоке `finally` ядро закрывает контекст и браузер, в том числе при ошибке
или таймауте. Очистка вне лимита. Блокирующий синхронный код в обработчике
может задержать отмену. Таймаут клиента в 120 секунд относится ко всему API-запросу.

### Результаты тестов

12 декабря 2026 года повторный запуск с настоящим Chromium завершился успешно.
Все четыре теста прошли за 9,269 с. `pip check` не обнаружил конфликтов.

| Тест | Проверено |
| --- | --- |
| `test_load` | Загрузка, init script до скрипта игры и чистый localStorage при повторном запуске |
| `test_network` | Разрешённый ресурс загружен, другой локальный порт не получил прямой запрос и запрос после HTTP 302 |
| `test_cleanup` | При исключении и таймауте обработчика страницы закрыты, навигации не было |
| `test_invalid_input` | Отклонены file, HTTPS, удалённый хост и нулевой лимит до запуска браузера |

## Следующий этап. Предложение для согласования

В `origin/main` на коммите `065eaca` сигнатура и способ возврата частичных
результатов открыты для обсуждения. Следующие интерфейсы **ещё не реализованы**.

1. **Миша.** В `misha/zip-backend` (`dc7648a`) Flask вызывает синхронный
   `BROWSER_RUNNER(url, seconds)` с двумя позиционными аргументами и ждёт
   итерируемую коллекцию групп. Напрямую передавать `check_page` нельзя.
   Предлагается синхронная обёртка `run_browser(url: str, timeout_seconds: float) -> list[dict]`
   над асинхронной проверкой. Сервер явно передаёт свой лимит (сейчас 20 с).
   Браузер возвращает группы `resources`, `javascript`, `sdk`. Сервер добавляет
   `archive`, метаданные и формирует отчёт версии 1.
2. **Аня.** Сохранить `before_load(page)`. Добавить асинхронный
   `after_load(page) -> dict` до закрытия контекста. По предложению из
   `anna/sdk-checker` (`898c823`) обработчик читает
   `await page.evaluate("window.__sdkSnapshot?.()")` и возвращает
   `sdk_group(snapshot, location=page.url)`. При таймауте попытаться забрать
   частичный результат с отдельным коротким лимитом, если страница ещё доступна.
   Иначе использовать последний снимок или `None` с указанием причины.
   Длительность дополнительного лимита и окна наблюдения после загрузки нужно согласовать.
3. **Отчёт.** Добавить обработку HTTP и сетевых сбоев, ошибок JavaScript
   и отклонённых Promise. Предлагаемые ID из ветки сервера — `resources.requests`,
   `javascript.runtime`, `sdk.connection`, `sdk.init`, `sdk.ready`.
   [PR #6](https://github.com/ya-nenavizhu-kolyuchki/team-project/pull/6)
   демонстрирует только `sdk.ready`. Валидатор допускает несколько проверок.
   Для каждой группы нужны `id` и непустой `checks`. У проверки обязательны
   `id`, `description`, `status`, `location`, `evidence`, `hint`, `findings`.
   Идентификаторы должны быть стабильны. Время, строка и стек относятся к доказательствам.
   Сохранять завершённые результаты при прерывании. Для непроверенных частей
   использовать `unverified` с причиной в `evidence` и пустым `findings`.
   Для `passed` массив тоже пуст, для `issue` нужна хотя бы одна проблема.
   Подтверждённые находки при неполном запуске можно выделять в отдельные
   завершённые проверки. Одно исключение вместо частичных групп потеряет данные.

