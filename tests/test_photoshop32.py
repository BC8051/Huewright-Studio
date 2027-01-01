"""A photo goes to Photoshop and comes back (3.2): `photoshop`, `photoshop_window`. There is no Photoshop here. A program of a few lines
stands in for it, which opens the TIFF, paints on it and saves it in the ways programs save: the whole trip is made with it."""
from dataclasses import replace
import os
from pathlib import Path
import plistlib
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
import tifffile  # noqa: E402

import test_export_versions_window32 as versions32  # noqa: E402
from tone_relay import desktop, exports, photoshop, photoshop_window, social_window  # noqa: E402
from tone_relay.batch import as_edited  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.crop import crop_pixels  # noqa: E402
from tone_relay.edit_state import EditSettings, encode_state  # noqa: E402
from tone_relay.film import BUILTINS, Film  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402

# mode, then the files. 'swap': written beside and given the name, as Photoshop does; 'slow': into the file itself, half of it first.
EDITOR = '''
import os, sys, time
import numpy as np, tifffile
mode, files = sys.argv[1], sys.argv[2:]
for file in files:
    with tifffile.TiffFile(file) as tif:
        page = tif.pages[0]
        picture, tags = page.asarray(), [(code, page.tags[code].dtype, page.tags[code].count, page.tags[code].value, True) for code in (700, 34675) if code in page.tags]
    for turn in range(2 if mode == 'twice' else 1):
        picture = picture.copy()
        picture[:20 * (turn + 1), :30] = 65535, 0, 0
        beside = os.path.join(os.path.dirname(file), 'ps0001.tmp')
        layers = b'Adobe Photoshop Document Data Block\\0' + bytes(60)
        tifffile.imwrite(beside, picture, photometric='rgb', compression='lzw', predictor=True, metadata=None, extratags=[*tags, (37724, 7, len(layers), layers, True)])
        stem, ending = os.path.splitext(file)
        if mode == 'nothing':
            os.unlink(beside)
        elif mode == 'psd':
            os.unlink(beside)
            open(stem + '.psd', 'wb').write(b'8BPS' + bytes(100))
        elif mode == 'other':
            os.replace(beside, stem + ' \u62f7\u8c9d' + ending)
        elif mode == 'slow':
            whole = open(beside, 'rb').read()
            os.unlink(beside)
            with open(file, 'wb') as out:
                out.write(whole[:len(whole) // 2])
                out.flush()
                time.sleep(.8)
                out.write(whole[len(whole) // 2:])
        else:
            os.replace(beside, file)
        if mode == 'twice' and not turn:
            open(file + '.once', 'w').close()
            while os.path.exists(file + '.once'):
                time.sleep(.02)
print('done')
'''


