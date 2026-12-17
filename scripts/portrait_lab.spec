# PyInstaller spec for the ToneRelay Portrait Lab research build.
#   pyinstaller --noconfirm scripts/portrait_lab.spec
# Research weights are NOT bundled: the app downloads the pinned files on first use (portrait_lab/model_fetch.py).
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH).parent
ASSETS = ROOT / 'tone_relay' / 'assets'
BUNDLED = ['face.onnx', 'face_mesh_v2.onnx', 'person.onnx', 'person_detection_mediapipe_2023mar.onnx', 'portrait.onnx',
           'pose_estimation_mediapipe_2023mar.onnx', 'lama.onnx', 'LICENSE-LaMa.txt', 'demo_source.jpg', 'LICENSE-YuNet.txt', 'LICENSE-MediaPipe-FaceMesh.txt',
           'LICENSE-MediaPipe-Person.txt', 'LICENSE-MediaPipe-Portrait.txt', 'LICENSE-MediaPipe-Pose.txt', 'LICENSE-PPHumanSeg.txt']
datas = [(str(ASSETS / name), 'tone_relay/assets') for name in BUNDLED]
datas += [(str(ROOT / 'tone_relay' / name), 'tone_relay') for name in ('ui_strings.json',) if (ROOT / 'tone_relay' / name).is_file()]
datas += [(str(ROOT / 'research' / 'portrait_v2' / 'MODEL_REGISTRY.md'), '.'), (str(ROOT / 'portrait_lab' / 'README.md'), '.')]
binaries, hidden = [], []
for package in ('onnxruntime', 'rawpy', 'pillow_heif', 'certifi'):       # certifi: the certificate store for model downloads
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hidden += h

a = Analysis([str(ROOT / 'portrait_lab_main.py')], pathex=[str(ROOT)], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=['tkinter', 'matplotlib', 'pytest', 'wgpu'], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='ToneRelay Portrait Lab', console=False,
          icon=None, target_arch=None)
coll = COLLECT(exe, a.binaries, a.datas, name='ToneRelay Portrait Lab')
if sys.platform == 'darwin':
    app = BUNDLE(coll, name='ToneRelay Portrait Lab.app', bundle_identifier='studio.tonerelay.research.portraitlab',
                 info_plist={'CFBundleShortVersionString': '0.9.0', 'NSHighResolutionCapable': True,
                             'LSMinimumSystemVersion': '13.0'})
