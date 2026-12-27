"""Put the whole desktop program into an iPad app (experiment, owner 2026-12-28).

    python scripts/ipad_app.py --target device|simulator-arm64|simulator-x86_64 --pyside PYSIDE-SETUP --wheels DIR
                               --native DIR --out DIR [--team TEAMID]

Qt's own tool (pyside6-ios-deploy) makes the Xcode project for ipad/main.py. It copies only .py files and has no way to
add packages, so this adds what is missing: NumPy, Pillow, OpenCV, RawPy, tifffile and pypng beside PySide6, the
program with its pictures, and the step that turns their .so files into the frameworks iOS accepts.
"""
from argparse import ArgumentParser
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = 'com.bc8051.huewright.trial'
TAGS = {'device': ('ios_arm64', 'iphoneos'), 'simulator-arm64': ('ios_arm64_simulator', 'arm64_iphonesimulator'),
        'simulator-x86_64': ('ios_x86_64_simulator', 'x86_64_iphonesimulator')}


def run(command, **options):
    print('+', ' '.join(map(str, command)), flush=True)
    subprocess.run(list(map(str, command)), check=True, **options)


def packages(options, folder):
    folder.mkdir(parents=True)
    for wheel in sorted(options.wheels.glob('*.whl')):
        if wheel.name.lower().startswith(('pyside6', 'shiboken6')):
            continue
        print('package', wheel.name, flush=True)
        with zipfile.ZipFile(wheel) as source:
            source.extractall(folder)
    for unused in ('numpy/tests', 'numpy/f2py', 'numpy/_core/tests', 'numpy/_core/include', 'numpy/_core/lib',
                   'numpy/random/tests', 'numpy/linalg/tests', 'numpy/fft/tests', 'numpy/ma/tests', 'numpy/lib/tests',
                   'numpy/polynomial/tests', 'numpy/matrixlib/tests', 'numpy/typing/tests', 'numpy/testing/tests'):
        shutil.rmtree(folder / unused, ignore_errors=True)
    for path in options.native.iterdir():
        shutil.copytree(path, folder / path.name) if path.is_dir() else shutil.copy2(path, folder / path.name)
    listed = subprocess.check_output(['git', 'ls-files', 'tone_relay', 'LICENSES.md'], cwd=ROOT, text=True).split('\n')
    for name in filter(None, listed):
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    shutil.copy2(ROOT / 'ipad/leaks.py', folder / 'tone_relay/ipad_leaks.py')       # (for the self test only)


def cores(target, folder):
    """The program's own C cores, with the flags of scripts/build_color_native.py and build_lens_native.py."""
    sys.path.insert(0, str(ROOT / 'scripts'))
    from ipad_native import TARGETS, clang
    sdk, _, _, triple, _ = TARGETS[target]
    for name in ('color_core', 'lens_core'):
        run([*clang(sdk, triple, cxx=False), '-std=c99', '-O3', '-ffp-contract=off', '-fno-fast-math',
             '-fvisibility=hidden', '-dynamiclib', ROOT / f'tone_relay/native/{name}.c',
             '-o', folder / f'tone_relay/native/{name}.so'])


def portable(project, stage):
    """The generated project names folders of the Mac that made it. Bring Python and main.py into its own folder and
    write every path from there, so that the folder can be zipped, copied and built on another Mac."""
    folder = project.parent
    path = project / 'project.pbxproj'
    text = path.read_text(encoding='utf-8')
    python = re.search(r'path = "(/[^"]*/Python\.xcframework)"', text)[1]
    shutil.copytree(python, folder / 'Python.xcframework', symlinks=True)
    for unused in ('test', 'idlelib', 'turtledemo', 'ensurepip', 'tkinter'):
        for found in (folder / 'Python.xcframework').glob(f'**/lib*/python3.*/{unused}'):
            shutil.rmtree(found)
    shutil.copy2(stage / 'main.py', folder / 'main.py')
    lines = []
    for line in text.split('\n'):
        if 'shellScript = ' in line:
            line = line.replace(f'{stage}/main.py', '\\"$PROJECT_DIR\\"/main.py')
            line = line.replace(str(folder), '\\"$PROJECT_DIR\\"')
            line = re.sub(r'(\.\./)+[^\\ ]*Python\.xcframework', 'Python.xcframework', line)
        elif 'isa = PBXFileReference' in line and re.search(r'path = "?/', line):
            line = line.replace(python, 'Python.xcframework').replace(f'{folder}/', '')
            line = re.sub(r'sourceTree = [^;]*;', 'sourceTree = "<group>";', line)
        else:
            line = line.replace(str(folder), '$(PROJECT_DIR)')
        lines.append(line)
    text = '\n'.join(lines)
    left = sorted(set(re.findall(r'/Users/[^"; ]*', text)))
    if left:
        raise ValueError(f'The project still names folders of this Mac: {left[:4]}')
    path.write_text(text, encoding='utf-8')


