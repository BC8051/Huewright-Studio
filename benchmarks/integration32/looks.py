"""Pictures of the panels and dialogs of 3.2, and what in them is cut or not in the language: `python looks.py LANGUAGE OUT [WIDTH HEIGHT]`.
With QT_SCALE_FACTOR=2 for a display of twice the pixels. Each picture is a PNG in OUT; CUT and WORDS lines name what does not fit
or is left in another language."""
import os
from pathlib import Path
import sys
from tempfile import mkdtemp

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rig as rigs  # noqa: E402
from PySide6.QtCore import QItemSelectionModel, Qt  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QComboBox, QDialog, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QWidget  # noqa: E402

code, out = sys.argv[1], Path(sys.argv[2])
size = tuple(map(int, sys.argv[3:5])) if len(sys.argv) > 4 else (1030, 670)
out.mkdir(parents=True, exist_ok=True)
top = Path(mkdtemp(prefix='look-')).resolve()
rig = rigs.Rig(top, language=code, size=size)
rigs.photos(rig.folder)
(rig.folder / 'G_broken.jpg').unlink()
(top / 'out').mkdir()
rigs.Image.fromarray(rigs.outdoors(50, (300, 500))).save(top / 'sky.jpg')
rig.stand_in_photoshop()
if os.environ.get('KNOWN_SKY', '1') == '1':
    rig.known_sky()
settings = rig.settings()
settings.setValue('output_folder', str(top / 'out')), settings.setValue('copies/told', True)
settings.sync()
w = rig.open()
rig.quiet()
seen_words = set()


def plain(text):
    return text.replace('&&', '&')


def cut(window):
    """Texts that do not fit where they are written, and controls that lie over each other or outside of what holds them."""
    for one in window.findChildren(QWidget):
        if not one.isVisible() or one.window() is not window.window() or one.width() <= 1:
            continue
        name = f'{type(one).__name__}'
        if name in ('Elided', 'ShortButton', 'SignButton'):
            continue
        if isinstance(one, QLabel) and one.text() and one.pixmap().isNull():
            if one.wordWrap():
                need = one.heightForWidth(one.width())
                if need > one.height() + 1:
                    yield f'{name} height {one.height()} of {need}: {one.text()!r}'
                metrics = one.fontMetrics()
                longest = max((metrics.horizontalAdvance(word) for word in one.text().split()), default=0) if code == 'en' else 0
                if longest > one.contentsRect().width() + 1:
                    yield f'{name} word wider ({longest} of {one.contentsRect().width()}): {one.text()!r}'
            elif one.sizeHint().width() > one.width() + 1:
                yield f'{name} width {one.width()} of {one.sizeHint().width()}: {one.text()!r}'
        elif isinstance(one, QAbstractButton) and one.text():
            need = one.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, one.text()).width()
            room = one.width() - (one.sizeHint().width() - need)
            if need > room + 1 and one.width() < one.sizeHint().width() - 1:
                yield f'{name} width {one.width()} of {one.sizeHint().width()}: {one.text()!r}'
        elif isinstance(one, QComboBox) and one.count():
            need = one.fontMetrics().horizontalAdvance(one.currentText())
            option = one.width() - 26 - (one.iconSize().width() + 4 if not one.itemIcon(one.currentIndex()).isNull() else 0)
            if need > option:
                yield f'{name} {one.accessibleName()} width {one.width()}, text {need}: {one.currentText()!r}'
        elif isinstance(one, QLineEdit) and not one.text() and one.placeholderText() and not isinstance(one.parent(), QComboBox):
            need = one.fontMetrics().horizontalAdvance(one.placeholderText())
            if need > one.width() - 10:
                yield f'{name} hint width {one.width()}, text {need}: {one.placeholderText()!r}'
        parent = one.parentWidget()
        if parent is not None and parent.layout() is not None and not isinstance(parent, QAbstractScrollArea) and parent.layout().indexOf(one) >= 0:
            if not parent.rect().adjusted(-1, -1, 1, 1).contains(QWidget.geometry(one)):
                yield f'{name} outside of its {type(parent).__name__}: {QWidget.geometry(one).getRect()} in {parent.size().toTuple()} {getattr(one, "text", lambda: "")()!r}'
    boxes = [one for one in window.findChildren(QWidget) if one.isVisible() and one.window() is window.window() and isinstance(one, (QLabel, QAbstractButton, QComboBox, QLineEdit)) and one.width() > 2
             and not isinstance(one.parent(), (QComboBox,)) and one.parentWidget().layout() is not None and one.parentWidget().layout().indexOf(one) >= 0]
    for number, one in enumerate(boxes):
        for other in boxes[number + 1:]:
            if one.parentWidget() is other.parentWidget():
                both = QWidget.geometry(one).intersected(QWidget.geometry(other))
                if both.width() > 2 and both.height() > 2:
                    yield f'over each other: {getattr(one, "text", lambda: "")()!r} and {getattr(other, "text", lambda: "")()!r} {both.getRect()}'


