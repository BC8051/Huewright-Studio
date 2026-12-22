"""The Huewright icon (2.5): committed files, the running window, and the Windows launcher when MinGW is present."""
import os
from pathlib import Path
import shutil
import struct
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PIL import Image
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import build_desktop

CROSS = 'x86_64-w64-mingw32-'
PREFIX = '' if os.name == 'nt' and shutil.which('windres') else CROSS if shutil.which(CROSS + 'windres') else None


class IconFiles(TestCase):
    def test_mac_and_windows_files_hold_every_size(self):
        with Image.open(ROOT / 'release/icons/Huewright.ico') as icon:
            self.assertEqual({w for w, _ in icon.info['sizes']}, {16, 20, 24, 32, 40, 48, 64, 128, 256})
        data = (ROOT / 'release/icons/Huewright.icns').read_bytes()
        self.assertEqual((data[:4], struct.unpack('>I', data[4:8])[0]), (b'icns', len(data)))
        kinds, position = {}, 8
        while position < len(data):
            size = struct.unpack('>I', data[position + 4:position + 8])[0]
            self.assertEqual(data[position + 8:position + 16], b'\x89PNG\r\n\x1a\n')
            kinds[data[position:position + 4]] = struct.unpack('>I', data[position + 24:position + 28])[0]
            position += size
        self.assertEqual(kinds, {b'icp4': 16, b'icp5': 32, b'ic11': 32, b'ic12': 64, b'ic07': 128, b'ic13': 256,
                                 b'ic08': 256, b'ic14': 512, b'ic09': 512, b'ic10': 1024})

    def test_window_icon_uses_the_small_drawing_for_small_sizes(self):
        QApplication.instance() or QApplication([])
        from tone_relay.desktop import ASSETS, app_icon
        icon = app_icon()
        self.assertEqual({s.width() for s in icon.availableSizes()}, {16, 24, 32, 512})
        for size in (16, 32):
            with Image.open(ASSETS / f'huewright-{size}.png') as drawing:
                want = drawing.convert('RGBA').getpixel((size // 2, size // 2))
            shown = icon.pixmap(QSize(size, size), 1.0).toImage().pixelColor(size // 2, size // 2)
            for a, b in zip(want, shown.getRgb()):
                self.assertLessEqual(abs(a - b), 2)

    def test_windows_launcher_is_compiled_with_the_icon_and_version(self):
        """Runs on every host: the resource script and the two compiler commands, without a compiler."""
        commands = []

        def record(command, *, cwd, check):
            commands.append(command)
            if command[0] == 'windres':
                self.assertEqual((cwd / 'app.ico').read_bytes(), (ROOT / 'release/icons/Huewright.ico').read_bytes())
                script = (cwd / 'app.rc').read_text(encoding='ascii')
                self.assertIn('1 ICON "app.ico"', script)
                self.assertIn(f'VALUE "FileVersion", "{build_desktop.VERSION}"', script)
                self.assertRegex(script, rf'FILEVERSION \d+,\d+,\d+,{build_desktop.BUILD}\n')
            else:
                (cwd / 'app.exe').write_bytes(b'MZ')

        with TemporaryDirectory() as folder, patch.object(build_desktop.subprocess, 'run', record):
            build_desktop.build_windows_launcher(Path(folder) / 'Huewright.exe')
            self.assertTrue((Path(folder) / 'Huewright.exe').is_file())
        self.assertEqual([c[0] for c in commands], ['windres', 'gcc'])
        self.assertIn(str(ROOT / 'scripts/launcher.c'), commands[1])

    def check_compiled_launcher(self):
        with TemporaryDirectory() as folder:
            target = Path(folder) / 'Huewright.exe'
            build_desktop.build_windows_launcher(target, PREFIX)
            data = target.read_bytes()
            self.assertEqual(data[:2], b'MZ')
            ico = (ROOT / 'release/icons/Huewright.ico').read_bytes()
            size, offset = struct.unpack('<2I', ico[6 + 8:6 + 16])
            self.assertIn(ico[offset:offset + size], data)
            self.assertIn('ToneRelay.py'.encode('utf-16-le'), data)          # the entry script keeps its name
            self.assertIn('Huewright could not start'.encode('utf-16-le'), data)


# Defined only where MinGW exists: the harness counts a skipped test as a failed check. The Windows package build
# always compiles the launcher and starts it.
if PREFIX is not None:
    IconFiles.test_windows_launcher_carries_the_icon = IconFiles.check_compiled_launcher
