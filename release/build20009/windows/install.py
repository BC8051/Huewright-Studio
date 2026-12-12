# -*- coding: utf-8 -*-
"""ToneRelay Build 20009 cumulative Windows updater. Standard library only."""
import ast
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

VERSION = "2.0.0-beta.1+hif.wb.7"
PAYLOAD_SHA = '34f1e6288b8f50a00c329898468df5bc8bf41e62ed6fdff1d3a5c0eec9a5f09d'
FILES = {'CHANGELOG.md': '45a095c9fc50e6adac9c4d66303f7a21222f602eafc06de4aab86b8ed1a25660', 'INSTALL.md': '418fc029c457de14b1f77e910b5e77ccfdf2a023b1cb9c47456a2b08073d1566', 'KNOWN_ISSUES.md': '882a1ade67f75269cbc39fa04e6a76707f6a831cd66731ec16a6d0edabbdfbb6', 'THIRD_PARTY.md': '3d0a45fd5c7e40f2be3dd8a494a8319fbbdff9e33e7ae80006f5903b46686bb3', 'resources/tone_relay/__init__.py': '39e97b477487ece315adea72cb7bd582862d0f7aceed576932eeba97c621c09b', 'resources/tone_relay/ai_masks.py': 'a88680c9228aee75d6246a40572585e63281fb608c5c855c9c2c190e3e5ed09d', 'resources/tone_relay/background.py': '2403b872919b5cb2397d6d11a4d134b9724c619e5ad36314e6f92d6db64e854b', 'resources/tone_relay/batch.py': '801f32490785315c65237459e6b8de4b13694764bdfb97221ec6de902ef99239', 'resources/tone_relay/buffers.py': 'c1fcf7694d97e93e6dc8b34ab5b7092af29a1ee5fe7ed5905f85eeeeb39e3cda', 'resources/tone_relay/compute.py': 'a4174957fd27c3cba2b48e9aae764dd09883d287e02975eda893a68d50e5c7f5', 'resources/tone_relay/denoise.py': '51c394c97c8eebf5a9e0d116e59da1548cc7cca40fabb7624ba2a949a0023780', 'resources/tone_relay/depth.py': '7c9995feb3bcbbed729726515bf69df413adb4c03ea3a67e0d35a06e8cbaba9f', 'resources/tone_relay/desktop.py': '39586283bc6a131f532afc32e9962c2554cbc76edbfced4d3186ca03bd45d8d6', 'resources/tone_relay/develop_dialog.py': 'af2c3fb435821d4d1e411964aef3ec92f4a652ddaecbe50a3876ccee8b5d27b4', 'resources/tone_relay/edit_state.py': '8fb01f4d35d1112809473dc468071fe8377fd5deb2b1daad3ae9d3974d568389', 'resources/tone_relay/exports.py': '4314879b66ea612b4c6d82a2b1f450984630bb4863cf24fd9a001280e0fa6625', 'resources/tone_relay/film_negative.py': 'c61e1f9529ccb7f31a792fb9f68c356663b91fca411eda9e64af6725b19570c8', 'resources/tone_relay/flyaway_repair.py': 'b215d020ef4fd1fff356d1cc94b4b771aa6ebac8e8991383a957a3e115a6e38d', 'resources/tone_relay/flyaways.py': '8fbafa8110ac0c81a72df110da25bd30b215aeb39749c10ae02dd2d14405b1cc', 'resources/tone_relay/grade_choices.py': 'dc326d428d1c52731737295c275bb7f13dfb9e54885362a52f7002dc242af789', 'resources/tone_relay/grade_widgets.py': 'e7a16a04b8e98157cf876c7042145fe9c7a20b61e6087d0ff15de0924162853c', 'resources/tone_relay/imaging.py': 'd2b9b341b77a5f6efd33c4a06bfa49cd75599366979b8edc55cd490c4a45a3a6', 'resources/tone_relay/model_dialog.py': '8bb250b7914ba5514d90b888c3145b5cfc7531a72991bbb1ac86d602b364714a', 'resources/tone_relay/model_store.py': '15cc4081d413156d1f5053c38a395bf18bbc65b984f8f5cddf12aea27acd4443', 'resources/tone_relay/preview.py': '083c3cfed461e7c8221efce85e91f38f478bb706a2c7fdb254fa0a3f17e359b1', 'resources/tone_relay/raw_develop.py': '68b9caa66bf189ba416460b1c5d2bdbc6698615cbf5ed43bfd2070b37f5a17f0', 'resources/tone_relay/raw_engine.py': '2f83f8d8f22e2e0b8630665cba46ffd9de7b6ff712d0574f5258282f45ad54bc', 'resources/tone_relay/retouch.py': 'a0ead8b978721cb8249a622803622b22e9c6fa382f2c010e98b426292571d23c', 'resources/tone_relay/scene_match.py': '6bc35211cae06b1545ba5bc73c0615dfa20e6af3cd642aeb7c445e349989de64', 'resources/tone_relay/widgets.py': '3762569204ab1b63ff3d62ad962a126fe2928dfb265f55c96f46c640988ffe65', '快速使用.txt': '6b5391703cd08e92c4af5ebabbdcd2479a99ec3bea278c402e02891b3098d7cf'}
NATIVE = {'ToneRelay.exe': '348af0f51df7d34627b836696deb1d3cab4df8e82f40e377e064cd959d8d12e5', 'runtime/python/python.exe': '0714129961f2b79817291a6b23a625d0083395289c3b0f16616c6e6df66603da', 'runtime/python/python312.dll': 'e966b4c9894c43ecac3120408caa791cd39a8cbf24561af8a85c4237e58d4e0c', 'resources/tone_relay/assets/dnglab.exe': '5a0205060b54490e122fa43b4f88f126db81970065035c64e3b86d9e425ebf46', 'runtime/python/Lib/site-packages/rawpy/_rawpy.cp312-win_amd64.pyd': 'ded8874504da40e090ea48f317f02fa0fe62889e6e10b53d9dc7dd08f9edd0f0', 'runtime/python/Lib/site-packages/PySide6/QtCore.pyd': '97612934c29d24c2f4c6a16a75171c061384261877038fe80f43048c800c92f8', 'runtime/python/Lib/site-packages/_pillow_heif.cp312-win_amd64.pyd': '142d8cd6e820bac526afcdcfb19347a01ec5ce3f519d57bfae77bb02b65ad352', 'runtime/python/Lib/site-packages/libheif-2496d3d1ba316c692db7ffb55fed2fa9.dll': '63299910bbdc9b74ee11e43804bc4540608b2dcc935553ee92be4ea24bc6a72c'}
SUPPORTED = {"1.8.1", "2.0.0-beta.1", "2.0.0-beta.1+hif.1",
             "2.0.0-beta.1+hif.wb.1", "2.0.0-beta.1+hif.wb.2",
             "2.0.0-beta.1+hif.wb.3", "2.0.0-beta.1+hif.wb.4",
             "2.0.0-beta.1+hif.wb.5", "2.0.0-beta.1+hif.wb.6", VERSION}

