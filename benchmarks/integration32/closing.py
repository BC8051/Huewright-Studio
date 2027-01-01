"""The window is closed while each kind of work is under way: `python closing.py [KIND...]`. For every kind and every answer to the
question (stop, wait, cancel): whether it closes, how long that takes, what was asked, that the last edit is stored, that the originals
are as they were and that no half-written file is left."""
import hashlib
from pathlib import Path
import shutil
import sys
from tempfile import mkdtemp
from time import monotonic
import os

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rig as rigs  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402
from tone_relay import exports  # noqa: E402
from tone_relay.edit_state import EditStore  # noqa: E402

RAW = os.environ.get('RAW', '')
replace = rigs.desktop.replace


def accept(front):
    """Goes on with whatever is asked, as with the button that begins the work."""
    if isinstance(front, QMessageBox):
        (front.defaultButton() or front.buttons()[0]).click()
    elif hasattr(front, 'start') and hasattr(front, 'folder') and hasattr(front, 'title'):      # (the page for a client)
        front.folder.setText(str(out)), front.sync(), front.start.click()
    elif hasattr(front, 'check'):
        front.check()
        if front.isVisible():
            front.reject()
    elif hasattr(front, 'groups'):
        front.accept()
    elif isinstance(front, QDialog) and front.metaObject().className() == 'BatchActivity':
        return
    else:
        front.accept()


def choose(w, *rows):
    w._show_single()
    w.list.setCurrentRow(rows[0], rigs.desktop.QItemSelectionModel.SelectionFlag.ClearAndSelect)
    for row in rows[1:]:
        w.photos[row].entry.setSelected(True)
    rig.quiet(90)


def heal(w):
    from tone_relay.retouch import Stroke
    choose(w, 1)
    w._change_page(2)
    w.portrait_tabs.button(3).click()
    w.brush_picker.setCurrentIndex(next(i for i, b in enumerate(rigs.desktop.BRUSHES) if b[1] == 'ai_remove'))
    w._brush_selected()
    w._add_stroke([(.3, .3), (.35, .35), (.4, .3)])


def pick_card(w, folder):
    w.card_import._add_folder(str(folder))
    w.card_import.dialog.source.setCurrentIndex(w.card_import.dialog.source.findData(str(folder)))
    w.card_import._ask_card()


def imported(w):
    w.settings.setValue('card_import/target', str(out))
    w.card_import.open()
    rig.turn(.2)
    w.card_import.dialog.again.setChecked(True)         # (all of them again, also what the answer before has imported)
    pick_card(w, rig.top / 'card')
    rig.wait(lambda: w.card_import.dialog.start_button.isEnabled(), 'the plan', 60)
    w.card_import.start()


def parts(w):
    # (drawn once more as in the file only where the photo is larger than its preview)
    choose(w, next(row for row, shot in enumerate(w.photos) if shot.path.name == 'A_large.jpg'))
    w._load_reference(rigs.ROOT / 'tone_relay/assets/demo_reference.jpg')
    rig.quiet(90)
    w._change_page(0)
    w.region_row.group.button(3).click() if hasattr(w, 'region_row') else None
    w.match_button.click()
    rig.wait(lambda: not w.matching, 'the match')
    rig.wait(lambda: any('as_the_file' in str(getattr(t[0].work, '__qualname__', '')) or 'arts' in str(getattr(t[0].work, '__qualname__', '')) for t in w.jobs.values()) or w.parts_shown is not None, 'parts at file quality', 40)


def facts(w):
    for path in (rig.top / 'data' / 'facts').glob('*'):
        path.unlink()
    w.browse_folder(rig.top / 'many')
    rig.wait(lambda: w.folder == rig.top / 'many', 'many')
    w._sort_chosen('taken')


KINDS = {
    'export': lambda w: (choose(w, len(w.photos) - 1), w._export()),
    'batch': lambda w: (choose(w, *range(8)), w._export_batch(only_selected=True)),
    'repair': heal,
    'card import': imported,
    'client page': lambda w: w.client_proof.make(),
    'camera data': facts,
    'parts': parts,
    'groups': lambda w: w.groups.set_on(True),
    'eyes': lambda w: (w._set_gallery(True), w.eyes.toggle()),
    'photoshop': lambda w: (choose(w, 0, 1, 2), w.photoshop_action.trigger()),
    'collage': lambda w: (choose(w, 0, 1, 2), w.collage_action.trigger()),
    'template': lambda w: (choose(w, 0), w._save_template()),
    'paste, even faces': lambda w: (choose(w, 0), w._set_even(True), w._copy_photo_settings(), choose(w, 1, 2, 4), w._paste_photo_settings()),
    'side by side': lambda w: (choose(w, len(w.photos) - 1), w.compare.enter()),
    'sky': lambda w: (choose(w, 4), w.sky_panel.add_file(str(rig.top / 'sky.jpg'))),
    'nothing': lambda w: choose(w, 0),
}
top = Path(mkdtemp(prefix='closing-')).resolve()
rig = rigs.Rig(top, styled=False)
rigs.photos(rig.folder, [RAW] if RAW else ())
(rig.folder / 'G_broken.jpg').unlink()
with rigs.Image.open(rig.folder / 'A_0.jpg') as small:
    small.resize((5 * small.width, 5 * small.height)).save(rig.folder / 'A_large.jpg', quality=93)
