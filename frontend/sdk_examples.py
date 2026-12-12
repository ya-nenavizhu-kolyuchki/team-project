"""Generate two original mini-games and SDK regression fixtures for the demo."""
import json
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


GAMES = {
    "reaction": ("Реакция", """
<p>Нажмите на цель, когда она станет зелёной.</p>
<button id="target" disabled>Ждите</button> <output id="score"></output>
<script>
  const target = document.querySelector('#target');
  const score = document.querySelector('#score');
  const arm = () => {
    target.disabled = true;
    target.style.background = '';
    target.textContent = 'Ждите';
    setTimeout(() => {
      target.disabled = false;
      target.style.background = 'lightgreen';
      target.textContent = 'Нажимайте!';
      const start = performance.now();
      target.onclick = () => {
        score.textContent = Math.round(performance.now() - start) + ' мс';
        arm();
      };
    }, 650 + Math.random() * 600);
  };
  arm();
</script>"""),
    "memory": ("Память", """
<p>Откройте две одинаковые карточки.</p>
<div id="board"></div> <output id="score"></output>
<script>
  const cards = ['◆', '●', '▲', '■'].flatMap(symbol => [symbol, symbol]);
  for (let i = cards.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [cards[i], cards[j]] = [cards[j], cards[i]];
  }
  let first, busy = false, pairs = 0;
  cards.forEach((value, index) => {
    const card = document.createElement('button');
    card.textContent = '?';
    card.setAttribute('aria-label', 'Карточка ' + (index + 1));
    card.onclick = () => {
      if (busy) return;
      card.textContent = value;
      card.disabled = true;
      if (!first) { first = { card, value }; return; }
      if (first.value === value) {
        first = undefined;
        document.querySelector('#score').textContent = 'Пары: ' + ++pairs + '/4';
        return;
      }
      busy = true;
      setTimeout(() => {
        for (const button of [first.card, card]) {
          button.textContent = '?';
          button.disabled = false;
        }
        first = undefined;
        busy = false;
      }, 450);
    };
    document.querySelector('#board').append(card);
  });
</script>"""),
}

CASES = (
    ("reaction", "ok"),
    ("reaction", "init-error"),
    ("reaction", "late-ready"),
    ("memory", "ok"),
    ("memory", "no-ready"),
    ("memory", "offline-sdk"),
)


def build_html(game, scenario):
    title, gameplay = GAMES[game]
    script = "sdk-mock.js" if scenario != "offline-sdk" else "https://sdk.example.invalid/sdk.js"
    ready = {
        "no-ready": "",
        "late-ready": "setTimeout(() => sdk.features.LoadingAPI.ready(), 15_000);",
    }.get(scenario, "sdk.features.LoadingAPI.ready();")
    return f"""<!doctype html>
<html lang="ru"><meta charset="utf-8"><title>{title}</title>
<style>body {{ font: 20px system-ui; margin: 2rem; }} button {{ padding: .6em; margin: .2em; }}</style>
<h1>{title}</h1>
{gameplay}
<script src="{script}"></script>
<script>
  if (window.YaGames) {{
    window.YaGames.init().then(sdk => {{ {ready} }}, () => {{}});
  }}
</script></html>
"""


def build_adapter(scenario):
    failure = ""
    if scenario == "init-error":
        failure = 'throw Object.assign(new Error("Demo SDK: init-error"), { code: "DEMO_INIT_ERROR" });'
    return f"""window.YaGames = {{
  __localDemo: true,
  async init() {{
    {failure}
    return {{ features: {{ LoadingAPI: {{ ready() {{}} }} }} }};
  }}
}};
"""


def check(ident, description, evidence, status="passed", hint="Исправления не требуются.", location=None):
    return dict(id=ident, description=description, status=status, location=location,
                evidence=evidence, hint=hint, findings=[])


def expected(name, scenario):
    offline = scenario == "offline-sdk"
    resource = check("resources.requests", "Загрузка ресурсов", "Ошибок загрузки не зафиксировано.")
    if offline:
        resource.update(status="unverified", complete=False,
                        evidence="Обращение к внешнему SDK заблокировано локальной сетевой политикой.",
                        hint="Повторите в окружении с доступом к SDK.")
    connection = check("sdk.connection", "Подключение SDK", "Наблюдался тестовый адаптер.")
    init = check("sdk.init", "Инициализация SDK", "Тестовый адаптер вернул объект SDK.")
    ready = check("sdk.ready", "Game Ready", "Вызов ready() тестового адаптера зафиксирован.")
    if offline:
        for record in (connection, init, ready):
            record.update(status="unverified", evidence="Внешний SDK недоступен в локальном окружении.",
                          hint="Повторите в поддерживаемом окружении SDK.")
    elif scenario == "init-error":
        init.update(status="issue", location="sdk-mock.js", evidence="Тестовый адаптер отклонил init(): DEMO_INIT_ERROR.",
                    hint="Проверьте конфигурацию адаптера и обработку отказа init().")
        init["findings"].append({
            "id": "sdk.init.demo-error",
            **{key: init[key] for key in ("description", "location", "evidence", "hint")},
        })
        ready.update(status="unverified", evidence="Объект SDK не получен из-за отказа init().",
                     hint="Повторите после исправления инициализации.")
    elif scenario in ("late-ready", "no-ready"):
        ready.update(status="unverified", evidence="Сигнал Game Ready не наблюдался за 10 секунд.",
                     hint="Проверьте, когда вызывается ready(), и при необходимости повторите наблюдение.")
    groups = {
        "archive": [check("archive.index", "index.html в корне", "index.html найден.")],
        "resources": [resource],
        "javascript": [check("javascript.runtime", "Ошибки JavaScript и Promise", "Необработанных ошибок не зафиксировано.")],
        "sdk": [connection, init, ready],
    }
    return dict(schema_version=1, run_id=f"example-{name}", build_name=f"{name}.zip",
                duration_ms=None, groups=[dict(id=group, checks=checks) for group, checks in groups.items()])


def main():
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("dist/examples")
    directory.mkdir(parents=True, exist_ok=True)
    for game, scenario in CASES:
        name = f"{game}-{scenario}"
        with ZipFile(directory / f"{name}.zip", "w") as archive:
            archive.writestr(ZipInfo("index.html"), build_html(game, scenario), compress_type=ZIP_DEFLATED)
            if scenario != "offline-sdk":
                archive.writestr(ZipInfo("sdk-mock.js"), build_adapter(scenario), compress_type=ZIP_DEFLATED)
        (directory / f"{name}.json").write_text(
            json.dumps(expected(name, scenario), ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
        )


if __name__ == "__main__":
    main()
