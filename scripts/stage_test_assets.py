"""Stage what the full Studio 2.4 test suite needs on a clean CI checkout (nothing is committed).

    python scripts/stage_test_assets.py --source-zip ToneRelay_2.3.3_Source.zip --portrait-models models/portrait_v2

1. The pinned bundled assets (`SOURCE_ASSETS.json`, e.g. face_mesh_v2.onnx, lama.onnx, portrait.onnx,
   demo_source.jpg) are extracted from a published ToneRelay Source ZIP; each file must match its pinned
   SHA-256 and size, anything else is refused.
2. The Portrait V2 research weights are downloaded from their pinned revisions (tone_relay/portrait_v2/models.py),
   SHA-256 checked. They stay outside Git and outside the packaged app.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import sys
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def stage_assets(archive):
    lock = json.loads((ROOT / 'SOURCE_ASSETS.json').read_text(encoding='utf-8'))
    with zipfile.ZipFile(archive) as z:
        names = {PurePosixPath(n).relative_to(PurePosixPath(n).parts[0]).as_posix(): n
                 for n in z.namelist() if len(PurePosixPath(n).parts) > 1}
        for name, record in lock['files'].items():
            data = z.read(names[name])
            if len(data) != record['size'] or sha256(data).hexdigest() != record['sha256']:
                raise ValueError(f'Pinned asset does not match: {name}')
            target = ROOT.joinpath(*PurePosixPath(name).parts)
            if not target.resolve().is_relative_to(ROOT / 'tone_relay' / 'assets'):
                raise ValueError(f'Unexpected asset path: {name}')
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    print(f'{len(lock["files"])} pinned assets staged', flush=True)


def stage_portrait(folder):
    os.environ['TONERELAY_PORTRAIT_V2_MODELS'] = str(folder)
    sys.path.insert(0, str(ROOT))
    from tone_relay.portrait_v2 import models
    from tone_relay.portrait_v2.studio import REQUIRED
    folder.mkdir(parents=True, exist_ok=True)
    for key in REQUIRED:
        model = models.REGISTRY[key]
        target = folder / model.file
        if target.is_file() and target.stat().st_size == model.size:
            continue
        digest, temp = sha256(), target.with_suffix('.part')
        with urlopen(Request(model.url, headers={'User-Agent': 'Huewright-CI'}), timeout=120) as r, temp.open('wb') as out:
            while block := r.read(1 << 20):
                out.write(block)
                digest.update(block)
        if temp.stat().st_size != model.size or digest.hexdigest() != model.sha256:
            temp.unlink()
            raise ValueError(f'{model.file}: pinned SHA-256 mismatch')
        temp.replace(target)
        print(f'{model.file}: {model.size:,} verified bytes', flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-zip', type=Path)
    p.add_argument('--portrait-models', type=Path)
    a = p.parse_args()
    if a.source_zip:
        stage_assets(a.source_zip)
    if a.portrait_models:
        stage_portrait(a.portrait_models.resolve())
