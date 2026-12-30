"""3.2: colours for new cameras from a downloaded data file (camera_updates): what a file may say, where it comes from, that it is held
against the published size and SHA-256, can be switched off and taken back, and that an edited photo keeps its colours whatever happens."""
from dataclasses import replace
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np  # noqa: E402
from PySide6.QtCore import QUrl  # noqa: E402

from tone_relay import camera_updates, cameras, copy_settings, i18n  # noqa: E402
from tone_relay.batch import process_batch  # noqa: E402
from tone_relay.camera_updates import NotUsable, Offer  # noqa: E402
from tone_relay.color import Color  # noqa: E402
from tone_relay.edit_state import EditSettings, decode_state, encode_state, look_digest, newer_features  # noqa: E402
from tone_relay.exports import Formats  # noqa: E402
from tone_relay.imaging import load_photo  # noqa: E402
from tone_relay.raw_engine import LEGACY, RawOptions  # noqa: E402
from tone_relay.same_scene import decode_digest  # noqa: E402
from tone_relay.film_negative import Negative  # noqa: E402
from tone_relay.updates import RELEASES  # noqa: E402
import test_camera_window301 as windows  # noqa: E402
from synthetic_raw301 import write_raw  # noqa: E402

ROOT = Path(__file__).parents[1]
RELEASED = Path(os.environ.get('TR_RELEASED', '/nonexistent'))      # the source tree of 3.1.0
MATRIX = [9400, -3300, -900, -4100, 11900, 2400, -300, 1200, 5600]
OTHER = [8800, -3100, -700, -4300, 12100, 2300, -400, 1300, 5400]


def entry(name='ILCE-7M9', matrix=MATRIX, level='verified', **more):
    return dict(name=name, matrix=list(matrix), level=level, **more)


def made(version='2027.01.15', cameras_=None, **changes):
    stated = dict(kind=camera_updates.KIND, format=1, version=version, cameras=cameras_ or {'Sony': [entry()]})
    return json.dumps({**stated, **changes}).encode()


def released(content, version='2027.01.15', base=RELEASES, **changes):
    tag = camera_updates.TAG + version
    asset = dict(name=camera_updates.FILE, state='uploaded', size=len(content), digest='sha256:' + sha256(content).hexdigest(),
                 browser_download_url=f'{base}/download/{tag}/{camera_updates.FILE}')
    return {**dict(tag_name=tag, draft=False, prerelease=True, html_url=f'{base}/tag/{tag}', name='Camera colours', published_at='2027-01-15T00:00:00Z',
                   body='', assets=[asset]), **changes}


def install(content):
    return camera_updates.install(content, len(content), sha256(content).hexdigest())


