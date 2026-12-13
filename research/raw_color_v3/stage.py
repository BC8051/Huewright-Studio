"""Stage only the pinned portrait asset from the exact ToneRelay v2.3.0 source package."""
from pathlib import Path
from zipfile import ZipFile
import argparse
import json
from hashlib import sha256
from .repeat import file_hash

ARCHIVE = 'b645620edd8612aedda4b36e7bbde9723c687eefd101e0fe553b9ec44cb08d5d'
KEY = 'tone_relay/assets/portrait.onnx'


def stage(archive):
    root = Path(__file__).resolve().parents[2]
    if file_hash(archive) != ARCHIVE:
        raise ValueError('Source archive SHA-256 mismatch')
    pin = json.loads((root/'SOURCE_ASSETS.json').read_text())['files'][KEY]
    with ZipFile(archive) as source:
        item, = [i for i in source.infolist() if i.filename.endswith(KEY)]
        if item.file_size != pin['size']:
            raise ValueError('Unexpected model size')
        data = source.read(item)
    if sha256(data).hexdigest() != pin['sha256']:
        raise ValueError('Unexpected portrait SHA-256')
    target = root/KEY
    if not target.exists():
        with target.open('xb') as f:
            f.write(data)
    if file_hash(target) != pin['sha256']:
        raise ValueError('Preserved existing non-matching local asset')
    print(pin['sha256'])


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    stage(parser.parse_args().archive)