(top / 'many').mkdir(), shutil.copytree(rig.folder, top / 'card' / 'DCIM' / '100TEST')
for number in range(400):
    shutil.copyfile(rig.folder / 'C_0.jpg', top / 'many' / f'M_{number:03}.jpg')
rigs.Image.fromarray(rigs.outdoors(50, (300, 500))).save(top / 'sky.jpg')
rig.stand_in_photoshop('nothing')
rig.known_sky()
sums = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in rig.folder.iterdir()}
for kind in sys.argv[1:] or KINDS:
    for answer in ('stop', 'wait', 'cancel'):
        out = top / 'out' / f'{kind}-{answer}'.replace(' ', '')
        out.mkdir(parents=True)
        settings = rig.settings()
        settings.setValue('output_folder', str(out)), settings.setValue('copies/told', True), settings.setValue('export/interface', 'simple'), settings.setValue('groups/on', False)
        settings.sync()
        rig.where = f'{kind}, {answer}'
        rig.hands = accept
        w = rig.open()
        rig.quiet(90)
        w.groups.set_on(False)
        edited = w.photos[3]
        w.list.setCurrentRow(3), w._show_single()
        rig.quiet(90)
        value = round(.01 * (1 + len(rig.faults) + (hash(rig.where) % 97)), 2)
        w._change_photo('曝光度', grade=replace(edited.grade, exposure=value))
        path = edited.path
        try:
            KINDS[kind](w)
        except Exception:           # noqa: BLE001
            sys.excepthook(*sys.exc_info())
        rig.turn(.05)
        running, asked = w._activity().split(' | ')[0], []

        def hands(front):
            if isinstance(front, QMessageBox):
                asked.append(front.windowTitle())
                names = {'stop': '停止並關閉', 'wait': '等完成後關閉', 'cancel': '取消'}
                button = next((b for b in front.buttons() if b.text() == names[answer]), None)
                if button is None and front.windowTitle() == '完成後關閉':
                    return
                (button or front.defaultButton() or front.buttons()[0]).click()
            elif front.metaObject().className() != 'BatchActivity':
                rig.put_away(front)
        rig.hands = hands
        began = monotonic()
        w.close()
        if asked and (answer == 'cancel' or asked == ['匯出仍在進行'] and answer == 'wait'):      # (an export alone: 繼續匯出 is all there is)
            rig.turn(.3)
            if (w.closed or w.closing or not w.isVisible()) and (w._exporting() or w.repairs):
                rig.note('close', 'it closed although 取消 was pressed')
            rig.wait(lambda: not (w._exporting() or w._repairs_under_way() or w.card_import.under_way), 'the work ends', 150)
            rig.turn(.3)
            w.close()
        rig.wait(lambda: w.closed, 'closed', 90)
        spent = monotonic() - began
        rig.turn(.3)
        if w.jobs:
            exports.discard_unfinished()                # (as `desktop._leave` at the end of the program)
        store = EditStore(top / 'data' / 'photo-edits.sqlite3')
        kept = store.read_many([path]).get(path)
        if kept is None or kept.grade.exposure != value:
            rig.note('stored', f'{path.name}: {kept and kept.grade.exposure} for {value}')
        left = [p.name for p in out.rglob('*') if 'tonerelay' in p.name.lower() or p.suffix in ('.tmp', '.part') or p.name.startswith('.')]
        left += [p.name for p in rig.folder.iterdir() if 'tonerelay' in p.name.lower() or p.suffix in ('.tmp', '.part')]
        for file in list(out.rglob('*')):
            if file.suffix.lower() in ('.jpg', '.tif', '.png'):
                try:
                    rigs.Image.open(file).load()
                except Exception as error:      # noqa: BLE001
                    rig.note('file', f'{file.name}: {error}')
        if left:
            rig.note('left', str(left[:6]))
        print(f'{kind:18} {answer:7} {spent:6.1f} s  asked {asked}  files {sum(p.is_file() for p in out.rglob("*"))}  was running: {running[:90]}', flush=True)
        for more in rig.folder.glob('*-編輯*'):
            more.unlink()
        for more in QApplication.topLevelWidgets():         # (the program ends with its window; here the next one follows)
            more.hide()
        if not w.jobs:                  # (else its pools would be waited for; the program ends with `desktop._leave` then)
            w.deleteLater()
        rig.turn(.05)
for path, said in sums.items():
    if hashlib.sha256(path.read_bytes()).hexdigest() != said:
        rig.note('original', path.name)
print(f'{len(rig.faults)} faults')
sys.stdout.flush()
shutil.rmtree(top, ignore_errors=True)
os._exit(0)