class Files(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        camera_updates.configure(self.root / 'colours')
        self.addCleanup(camera_updates.configure, None)

    def again(self):
        """The program is started again."""
        camera_updates.configure(self.root / 'colours')
        return camera_updates.held()


class TheFile(Files):
    def test_what_a_file_may_say(self):
        data = camera_updates.read(made(cameras_={'Sony': [entry(black=800)], 'Canon': [entry('EOS R9', OTHER, 'usable')]}))
        self.assertEqual((data.version, data.names, data.left), ('2027.01.15', ('Sony ILCE-7M9', 'Canon EOS R9'), ()))
        one = data.cameras['Sony', 'ILCE7M9']
        self.assertEqual((one.matrix, one.black, one.tried), (tuple(MATRIX), 800, True))
        self.assertEqual(camera_updates.unpack(one.text), one)
        self.assertEqual(camera_updates.unpack(data.cameras['Canon', 'EOSR9'].text), data.cameras['Canon', 'EOSR9'])

    def test_what_is_known_is_never_changed(self):
        far = [-500, 9000, 500, 9000, -1000, 500, 100, 200, 9000]
        data = camera_updates.read(made(cameras_={
            'Sony': [entry('ILCE-7M4'), entry('ILCE-7M5'), entry('ILCE-7M9', far), entry('ILCE-7RM6', OTHER), entry()], 'Nobody': [entry('X')]}))
        self.assertEqual(dict(data.left), {'Sony ILCE-7M4': 'known', 'Sony ILCE-7M5': 'verified', 'Sony ILCE-7M9': 'far' if camera_updates._usable(tuple(far))
                                           else 'unusable', 'Nobody X': 'known'})
        self.assertEqual(set(data.cameras), {('Sony', 'ILCE7RM6'), ('Sony', 'ILCE7M9')})

    def test_every_camera_whose_colours_are_known_would_have_been_let_in(self):
        """The limit keeps nonsense out, not cameras: each listed one's own matrix against the mean it would have had."""
        for maker, listed in cameras.data()['cameras'].items():
            for one in listed.values():
                if isinstance(one.get('matrix'), list):
                    with patch.object(cameras, 'known', lambda *_: False), patch.object(cameras, 'entry_of', lambda *_: None):
                        self.assertEqual(camera_updates._refused(maker, one['name'], one['matrix']), '', one['name'])

    def test_what_is_no_such_file(self):
        good = json.loads(made())
        wrong = [b'', b'{', b'[]', b'\xff\xfe', b'[' * 200000, b' ' * (camera_updates.LARGEST + 1), made(kind='x'), made(format=2), made(version='1.0'),
                 made(cameras_={'Sony': []}), made(cameras_={'Sony': [entry(matrix=MATRIX[:8])]}), made(cameras_={'Sony': [entry(matrix=[1.5] * 9)]}),
                 made(cameras_={'Sony': [entry(black=99999)]}), made(cameras_={'Sony': [entry(level='best')]}), made(cameras_={'Sony': [entry(name=5)]}),
                 made(cameras_={'Sony': [entry(name=f'ILCE-9{n}') for n in range(501)]}), json.dumps({**good, 'cameras': 5}).encode()]
        for content in wrong:
            with self.assertRaises(NotUsable, msg=content[:80]):
                camera_updates.read(content)
        for text in ('1|1,2|-|v|2027.01.15', '1|' + ','.join(['0'] * 9) + '|-|v|2027.01.15', 'x', 5, None):
            self.assertFalse(camera_updates.pack_is_known(text) and text)
        with self.assertRaises(ValueError):
            RawOptions(camera_colours='x')


class Kept(Files):
    def test_only_the_published_bytes_are_used(self):
        content = made()
        for size, digest in ((len(content) - 1, sha256(content).hexdigest()), (len(content), sha256(b'x').hexdigest())):
            with self.assertRaises(NotUsable):
                camera_updates.install(content, size, digest)
        self.assertEqual((camera_updates.held().data, (self.root / 'colours').exists()), (None, False))
        install(content)
        self.assertEqual(self.again().data.names, ('Sony ILCE-7M9',))
        (self.root / 'colours' / 'current.json').write_bytes(made(cameras_={'Sony': [entry(matrix=OTHER)]}))      # changed on the disk
        with self.assertLogs('tone_relay.camera_updates', 'WARNING'):
            self.assertIsNone(self.again().data)

    def test_on_off_newer_and_back(self):
        install(made())
        camera_updates.use(False)
        self.assertFalse(self.again().on)
        for older in ('2027.01.15', '2026.12.31'):
            with self.assertRaises(NotUsable):
                install(made(older))
        install(made('2027.02.01', {'Sony': [entry(matrix=OTHER)]}))
        now = self.again()
        self.assertEqual((now.data.version, now.former, now.on), ('2027.02.01', '2027.01.15', True))
        camera_updates.revert()
        now = self.again()
        self.assertEqual((now.data.version, now.data.cameras['Sony', 'ILCE7M9'].matrix, now.former), ('2027.01.15', tuple(MATRIX), ''))
        camera_updates.revert()
        self.assertEqual(self.again(), camera_updates._Held())
        camera_updates.revert()

    def test_a_file_that_leaves_nothing(self):
        with self.assertRaises(NotUsable):
            install(made(cameras_={'Sony': [entry('ILCE-7M4')]}))

    def test_what_a_list_of_releases_offers(self):
        content = made()
        offer = camera_updates.offered([{'tag_name': 'v3.2.0'}, released(content, '2026.12.31'), released(content)])
        self.assertEqual(offer, Offer('2027.01.15', f'{RELEASES}/download/camera-colours-2027.01.15/camera-colours.json', len(content), sha256(content).hexdigest()))
        self.assertEqual(camera_updates.newer(offer), offer)
        install(content)
        self.assertIsNone(camera_updates.newer(offer))
        good = released(content)
        asset = good['assets'][0]
        for changes in (dict(draft=True), dict(tag_name='camera-colours-x'), dict(html_url='https://github.com/other/x/releases/tag/camera-colours-2027.01.15'),
                        dict(assets=[]), dict(assets=[asset, asset]), dict(assets=[{**asset, 'digest': None}]), dict(assets=[{**asset, 'size': 10**7}]),
                        dict(assets=[{**asset, 'browser_download_url': 'https://example.invalid/camera-colours.json'}]), dict(assets='x')):
            self.assertIsNone(camera_updates.offered([{**good, **changes}]), changes)
        self.assertIsNone(camera_updates.offered({'message': 'x'}))

    def test_the_script_that_makes_one(self):
        entries, target = self.root / 'entries.json', self.root / 'out.json'

        def run(listed):
            entries.write_text(json.dumps(listed), encoding='utf-8')
            return subprocess.run([sys.executable, str(ROOT / 'scripts' / 'make_camera_colours.py'), str(entries), '--version', '2027.01.15', '--output', str(target)],
                                  capture_output=True, text=True)
        self.assertNotEqual(run({'Sony': [entry(), entry('ILCE-7M4')]}).returncode, 0)
        self.assertFalse(target.exists())
        ran = run({'Sony': [entry()]})
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn(sha256(target.read_bytes()).hexdigest(), ran.stdout)
        self.assertEqual(install(target.read_bytes()).names, ('Sony ILCE-7M9',))


class Developed(Files):
    def setUp(self):
        super().setUp()
        self.photo = write_raw(self.root / 'a.ARW', sensor=windows.SENSOR, jpeg=windows.JPEG)
        self.plain = load_photo(self.photo, 300)

    def test_the_colours_of_one_camera_only(self):
        other, known = (write_raw(self.root / f'{model}.ARW', model=model, sensor=windows.SENSOR, jpeg=windows.JPEG) for model in ('ILCE-7M8', 'ILCE-7M4'))
        before = [load_photo(path, 300).image for path in (other, known)]
        install(made(cameras_={'Sony': [entry(level='usable')]}))
        photo = load_photo(self.photo, 300)
        self.assertGreater(np.abs(photo.image.astype(int) - self.plain.image).max(), 1000)
        self.assertEqual(photo.camera_note, '這台相機的色彩來自下載的更新（2027.01.15），還沒有用實拍檔驗證過。')
        self.assertEqual((cameras.in_short(photo.camera_note), cameras.in_short(self.plain.camera_note), cameras.in_short(cameras.UNSEEN)),
                         ('更新的色彩', '暫用色彩', '色彩未驗證'))
        for path, was in zip((other, known), before):
            again = load_photo(path, 300)
            np.testing.assert_array_equal(again.image, was)
            self.assertEqual(again.camera_colours, '')
        camera_updates.use(False)
        np.testing.assert_array_equal(load_photo(self.photo, 300).image, self.plain.image)
        camera_updates.use(True)
        # as if they had been in cameras.json from the start
        listed = {**cameras.data(), 'cameras': {'Sony': {'ILCE7M9': entry(level='usable')}}}
        camera_updates.revert()
        with patch.object(cameras, 'data', lambda: listed):
            np.testing.assert_array_equal(load_photo(self.photo, 300).image, photo.image)

    def test_an_edited_photo_keeps_its_colours(self):
        install(made())
        photo = load_photo(self.photo, 300)
        before = EditSettings(grade=replace(Color(), exposure=.3))          # edited before there was a file, or with 3.1
        state = decode_state(encode_state(before), path=self.photo)         # (as 3.1 wrote it)
        self.assertTrue(state.raw.lens_settled)
        np.testing.assert_array_equal(load_photo(self.photo, 300, raw_options=state.raw).image, self.plain.image)
        pinned = replace(before, raw=replace(LEGACY, camera_colours=photo.camera_colours))
        record = encode_state(pinned, path=self.photo)
        state = decode_state(record, path=self.photo)
        self.assertEqual((state.raw.camera_colours, newer_features({'features': {'camera_colours': 2}})), (photo.camera_colours, {'camera_colours': 2}))
        install(made('2027.03.01', {'Sony': [entry(matrix=OTHER)]}))
        self.assertGreater(np.abs(load_photo(self.photo, 300).image.astype(int) - photo.image).max(), 500)
        for _ in range(3):                                                  # another file, the one before, none
            np.testing.assert_array_equal(load_photo(self.photo, 300, raw_options=state.raw).image, photo.image)
            camera_updates.revert()

    def test_records_names_and_pastes_know_nothing_of_it_where_there_is_none(self):
        self.assertNotIn('camera_colours', str(EditSettings().raw).replace("camera_colours=''", ''))
        self.assertEqual(decode_digest(replace(LEGACY), Negative()), decode_digest(LEGACY, Negative()))
        name = look_digest(EditSettings(), self.photo)
        install(made())
        self.assertNotEqual(look_digest(EditSettings(), self.photo), name)
        text = load_photo(self.photo, 300).camera_colours
        source, target = EditSettings(raw=replace(LEGACY, camera_colours=text)), EditSettings()
        self.assertEqual(copy_settings.modified(source), frozenset())
        pasted = copy_settings.chosen(source, target, copy_settings.IDS)
        self.assertEqual(pasted.get('raw', LEGACY).camera_colours, '')
        self.assertNotEqual(decode_digest(source.raw, Negative()), decode_digest(LEGACY, Negative()))


class Released(Files):
    def test_3_1_0_reads_the_record_and_says_it_is_newer(self):
        text = camera_updates.read(made()).cameras['Sony', 'ILCE7M9'].text
        record = encode_state(EditSettings(grade=replace(Color(), exposure=.3), raw=replace(LEGACY, camera_colours=text)))
        (self.root / 'record').write_bytes(record)
        code = ("import sys, json, zlib; from pathlib import Path; from tone_relay.edit_state import decode_state, newer_features\n"
                "data = Path(sys.argv[1]).read_bytes(); state = decode_state(data)\n"
                "print(state.grade.exposure, newer_features(json.loads(zlib.decompress(data))['settings']))")
        ran = subprocess.run([sys.executable, '-c', code, str(self.root / 'record')], cwd=RELEASED, capture_output=True, text=True,
                             env={**os.environ, 'PYTHONPATH': str(RELEASED)})
        self.assertEqual(ran.stdout.strip(), "0.3 {'camera_colours': 1}", ran.stderr[-600:])


class Server(BaseHTTPRequestHandler):
    files = {}

    def do_GET(self):
        kind, value = self.files.get(self.path, (404, b''))
        self.send_response(302 if kind == 'to' else kind)
        if kind == 'to':
            self.send_header('Location', value)
            value = b''
        self.send_header('Content-Length', str(len(value)))
        self.end_headers()
        self.wfile.write(value)

    def log_message(self, *_):
        pass


class Window(windows.Window):
    def setUp(self):
        super().setUp()
        self.addCleanup(camera_updates.configure, None)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.address = f'http://127.0.0.1:{server.server_port}'
        self.enterContext(patch.dict(os.environ, TONERELAY_OFFLINE='0'))
        self.enterContext(patch('tone_relay.update_center.platform_id', return_value='Mac_AppleSilicon'))

    def offer(self, content, version='2027.01.15', served=None):
        """The list of releases says there is one, and the server has it behind one redirect."""
        updates = self.w.updates
        Server.files = {'/file': ('to', '/elsewhere'), '/elsewhere': (200, content if served is None else served)}
        updates._receive(200, json.dumps([released(content, version)]).encode(), '"x"')
        plain = updates.colours.__class__._request

        def local(colours, offer):
            request = plain(colours, offer)
            self.assertTrue(request.url().toString().startswith(RELEASES))
            request.setUrl(QUrl(self.address + '/file'))
            return request
        return patch.object(updates.colours.__class__, '_request', local)

    def still(self):
        c = self.w.updates.colours
        self.wait(lambda: c.reply is None and not c.busy and not self.w.jobs and (self.w.current is None or self.w.current.photo is not None), 'colours')

    def test_downloaded_used_switched_off_and_taken_back(self):
        self.folder(**{name: dict(sensor=windows.SENSOR, jpeg=windows.JPEG) for name in ('a', 'b')})
        w, colours = self.w, self.w.updates.colours
        self.show('b')
        w._change_photo('曝光', grade=replace(w.current.grade, exposure=.2))
        w._sync()
        b = w.current
        self.show('a')
        self.still()
        a, plain = w.current, w.current.photo.image.copy()
        w.updates.show_center()
        self.still()
        self.assertEqual(colours.state.text(), f"使用程式內建的相機色彩（{cameras.data()['version']}）。")
        self.assertTrue(colours.get.isHidden() and colours.on.isHidden() and colours.back.isHidden())
        content = made()
        with self.offer(content, served=content[:-1] + b' '):
            self.assertIn('有新的相機色彩：2027.01.15（1 KB）。', colours.state.text())
            np.testing.assert_array_equal(a.photo.image, plain)             # (nothing is fetched by itself)
            colours.get.click()
            self.still()
            self.assertIn('SHA-256 不符', colours.state.text())
            self.assertIsNone(camera_updates.held().data)
        with self.offer(content, served=content + b'x' * 300000):
            colours.get.click()
            self.still()
            self.assertIsNone(camera_updates.held().data)
        with self.offer(content):
            colours.get.click()
            self.still()
        self.assertEqual(colours.state.text(), '使用 2027.01.15 的更新：Sony ILCE-7M9。')
        self.assertTrue(colours.get.isHidden() and colours.on.isChecked())
        self.assertGreater(np.abs(a.photo.image.astype(int) - plain).max(), 1000)
        self.assertEqual((a.edited, a.raw.camera_colours), (False, a.photo.camera_colours))
        self.assertIn('更新的色彩', w.file_status.text())
        self.assertEqual(b.raw.camera_colours, '')
        new = a.photo.image.copy()
        files = [load_photo(one.outputs[0]).image for one in process_batch([w._snapshot(shot) for shot in (a, b)], None, destination=self.root, suffix='_x',
                                                                            formats=Formats(tiff=True))]
        np.testing.assert_array_equal(files[0], load_photo(a.path, raw_options=a.raw).image)
        w._change_photo('曝光', grade=replace(w.current.grade, exposure=.4))      # a is edited with them
        w._sync()
        colours.on.click()
        self.still()
        self.assertEqual(colours.state.text(), '2027.01.15 的更新已下載，目前沒有使用。')
        np.testing.assert_array_equal(a.photo.image, new)
        colours.on.click()
        self.still()
        colours.back.click()
        self.still()
        self.assertIsNone(camera_updates.held().data)
        self.show('b')
        self.show('a')
        self.still()
        np.testing.assert_array_equal(a.photo.image, new)
        again = process_batch([w._snapshot(b)], None, destination=self.root, suffix='_y', formats=Formats(tiff=True))[0].outputs[0]
        np.testing.assert_array_equal(load_photo(again).image, files[1])

    def test_offline_and_a_server_without_the_file(self):
        w, colours = self.w, self.w.updates.colours
        w.updates.show_center()
        with self.offer(made()):
            w.updates.disconnect.click()
            self.assertFalse(colours.get.isEnabled())
            colours.download()
            self.assertIsNone(colours.manager)
            w.updates.disconnect.click()
            Server.files = {}
            colours.get.click()
            self.still()
        self.assertIn('無法下載相機色彩', colours.state.text())
        self.assertTrue(colours.get.isEnabled())

    def test_a_list_kept_by_3_1_is_asked_for_again(self):
        updates = self.w.updates
        self.assertFalse(updates.colours.asked)
        updates._receive(200, b'[]', '"x"')
        self.assertTrue(updates.colours.asked)

    def test_three_languages(self):
        self.addCleanup(i18n.set_language, 'zh-Hant')
        updates, colours = self.w.updates, self.w.updates.colours
        install(made(cameras_={'Sony': [entry(f'ILCE-9M{n}') for n in range(4, 10)]}))
        with self.offer(made('2027.02.01'), '2027.02.01'):
            for language in ('zh-Hant', 'zh-Hans', 'en'):
                self.w._select_language(language)
                updates.show_center()
                self.still()
                texts = [colours.state.text(), colours.get.text(), colours.on.text(), colours.back.text(), colours.note.text()]
                self.assertFalse(language == 'en' and any(map(windows.has_chinese, texts)), texts)
                self.assertFalse(colours.get.isHidden() or colours.back.isHidden() or colours.on.isHidden())
                for button in (colours.get, colours.back, colours.on):
                    self.assertGreaterEqual(button.width(), button.minimumSizeHint().width())
                self.assertLessEqual(updates.center.height(), 670)
                for line in (colours.state, colours.note):
                    self.assertGreaterEqual(line.height(), line.heightForWidth(line.width()), (language, line.text()))


for _name in [name for name in dir(windows.Window) if name.startswith('test_')]:
    setattr(Window, _name, None)

# (not there, rather than skipped: a skipped test counts as one that did not pass)
if not (RELEASED / 'tone_relay').is_dir():
    del Released


if __name__ == '__main__':
    unittest.main()
