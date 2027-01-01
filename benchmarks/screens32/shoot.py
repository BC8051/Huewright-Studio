"""The pictures of the README: the window of this version in one language, with photos that anybody may use.

    python shoot.py <out> <zh-Hant|zh-Hans|en> <kodak> <raw> [scene ...]

`kodak`: kodim01.png … kodim24.png (the Kodak test pictures, released for unrestricted use). `raw`: the public-domain RAW samples of
scripts/fetch_raw_qa.py and scripts/fetch_new_cameras.py. The depth model and the others of a full package must be in tone_relay/assets/models.
Everything is made by the program itself; nothing is painted over afterwards. Each scene is one function and leaves the window as it
found it. Without a scene all of them are made."""
from dataclasses import replace
import os
from pathlib import Path
import faulthandler
import shutil
import sys
import time
import traceback

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.update(TONERELAY_PREFETCH='0', TONERELAY_OFFLINE='1')
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT)]

from PIL import Image                                           # noqa: E402
from PySide6.QtCore import QSettings, QTimer, Qt                # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMessageBox       # noqa: E402

SIZE = 1600, 1000
KODAK = {'barn': 22, 'chalet': 24, 'forest-stream': 13, 'harbor': 11, 'hibiscus': 7, 'island': 16, 'lighthouse': 21, 'parrots': 23,
         'portrait': 4, 'old-town': 8}
RAW = {'red-rocks.RAF': 'X-T30III.RAF', 'rooftops.RAF': 'X-T5.RAF', 'garden.CR3': 'R6III-CRAW.CR3', 'playground.ORF': 'OM-3.ORF'}
SCENES = {}


def scene(number):
    def kept(function):
        SCENES[function.__name__] = f'{number:02}-{function.__name__.replace("_", "-")}', function
        return function
    return kept