class Folder(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()


class Finding(Folder):
    def app(self, name, version, bundle=photoshop.BUNDLE):
        contents = self.folder / 'Applications' / name / 'Contents'
        contents.mkdir(parents=True)
        (contents / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': bundle, 'CFBundleShortVersionString': version}))
        return contents.parent

    def on_mac(self, listed=''):
        asked = []

        def run(arguments, **_):
            asked.append(arguments)
            if listed is None:
                raise subprocess.TimeoutExpired(arguments, 5)
            return subprocess.CompletedProcess(arguments, 0, listed)
        found = photoshop.find('darwin', roots=(self.folder / 'Applications', self.folder / 'none'), run=run)
        self.assertEqual([arguments[0] for arguments in asked], ['/usr/bin/mdfind'])
        return found

    def test_the_newest_on_a_mac(self):
        self.assertIsNone(self.on_mac())
        self.app('Adobe Photoshop Elements 2030/Adobe Photoshop Elements Editor.app', '30.0', 'com.adobe.PhotoshopElements')
        self.assertIsNone(self.on_mac())
        cs6 = self.app('Adobe Photoshop CS6/Adobe Photoshop CS6.app', '13.0.6')
        self.assertEqual(self.on_mac(None), cs6)                                    # (Spotlight is off)
        self.app('Adobe Photoshop 2024/Adobe Photoshop 2024.app', '25.12')
        newest = self.app('Adobe Photoshop 2026/Adobe Photoshop 2026.app', '27.1.0')
        self.app('Adobe Photoshop (Beta)/Adobe Photoshop (Beta).app', '27.9')
        self.assertEqual(self.on_mac(), newest)
        elsewhere = self.app('../Tools/Adobe Photoshop 2027.app', '28.0')
        trash = self.app('../.Trash/Adobe Photoshop 2028.app', '29.0')
        self.assertEqual(self.on_mac(f'{elsewhere}\n{trash}\n').resolve(), elsewhere.resolve())
        (newest / 'Contents' / 'Info.plist').write_bytes(b'\0 nothing')              # (damaged: not taken, and no error)
        self.assertNotEqual(self.on_mac(), newest)

    def test_the_newest_on_windows(self):
        def program(name):
            path = self.folder / 'Program Files' / 'Adobe' / name / 'Photoshop.exe'
            path.parent.mkdir(parents=True)
            path.touch()
            return path

        def find(*registered):
            return photoshop.find('win32', folders=(self.folder / 'Program Files', None), registered=lambda: registered)
        self.assertIsNone(find((self.folder / 'gone' / 'Photoshop.exe', '180.0')))
        old = program('Adobe Photoshop 2024')
        self.assertEqual(find(), old)
        new = program('Adobe Photoshop 2026')
        program('Adobe Photoshop (Beta)')
        self.assertEqual(find((old, '180.0')), new)
        own = self.folder / 'D' / 'Photoshop'
        own.mkdir(parents=True)
        (own / 'Photoshop.exe').touch()
        self.assertEqual(find((own / 'Photoshop.exe', '200.0')), new)                 # (nothing says that this one is newer)
        with patch.object(photoshop, '_registered', side_effect=OSError):
            self.assertEqual(photoshop.find('win32', folders=(self.folder / 'Program Files',), registered=photoshop._registered), new)
        self.assertIsNone(photoshop.find('linux'))

    def test_what_can_be_started(self):
        for name in ('a.exe', 'a.bat', 'a.cmd', 'a.txt'):
            (self.folder / name).touch()
        self.assertEqual([photoshop.usable(self.folder / name, 'win32') for name in ('a.exe', 'a.bat', 'a.cmd', 'a.txt', 'gone.exe')], [True] + [False] * 4)
        app = self.app('Affinity Photo 2.app', '2.0', 'com.other')
        self.assertTrue(photoshop.usable(app, 'darwin'))
        self.assertFalse(photoshop.usable(self.folder / 'gone.app', 'darwin'))
        self.assertEqual([photoshop.title(name) for name in (None, '', app, 'C/Adobe Photoshop 2026.app', 'x/Photoshop.exe')],
                         ['Photoshop', 'Photoshop', 'Affinity Photo 2', 'Photoshop', 'Photoshop'])

    def test_each_file_is_one_argument_whatever_it_is_called(self):
        names = ['-rf.tif', 'a "b" \'c\'.tif', '初音 ミク -編輯.tif', '$(touch x);&.tif', '--args.tif']
        files = [self.folder / name for name in names]
        for system, program, first in (('darwin', '/A/Adobe Photoshop 2026.app', ['/usr/bin/open', '-a', str(Path('/A/Adobe Photoshop 2026.app'))]),
                                       ('win32', 'C:/P/Photoshop.exe', [str(Path('C:/P/Photoshop.exe'))]), ('linux', '/usr/bin/gimp', [str(Path('/usr/bin/gimp'))])):
            arguments = photoshop.command(Path(program), files, system)
            self.assertEqual(arguments, first + [str(file) for file in files])
            self.assertFalse([one for one in arguments[len(first):] if one.startswith('-')])

    if os.name == 'posix':                          # (a program of one file, which only these systems have)
        def test_a_program_really_gets_them(self):
            program, out = self.folder / 'my editor', self.folder / 'out'
            program.write_text(f'#!/bin/sh\nfor one in "$@"; do printf "%s\\n" "$one" >> "{out}"; done\nenv | grep -c "^QT_\\|^PYTHON" >> "{out}"\necho end >> "{out}"\n')
            program.chmod(0o755)
            files = [self.folder / name for name in ('-n.tif', 'a "b" $HOME `x`.tif', '中 文.tif')]
            with patch.dict(os.environ, {'QT_PLUGIN_PATH': '/mine', 'PYTHONHOME': '/mine'}):
                photoshop.launch(program, files)
            end = monotonic() + 20
            while not (out.exists() and out.read_text().endswith('end\n')) and monotonic() < end:
                sleep(.02)
            self.assertEqual(out.read_text().splitlines(), [*map(str, files), '0', 'end'])

    def test_one_that_does_not_start(self):
        broken = self.folder / 'broken'
        broken.write_bytes(b'\0\0')
        broken.chmod(0o755)
        with self.assertRaisesRegex(ValueError, '^無法啟動「broken」'):
            photoshop.launch(broken, [self.folder / 'a.tif'])


class Names(Folder):
    def test_the_name(self):
        name = lambda source, language='zh-Hant': photoshop.name_for(Path(source), self.folder, language)
        self.assertEqual([name('DSCF0278.RAF', language) for language in ('zh-Hant', 'zh-Hans', 'en')], ['DSCF0278-編輯', 'DSCF0278-编辑', 'DSCF0278-Edit'])
        (self.folder / 'dscf0278-編輯.TIF').touch()                                    # (one name to Windows and macOS)
        self.assertEqual(name('DSCF0278.RAF'), 'DSCF0278-編輯_02')
        (self.folder / 'DSCF0278-編輯_02.tif').touch()
        self.assertEqual(name('DSCF0278.RAF'), 'DSCF0278-編輯_03')
        self.assertEqual(name('DSCF0278-編輯.tif'), 'DSCF0278-編輯_03')                 # (edited again: another one of the same photo)
        self.assertEqual(name('DSCF0278-Edit_04.tif', 'en'), 'DSCF0278-Edit')
        (self.folder / 'IMG_1-Edit.jpg').touch()                                       # (another ending is another file)
        self.assertEqual(name('IMG_1.CR3', 'en'), 'IMG_1-Edit')
        self.assertEqual(name('-編輯.jpg'), '-編輯-編輯')

    def test_which_photo_it_was_made_of(self):
        for stem, photo in (('A-編輯', 'A'), ('A-编辑_02', 'A'), ('A-Edit', 'A'), ('A-edit-2', 'A'), ('A-編輯 拷貝', 'A'), ('A-B-Edit_12', 'A-B'), ('A', None),
                            ('A-Edited', None), ('-Edit', None), ('A編輯', None), ('Credit', None), ('A-Editorial', None)):
            self.assertEqual(photoshop.photo_of(stem), photo, stem)

    def test_behind_the_photo(self):
        paths = lambda *names: tuple(map(Path, names))
        # by name an edited one stands before its photo ('-' comes before '.')
        self.assertEqual(photoshop.beside(paths('a/1-編輯.tif', 'a/1-編輯_02.tif', 'a/1.JPG', 'a/1.RAF', 'a/2.jpg', 'a/3-Edit.tif', 'b/2-Edit.tif')),
                         paths('a/1.JPG', 'a/1.RAF', 'a/1-編輯.tif', 'a/1-編輯_02.tif', 'a/2.jpg', 'a/3-Edit.tif', 'b/2-Edit.tif'))
        self.assertEqual(photoshop.beside(paths('a/IMG_1-Edit.tif', 'a/img_1.cr3', 'a/2.jpg')), paths('a/img_1.cr3', 'a/IMG_1-Edit.tif', 'a/2.jpg'))
        many = [Path(f'a/{number:05d}{ending}') for number in range(3000) for ending in ('-編輯.tif', '.raf')]
        began = monotonic()
        self.assertEqual(photoshop.beside(many)[:3], paths('a/00000.raf', 'a/00000-編輯.tif', 'a/00001.raf'))
        self.assertLess(monotonic() - began, 2)
        self.assertEqual(photoshop.beside(iter(())), ())

    def test_half_a_file_is_not_whole(self):
        path = self.folder / 'a.tif'
        pixels = np.random.default_rng(1).integers(0, 65535, (120, 90, 3), np.uint16)
        for more in ({}, {'compression': 'lzw', 'predictor': True}, {'byteorder': '>'}, {'bigtiff': True}, {'tile': (32, 32)}, {'rowsperstrip': 7}):
            tifffile.imwrite(path, pixels, photometric='rgb', metadata=None, **more)
            data = path.read_bytes()
            self.assertTrue(photoshop.whole(path), more)
            for part in (0, 3, 8, 200, len(data) // 2, len(data) - 1):
                path.write_bytes(data[:part])
                self.assertFalse(photoshop.whole(path), (more, part))
        self.assertFalse(photoshop.whole(self.folder / 'gone.tif'))


class Watching(Folder):
    def setUp(self):
        super().setUp()
        self.source, self.path = self.folder / 'A.RAF', self.folder / 'A-編輯.tif'
        self.source.write_bytes(b'raw')
        self.save(1)
        self.told = []
        self.watch = photoshop.Watch(lambda *event: self.told.append(event), pause=.02, patience=.3)
        self.addCleanup(self.watch.stop)

    def save(self, level, path=None, part=None):
        path = path or self.path
        beside = self.folder / 'ps1.tmp'
        tifffile.imwrite(beside, np.full((30, 40 + level, 3), level, np.uint16), photometric='rgb', metadata=None)
        os.replace(beside, path)

    def until(self, count):
        end = monotonic() + 20
        while len(self.told) < count and monotonic() < end:
            sleep(.005)
        sleep(.15)
        self.assertEqual(len(self.told), count, self.told)

    def test_each_time_it_is_saved(self):
        self.watch.add(self.path, self.source)
        sleep(.2)
        self.assertEqual(self.told, [])                             # handed over, and nothing done to it
        for count in (1, 2):
            self.save(1 + count)
            self.until(count)
        self.assertEqual(self.told, [('saved', self.path, self.source)] * 2)

    def test_nobody_is_kept_from_saving(self):
        """On Windows a file cannot be replaced while anybody has it open, and `os.stat` opens it: the stand-in for Photoshop was
        refused once in many runs of these tests (run 53095202234), and Photoshop would have been."""
        stop, looks = Event(), []

        def look():
            while not stop.is_set():
                looks.append(photoshop._state(self.path))
        looking = Thread(target=look)
        looking.start()
        refused, beside = 0, self.folder / 'ps1.tmp'
        try:
            for size in range(1, 1501):
                beside.write_bytes(bytes(size))
                try:
                    os.replace(beside, self.path)
                except PermissionError:
                    refused += 1
        finally:
            stop.set()
            looking.join()
        self.assertEqual(refused, 0, f'{len(looks)} looks')
        self.assertGreater(len(set(looks)), 20)                     # (they did see the file change)
        there = os.stat(self.path)
        self.assertEqual(photoshop._state(self.path), (there.st_size, there.st_mtime_ns))       # (in the same units, asked either way)
        self.assertIsNone(photoshop._state(self.folder / 'none.tif'))

    def test_saved_before_the_first_look(self):
        self.watch.pause = .2
        self.watch.add(self.path, self.source)
        self.save(2)
        self.until(1)

    def test_not_while_it_is_written(self):
        self.save(9)
        data = self.path.read_bytes()
        self.save(1)
        self.watch.patience = 30
        self.watch.add(self.path, self.source)
        with open(self.path, 'wb') as file:                         # (into the file, slower than the looks)
            for part in range(4):
                file.write(data[part * len(data) // 4:(part + 1) * len(data) // 4])
                file.flush()
                if part < 3:        # (closed at once after the last part: on the Intel Mac host the close set the time of the file anew a
                    sleep(.12)      # look later, which is one more saving, and is told again as each saving is. Run 52795017384.)
                    self.assertEqual(self.told, [], part)
        self.until(1)

    def test_gone_for_a_while(self):
        self.watch.add(self.path, self.source)
        self.path.unlink()
        sleep(.2)
        self.assertEqual(self.told, [])
        self.save(3)
        self.until(1)

    def test_one_that_is_never_whole_is_told_of_in_the_end(self):
        self.watch.add(self.path, self.source)
        self.path.write_bytes(self.path.read_bytes()[:-50])
        self.until(1)

    def test_other_names(self):
        self.watch.add(self.path, self.source)
        self.watch.expect(self.folder / 'A-編輯_02.tif')
        self.save(4, self.folder / 'A-編輯_02.tif')                  # (this program's own next one)
        self.save(4, self.folder / 'A_web.tif')                      # (an export of the photo)
        self.save(4, self.folder / 'B-編輯.tif')
        (self.folder / 'A-編輯.xmp').touch()
        sleep(.3)
        self.assertEqual(self.told, [])
        (self.folder / 'A-編輯.psd').write_bytes(b'8BPS')
        self.until(1)
        other = self.folder / 'A-編輯 拷貝.tif'
        self.save(5, other)
        self.until(2)
        self.save(6, other)
        self.until(3)
        self.assertEqual(self.told, [('foreign', self.folder / 'A-編輯.psd', self.source), *[('saved', other, self.source)] * 2])

    def test_the_folder_goes_away(self):
        inner = self.folder / 'inner'
        inner.mkdir()
        path = inner / 'A-編輯.tif'
        self.save(1, path)
        self.watch.add(path, self.source)
        os.rename(inner, self.folder / 'away')
        sleep(.2)
        self.assertEqual((self.told, self.watch.running), ([], True))
        os.rename(self.folder / 'away', inner)
        self.save(2, path)
        self.until(1)


class Trip(versions32.Window):
    STYLED = False

    def setUp(self):
        super().setUp()
        self.w.photoshop_watch.pause = .05
        self.addCleanup(self.w.photoshop_watch.stop)
        self.settings.setValue(photoshop_window.TOLD, True)
        self.editor = self.folder / 'editor.py'
        self.editor.write_text(EDITOR, encoding='utf-8')
        self.mode, self.started, self.asked = 'swap', [], []
        for name, stand_in in (('find', lambda: Path('/x/Adobe Photoshop 2026.app')), ('launch', self.launch)):
            patched = patch.object(photoshop, name, stand_in)
            patched.start()
            self.addCleanup(patched.stop)

    def launch(self, program, files):
        self.started.append((program, list(files), subprocess.Popen([sys.executable, str(self.editor), self.mode, *map(str, files)], stdout=subprocess.PIPE,
                                                                   stderr=subprocess.STDOUT)))

    def names(self):
        return [shot.path.name for shot in self.w.photos]

    def edited_in(self, mode):
        """The command is given, and the editor has ended."""
        self.mode = mode
        before = len(self.started)
        self.w.photoshop_action.trigger()
        self.until(lambda: len(self.started) > before and self.w.export_job is None, 'started')
        if mode != 'twice':
            self.addCleanup(self.started[-1][2].stdout.close)
            code, said = self.started[-1][2].wait(60), self.started[-1][2].stdout.read().decode('utf-8', 'replace').strip()
            self.assertEqual((code, said.splitlines()[-1:]), (0, ['done']), said)

    def opened(self, path):
        self.until(lambda: self.w.current is not None and self.w.current.path == path and self.w.current.photo is not None and not self.w.preview_running, f'{path} is shown')

    def test_there_and_back(self):
        self.open(3)
        w, shot = self.w, self.w.current
        self.assertEqual((w.photoshop_action.text(), w.photoshop_action.isEnabled()), ('在 Photoshop 編輯…', True))
        w._read_external_settings(shot)
        shot.grade, shot.film, shot.crop = Color(exposure=.4), Film.for_preset(BUILTINS['portra400']), (.1, .1, .8, .7)
        photo = w._snapshot(shot)
        before, history = (encode_state(EditSettings.from_edit(shot)), shot.path.read_bytes(), shot.path.stat().st_mtime_ns), len(w.undo_history)
        said, tell = [], w._message
        w._message = lambda text: (said.append(text), tell(text))
        self.edited_in('swap')
        path = self.photos / 'IMG_0-編輯.tif'
        self.assertEqual(self.started[0][:2], (Path('/x/Adobe Photoshop 2026.app'), [path]))
        self.opened(path)                                           # (it was the photo on screen: now its edited one is)
        self.assertEqual(self.names(), ['IMG_0.jpg', 'IMG_0-編輯.tif', 'IMG_1.jpg', 'IMG_2.jpg'])
        self.assertEqual((encode_state(EditSettings.from_edit(shot)), shot.path.read_bytes(), shot.path.stat().st_mtime_ns), before)
        self.assertEqual(len(w.undo_history), history)
        self.assertFalse(w.current.edited)
        self.assertEqual(encode_state(EditSettings.from_edit(w.current)), encode_state(EditSettings()))
        # what was handed over is what an export writes, and what came back has the red corner on it
        cube, state = as_edited(photo)
        written, = exports.export_photo(photo.source, self.out, 'same', photoshop_window.HANDED, cube, photo.optics, state=state)
        expected = tifffile.imread(written).copy()
        self.assertEqual(expected.dtype, np.uint16)
        expected[:20, :30] = 65535, 0, 0
        np.testing.assert_array_equal(tifffile.imread(path), expected)
        np.testing.assert_array_equal(load_photo(path).image, expected)
        self.assertIn('「IMG_0-編輯.tif」已加入清單，在原照片旁邊', said)
        self.assertEqual([name for name in os.listdir(self.photos) if 'tonerelay' in name or name.endswith('.tmp')], [])

    def test_saved_twice_and_edited_here_in_between(self):
        self.open(2)
        w = self.w
        self.edited_in('twice')
        path = self.photos / 'IMG_0-編輯.tif'
        self.opened(path)
        first = w.current
        self.assertEqual(int(first.photo.image[25, 5, 1] > 30000), int(first.photo.image[25, 60, 1] > 30000))
        w._change_photo('曝光', grade=replace(first.grade, exposure=.5))
        w._save_catalog()
        self.until(lambda: not (w.jobs or w.pending_saves), 'stored')
        offered = []
        w._offer_changed = lambda names: offered.append(set(names))
        Path(str(path) + '.once').unlink()                          # the editor goes on, and saves again
        self.addCleanup(self.started[-1][2].stdout.close)
        self.assertEqual(self.started[-1][2].wait(60), 0)
        self.until(lambda: w.current is not first and w.current.path == path, 'the new one')
        self.opened(path)
        self.assertEqual(tuple(w.current.photo.image[30, 5]), (65535, 0, 0))
        self.assertEqual(self.names(), ['IMG_0.jpg', 'IMG_0-編輯.tif', 'IMG_1.jpg'])
        self.until(lambda: offered, 'the question')                 # what was done here is asked about, neither lost nor put on another picture
        self.assertEqual((offered, w.current.edited), ([{str(path)}], False))

    def test_written_slowly_into_the_file(self):
        self.open()
        self.edited_in('slow')
        path = self.photos / 'IMG_0-編輯.tif'
        self.opened(path)
        self.assertEqual(tuple(self.w.current.photo.image[5, 5]), (65535, 0, 0))
        self.assertEqual(self.w.load_failed, type(self.w.load_failed)())

    def test_closed_without_saving(self):
        self.open()
        self.edited_in('nothing')
        for _ in range(60):
            self.app.processEvents()
            sleep(.01)
        self.assertEqual(self.names(), ['IMG_0.jpg'])
        self.assertTrue((self.photos / 'IMG_0-編輯.tif').is_file())  # (it stays, and the folder shows it: nobody can know that the editor is done)

    def test_saved_under_another_name(self):
        self.open(2)
        self.edited_in('other')
        self.opened(self.photos / 'IMG_0-編輯 拷貝.tif')
        self.assertEqual(self.names(), ['IMG_0.jpg', 'IMG_0-編輯 拷貝.tif', 'IMG_1.jpg'])

    def test_saved_as_a_psd(self):
        self.open()
        said = []
        self.w._alert = lambda title, text: said.append((title, text))
        self.edited_in('psd')
        self.until(lambda: said, 'the message')
        self.assertEqual(said, [('已存成「IMG_0-編輯.psd」', photoshop_window.PSD)])
        self.assertEqual(self.names(), ['IMG_0.jpg'])

    def test_several_at_once_and_a_second_time(self):
        self.open(3)
        self.w.list.selectAll()
        self.w._sync_photo_menu()
        self.edited_in('swap')
        self.assertEqual(len(self.started), 1)
        self.until(lambda: len(self.w.photos) == 6, 'all are back')
        self.assertEqual(self.names(), [name for number in range(3) for name in (f'IMG_{number}.jpg', f'IMG_{number}-編輯.tif')])
        self.w.list.setCurrentRow(0)
        self.w.list.clearSelection()
        self.w.list.item(0).setSelected(True)
        self.edited_in('swap')
        self.until(lambda: len(self.w.photos) == 7, 'one more')
        self.assertEqual(self.names()[:4], ['IMG_0.jpg', 'IMG_0-編輯.tif', 'IMG_0-編輯_02.tif', 'IMG_1.jpg'])

    def test_the_user_looks_at_another_photo_or_another_folder(self):
        self.open(3)
        w = self.w
        w.photoshop_watch.pause = 1.
        self.edited_in('swap')
        w.list.setCurrentRow(2)
        looked_at = w.photos[2]
        self.until(lambda: len(w.photos) == 4, 'back')
        self.assertIs(w.current, looked_at)
        self.edited_in('swap')                                      # (of IMG_2)
        other = self.folder / 'other'
        other.mkdir()
        w.browse_folder(other)
        self.until(lambda: w.folder == other, 'the other folder')
        self.until(lambda: w.status.text() == '「IMG_2-編輯.tif」已儲存，在資料夾「photos」', 'said')
        self.assertEqual(self.names(), [])
        w.browse_folder(self.photos)                                # opened again, also in another session
        self.until(lambda: w.folder == self.photos and len(w.photos) == 5, 'the folder')
        self.assertEqual(self.names(), ['IMG_0.jpg', 'IMG_0-編輯.tif', 'IMG_1.jpg', 'IMG_2.jpg', 'IMG_2-編輯.tif'])

    def test_a_question_is_waited_for(self):
        self.open()
        with patch.object(type(self.w), '_dialog_open', return_value=True) as asked:
            self.edited_in('swap')
            self.until(lambda: asked.call_count, 'it came back')
            self.assertEqual(self.names(), ['IMG_0.jpg'])
        self.until(lambda: len(self.w.photos) == 2, 'after the question')

    # ---- what is asked before ----
    def answers(self, *titles):
        """The buttons with these texts are pressed, one question after the other."""
        titles = list(titles)

        def run(box):
            self.asked.append(box.text())
            title = titles.pop(0)
            next(button for button in box.buttons() if button.text() == title).click()
            return 0
        return patch.object(photoshop_window, 'exec_localized', side_effect=run)

    def test_it_is_explained_once(self):
        self.open()
        self.settings.setValue(photoshop_window.TOLD, False)
        with self.answers('取消'):
            self.w._edit_in_photoshop()
        self.assertEqual((self.started, self.w.export_job, self.settings.value(photoshop_window.TOLD, type=bool)), ([], None, False))
        with self.answers('繼續'):
            self.edited_in('swap')
        self.until(lambda: len(self.w.photos) == 2, 'back')
        self.edited_in('nothing')                                   # (no question any more)

    def test_there_is_no_photoshop(self):
        self.open()
        program = self.folder / ('mine.exe' if os.name == 'nt' else 'mine')
        program.touch()
        program.chmod(program.stat().st_mode | stat.S_IXUSR)
        with patch.object(photoshop, 'find', lambda: None):
            with self.answers('取消'):
                self.w._edit_in_photoshop()
                self.until(lambda: self.asked and self.w.export_job is None, 'asked')
            self.assertEqual(self.started, [])
            with self.answers('選擇程式…'), patch.object(photoshop_window.file_dialogs, 'getOpenFileName', return_value=(str(program), '')):
                self.edited_in('swap')
        self.assertEqual(self.started[0][0], program)
        self.assertEqual(self.settings.value(photoshop_window.PROGRAM), str(program))
        self.w._sync_photo_menu()
        self.assertEqual(self.w.photoshop_action.text(), '在 mine 編輯…')
        self.until(lambda: len(self.w.photos) == 2, 'back')
        program.unlink()                                            # (it was uninstalled: Photoshop is looked for again)
        self.edited_in('nothing')
        self.assertEqual(self.started[1][0], Path('/x/Adobe Photoshop 2026.app'))

    def test_a_folder_that_cannot_be_written(self):
        self.open(2)
        place = self.folder / 'place'
        place.mkdir()
        real = photoshop.writable
        with patch.object(photoshop, 'writable', lambda folder: folder != self.photos and real(folder)):
            with self.answers('取消'):
                self.w._edit_in_photoshop()
                self.until(lambda: self.asked and self.w.export_job is None, 'asked')
            self.assertEqual(self.started, [])
            with self.answers('選擇資料夾…'), patch.object(photoshop_window.file_dialogs, 'getExistingDirectory', return_value=str(place)):
                self.edited_in('swap')
            self.opened(place / 'IMG_0-編輯.tif')
            self.assertEqual(self.names(), ['IMG_0.jpg', 'IMG_0-編輯.tif', 'IMG_1.jpg'])
            self.w.list.setCurrentRow(2)
            self.edited_in('nothing')                               # (the place is known for this session)
        self.assertEqual(sorted(os.listdir(self.photos)), ['IMG_0.jpg', 'IMG_1.jpg'])
        self.assertEqual(len(self.asked), 2)

    def test_what_fails_is_said(self):
        self.open(2)
        self.w.list.selectAll()
        self.w._sync_photo_menu()
        said = []
        self.w._alert = lambda title, text: said.append((title, text))
        (self.photos / 'IMG_1.jpg').write_bytes(b'\xff\xd8 nothing')
        self.edited_in('swap')
        self.assertEqual([path.name for path in self.started[0][1]], ['IMG_0-編輯.tif'])
        self.assertEqual(len(said), 1)
        self.assertIn('IMG_1.jpg', said[0][1])
        self.until(lambda: len(self.w.photos) == 3, 'the other one')
        with patch.object(photoshop, 'launch', side_effect=ValueError('無法啟動「Photoshop」：no')):
            self.w.list.clearSelection()
            self.w.list.setCurrentRow(0)
            self.w._edit_in_photoshop()
            self.until(lambda: len(said) == 2 and self.w.export_job is None, 'said')
        self.assertEqual(said[1], ('無法在 Photoshop 編輯', '無法啟動「Photoshop」：no'))

    def test_the_program_in_the_preferences(self):
        from tone_relay.shortcuts import PreferencesDialog
        dialog = PreferencesDialog(self.w)
        self.addCleanup(dialog.deleteLater)
        row = dialog.editor
        self.assertEqual((row.name.text(), row.usual.isEnabled()), ('自動尋找 Photoshop', False))
        with patch.object(photoshop_window.file_dialogs, 'getOpenFileName', return_value=(sys.executable, '')):
            row._choose()
        self.assertEqual((row.name.text(), row.usual.isEnabled()), (Path(sys.executable).stem, True))
        self.assertEqual(self.settings.value(photoshop_window.PROGRAM, ''), '')
        row.store()
        self.assertEqual(self.settings.value(photoshop_window.PROGRAM), sys.executable)
        row.usual.click()
        row.store()
        self.assertIsNone(photoshop_window.chosen_program(self.settings))
        with patch.object(photoshop_window.file_dialogs, 'getOpenFileName', return_value=(str(self.editor), '')), \
                patch.object(photoshop_window.QMessageBox, 'warning') as warned:
            row._choose()                                           # (no program)
        self.assertEqual((warned.call_count, row.program), (1, None))


if __name__ == '__main__':
    unittest.main()