def shoot(name, widget, check=None):
    rig.turn(.05)
    picture = widget.grab()
    picture.save(str(out / f'{name}.png'))
    print(f'-- {name} {widget.size().toTuple()}', flush=True)
    for one in dict.fromkeys(cut(check or widget)):
        print(f'CUT {code} {name}: {one}')
    for where, text in rigs.spoken(check or widget):
        if rigs.foreign(text, code) and text not in seen_words:
            seen_words.add(text)
            print(f'WORDS {code} {name} {where}: {text!r}')


def asked(name, act, prepare=lambda front: None, times=1):
    """`act` opens something that waits; it is looked at, then put away."""
    left = [times]

    def hands(front):
        if isinstance(front, QMenu) or left[0]:
            left[0] -= 1
            prepare(front)
            rig.turn(.1)
            suffix = '' if times == 1 else f'-{times - left[0]}'
            shoot(name + suffix, front)
            if isinstance(front, QDialog):
                over = front.frameGeometry()
                if over.width() > 1300 or over.height() > 768:
                    print(f'LARGE {code} {name}: {over.size().toTuple()}')
        rig.put_away(front)
    rig.hands = hands
    act()
    rig.turn(.1)
    if left[0] > 0 and times == 1:
        rig.wait(lambda: left[0] <= 0, f'{name} opens', 20)
    rig.quiet(60)
    rig.hands = rig.put_away


def panel(name, page, open_=()):
    w._change_page(page)
    rig.turn(.05)
    for fold in w.pages.currentWidget().findChildren(rigs.desktop.Fold):
        fold.set_expanded(open_ == 'all' or fold.title.text() in open_ if hasattr(fold, 'title') else True)
    rig.quiet(60)
    current = w.pages.currentWidget()
    inside = current.widget() if isinstance(current, QScrollArea) else current
    shoot(name, inside)
    if isinstance(current, QScrollArea) and current.horizontalScrollBar().maximum() > 0:
        print(f'WIDE {code} {name}: {current.horizontalScrollBar().maximum()} px to the side')


def choose(*rows):
    w._show_single()
    w.list.setCurrentRow(rows[0], QItemSelectionModel.SelectionFlag.ClearAndSelect)
    for row in rows[1:]:
        w.photos[row].entry.setSelected(True)
    rig.quiet(60)


def row_of(name):
    return next(i for i, shot in enumerate(w.photos) if shot.file.name == name)


def whole(name):
    shoot(name, w)


def main():
    steps = {name[5:]: value for name, value in globals().items() if name.startswith('look_')}
    wanted = os.environ.get('ONLY', '').split(',') if os.environ.get('ONLY') else steps
    for name in wanted:
        rig.where = f'{code} {name}'
        try:
            steps[name]()
        except Exception:       # noqa: BLE001
            sys.excepthook(*sys.exc_info())
    print(f'{len(rig.faults)} faults')
    sys.stdout.flush()
    os._exit(0)


def look_windows():
    whole('w-grid')
    w.groups.set_on(True), w.groups.set_lids(True)
    rig.quiet(60), rig.turn(1.)
    w._set_filter_shown(True)
    whole('w-grid-groups')
    w.groups.set_on(False)
    w.eyes.toggle()
    rig.quiet(60), rig.turn(.5)
    whole('w-grid-eyes')
    w.eyes.toggle()
    choose(row_of('B_two.jpg'))
    whole('w-single')
    w.eyes.toggle()
    rig.quiet(60), rig.turn(.5)
    whole('w-eyes')
    w._show_single()
    w.compare.enter()
    rig.quiet(60), rig.turn(.5)
    whole('w-beside')
    w.compare.leave()
    w._show_side_steps()
    w._change_photo('曝光度', grade=rigs.desktop.replace(w.current.grade, exposure=.5))
    w._change_photo('色溫', grade=rigs.desktop.replace(w.current.grade, warmth=.2)) if hasattr(w.current.grade, 'warmth') else None
    w._undo()
    rig.quiet(60)
    whole('w-steps')
    w._show_albums()
    rig.quiet(60)
    whole('w-albums')
    w._set_panel_preference('folders', False)


def look_pages():
    choose(row_of('B_two.jpg'))
    names = {0: 'match', 1: 'edit', 3: 'presets', 4: 'optics', 5: 'removal', 6: 'blur', 7: 'rays', 8: 'crop'}
    for page, name in names.items():
        panel(f'p-{name}', page, 'all')
    w._change_page(2)
    for tab in range(len(w.portrait_tabs.buttons())):
        w.portrait_tabs.button(tab).click()
        rig.quiet(60)
        panel(f'p-portrait{tab}', 2, 'all')


