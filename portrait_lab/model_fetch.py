"""First-run download of the pinned research models into the user's data folder, SHA-256 verified.

The Lab build does not redistribute these weights; it fetches each from its publisher's pinned revision.
"""
from hashlib import sha256
import os
from pathlib import Path
import ssl
import sys
from urllib.request import Request, urlopen

from tone_relay.portrait_v2 import models

REQUIRED = ('person_ins_s', 'wholebody_m', 'parsing_b2', 'matte_birefnet')      # the last one outlines the person layer
OPTIONAL = ('wholebody_l',)


def user_dir():
    if sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support'
    elif os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
    else:
        base = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share')
    return base / 'ToneRelay Portrait Lab' / 'models'


def configure():
    """Use an explicit override, else models next to the source tree (developers), else the user folder."""
    if os.environ.get('TONERELAY_PORTRAIT_V2_MODELS'):
        return models.model_dir()
    if all(models.available(k) for k in REQUIRED):
        return models.model_dir()
    os.environ['TONERELAY_PORTRAIT_V2_MODELS'] = str(user_dir())
    return models.model_dir()


def missing(keys=REQUIRED):
    return [k for k in keys if not models.available(k)]


def total_bytes(keys):
    return sum(models.REGISTRY[k].size for k in keys)


def tls_context():
    """Certificate checking with a certificate store that is always there.

    A packaged build carries its own OpenSSL, which on a user's Mac or PC often has no certificate store to look in;
    every download then fails with CERTIFICATE_VERIFY_FAILED. The bundled certifi store is used when present, and the
    system's default otherwise. Verification is never switched off: these are model files that the app will load.
    """
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:                                       # certifi missing or unreadable: the platform's own store
        return ssl.create_default_context()


def manual_steps(keys):
    """What to tell the user when the download cannot be made from inside the app."""
    lines = [f'把下列檔案放進這個資料夾後重新分析：{models.model_dir()}']
    lines += [f'  {models.REGISTRY[k].file}　←　{models.REGISTRY[k].url}' for k in keys]
    return '\n'.join(lines)


def fetch(keys, progress=None, cancelled=lambda: False):
    """Download and verify. A partial or wrong file is never left under the final name."""
    folder = models.model_dir()
    folder.mkdir(parents=True, exist_ok=True)
    done, total = 0, total_bytes(keys)
    context = tls_context()
    for key in keys:
        model = models.REGISTRY[key]
        target = folder / model.file
        temp = target.with_suffix(target.suffix + '.part')
        digest = sha256()
        with urlopen(Request(model.url, headers={'User-Agent': 'ToneRelay-Portrait-Lab'}), timeout=60, context=context) as response, temp.open('wb') as out:
            while True:
                if cancelled():
                    out.close()
                    temp.unlink(missing_ok=True)
                    raise InterruptedError('download cancelled')
                block = response.read(1 << 20)
                if not block:
                    break
                out.write(block)
                digest.update(block)
                done += len(block)
                if progress:
                    progress(model.file, done / total)
        if temp.stat().st_size != model.size or digest.hexdigest() != model.sha256:
            temp.unlink(missing_ok=True)
            raise ValueError(f'{model.file}: downloaded file does not match the pinned SHA-256')
        temp.replace(target)
    return folder


if __name__ == '__main__':
    configure()
    need = missing(REQUIRED + OPTIONAL if '--all' in sys.argv else REQUIRED)
    fetch(need, lambda name, fraction: print(f'\r{name} {fraction:5.1%}', end='', flush=True))
    print(f'\nmodels ready in {models.model_dir()}')
