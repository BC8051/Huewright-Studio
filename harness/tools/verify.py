"""Run the existing Huewright tests without claiming untested native/GPU support."""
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


def unit_commands(root, parts):
    """The unit run as commands, each one process. One part: unittest's own discovery, as always. More: the test
    modules in the order of that discovery, cut into `parts` runs of neighbours, each its own process.

    Why parts (2026-12-24, run 51541762529): a closed test window keeps its pictures until the process ends, so
    the one process of the whole suite grew with every window test: measured on Linux, 5.8 GB after 297 of 1065
    tests, and single modules keep 250 to 1350 MB. The 16 GB Ubuntu runner was shut down 22 minutes into the
    unit run. Neighbouring modules still share a process, so a closed window that keeps working still slows the
    tests that follow it within a part."""
    discover = [sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v']
    modules = sorted(path.stem for path in (root/'tests').glob('test*.py')) if (root/'tests').is_dir() else []
    parts = min(parts, len(modules))
    if parts <= 1:
        return [discover]
    cuts = [round(index * len(modules) / parts) for index in range(parts + 1)]
    # -X faulthandler (2026-12-26, run 51942232498): a part ended without unittest's report and nothing in the log
    # said where; a fault now writes every thread's stack into the log.
    return [[sys.executable, '-X', 'faulthandler', '-m', 'unittest', '-v', *modules[start:stop]]
            for start, stop in zip(cuts, cuts[1:])]


def run_check(name, commands, root, output, env, timeout, prerequisite=None, keep_going=False, part_timeout=None):
    """`commands`: one command, or for the unit run a list of them that share the log and the time limit."""
    import re
    commands = commands if isinstance(commands[0], list) else [commands]
    result = {'name': name, 'command': commands[0] if len(commands) == 1 else commands}
    if prerequisite and not prerequisite.is_file() and not prerequisite.is_dir():
        return dict(result, status='BLOCKED', reason=f'Missing {prerequisite.name}')
    log = output / (name + '.log')
    start = time.monotonic()
    counts, skipped_count, parts, failed = [], 0, [], None
    with log.open('wb') as f:
        for index, command in enumerate(commands):
            at = f.tell()
            left = timeout - (time.monotonic() - start)
            if part_timeout:
                left = min(left, part_timeout)
            part = {'modules': len(command) - 6} if len(commands) > 1 else {}
            began = time.monotonic()
            try:
                if left <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                p = subprocess.run(command, cwd=root, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=left)
                result.update(status='PASS' if p.returncode == 0 else 'FAIL', returncode=p.returncode)
            except subprocess.TimeoutExpired:
                result.update(status='FAIL', reason='Timed out')
                part.update(timed_out=True)
            except OSError as e:
                result.update(status='BLOCKED', reason=str(e))
            f.flush()
            with log.open('rb') as written:
                written.seek(at)
                text = written.read()
            if part.get('timed_out'):
                f.write(b'\nhung part: ' + b'\n'.join(text.splitlines()[-12:]) + b'\n-- end of hung part\n')
                f.flush()
            match = re.search(rb'Ran (\d+) tests? in ', text)
            if not match and not part.get('timed_out') and result.get('returncode') and len(commands) > 1:
                # Ended without unittest's report (a fault, or the system ended it): where it was, for the
                # annotations of the workflow, which show these blocks.
                part.update(returncode=result['returncode'])
                f.write(b'\nhung part: ended with code %d without a report | ' % result['returncode']
                        + b'\n'.join(text.splitlines()[-40:]) + b'\n-- end of hung part\n')
                f.flush()
            counts.append(int(match.group(1)) if match else 0)
            skipped = re.search(rb'skipped=(\d+)', text)
            skipped_count += int(skipped.group(1)) if skipped else 0
            parts.append(dict(part, tests=counts[-1], status=result['status'], elapsed_s=round(time.monotonic() - began, 3)))
            if result['status'] != 'PASS':
                if len(commands) > 1:
                    result.setdefault('failed_part', index + 1)
                failed = failed or dict(result)
                if not keep_going:
                    break           # the parts after a failed one are not run: the job has failed already
    if failed:
        result.update(status=failed['status'], returncode=failed.get('returncode'))
    result.update(elapsed_s=round(time.monotonic()-start, 3), log=log.name)
    if len(commands) > 1:
        result.update(parts=parts)
    if name == 'unit' and result['status'] == 'PASS':
        if not all(counts):
            result.update(status='BLOCKED', reason='No executed unittest count found')
        else:
            result.update(tests_reported=sum(counts), skipped_reported=skipped_count)
            if skipped_count:
                result.update(status='BLOCKED', reason='Some tests skipped; review log and scope')
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project', required=True, type=pathlib.Path)
    p.add_argument('--output', required=True, type=pathlib.Path, help='New local output directory; existing files are not overwritten.')
    p.add_argument('--raw', type=pathlib.Path, help='Authorized local RAW for optional Qt offscreen smoke')
    p.add_argument('--timeout', type=int, default=600, help='Seconds for each check; the parts of the unit run share one such limit.')
    p.add_argument('--parts', type=int, default=1, help='Run the unit tests as this many processes of neighbouring modules (default: one process).')
    p.add_argument('--part-timeout', type=int, help='Seconds for one part at most, so that one that hangs leaves time for the others.')
    p.add_argument('--keep-going', action='store_true', help='Run the parts after a failed one too (the check still fails).')
    args = p.parse_args(argv)
    root, output = args.project.resolve(), args.output.resolve()
    if not root.is_dir() or args.timeout <= 0 or args.parts <= 0:
        p.error('Project must exist; timeout and parts must be positive')
    if args.raw and not args.raw.is_file():
        p.error('RAW fixture must exist')
    try:
        output.mkdir(parents=True, exist_ok=False)
    except OSError as e:
        p.error(f'Cannot create a new output directory: {e}')
    env = os.environ.copy()
    env['PYTHONPATH'] = str(root) + (os.pathsep + env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
    commands = unit_commands(root, args.parts)
    unit_env = env if len(commands) == 1 else dict(env, PYTHONPATH=str(root/'tests') + os.pathsep + env['PYTHONPATH'])   # as discovery: the tests folder first
    # A question of the application that no test answers is cancelled after ten minutes and named in the log
    # (i18n._limit_unanswered), instead of holding its part until the part's time limit.
    unit_env = dict(unit_env, HUEWRIGHT_MODAL_LIMIT=unit_env.get('HUEWRIGHT_MODAL_LIMIT', '600'))
    checks = [run_check('unit', commands, root, output, unit_env, args.timeout, root/'tests', args.keep_going, args.part_timeout)]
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