def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def version_of(root):
    source = (root / "resources/tone_relay/__init__.py").read_text(encoding="utf-8")
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("Could not identify ToneRelay version.")

def verify_native(root):
    for name, expected in NATIVE.items():
        file = root / name
        if not file.is_file() or digest(file) != expected:
            raise ValueError("Incompatible or damaged Windows runtime: " + name)

def verify_payload(payload):
    if digest(payload) != PAYLOAD_SHA:
        raise ValueError("Payload SHA-256 mismatch. Extract or download the patch again.")
    with zipfile.ZipFile(payload) as archive:
        if len(archive.namelist()) != len(FILES) or set(archive.namelist()) != set(FILES):
            raise ValueError("Unexpected payload contents.")
        for name, expected in FILES.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != expected:
                raise ValueError("Payload file checksum mismatch: " + name)

def validate_base(root):
    if not (root / "ToneRelay.exe").is_file():
        nested = root / "ToneRelay"
        if (nested / "ToneRelay.exe").is_file():
            root = nested.resolve()
        else:
            raise ValueError("Select the extracted ToneRelay folder containing ToneRelay.exe.")
    current = version_of(root)
    if current not in SUPPORTED:
        raise ValueError("Unsupported source version: " + str(current))
    verify_native(root)
    return root, current

def install(source, patch_dir):
    root, current = validate_base(Path(source).resolve())
    payload = Path(patch_dir) / "ToneRelay_payload.zip"
    verify_payload(payload)
    print("[1/5] Verified source:", current, flush=True)
    print("[2/5] Copying the Windows app and runtime; original remains unchanged.", flush=True)
    destination_parent = root.parent
    needed = sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
    if shutil.disk_usage(destination_parent).free < needed + 64 * 1024 * 1024:
        raise OSError("Insufficient disk space in source parent folder.")
    # Stage on the same volume so that publication is a directory rename.
    stage = Path(tempfile.mkdtemp(prefix=".tr-", dir=destination_parent))
    try:
        ready = stage / "app"
        shutil.copytree(root, ready, symlinks=True)
        print("[3/5] Applying all Build 20009 modules and documentation.", flush=True)
        with zipfile.ZipFile(payload) as archive:
            for name in FILES:
                target = ready / name
                # Do not follow unexpected links outside the copied tree.
                if not target.resolve().is_relative_to(ready.resolve()):
                    raise ValueError("Unexpected linked update path: " + name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("wb") as stream:
                    stream.write(archive.read(name))
        # Remove stale bytecode for replaced source modules, only in the new copy.
        package = ready / "resources/tone_relay"
        cache = package / "__pycache__"
        if cache.is_dir() and not cache.is_symlink():
            for name in FILES:
                if name.startswith("resources/tone_relay/") and name.endswith(".py"):
                    stem = Path(name).stem
                    for entry in cache.glob(stem + ".*.pyc"):
                        entry.unlink()
                    old = package / (stem + ".pyc")
                    if old.is_file():
                        old.unlink()
        print("[4/5] Verifying installed modules, version, and native binaries.", flush=True)
        for name, expected in FILES.items():
            if digest(ready / name) != expected:
                raise ValueError("Installed checksum mismatch: " + name)
            if name.endswith(".py"):
                compile((ready / name).read_bytes(), name, "exec")
        if version_of(ready) != VERSION:
            raise ValueError("Version verification failed.")
        verify_native(ready)
        (ready / "BUILD.txt").write_text("ToneRelay " + VERSION + " / Build 20009 / Windows x64\n", encoding="utf-8")
        print("[5/5] Publishing verified copy.", flush=True)
        dest = destination_parent / "ToneRelay_Build20009"
        i = 2
        while dest.exists():
            dest = destination_parent / ("ToneRelay_Build20009_" + str(i))
            i += 1
        ready.rename(dest)
        return dest
    finally:
        shutil.rmtree(stage, ignore_errors=True)

if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError("Expected the extracted ToneRelay folder path.")
        dest = install(sys.argv[1], Path(__file__).resolve().parent)
        print("\nSUCCESS: ToneRelay Build 20009\n" + str(dest / "ToneRelay.exe"), flush=True)
        if os.name == "nt":
            try:
                os.startfile(str(dest))
            except OSError:
                pass
    except Exception as exc:
        print("\nUPDATE FAILED: " + str(exc), file=sys.stderr, flush=True)
        print("The original app and photo files were not modified.", file=sys.stderr)
        sys.exit(1)
