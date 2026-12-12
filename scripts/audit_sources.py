"""Check the tracked release inputs for common secrets and floating versions."""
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


def main():
    tracked = subprocess.check_output(['git', '-C', str(ROOT), 'ls-files', '-z']).split(b'\0')
    problems = []
    for name in filter(None, tracked):
        path = ROOT / name.decode('utf-8')
        data = path.read_bytes()
        for label, pattern in CREDENTIALS.items():
            if path.name != Path(__file__).name and pattern.search(data):
                problems.append(f'{path.relative_to(ROOT)}: potential {label}')
        if path.suffix in ('.onnx', '.onnx_data', '.safetensors', '.pth', '.pt', '.ckpt'):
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
    if problems:
        raise SystemExit('\n'.join(problems))
    print('Tracked source credential patterns, workflow revisions, requirements and model metadata passed')


if __name__ == '__main__':
    main()