def patch_project(project, folder):
    path = project / 'project.pbxproj'
    text = path.read_text(encoding='utf-8')
    copy = '\\"$PKG/shiboken6/\\"\\n";'
    if text.count(copy) != 1:
        raise ValueError('The packages step of the generated project is not the reviewed one')
    # (Qt itself is linked into the program: its frameworks, plugins and headers need not be in the package too)
    text = text.replace(copy, '\\"$PKG/shiboken6/\\"\\nrm -rf \\"$PKG/PySide6/Qt\\"\\nrsync -a '
                        f'\\"$PROJECT_DIR/{folder.name}/\\" \\"$PKG/\\"\\n";')
    text, count = re.subn(r'(install_python [^\\"]*Python\.xcframework)(\\n")', r'\1 packages\2', text)
    if count != 1:
        raise ValueError('The Python step of the generated project is not the reviewed one')
    path.write_text(text, encoding='utf-8')
    info = project.parent / 'Info.plist'
    values = plistlib.loads(info.read_bytes())
    for key in [key for key in values if key.startswith('NS') and key.endswith('UsageDescription')]:
        values[key] = 'Huewright 不使用這項功能。'
    wide = ['UIInterfaceOrientationLandscapeLeft', 'UIInterfaceOrientationLandscapeRight']
    values.update({'CFBundleDisplayName': 'Huewright 試驗', 'UISupportedInterfaceOrientations': wide,
                   'UISupportedInterfaceOrientations~ipad': wide, 'UIRequiresFullScreen': True,
                   # Photos can be put into the app's folder with the Files app or from a Mac, and exports taken out.
                   'UIFileSharingEnabled': True, 'LSSupportsOpeningDocumentsInPlace': True})
    info.write_bytes(plistlib.dumps(values))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--target', choices=TAGS, required=True)
    for name in ('pyside', 'wheels', 'native', 'out'):
        parser.add_argument('--' + name, type=lambda text: Path(text).resolve(), required=True)
    parser.add_argument('--team', default='')
    options = parser.parse_args()
    stage = options.out / 'app'
    stage.mkdir(parents=True)
    shutil.copy2(ROOT / 'ipad/main.py', stage / 'main.py')
    tag = TAGS[options.target][0]
    wheel = {name: next(options.wheels.glob(f'{name}-*-{tag}.whl')) for name in ('pyside6', 'shiboken6')}
    run([sys.executable, options.pyside / 'sources/pyside-tools/ios_deploy.py', 'main.py', '--name', 'Huewright',
         '--bundle-id', BUNDLE, f'--wheel-pyside={wheel["pyside6"]}', f'--wheel-shiboken={wheel["shiboken6"]}',
         *(['--team-id', options.team] if options.team else [])], cwd=stage)
    folder = stage / 'deployment' / tag / 'app_packages'
    packages(options, folder)
    cores(options.target, folder)
    patch_project(folder.parent / 'Huewright.xcodeproj', folder)
    portable(folder.parent / 'Huewright.xcodeproj', stage)
    if options.target == 'device':
        shutil.copy2(ROOT / 'ipad/安裝到iPad.md', folder.parent / '安裝到iPad.md')
    print('PROJECT', folder.parent / 'Huewright.xcodeproj', flush=True)


if __name__ == '__main__':
    main()
