"""Stage the bundled 2.3.3 portrait assets the Lab needs from a ToneRelay Source archive (hash-checked).

  python scripts/portrait_lab_assets.py ToneRelay_2.3.3_Source.zip
"""
from hashlib import sha256
from pathlib import Path
import runpy
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = runpy.run_path(str(ROOT / 'tone_relay' / 'builtin_models.py'))['FILES']
NEEDED = ('face.onnx', 'face_mesh_v2.onnx', 'person.onnx', 'person_detection_mediapipe_2023mar.onnx', 'portrait.onnx',
          'pose_estimation_mediapipe_2023mar.onnx',
          'lama.onnx')                   # background repair for the person layer (Apache-2.0); hash from SOURCE_ASSETS.json
SAMPLE = ('demo_source.jpg',)          # NASA portrait (public domain); hash comes from SOURCE_ASSETS.json


def main(archive):
    import json
    lock = json.loads((ROOT / 'SOURCE_ASSETS.json').read_text(encoding='utf-8'))['files']
    out = ROOT / 'tone_relay' / 'assets'
    with ZipFile(archive) as source:
        for name in NEEDED + (SAMPLE[0],):
            data = source.read(f'ToneRelay/tone_relay/assets/{name}')
            expected = FILES[name]['sha256'] if name in FILES else lock[f'tone_relay/assets/{name}']['sha256']
            if sha256(data).hexdigest() != expected:
                raise ValueError(f'Unexpected content: {name}')
            (out / name).write_bytes(data)
            print('ok', name, len(data))


if __name__ == '__main__':
    main(sys.argv[1])
