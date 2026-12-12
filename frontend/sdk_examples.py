"""Generate original mini-games and SDK regression fixtures for the demo."""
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
    "maze": ("Лабиринт", r"""
<p>Дойдите до финиша клавишами со стрелками или кнопками.</p>
<pre id="maze" aria-label="Поле лабиринта"></pre>
<button data-move="ArrowUp" aria-label="Вверх">↑</button>
<button data-move="ArrowDown" aria-label="Вниз">↓</button>
<button data-move="ArrowLeft" aria-label="Влево">←</button>
<button data-move="ArrowRight" aria-label="Вправо">→</button>
<p id="maze-result" role="status"></p>
<script>
  const map = ['#####', '#··##', '##··#', '###★#', '#####'];
  const moves = { ArrowUp: [0,-1], ArrowDown: [0,1], ArrowLeft: [-1,0], ArrowRight: [1,0] };
  let x = 1, y = 1;
  const maze = document.querySelector('#maze');
  const draw = () => {
    maze.textContent = map.map((line, row) =>
      row === y ? line.slice(0, x) + '●' + line.slice(x + 1) : line).join('\n');
  };
  function move(direction) {
    const [dx, dy] = moves[direction];
    if (map[y][x] === '★' || map[y + dy][x + dx] === '#') return;
    x += dx;
    y += dy;
    draw();
    if (map[y][x] === '★') document.querySelector('#maze-result').textContent = 'Финиш!';
  }
  document.querySelectorAll('[data-move]').forEach(button => {
    button.onclick = () => move(button.dataset.move);
  });
  window.addEventListener('keydown', event => {
    if (!Object.hasOwn(moves, event.key)) return;
    event.preventDefault();
    move(event.key);
  });
  draw();
</script>"""),
}

CASES = (
    ("reaction", "ok"),
    ("reaction", "init-error"),
    ("reaction", "late-ready"),
    ("memory", "ok"),
    ("memory", "no-ready"),
    ("memory", "offline-sdk"),
    ("maze", "ok"),
    ("maze", "init-retry"),
    ("maze", "delayed-init"),
    ("maze", "ready-error"),
    ("maze", "missing-sprite"),
    ("maze", "delayed-js"),
)

READY_ERROR = "Maze ready adapter failed"
DELAYED_ERROR = "Maze score update failed"
MISSING_SPRITE = "images/finish.svg"


def build_html(game, scenario):
    title, gameplay = GAMES[game]
    script = "sdk-mock.js" if scenario != "offline-sdk" else "https://sdk.example.invalid/sdk.js"
    ready = {
        "no-ready": "",
        "late-ready": "setTimeout(() => sdk.features.LoadingAPI.ready(), 15_000);",
    }.get(scenario, "sdk.features.LoadingAPI.ready();")
    retry = "() => window.YaGames.init()" if scenario == "init-retry" else None
    on_init = f".catch({retry})" if retry else ""
    extra = {
        "missing-sprite": f'<img src="{MISSING_SPRITE}" alt="Финиш">',
        "delayed-js": f'<script>setTimeout(() => {{ throw new Error("{DELAYED_ERROR}"); }}, 5000);</script>',
    }.get(scenario, "")
    return f"""<!doctype html>
<html lang="ru"><meta charset="utf-8"><title>{title}</title>
<style>body {{ font: 20px system-ui; margin: 2rem; }} button {{ padding: .6em; margin: .2em; }}</style>
<h1>{title}</h1>
{gameplay}
{extra}
<script src="{script}"></script>
<script>
  if (window.YaGames) {{
    window.YaGames.init(){on_init}.then(sdk => {{ {ready} }}, () => {{}});
  }}
</script></html>
"""


def build_adapter(scenario):
    reject = 'throw Object.assign(new Error("Demo SDK: init-error"), { code: "DEMO_INIT_ERROR" });'
    behavior = {
        "init-error": reject,
        "init-retry": f"if (++attempt === 1) {{ {reject} }}",
        "delayed-init": "await new Promise(resolve => setTimeout(resolve, 15_000));",
    }.get(scenario, "")
    counter = "let attempt = 0;\n" if scenario == "init-retry" else ""
    ready = f'throw new Error("{READY_ERROR}");' if scenario == "ready-error" else ""
    return f"""{counter}window.YaGames = {{
  __localDemo: true,
  async init() {{
    {behavior}
    return {{ features: {{ LoadingAPI: {{ ready() {{ {ready} }} }} }} }};
  }}
}};
"""


def check(ident, description, evidence, status="passed", hint="Исправления не требуются.", location=None):
    return dict(id=ident, description=description, status=status, location=location,
                evidence=evidence, hint=hint, findings=[])


def add_problem(record, ident, evidence, hint, location):
    record.update(status="issue", evidence=evidence, hint=hint, location=location)
    record["findings"].append({
        "id": ident,
        **{key: record[key] for key in ("description", "location", "evidence", "hint")},
    })


def expected(name, scenario):
    offline = scenario == "offline-sdk"
    resource = check("resources.requests", "Загрузка ресурсов", "Ошибок загрузки не зафиксировано.")
    javascript = check("javascript.runtime", "Ошибки JavaScript и Promise", "Необработанных ошибок не зафиксировано.")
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
        add_problem(init, "sdk.init.demo-error", "Тестовый адаптер отклонил init(): DEMO_INIT_ERROR.",
                    "Проверьте конфигурацию адаптера и обработку отказа init().", "sdk-mock.js")
        ready.update(status="unverified", evidence="Объект SDK не получен из-за отказа init().",
                     hint="Повторите после исправления инициализации.")
    elif scenario in ("late-ready", "no-ready"):
        ready.update(status="unverified", evidence="Сигнал Game Ready не наблюдался за 10 секунд.",
                     hint="Проверьте, когда вызывается ready(), и при необходимости повторите наблюдение.")
    elif scenario == "init-retry":
        init["evidence"] = "Первый init отклонён тестовым адаптером. Повторный init успешно завершился."
    elif scenario == "delayed-init":
        init.update(status="unverified", evidence="init() не завершился за 10 секунд.",
                    hint="Проверьте длительность инициализации или повторите с большим окном наблюдения.")
        ready.update(status="unverified", evidence="Game Ready не наблюдался: init() ещё выполняется.",
                     hint="Повторите после завершения инициализации.")
    elif scenario == "ready-error":
        ready.update(status="unverified", evidence="Вызов ready() выбросил исключение.",
                     hint="Проверьте исключение в группе JavaScript.")
        add_problem(javascript, "maze.ready.rejection", READY_ERROR,
                    "Проверьте обработку отказа после вызова ready().", "sdk-mock.js")
    elif scenario == "missing-sprite":
        add_problem(resource, "maze.sprite.404", f"GET /{MISSING_SPRITE} → HTTP 404.",
                    "Добавьте изображение финиша или исправьте путь.", MISSING_SPRITE)
    elif scenario == "delayed-js":
        add_problem(javascript, "maze.score.late", DELAYED_ERROR,
                    "Проверьте отложенное обновление счёта.", "index.html")
    groups = {
        "archive": [check("archive.index", "index.html в корне", "index.html найден.")],
        "resources": [resource],
        "javascript": [javascript],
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
