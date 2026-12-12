# Сервер проверки ZIP

Из корня репозитория создайте виртуальное окружение Python 3.12 и активируйте его.

**macOS или Linux**

```sh
python3.12 -m venv .venv
source .venv/bin/activate
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**Установка и запуск на обеих системах**

```sh
python -m pip install -r backend/requirements.txt
python -m playwright install chromium --only-shell
python -m backend.server
```

Первая команда устанавливает Flask и зависимости браузерного модуля Саида. Вторая скачивает соответствующую версию Chromium. Повторять установку при каждом запуске не требуется.

Сервер принимает ZIP по адресу `http://127.0.0.1:8000/api/checks`, методом POST с полем формы `build`. Он запускает локальную сборку в Chromium и возвращает JSON по четырём группам проверок. Таймаут браузерной проверки составляет 25 секунд.

Если в ветке есть интерфейс, перед запуском сервера соберите его в режиме API из папки frontend командой `npm ci`, затем `npm run build` (Node.js 24+). В режиме API в frontend/index.html указан `data-mode="api"`. Сервер отдаёт собранный интерфейс по адресу http://127.0.0.1:8000/.
