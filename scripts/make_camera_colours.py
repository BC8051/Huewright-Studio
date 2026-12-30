"""Write the data file that brings colours for new cameras to a released Huewright (tone_relay/camera_updates.py), and check it.

    python scripts/make_camera_colours.py entries.json --version 2027.01.15 [--output camera-colours.json]

`entries.json`: {"Sony": [{"name": "ILCE-7M9", "matrix": [nine integers, XYZ to camera, as in assets/cameras.json], "black": 512,
"level": "usable"}]}. `black` only where LibRaw reads it wrong; `level` is 'verified' for a camera whose files were developed and laid
beside its JPEG. A camera this version leaves out is named with the reason, and the file is not written.

It uploads nothing. How it is published: docs/studio/CAMERA-COLOURS-3.2.md."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tone_relay import camera_updates       # noqa: E402


def make(entries, version):
    content = json.dumps({'kind': camera_updates.KIND, 'format': camera_updates.FORMAT, 'version': version, 'cameras': entries},
                         ensure_ascii=False, indent=1).encode() + b'\n'
    return content, camera_updates.read(content)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('entries', type=Path)
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', type=Path, default=Path(camera_updates.FILE))
    options = parser.parse_args()
    content, data = make(json.loads(options.entries.read_text(encoding='utf-8')), options.version)
    if data.left:
        sys.exit('left out: ' + ', '.join(f'{name} ({reason})' for name, reason in data.left))
    options.output.write_bytes(content)
    print(f'{options.output}: {len(data.cameras)} cameras, {len(content)} bytes, SHA-256 {sha256(content).hexdigest()}')
    print(f'release tag {camera_updates.TAG}{data.version}, asset {camera_updates.FILE}')


if __name__ == '__main__':
    main()