def look_narrow():
    choose(row_of('B_two.jpg'))
    w._show_albums()
    rig.quiet(60)
    whole('w-albums')


def look_active():
    """The panels with what they show once they are used."""
    choose(row_of('B_two.jpg'))
    w._change_page(2)
    w._pick_people(True)
    rig.quiet(60)
    whole('w-people')
    people = w._people()
    if people is not None:
        w._pick_person(people.persons[0].place)
    rig.quiet(60)
    w.portrait_tabs.button(0).click()
    whole('w-person')
    shoot('a-person', w.pages.currentWidget().widget())
    w._release_person()
    w._pick_people(False)
    choose(row_of('C_0.jpg'))
    w._open_tool('sky')
    w.sky_panel.add_file(str(top / 'sky.jpg'))
    rig.wait(lambda: w.current.optics.sky.active, 'sky')
    rig.quiet(60)
    w.sky_panel.pick.setChecked(True)
    whole('w-sky')
    w._open_tool('scene_effects')
    w.effects_panel.kinds.findChildren(QPushButton)[1].click()
    rig.quiet(60)
    whole('w-effects')
    panel('a-optics', 4, 'all')
    w._load_reference(rigs.ROOT / 'tone_relay/assets/demo_reference.jpg')
    rig.quiet(60)
    choose(row_of('A_0.jpg'))
    w._change_page(0)
    w.match_button.click()
    rig.quiet(60)
    panel('a-match', 0, 'all')
    asked('d-template', w._save_template)
    from tone_relay.color import Color


def look_masks():
    choose(row_of('A_0.jpg'))
    w._new_mask('radial')
    rig.quiet(60)
    whole('w-mask')
    w._cancel_grade_tool()
    w._mask_brush()
    rig.quiet(60)
    panel('a-edit', 1, 'all')


def look_dialogs():
    choose(row_of('A_0.jpg'))
    ticks = lambda front: [front.panel.list.item(row).setCheckState(Qt.CheckState.Checked) for row in range(front.panel.list.count())] if hasattr(front, 'panel') else None
    asked('d-export', w._export)
    asked('d-export-versions', w._export, ticks)
    choose(0, 1, 2)
    asked('d-export-many', lambda: w._export_batch(only_selected=True), ticks)
    asked('d-collage', w._make_collage, lambda front: rig.turn(1.5))
    choose(row_of('A_0.jpg'))
    asked('d-pair', w._make_pair, lambda front: rig.turn(1.5))
    asked('d-rules', w._rules_dialog, lambda front: (front._add(), rig.turn(.1)))
    asked('d-copy', w._choose_photo_settings)
    asked('d-keys', w._show_shortcuts)
    asked('d-preferences', w._preferences)
    asked('d-client', w.client_proof.make)
    asked('d-return', w.client_proof.take)
    asked('d-album', w._make_album)
    album = w.catalog.add_album('A') if hasattr(w.catalog, 'add_album') else None
    w._read_albums()
    rig.quiet(60)
    asked('d-choose-album', w._choose_album)
    asked('d-develop', w._develop_options)
    asked('d-models', w._model_center)
    asked('d-start', w._quick_start)
    asked('d-delete', w._delete_photos)
    rig.settings().setValue('photoshop/told', False)
    w.settings.setValue(sys.modules['tone_relay.photoshop_window'].TOLD, False)
    asked('d-photoshop', w._edit_in_photoshop)
    asked('d-no-photoshop', w._ask_photoshop)
    asked('d-elsewhere', lambda: w._ask_elsewhere(top))
    asked('d-sort', w._sort_pressed)
    asked('d-groups', w.groups.button.click)
    asked('d-facts', w._facts_open)
    asked('d-context', lambda: w.list.customContextMenuRequested.emit(w.list.visualRect(w.list.model().index(0, 0)).center()))
    if hasattr(w, '_ask_import'):
        asked('d-close-import', w._ask_import)
    asked('d-close-repairs', lambda: w._ask_repairs([w.photos[0].path], True))
    asked('d-gone-template', lambda: w._ask_replace('Miku'))


def look_import():
    settings = w.settings
    settings.setValue('card_import/target', str(top / 'out'))
    w.card_import.open()
    rig.turn(.3)
    source = w.card_import.dialog.source
    w.card_import._add_folder(str(rig.folder))
    source.setCurrentIndex(source.findData(str(rig.folder)))
    w.card_import._ask_card()
    rig.wait(lambda: w.card_import.plan is not None, 'the plan', 30)
    shoot('d-import', w.card_import.dialog)
    w.card_import.put_away()


def look_menus():
    for menu in w.findChildren(QMenu):
        if menu.actions() and menu.title():
            menu.adjustSize()
            shoot('m-' + str(abs(hash(menu.title())) % 1000) + '-' + ''.join(c for c in menu.title() if c.isalnum())[:12], menu)


main()