class Stage:
    def __init__(self, out, language, kodak, raw):
        from tone_relay import desktop
        self.out, self.language = Path(out), language
        self.out.mkdir(parents=True, exist_ok=True)
        self.root = self.out.parent / f'.{language}'
        shutil.rmtree(self.root, ignore_errors=True)
        self.photos, self.data = self.root / 'Travel', self.root / 'data'
        self.photos.mkdir(parents=True)
        self.data.mkdir()
        for name, number in KODAK.items():
            picture = Image.open(Path(kodak) / f'kodim{number:02}.png').convert('RGB')
            w, h = picture.size
            picture = picture.crop((8, 8, w - 8, h - 8))        # (they have a dark frame of some pixels)
            picture.resize((picture.width * 2, picture.height * 2), Image.Resampling.LANCZOS).save(self.photos / f'{name}.jpg', quality=95, subsampling=0)
        for name, source in RAW.items():
            shutil.copyfile(Path(raw) / source, self.photos / name)
        self.app = desktop.Application([])
        self.app.setQuitOnLastWindowClosed(False)
        self.app.setStyle('Fusion')                     # (as `desktop.main` does)
        self.app.setStyleSheet(desktop.STYLE + desktop.WORKSPACE_STYLE + desktop.WORKSPACE_MODE_STYLE)
        self.said = []
        settings = QSettings(str(self.data / 'preferences.ini'), QSettings.Format.IniFormat)
        settings.setValue('ui_language', language)
        settings.setValue('output_folder', str(self.root / 'Huewright'))
        self.w = desktop.MainWindow(settings=settings, data_dir=self.data)
        self.w._alert = lambda title, text: self.said.append(f'{title}: {text}')
        self.w.resize(*SIZE)
        self.w.show()
        self.pump(.5)
        self.w.browse_folder(self.photos)
        self.wait(lambda: len(self.w.photos) == len(KODAK) + len(RAW) and self.w.gallery_open)
        self.idle()

    # ---- waiting
    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.004)

    def wait(self, ready, seconds=100):
        end = time.monotonic() + seconds
        while not ready():
            self.app.processEvents()
            time.sleep(.004)
            assert time.monotonic() < end, 'timeout'

    def idle(self):
        w = self.w
        calm = lambda: (not w.jobs and not w.loading and not w.preview_running and not w.preview_timer.isActive() and not w.live_running and not w.detecting      # noqa: E731
                        and not w.pending_saves and (w.current is None or w.gallery_open or w.last_preview == w.preview_revision))
        for _ in range(3):
            self.wait(calm)
            self.pump(.3)

    # ---- the window
    def show(self, name):
        w = self.w
        if w.compare.on:
            w.compare.leave()
        if w.gallery_open:
            w._set_gallery(False)
        w.list.clearSelection()
        w.list.setCurrentRow(next(row for row, shot in enumerate(w.photos) if shot.title == name))
        self.pump(.2)
        self.idle()
        return w.current

    def change(self, **values):
        self.w._change_photo('README', **values)
        self.w._sync()
        self.w._queue_preview(1)
        self.idle()

    def plain(self):
        """The photo without edits again."""
        from tone_relay.edit_state import EditSettings
        self.change(**{name: value for name, value in EditSettings().changes().items() if name != 'lens_kept'})

    def open(self, name):
        if name in ('edit', 'crop', 'presets', 'match', 'portrait', 'remove', 'mask', 'optics', 'blur', 'rays'):
            if self.w.rail_tool != name or not self.w.editor_action.isChecked():
                self.w._rail_tool(name)
            page = self.w.pages.currentWidget()
            if hasattr(page, 'verticalScrollBar'):
                page.verticalScrollBar().setValue(0)
        else:
            self.w._open_tool(name)
        self.pump(.4)
        self.idle()

    def compare(self, on):
        """Before and after in one picture, with the line between them."""
        self.w._view_chosen(2 if on else 1)
        self.pump(.3)

    def to(self, widget, above=0):
        """The panel scrolled so that `widget` is `above` pixels below its top."""
        from PySide6.QtCore import QPoint
        page = self.w.pages.currentWidget()
        self.pump(.1)
        bar = page.verticalScrollBar()
        bar.setValue(widget.mapTo(page.widget(), QPoint(0, 0)).y() - above)
        self.pump(.2)

    def grab(self, widget, number):
        focus = QApplication.focusWidget()
        if focus is not None:
            focus.clearFocus()
        self.pump(.3)
        target = self.out / f'{number}.jpg'
        picture = widget.grab().toImage()
        picture.save(str(self.out / f'{number}.png'))
        with Image.open(self.out / f'{number}.png') as image:
            image.convert('RGB').save(target, quality=86, optimize=True, progressive=True, subsampling=0)
        (self.out / f'{number}.png').unlink()
        print(number, picture.width(), picture.height(), target.stat().st_size // 1024, 'KB', flush=True)

    def dialog(self, begin, number, prepare=lambda dialog: None):
        """`begin()` opens a dialog of its own event loop; it is shown, and put away again."""
        trouble = []

        def taken():
            dialog = QApplication.activeModalWidget()
            try:
                assert dialog is not None, 'no dialog'
                prepare(dialog)
                self.grab(dialog, number)
            except Exception as error:
                trouble.append(error)
                traceback.print_exc()
            finally:
                if dialog is not None:
                    dialog.reject()
        QTimer.singleShot(1200, taken)
        begin()
        if trouble:
            raise trouble[0]


# ---- the scenes ---------------------------------------------------------------------------------------------------------------------

@scene(2)
def edit(s, number):
    shot = s.show('chalet.jpg')
    s.change(grade=replace(shot.grade, exposure=.3, contrast=.1, highlights=-.45, shadows=.3, vibrance=.18))
    s.open('edit')
    s.grab(s.w, number)


@scene(3)
def raw_detail(s, number):
    s.show('red-rocks.RAF')
    s.open('edit')
    s.w._open_fine('detail')
    s.idle()
    s.to(s.w.fine_folds['detail'].header, 10)
    s.grab(s.w, number)


@scene(4)
def crop(s, number):
    from tone_relay.geometry import Geometry
    s.show('old-town.jpg')
    s.open('crop')
    s.change(geometry=Geometry(angle=-1.5), crop=(.06, .07, .95, .95))
    s.grab(s.w, number)
    s.open('edit')
    s.plain()


@scene(5)
def presets(s, number):
    s.show('hibiscus.jpg')
    s.open('presets')
    s.pump(6)
    s.idle()
    s.grab(s.w, number)
    s.open('edit')


@scene(6)
def match(s, number):
    w = s.w
    s.show('forest-stream.jpg')
    s.open('match')
    w._load_reference(s.photos / 'barn.jpg')
    s.idle()
    w.mode_combo.setCurrentIndex(w.mode_combo.findData('distribution'))
    w._match()
    s.idle()
    s.compare(True)
    s.grab(w, number)
    s.compare(False)
    s.open('edit')


@scene(7)
def lens_blur(s, number):
    w = s.w
    shot = s.show('parrots.jpg')
    s.open('blur')
    from tone_relay.lens_blur import LensBlur
    s.change(optics=replace(shot.optics, lens=LensBlur(enabled=True, amount=.65, renderer=2, auto_focus=2)))
    s.pump(2)
    s.idle()
    s.grab(w, number)
    s.open('edit')
    s.plain()


@scene(8)
def creative_rays(s, number):
    from tone_relay.creative_rays import new_edit
    shot = s.show('forest-stream.jpg')
    s.open('rays')
    s.change(optics=replace(shot.optics, rays=new_edit('forest', 'dramatic')))
    s.pump(4)
    s.idle()
    s.grab(s.w, number)
    s.open('edit')
    s.plain()


@scene(9)
def export(s, number):
    s.show('chalet.jpg')

    def prepare(dialog):
        for row in range(dialog.panel.list.count()):
            dialog.panel.list.item(row).setCheckState(Qt.CheckState.Checked)
        dialog.folder.setText('~/Pictures/Huewright')
        s.pump(1)
    s.dialog(s.w._export, number, prepare)


@scene(10)
def side_by_side(s, number):
    """A photo and its virtual copy, which has another look (after `steps`, which makes the copy)."""
    w = s.w
    copy = next(shot for shot in w.photos if shot.title.startswith('barn.jpg') and shot.title != 'barn.jpg')
    s.show(copy.title)
    s.change(grade=replace(copy.grade, warmth=-.1, saturation=-1., contrast=.25))
    w._set_gallery(True)
    w.list.clearSelection()
    for row, shot in enumerate(w.photos):
        if shot.title.startswith('barn.jpg'):
            w.list.item(row).setSelected(True)
    w.compare.enter()
    s.pump(4)
    s.idle()
    s.grab(w, number)
    w.compare.leave()
    s.pump(.5)


@scene(11)
def import_card(s, number):
    from tone_relay import card_import_dialog
    from tone_relay.card_import import Card
    card = s.root / 'card'
    folder = card / 'DCIM' / '101_FUJI'
    folder.mkdir(parents=True)
    taken = time.mktime((2026, 12, 20, 15, 20, 0, 0, 0, -1))
    for i, name in enumerate(('barn', 'chalet', 'forest-stream', 'harbor', 'hibiscus', 'island', 'lighthouse', 'old-town', 'parrots')):
        shutil.copyfile(s.photos / f'{name}.jpg', folder / f'DSCF{2101 + i}.JPG')
        os.utime(folder / f'DSCF{2101 + i}.JPG', (taken + 40 * i,) * 2)
    (folder / 'DSCF2110.MOV').write_bytes(b'0')
    former = card_import_dialog.cards, card_import_dialog.same_disk
    # (the card and the disk for the second copy are folders here; the window shows them as the disks they would be)
    card_import_dialog.cards, card_import_dialog.same_disk = lambda: [Card(card, 'FUJIFILM', True)], lambda _choice: False
    center = s.w.card_import
    center.open()
    dialog = center.dialog
    for place, field in (('Photos', dialog.target), ('Backup', dialog.second)):
        (s.root / place).mkdir()
        field.setText(str(s.root / place))
    dialog.backup.setChecked(True)
    dialog.role_text.setText({'en': 'Trip'}.get(s.language, '旅行'))
    center.changed()
    s.pump(1)
    s.wait(lambda: not center.timer.isActive() and not center.reading and not s.w.jobs)
    for name, field in (('~/Pictures/Photos', dialog.target), ('/Volumes/Backup/Photos', dialog.second)):
        field.setText(name)                 # (only what the fields show; nothing is imported)
        field.setCursorPosition(0)
    s.pump(.1)
    s.grab(dialog, number)
    center.put_away()
    card_import_dialog.cards, card_import_dialog.same_disk = former
    s.pump(.5)


@scene(12)
def client(s, number):
    """The page the client gets, as the program makes it, in a browser of its own."""
    from tone_relay.client_proof import Options, SIZES
    from tone_relay.client_proof_dialog import number_tile
    w, told = s.w, []
    s.show('barn.jpg')
    w._set_gallery(True)
    shots = [shot for shot in w.photos if shot.title in ('chalet.jpg', 'forest-stream.jpg', 'harbor.jpg', 'hibiscus.jpg', 'island.jpg', 'lighthouse.jpg',
                                                          'old-town.jpg', 'parrots.jpg', 'red-rocks.RAF')]
    folder = s.root / 'client'
    folder.mkdir()
    w.client_proof._tell = lambda made, _options: told.append(made.page)
    w.client_proof._run(tuple(shots), Options({'en': 'Weekend trip'}.get(s.language, '週末小旅行' if s.language == 'zh-Hant' else '周末小旅行'), s.language,
                                              SIZES['medium'] if 'medium' in SIZES else sorted(SIZES.values())[1], True, False, None, number_tile), folder)
    s.wait(lambda: told)
    s.idle()
    shutil.copyfile(told[0], s.out / f'{number}.html')          # (client_page.py takes its picture, and removes it)
    print('   page', told[0].stat().st_size // 1024, 'KB')


@scene(13)
def collage(s, number):
    w = s.w
    s.show('barn.jpg')
    w._set_gallery(True)
    w.list.clearSelection()
    for row, shot in enumerate(w.photos):
        if shot.title in ('barn.jpg', 'hibiscus.jpg', 'lighthouse.jpg', 'parrots.jpg'):
            w.list.item(row).setSelected(True)
    s.pump(.3)

    def prepare(dialog):
        dialog.folder.setText('~/Pictures/Huewright')
        s.pump(3)
    s.dialog(w._make_collage, number, prepare)
    w.list.clearSelection()


@scene(0)
def steps(s, number):
    """Snapshots and steps beside the photo, and a virtual copy of it in the list. The first: the list begins with what is done here."""
    w = s.w
    words = {'zh-Hant': ('自然', '暖色調'), 'zh-Hans': ('自然', '暖色调'), 'en': ('Natural', 'Warm')}[s.language]
    s.show('barn.jpg')

    def moved(*changes):
        for title, values in changes:
            w._change_photo(title, grade=replace(w.current.grade, **values))
        w._sync()
        w._queue_preview(1)
        s.idle()
    moved(('曝光度', dict(exposure=.25)), ('亮部', dict(highlights=-.35)), ('陰影', dict(shadows=.3)))
    w._show_side_steps()
    w._ask_name = lambda *_: words[0]
    w._make_snapshot()
    s.idle()
    moved(('暖度偏移', dict(warmth=.35)), ('細節飽和度', dict(vibrance=.25)))
    w._ask_name = lambda *_: words[1]
    w._make_snapshot()
    s.idle()
    w._tell_copies = lambda *_: None            # (what it says once, the first time)
    w._make_copies()
    s.idle()
    s.show('barn.jpg')
    s.open('edit')
    s.grab(w, '14-steps')
    w._show_side('steps', False)
    s.pump(.3)


@scene(19)
def grid(s, number):
    """Albums, sorting and the filters under the grid. The last: the photos show what was done to them."""
    w = s.w
    words = {'zh-Hant': ('最愛', '海邊', '交件 12 月'), 'zh-Hans': ('最爱', '海边', '交件 12 月'), 'en': ('Favorites', 'Seaside', 'December delivery')}[s.language]
    s.show('barn.jpg')
    w._set_gallery(True)
    for name, members in zip(words, (('barn.jpg', 'chalet.jpg', 'parrots.jpg', 'red-rocks.RAF'), ('harbor.jpg', 'island.jpg', 'lighthouse.jpg'),
                                     ('chalet.jpg', 'hibiscus.jpg'))):
        made = w.catalog.add_album(name)
        w.catalog.put_in_album(getattr(made, 'id', made), [(shot.path, shot.signature) for shot in w.photos if shot.title in members])
    w._read_albums()
    s.idle()
    for mark, members in ((dict(rating=5), ('barn.jpg', 'red-rocks.RAF')), (dict(rating=4), ('chalet.jpg', 'parrots.jpg')),
                          (dict(flag=1), ('red-rocks.RAF', 'lighthouse.jpg'))):
        w.list.clearSelection()
        for row, shot in enumerate(w.photos):
            if shot.title in members:
                w.list.item(row).setSelected(True)
        w._set_photo_mark(**mark)
    w.list.clearSelection()
    w.list.setCurrentRow(0)
    w._show_albums()
    s.open('edit')
    s.idle()
    s.grab(w, '01-grid')
    w._show_side('albums', False)
    s.pump(.3)


@scene(15)
def sky(s, number):
    w = s.w
    s.show('red-rocks.RAF')
    s.open('sky')
    w.sky_panel.add_file(str(s.photos / 'island.jpg'))
    s.pump(1)
    s.idle()
    s.to(w.sky_panel.header, 10)
    s.compare(True)
    s.grab(w, number)
    s.compare(False)
    s.open('edit')
    s.plain()


@scene(16)
def snow(s, number):
    w = s.w
    s.show('old-town.jpg')
    s.open('scene_effects')
    w.effects_panel._chosen(2)
    s.change(optics=replace(w.current.optics, scene_effects=replace(w.current.optics.scene_effects, amount=.85, size=1.3, seed=7)))
    s.pump(1)
    s.idle()
    s.to(w.effects_panel.header, 10)
    s.grab(w, number)
    s.open('edit')
    s.plain()


@scene(17)
def soft_filters(s, number):
    """The window with one of them, and a sheet of all three beside the photo without any: the same for every language."""
    import numpy as np
    w = s.w
    shot = s.show('lighthouse.jpg')
    s.open('optics')
    parts = []
    for mode in ('', 'mist_blue', 'mist_orange', 'mist_green'):
        s.change(optics=replace(shot.optics, diffusion_mode=mode or 'black_mist', diffusion_amount=.5 if mode else 0., glow_model=2))
        frame = w.preview_pixels
        frame = (frame >> 8).astype(np.uint8) if frame.dtype == np.uint16 else frame
        picture = Image.fromarray(np.ascontiguousarray(frame[..., :3]))
        parts.append(picture.resize((780, round(780 * picture.height / picture.width)), Image.Resampling.LANCZOS))
        if mode == 'mist_blue':
            s.to(w.diffusion_mode, 420)
            s.compare(True)
            s.grab(w, number)
            s.compare(False)
    wide, high = parts[0].size
    sheet = Image.new('RGB', (2 * wide + 12, 2 * high + 12), '#1a1b1d')
    for i, part in enumerate(parts):
        sheet.paste(part, (i % 2 * (wide + 12), i // 2 * (high + 12)))
    sheet.save(s.out / f'{number}-sheet.jpg', quality=88, optimize=True, progressive=True)
    s.open('edit')
    s.plain()


@scene(18)
def portrait(s, number):
    w = s.w
    shot = s.show('portrait.jpg')
    s.open('portrait')
    w.portrait_tabs.button(1).click()
    w.eye_look_fold.set_expanded(True)
    s.change(portrait=replace(shot.portrait, smooth=.25, eye_shadow=.6, eye_liner=.55, eye_lashes=.5, face_form=.45))
    w._request_detection()
    s.pump(2)
    s.idle()
    s.to(w.eye_look_fold.header, 260)
    s.compare(True)
    s.grab(w, number)
    s.compare(False)
    s.open('edit')
    s.plain()


def main(out, language, kodak, raw, *wanted):
    stage = Stage(out, language, kodak, raw)
    wrong = 0
    for name, (number, function) in sorted(SCENES.items(), key=lambda item: item[1][0]):
        if wanted and name not in wanted:
            continue
        began = time.monotonic()
        faulthandler.dump_traceback_later(150, exit=True)          # (a dialog that nobody answers)
        try:
            function(stage, number)
        except Exception:
            wrong += 1
            traceback.print_exc()
        print('   ', name, f'{time.monotonic() - began:.0f} s', flush=True)
    for text in dict.fromkeys(stage.said):
        print('said:', text[:300])
    shutil.rmtree(stage.root, ignore_errors=True)
    sys.stdout.flush()
    os._exit(bool(wrong))


if __name__ == '__main__':
    main(*sys.argv[1:])
