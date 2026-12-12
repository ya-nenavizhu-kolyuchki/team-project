"""Convert a single document's observer snapshot to report schema v1."""

from pathlib import Path

OBSERVER = Path(__file__).with_name("observer.js").read_text(encoding="utf-8")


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
                       evidence=prefix + evidence, hint=hint)
        findings = [dict(id="sdk.init.demo-error", **details)] if issue else []
        checks.append(dict(id="sdk." + key, status=status, findings=findings, **details))

    add("connection", "Подключение SDK", state.get("connected"),
        "Доступен метод YaGames.init().", "Метод YaGames.init() не обнаружен.",
        "Проверьте загрузку SDK до инициализации.")
    failed = state.get("init") == "failed"
    error = state.get("error") or "Ошибка YaGames.init()"
    # A real SDK may reject because the current environment is unsupported.
    add("init", "Инициализация SDK", state.get("init") == "resolved",
        error if failed else "YaGames.init() вернул объект SDK.",
        error if failed else "Успешное завершение YaGames.init() не наблюдалось.",
        "Проверьте окружение и обработку результата YaGames.init().",
        issue=demo and failed and state.get("demoError") is True)
    add("ready", "Game Ready", state.get("ready"),
        "Зафиксирован вызов LoadingAPI.ready().",
        "Вызов LoadingAPI.ready() не подтверждён.",
        "Проверьте вызов ready() после загрузки игры.")
    return {"id": "sdk", "checks": checks}
