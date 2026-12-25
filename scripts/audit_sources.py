"""Check the tracked release inputs for common secrets and floating versions."""
from argparse import ArgumentParser
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CREDENTIALS = {
    'GitHub token': re.compile(rb'\b(?:gh[pousr]_[A-Za-z0-9_]{30,}|github_pat_[A-Za-z0-9_]{35,})\b'),
    'private key': re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----'),
    'AWS access key': re.compile(rb'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b'),
    'Google API key': re.compile(rb'\bAIza[A-Za-z0-9_-]{35}\b'),
}


# Exclude the legacy build account and GitHub-hosted runner homes from personal path warnings.
PERSONAL_PATH = re.compile(rb'(?:/Users/|/home/|[A-Za-z]:[\\/]Users[\\/])(?!agent[/\\]|runner(?:admin)?[/\\])[-A-Za-z0-9._\x80-\xff]+[/\\]')
SENSITIVE_EXTENSIONS = {'.pem', '.pfx', '.p12', '.key', '.arw', '.nef', '.raf', '.cr2', '.cr3',
                        '.dng', '.jpg', '.jpeg', '.hif', '.heic', '.tif', '.tiff', '.psd'}


WEIGHTS = ('.onnx', '.onnx_data', '.safetensors', '.pth', '.pt', '.ckpt')
# Graphs that hold no weights (2.8: the scene model reads the publisher's own file through this one) and the size
# they stay under; anything larger under these names is a weight file after all.
GRAPHS = {'tone_relay/assets/scene_eomt.onnx': 400_000}


def weightless_graph(name, size):
    return size <= GRAPHS.get(name, -1)


def scan_bytes(data):
    for label, pattern in CREDENTIALS.items():
        if pattern.search(data):
            yield label
    if PERSONAL_PATH.search(data):
        yield 'user directory'


def audit_history(problems):
    """Check all reachable blobs, commit messages and historical paths, never print matching contents."""
    def git(*args):
        return subprocess.check_output(['git', '-C', str(ROOT), *args])

    if git('rev-parse', '--is-shallow-repository').strip() != b'false':
        raise ValueError('Full Git history required for --history')
    revisions = git('rev-list', '--all').splitlines()
    paths = set()
    for sha in revisions:
        paths.update(git('ls-tree', '-r', '-z', '--name-only', sha.decode()).split(b'\0'))
    for name in filter(None, paths):
        path = Path(name.decode('utf-8'))
        if path.suffix.lower() in SENSITIVE_EXTENSIONS or path.name in ('.env', 'id_rsa', 'id_ed25519'):
            problems.append('Unexpected photo or key file in history (review locally before publication)')
    identifiers = git('rev-list', '--objects', '--all', '--no-object-names').splitlines()
    count = 0
    with subprocess.Popen(['git', '-C', str(ROOT), 'cat-file', '--batch'],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        for obj in identifiers:
            proc.stdin.write(obj + b'\n')
            proc.stdin.flush()
            _, kind, size = proc.stdout.readline().split()
            data = proc.stdout.read(int(size))
            if proc.stdout.read(1) != b'\n' or len(data) != int(size):
                raise ValueError('Incomplete Git history scan')
            if kind not in (b'blob', b'commit', b'tag'):
                continue
            count += 1
            for label in scan_bytes(data):
                problems.append(f'{obj.decode()[:12]} in history: potential {label}')
        proc.stdin.close()
        if proc.wait() != 0:
            raise ValueError('Could not read all Git objects')
    print(f'Screened {len(revisions)} reachable commits and {count} Git objects')


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--history', action='store_true', help='Include all locally available refs in a full clone')
    args = parser.parse_args()
    tracked = subprocess.check_output(['git', '-C', str(ROOT), 'ls-files', '-z']).split(b'\0')
    problems = []
    for name in filter(None, tracked):
        path = ROOT / name.decode('utf-8')
        data = path.read_bytes()
        for label in scan_bytes(data):
            problems.append(f'{path.relative_to(ROOT)}: potential {label}')
        if path.suffix in WEIGHTS and not weightless_graph(path.relative_to(ROOT).as_posix(), len(data)):
            problems.append(f'Model weight tracked instead of manifest: {path.relative_to(ROOT)}')
        if path.parent == ROOT / '.github/workflows':
            for action in re.findall(rb'(?m)^\s*-?\s*uses:\s+([^\s@]+)@([^\s#]+)', data):
                if not re.fullmatch(rb'[0-9a-f]{40}', action[1]):
                    problems.append(f'{path.name}: GitHub action without exact revision')
    dependencies = (ROOT / 'requirements.txt').read_text(encoding='utf-8')
    for line in dependencies.splitlines():
        specification = line.partition(';')[0].strip()
        if specification and not specification.startswith('#') and '==' not in specification:
            problems.append(f'Unpinned application requirement: {specification}')
    registry = json.loads((ROOT / 'MODEL_REGISTRY.json').read_text(encoding='utf-8'))
    for model in registry:
        for file in model['files']:
            if not re.fullmatch('[0-9a-f]{64}', file['sha256']) or file['size'] <= 0:
                problems.append(f'Invalid model artifact metadata: {file["name"]}')
            if 'url' in file and not file['url'].startswith('https://'):
                problems.append(f'Untrusted model URL: {file["name"]}')
    if args.history:
        audit_history(problems)
    if problems:
        raise SystemExit('\n'.join(problems))
    print('Tracked source credential patterns, workflow revisions, requirements and model metadata passed')


if __name__ == '__main__':
    main()
