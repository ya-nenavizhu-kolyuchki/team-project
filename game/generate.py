import argparse
import json
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from scenarios import CASES, SIZES, RUNTIME, REJECTION, DELAYED

ROOT = Path(__file__).resolve().parent
BUILDS = ROOT / 'builds'


def compile_game():
    compiler = ROOT / 'node_modules/typescript/bin/tsc'
    if not compiler.exists():
        raise SystemExit('Установите TypeScript командой npm ci в папке game')
    subprocess.run(['node', compiler], cwd=ROOT, check=True)
    sources = (ROOT / 'src').glob('*.ts')
    files = [ROOT / name for name in ('index.html', 'style.css', 'theme.css', 'config.json')]
    files.extend(ROOT / 'js' / p.with_suffix('.js').name for p in sources)
    files.extend((ROOT / 'assets').glob('*.png'))
    files.append(ROOT / 'assets/jump.wav')
    return {p.relative_to(ROOT).as_posix(): p.read_bytes() for p in sorted(files)}


def variant(base, key):
    files = base.copy()

    def replace(name, old, new):
        if files[name].count(old.encode()) != 1:
            raise ValueError(f'{key}: в {name} ожидалось одно вхождение {old!r}')
        files[name] = files[name].replace(old.encode(), new.encode())

    if key == 'A02':
        replace('index.html', 'initDelay: 200', 'initDelay: 2000')
    if key == 'B01':
        del files['index.html']
    if key == 'B02':
        return {'game/' + path: data for path, data in files.items()}
    if key == 'B03':
        files['assets/dino run.png'] = files['assets/dino.png']
    if key in ('B04', 'F01'):
        files['assets/кактус.png'] = files['assets/cactus.png']
    if key in ('C01', 'F01'):
        del files['assets/cactus.png']
    if key == 'C02':
        del files['theme.css']
    if key == 'C03':
        del files['config.json']

    # Separate scripts keep both errors observable even when the first throws.
    scripts = []
    if key in ('D01', 'F01'):
        scripts.append(f'throw new Error("{RUNTIME}");')
    if key in ('D02', 'F01'):
        scripts.append(f'Promise.reject(new Error("{REJECTION}"));')
    if key == 'D03':
        scripts.append(f'setTimeout(() => {{ throw new Error("{DELAYED}"); }}, 5000);')
    if scripts:
        tags = ''.join(f'  <script>{code}</script>\n' for code in scripts)
        replace('index.html', '</body>', tags + '</body>')

    if key == 'E01':
        del files['js/sdk-mock.js']
        replace('index.html', 'js/sdk-mock.js', '/sdk.js')
    if key == 'E02':
        replace('index.html', 'src="js/sdk-mock.js"', 'src="js/sdk-mock.js" data-scenario="init-error"')
    if key in ('E03', 'E04', 'F01'):
        replace('index.html', 'callReady: true', 'callReady: false')
    if key == 'E04':
        replace('js/loader.js', 'const sdk = await window.YaGames.init();',
                'const pending = window.YaGames.init();\n'
                '        queueMicrotask(() => pending.features.LoadingAPI.ready());\n'
                '        const sdk = await pending;')
    return files


def write_zip(path, files, size=None):
    def entry(name):
        info = ZipInfo(name)  # fixed timestamp for repeatable builds
        info.compress_type = ZIP_DEFLATED
        return info

    with ZipFile(path, 'w') as archive:
        for name, data in files.items():
            archive.writestr(entry(name), data)
        if size is not None:
            remaining = size - sum(map(len, files.values()))
            if remaining < 0:
                raise ValueError('Базовая игра превышает лимит')
            block = bytes(1024 * 1024)
            with archive.open(entry('padding.bin'), 'w') as padding:
                while remaining:
                    remaining -= padding.write(block[:remaining])


def main():
    parser = argparse.ArgumentParser()
    options = parser.add_mutually_exclusive_group()
    options.add_argument('--all', action='store_true', help='Включить B05 и B06')
    options.add_argument('--scenario', choices=[case['id'] for case in CASES])
    args = parser.parse_args()
    base = compile_game()
    BUILDS.mkdir(exist_ok=True)
    for case in CASES:
        key = case['id']
        if args.scenario and args.scenario != key:
            continue
        if key in SIZES and not (args.all or args.scenario):
            continue
        write_zip(BUILDS / case['archive'], variant(base, key), SIZES.get(key))
        print(case['archive'])
    (ROOT / 'expected-results.json').write_text(
        json.dumps(CASES, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
