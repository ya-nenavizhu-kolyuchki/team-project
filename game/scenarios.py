LIMIT = 100_000_000  # backend/archive.py: MAX_BYTES
SIZES = {'B05': LIMIT, 'B06': LIMIT + 1}
RUNTIME = 'Dino animation initialization failed'
REJECTION = 'Failed to load dinosaur skin'
DELAYED = 'Cactus generator failed'

GROUPS = ('archive', 'resources', 'javascript', 'sdk')
SDK_CHECKS = ('sdk.connection', 'sdk.init', 'sdk.ready')


def finding(ident, description, location, evidence, hint):
    return dict(id=ident, description=description, location=location, evidence=evidence, hint=hint)


def missing(path):
    return finding('http-404:' + path, 'Ресурс не загружен', path, 'HTTP 404',
                   'Проверьте путь и наличие файла в ZIP.')


def bad_name(path):
    return finding('invalid-name:' + path, 'Недопустимое имя файла', path, path,
                   'Переименуйте файл без пробелов и кириллицы.')


def js_error(ident, message, location='index.html'):
    return finding(ident, 'Ошибка JavaScript', location, message, 'Проверьте код по стеку ошибки.')


def check(ident, title, problems=(), reason=None):
    if problems:
        status, evidence, hint = 'issue', problems[0]['evidence'], problems[0]['hint']
    elif reason:
        status, evidence, hint = 'unverified', reason, 'Повторите проверку после устранения причины.'
    else:
        status, evidence, hint = 'passed', 'Проверка пройдена.', 'Исправления не требуются.'
    return dict(id=ident, description=title, location=None, status=status,
                evidence=evidence, hint=hint, findings=list(problems))


def case(key, name, description, *, archive=(), resources=(), javascript=(), blocked=False,
         missing_index=False, no_sdk=False, init_error=False, no_ready=False):
    if missing_index:
        skipped = 'В корне ZIP отсутствует index.html.'
        archive_check = check('archive.index', 'index.html в корне', [no_index])
    else:
        skipped = 'Архив не допускает запуск игры.' if blocked else None
        archive_check = check('archive.structure', 'Структура ZIP и размер', archive)
    unavailable = skipped or ('SDK недоступен.' if no_sdk else None)
    ready_reason = unavailable
    if no_ready or init_error:
        ready_reason = 'Вызов LoadingAPI.ready() не зафиксирован.'
    init_findings = []
    if init_error:
        init_findings.append(finding('sdk.init.demo-error', 'Ошибка тестового адаптера', 'index.html',
                                     'Demo SDK: init-error', 'Проверьте инициализацию SDK.'))
    prefix = '' if unavailable else 'Тестовый адаптер. '
    groups = [
        {'id': 'archive', 'checks': [archive_check]},
        {'id': 'resources', 'checks': [check('resources.requests', 'Загрузка ресурсов', resources, skipped)]},
        {'id': 'javascript', 'checks': [check('javascript.runtime', 'Ошибки JS и Promise', javascript, skipped)]},
        {'id': 'sdk', 'checks': [
            check('sdk.connection', prefix + 'Подключение SDK', reason=unavailable),
            check('sdk.init', prefix + 'Инициализация SDK', init_findings, unavailable),
            check('sdk.ready', prefix + 'Game Ready', reason=ready_reason),
        ]},
    ]
    filename = f'{key}-{name}.zip'
    return {
        'id': key, 'archive': filename, 'description': description,
        'expected': dict(schema_version=1, run_id='expected-' + key, build_name=filename,
                         duration_ms=None, groups=groups),
    }


no_index = finding('index.html', 'index.html в корне', 'index.html', 'Нет файла index.html в корне ZIP.',
                   'Добавьте index.html в корень ZIP с точным регистром имени.')
oversize = finding('size-exceeded', 'Превышен размер', None, 'Распакованный объём превышает 100 МБ.',
                   'Уменьшите суммарный размер файлов.')
cyrillic = bad_name('assets/кактус.png')
cactus = missing('assets/cactus.png')
runtime = js_error('dino-init', RUNTIME)
rejection = js_error('skin-rejection', REJECTION)

CASES = [
    case('A01', 'valid', 'Контрольная игра'),
    case('A02', 'valid-delayed', 'Инициализация SDK через 2 секунды'),
    case('B01', 'no-index', 'Нет index.html', missing_index=True),
    case('B02', 'nested-index', 'Есть только game/index.html', missing_index=True),
    case('B03', 'spaces', 'Пробел в имени файла', archive=[bad_name('assets/dino run.png')]),
    case('B04', 'cyrillic', 'Кириллица в имени файла', archive=[cyrillic]),
    case('B05', 'size-limit', f'Ровно {LIMIT} байт'),
    case('B06', 'size-exceeded', f'Ровно {LIMIT + 1} байт', archive=[oversize], blocked=True),
    case('C01', 'missing-image', 'Нет спрайта кактуса', resources=[cactus]),
    case('C02', 'missing-css', 'Нет дополнительного CSS', resources=[missing('theme.css')]),
    case('C03', 'missing-config', 'Нет конфигурации для fetch', resources=[missing('config.json')]),
    case('D01', 'runtime-error', 'Синхронная ошибка', javascript=[runtime]),
    case('D02', 'promise-rejection', 'Необработанное отклонение Promise', javascript=[rejection]),
    case('D03', 'delayed-error', 'Ошибка через 5 секунд', javascript=[js_error('cactus-delay', DELAYED)]),
    case('E01', 'sdk-unavailable', 'SDK недоступен локально', resources=[missing('/sdk.js')], no_sdk=True),
    case('E02', 'sdk-init-error', 'Инициализация отклонена', init_error=True),
    case('E03', 'sdk-no-ready', 'Инициализация без Game Ready', no_ready=True),
    case('E04', 'sdk-wrong-usage', 'Вызов ready до завершения init', no_ready=True,
         javascript=[js_error('premature-ready', 'LoadingAPI', 'js/loader.js')]),
    case('F01', 'broken', 'Четыре проблемы и отсутствие Game Ready', archive=[cyrillic],
         resources=[cactus], javascript=[runtime, rejection], no_ready=True),
    case('F02', 'fixed', 'Исправленная версия F01'),
]
