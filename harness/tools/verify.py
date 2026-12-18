"""Run the existing ToneRelay tests without claiming untested native/GPU support."""
import argparse
import datetime
import json
import os
import pathlib
import platform
import subprocess
import sys
import time


def git_head(root):
    try:
        r = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def run_check(name, command, root, output, env, timeout, prerequisite=None):
    result = {'name': name, 'command': command}
    if prerequisite and not prerequisite.is_file() and not prerequisite.is_dir():
        return dict(result, status='BLOCKED', reason=f'Missing {prerequisite.name}')
    log = output / (name + '.log')
    start = time.monotonic()
    with log.open('wb') as f:
        try:
            p = subprocess.run(command, cwd=root, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=timeout)
            result.update(status='PASS' if p.returncode == 0 else 'FAIL', returncode=p.returncode)
        except subprocess.TimeoutExpired:
            result.update(status='FAIL', reason='Timed out')
        except OSError as e:
            result.update(status='BLOCKED', reason=str(e))
    result.update(elapsed_s=round(time.monotonic()-start, 3), log=log.name)
    if name == 'unit' and result['status'] == 'PASS':
        import re
        match = re.search(rb'Ran (\d+) tests? in ', log.read_bytes())
        if not match or int(match.group(1)) == 0:
            result.update(status='BLOCKED', reason='No executed unittest count found')
        else:
            count = int(match.group(1))
            skipped = re.search(rb'skipped=(\d+)', log.read_bytes())
            skipped_count = int(skipped.group(1)) if skipped else 0
            result.update(tests_reported=count, skipped_reported=skipped_count)
            if skipped_count:
                result.update(status='BLOCKED', reason='Some tests skipped; review log and scope')
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project', required=True, type=pathlib.Path)
    p.add_argument('--output', required=True, type=pathlib.Path, help='New local output directory; existing files are not overwritten.')
    p.add_argument('--raw', type=pathlib.Path, help='Authorized local RAW for optional Qt offscreen smoke')
    p.add_argument('--timeout', type=int, default=600)
    args = p.parse_args(argv)
    root, output = args.project.resolve(), args.output.resolve()
    if not root.is_dir() or args.timeout <= 0:
        p.error('Project must exist and timeout must be positive')
    if args.raw and not args.raw.is_file():
        p.error('RAW fixture must exist')
    try:
        output.mkdir(parents=True, exist_ok=False)
    except OSError as e:
        p.error(f'Cannot create a new output directory: {e}')
    env = os.environ.copy()
    env['PYTHONPATH'] = str(root) + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    checks = [run_check('unit', [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'], root, output, env, args.timeout, root/'tests')]
    if args.raw:
        env['QT_QPA_PLATFORM'] = 'offscreen'
        checks.append(run_check('qt_offscreen', [sys.executable, 'tests/qt_smoke.py', '--raw', str(args.raw.resolve())], root, output, env, args.timeout, root/'tests/qt_smoke.py'))
    else:
        checks.append({'name': 'qt_offscreen', 'status': 'SKIPPED', 'reason': 'No authorized RAW supplied'})
    report = {'timestamp_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'git_commit': git_head(root), 'platform': platform.platform(), 'architecture': platform.machine(), 'python': sys.version.split()[0], 'checks': checks, 'native_ui': 'NOT RUN', 'gpu': 'NOT RUN', 'release_gate': 'NOT EVALUATED'}
    (output/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    for check in checks:
        print(f"{check['name']}: {check['status']}")
    print('Native UI/GPU and release gates are not evaluated. Review logs before sharing.')
    return 1 if any(c['status'] in ('FAIL', 'BLOCKED') for c in checks) else 0


if __name__ == '__main__':
    raise SystemExit(main())
