"""Convert a single document's observer snapshot to report schema v1."""

from pathlib import Path

OBSERVER = Path(__file__).with_name("observer.js").read_text(encoding="utf-8")


def _timeline(state, key):
    """Keep the public evidence field textual and support older snapshots."""
    events = state.get("events")
    if not isinstance(events, list):
        return ""
    parts = []
    for event in events[:16]:
        if (isinstance(event, dict) and event.get("group") == key
                and isinstance(event.get("text"), str)):
            parts.append(event["text"][:300])
    count = state.get(key + "Calls")
    if type(count) is int and count > 1:
        parts.append(f"Всего вызовов — {count}")
    pending = state.get("pending")
    if key == "init" and type(pending) is int and pending > 0:
        parts.append(f"Незавершённых Promise — {pending}")
    if state.get("dropped"):
        parts.append("Журнал событий сокращён")
    duration = state.get("observedMs")
    if type(duration) is int:
        parts.append(f"Наблюдение до снимка — {duration} мс")
    return " " + ". ".join(parts) + "." if parts else ""


def sdk_group(snapshot=None, *, location="index.html", reason=None):
    """Use reason for a timeout, skipped build or unavailable browser."""
    state = snapshot or {}
    demo = state.get("demo") is True
    prefix = "Тестовый адаптер. " if demo else ""
    checks = []

    def add(key, title, passed, evidence, missing, hint, issue=False):
        status = "issue" if issue else "passed" if passed else "unverified"
        if status == "unverified":
            evidence = missing
            if reason:
                evidence += " " + reason
        details = dict(description=prefix + title, location=location,
                       evidence=prefix + evidence + _timeline(state, key), hint=hint)
        findings = [dict(id="sdk.init.demo-error", **details)] if issue else []
        failure_ms = state.get("initFailureMs")
        if findings and type(failure_ms) is int and failure_ms >= 0:
            findings[0]["timeline"] = dict(action="Инициализация SDK", elapsed_ms=failure_ms)
        checks.append(dict(id="sdk." + key, status=status, findings=findings, **details))

    add("connection", "Подключение SDK", state.get("connected"),
        "Доступен метод YaGames.init().", "Метод YaGames.init() не обнаружен.",
        "Проверьте загрузку SDK до инициализации.")
    failed = state.get("init") == "failed"
    error = state.get("error") or "Ошибка YaGames.init()"
    # A real SDK may reject because the current environment is unsupported.
    missing = "Успешное завершение YaGames.init() не наблюдалось."
    if state.get("initCalls") == 0:
        missing = "Вызов YaGames.init() не наблюдался."
    elif state.get("pending"):
        missing = "Ожидается завершение YaGames.init()."
    add("init", "Инициализация SDK", state.get("init") == "resolved",
        error if failed else "YaGames.init() вернул объект SDK.",
        error if failed else missing,
        "Проверьте окружение и обработку результата YaGames.init().",
        issue=demo and failed and not state.get("pending") and state.get("demoError") is True)
    add("ready", "Game Ready", state.get("ready"),
        "Зафиксирован вызов LoadingAPI.ready().",
        "Вызов LoadingAPI.ready() не подтверждён.",
        "Проверьте вызов ready() после загрузки игры.")
    return {"id": "sdk", "checks": checks}

