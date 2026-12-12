"""Convert Chromium events to schema-v1 checks."""
import hashlib
import re
import time
from urllib.parse import unquote, urlsplit
from weakref import WeakSet

from playwright.async_api import Request, Response

MAX_EVENTS = 100
MAX_TEXT = 1024
MAX_STACK = 4096


def origin(url: str) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname
    if (parsed.scheme != "http" or host not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username is not None or parsed.port == 0):
        raise ValueError("Expected a loopback HTTP URL")
    return f"http://{'[::1]' if host == '::1' else host}:{parsed.port or 80}"


def allowed(url: str, local: str) -> bool:
    try:
        return origin(url) == local
    except ValueError:
        return False


class Events:
    def __init__(self, url: str):
        self.url = url
        self.local = origin(url)
        self.start = time.monotonic()
        self.active = True
        self.main_error = ""
        self.sdk_reason = ""
        self.blocked = []
        self.findings = {"resources": [], "javascript": [], "console": []}
        self.limited = set()
        self.occurrences = {}
        self.http_errors = WeakSet()

    def clip(self, group, value, limit=MAX_TEXT):
        if len(value) <= limit:
            return value
        self.limited.add(group)
        return value[:limit] + "…"

    def room(self, group):
        if not self.active:
            return False
        if len(self.findings[group]) + (len(self.blocked) if group == "resources" else 0) >= MAX_EVENTS:
            self.limited.add(group)
            return False
        return True

    def add(self, group, kind, url, key, description, details, hint):
        # Keep distinct occurrences even when the exception and call site coincide.
        path = urlsplit(url).path if allowed(url, self.local) else url.split("?")[0]
        signature = re.sub(r"https?://(?:localhost|127\.0\.0\.1|\[::1\]):\d+", "", path + "|" + key)
        digest = hashlib.sha256(signature.encode("utf-8", "replace")).hexdigest()[:16]
        base = f"{kind}.{digest}"
        index = self.occurrences.get(base, 0) + 1
        self.occurrences[base] = index
        self.findings[group].append(dict(
            id=f"{base}.{index}", description=description, location=url,
            evidence=f"{kind} +{self.elapsed()} мс | {url} | {details}", hint=hint,
        ))

    def elapsed(self):
        return round((time.monotonic() - self.start) * 1000)

    def block(self, url, method, resource):
        if not self.active:
            return
        if resource == "script":
            if "sdk" in url.lower():
                self.sdk_reason = "Запрос внешнего скрипта SDK заблокирован политикой origin."
            elif not self.sdk_reason:
                self.sdk_reason = "Внешний скрипт заблокирован политикой origin. Доступность SDK не подтверждена."
        if self.room("resources"):
            self.blocked.append(
                f"blocked_request +{self.elapsed()} мс | {method[:32]} {resource} "
                f"{self.clip('resources', url)} | запрещено сетевой политикой"
            )

    def response(self, response: Response):
        if self.active and response.status >= 400:
            # A rejected script or stylesheet may also emit requestfailed (ERR_ABORTED).
            self.http_errors.add(response.request)
            self.network(response.request, "http_error",
                         f"HTTP {response.status} {response.status_text}", str(response.status))

    def failed(self, request: Request):
        if not self.active or request in self.http_errors:
            return
        if not allowed(request.url, self.local):
            # Direct denials were already recorded by the route. Redirects can bypass it.
            if request.redirected_from:
                self.block(request.url, request.method, request.resource_type)
            return
        self.network(request, "request_failed", request.failure or "Сбой сети", "network")

    def network(self, req, kind, reason, code):
        if not self.active:
            return
        reason = self.clip("resources", reason)
        if req.is_navigation_request() and req.frame.parent_frame is None:
            self.main_error = f"Ошибка загрузки документа: {reason}."
        if not self.room("resources"):
            return
        url = self.clip("resources", req.url)
        info = f"{req.method[:32]} {req.resource_type}"
        path = unquote(urlsplit(url).path) or "/"
        title = f"{req.method[:32]} {path} — {reason}"
        if code == "404":
            hint = (f"Откройте ZIP и найдите файл по пути «{path.lstrip('/')}» от корня архива. "
                    "Если он лежит в другом каталоге или отличается регистр букв, исправьте ссылку "
                    "в игре либо путь при сборке. Если файла нет — добавьте его в сборку. "
                    "Загрузите новый ZIP и убедитесь, что запрос больше не возвращает 404.")
        elif kind == "request_failed":
            hint = (f"В инструментах разработчика откройте «Сеть», повторите загрузку «{path}» "
                    f"и проверьте причину сбоя «{reason}». После исправления повторите запуск "
                    "и проверьте, что запрос завершился.")
        else:
            hint = (f"Откройте запрос {req.method[:32]} «{path}» на вкладке «Сеть». "
                    f"Сервер ответил {reason}. Проверьте тело ответа и обработчик этого адреса, "
                    "затем повторите проверку сборки.")
        self.add("resources", kind, url, f"{info} {code}", title,
                 f"{info} | {reason}", hint)

    def console(self, event):
        if event.get("type") != "error" or not self.room("console"):
            return
        frames = event.get("stackTrace", {}).get("callFrames", [])
        top = frames[0] if frames else {}
        url = top.get("url") or self.url
        args = event.get("args", [])
        message = self.clip("console", " ".join(
            str(arg.get("value", arg.get("description", arg.get("type", ""))))[:MAX_TEXT]
            for arg in args[:8]))
        line = top.get("lineNumber", -1) + 1
        self.add("console", "console_error", self.clip("console", url), message,
                 "Игра записала сообщение через console.error",
                 f"Строка {line or 'неизвестна'} | {message}",
                 "Откройте место вызова console.error и проверьте условие, которое привело к записи. "
                 "Если игра обработала ситуацию штатно, уточните уровень сообщения.")

    def exception(self, event):
        if not self.room("javascript"):
            return
        details = event["exceptionDetails"]
        exc = details.get("exception", {})
        text = details["text"]
        promise = "in promise" in text
        kind = "unhandled_rejection" if promise else "js_error"
        raw = exc.get("description") or str(exc.get("value", text))
        # V8 appends stack frames to description. Keep them out of the ID.
        first_frame = re.search(r"\r?\n[ \t]*at[ \t]+", raw)
        message = raw[:first_frame.start()] if first_frame else raw
        stack = raw[first_frame.start():].lstrip("\r\n") if first_frame else ""
        message = self.clip("javascript", message)
        frames = details.get("stackTrace", {}).get("callFrames", [])
        top = frames[0] if frames else {}
        url = self.clip("javascript", details.get("url") or top.get("url") or self.url)
        line = top.get("lineNumber", details.get("lineNumber", -1)) + 1
        column = top.get("columnNumber", details.get("columnNumber", -1)) + 1
        if not stack:
            stack = "\n".join(f"{f['functionName']} {f['url']}:{f['lineNumber']+1}:{f['columnNumber']+1}"
                              for f in frames)
        stack = self.clip("javascript", stack, MAX_STACK)
        position = f"{line}:{column}" if line else "позиция неизвестна"
        frame_url = top.get("url") or url
        file = unquote(urlsplit(frame_url).path) if allowed(frame_url, self.local) else frame_url
        place = f"{file}:{position}" if line else file
        if promise:
            action = ("Найдите операцию, вернувшую отклонённый Promise. Проверьте причину "
                      "отклонения и обработайте ошибку там, где ожидаете результат "
                      "(await внутри try/catch или обработчик .catch()).")
        elif "ReferenceError" in message:
            action = "Проверьте объявление и импорт указанного имени и порядок загрузки скриптов."
        elif "TypeError" in message:
            action = "Проверьте значение и тип объекта перед операцией, указанной в сообщении."
        else:
            action = "Поставьте точку останова в указанной позиции и проверьте условие, при котором возникает исключение."
        hint = (f"Откройте «{place}» в исходниках сборки. {action} "
                "Повторите действие в исправленной сборке и сравните отчёты.")
        self.add("javascript", kind, url, message,
                 f"{'Отклонённый Promise' if promise else 'Ошибка JavaScript'}: {message}",
                 f"{position} | {message}\n{stack}", hint)

    def group(self, name, reason):
        checks = [self._check(name, reason)]
        if name == "javascript":
            checks.append(self._check("console", reason))
        return {"id": name, "checks": checks}

    def _check(self, name, reason):
        resources = name == "resources"
        findings = self.findings[name]
        notes = [reason] if reason else []
        if name in self.limited:
            notes.append("Достигнут лимит событий или длины текста. Данные неполные.")
        if resources:
            notes.extend(self.blocked)
        complete = not notes
        status = "issue" if findings else "unverified" if notes else "passed"
        if findings:
            notes.insert(0, f"Подтверждено проблем: {len(findings)}.")
        identities = {
            "resources": ("resources.requests", "Загрузка ресурсов"),
            "javascript": ("javascript.runtime", "Ошибки JavaScript и Promise"),
            "console": ("javascript.console", "Сообщения игры через console.error"),
        }
        check_id, description = identities[name]
        return dict(
            id=check_id, description=description,
            status=status, complete=complete, location=None,
            evidence="\n".join(notes) or "За время наблюдения ошибок нет.",
            hint=(findings[0]["hint"] if findings else "Повторите проверку с доступными локальными ресурсами."
                  if notes else "Исправления не требуются."), findings=findings,
        )
