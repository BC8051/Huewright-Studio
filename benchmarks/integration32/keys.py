"""Every key of the program in every state of the 3.2 window: `python keys.py [STATE...]`. One line for each: what it did.

FAULT lines are errors and broken invariants; whether a key did the right thing is read off the lines."""
import os
from pathlib import Path
import sys
from tempfile import mkdtemp

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rig as rigs  # noqa: E402
from walk import Walk  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QAction, QKeySequence  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
top = Path(mkdtemp(prefix='keys-')).resolve()
rig = rigs.Rig(top, styled=False)
rigs.photos(rig.folder)
(rig.folder / 'G_broken.jpg').unlink()
(top / 'empty').mkdir(), (top / 'out').mkdir()
rigs.Image.fromarray(rigs.outdoors(50, (300, 500))).save(top / 'sky.jpg')
rig.known_sky()
rig.stand_in_photoshop()
settings = rig.settings()
settings.setValue('output_folder', str(top / 'out')), settings.setValue('copies/told', True)
settings.sync()
w = rig.open()
rig.quiet()
walk = Walk(rig)
asked = []


def hands(front):
    asked.append('menu' if isinstance(front, QMenu) else f'{type(front).__name__}[{front.windowTitle()}]')
    rig.put_away(front)


rig.hands = hands


def settle():
    rig.quiet(40)


def reset():
    for one in (w.card_import,):
        one.put_away() if getattr(one, 'dialog', None) is not None else None
    if w.isFullScreen():
        w._toggle_full_screen()
    w._set_focus_view(False)
    w._cancel_grade_tool()
    w._pick_people(False) if w.person_row.pick.isChecked() else None
    w._release_person()
    w.sky_panel.pick.setChecked(False)
    w.lens_panel.choose(None)
    w.eyes.leave()
    w.tag_filter.clear()
    w._set_filter_shown(False)
    if w.folder != rig.folder or w.album is not None or len(w.photos) != count[0]:
        for mark in (w.rating_filter, w.flag_filter, w.edit_filter):
            mark.setCurrentIndex(0)
        w._restore_deleted([p for p in w._deleted_paths()]) if w._deleted_paths() else None
        w.folder_hidden.clear()
        w.browse_folder(rig.folder)
        rig.wait(lambda: w.folder == rig.folder and w.album is None, 'folder')
    w._show_single()
    w._set_view(2)
    while len(w.undo_history) > base[0]:
        w._undo()
    w._change_page(1)
    w._set_panel_preference('editor', True), w._set_panel_preference('folders', False), w._set_panel_preference('filmstrip', True)
    w.list.setCurrentRow(1, rigs.desktop.QItemSelectionModel.SelectionFlag.ClearAndSelect)
    w.canvas.fit()
    w.activateWindow()
    w.canvas.setFocus()
    settle()


count, base = [len(w.photos)], [0]


def person():
    w.list.setCurrentRow(3)
    w._change_page(2)
    settle()
    w._pick_people(True)
    settle()


def chosen():
    person()
    people = w._people()
    if people is not None:
        w._pick_person(people.persons[0].place)
    settle()


def sky(pick=True):
    w.list.setCurrentRow(5)
    settle()
    w._open_tool('sky')
    w.sky_panel.add_file(str(top / 'sky.jpg'))
    rig.wait(lambda: w.current.optics.sky.active, 'sky')
    settle()
    w.sky_panel.pick.setChecked(pick)


def album():
    kept = w.catalog.albums() if hasattr(w.catalog, 'albums') else []
    found = kept[0] if kept else w.catalog.add_album('A')
    if not kept:
        from tone_relay.edit_state import file_signature
        w.catalog.put_in_album(found.id, [(shot.path, file_signature(shot.path)) for shot in w.photos[:4]])
    w._open_album(found)
    rig.wait(lambda: w.album is not None, 'album')


def copy():
    w.key_actions['virtual_copy'].trigger()
    settle()


def held():
    w._change_page(1), w._open_fine('light')
    w.grade_knobs['exposure'].slider.setSliderDown(True)
    w.grade_knobs['exposure'].slider.setSliderPosition(70)


def exporting():
    """An export that waits until the key has been pressed."""
    from threading import Event
    go = exporting.go = Event()
    w.batch_job = w._job(lambda report: go.wait(20), lambda *_: setattr(w, 'batch_job', None))
    w._sync()


def filtered():
    w.rating_filter.setCurrentIndex(5)
    w._filter_catalog()


def dialog():
    """The window for what a client sends back is open; it has the keyboard."""
    from tone_relay.client_proof_dialog import ReturnDialog
    dialog.one = ReturnDialog(w.client_proof)
    dialog.one.open()
    rig.hands = lambda front: None if front is dialog.one else hands(front)
    dialog.one.which.setFocus()


STATES = {
    'single': lambda: None, 'split': lambda: w._set_view(1) or w.modes.button(1).click(), 'grid': lambda: w._set_gallery(True), 'beside': lambda: w.compare.enter(),
    'eyes grid': lambda: (w._set_gallery(True), w.eyes.toggle()), 'eyes single': lambda: w.eyes.toggle(), 'album': album,
    'crop': lambda: w._toggle_crop(), 'mask brush': lambda: w._mask_brush(), 'gradient': lambda: w._new_mask('linear'), 'white balance': lambda: w._white_balance_tool(),
    'heal': lambda: w._open_tool('heal'), 'people': person, 'person chosen': chosen, 'sky gaps': sky, 'export': exporting, 'virtual copy': copy,
    'empty folder': lambda: (w.browse_folder(top / 'empty'), rig.wait(lambda: w.folder == top / 'empty', 'empty')), 'nothing passes': filtered, 'held slider': held,
    'number': lambda: (w._open_fine('light'), w.grade_knobs['exposure'].box.setFocus()), 'tag field': lambda: (w._set_filter_shown(True), w.tag_filter.setFocus()),
    'full screen': lambda: w._toggle_full_screen(), 'dialog open': dialog, 'several': lambda: [w.photos[i].entry.setSelected(True) for i in (0, 2)],
}


def state():
    shot = w.current
    tools = {'crop': w.canvas.crop_edit is not None, 'pick': w.canvas.pick_color, 'light': w.canvas.draw_light, 'brush': w.canvas.brush,
             'people': w.person_row.pick.isChecked(), 'person': bool(w._person()), 'gaps': w.sky_panel.pick.isChecked(), 'overlay': w.show_light_range.isChecked(), 'info': getattr(w, 'info_label', None) is not None and not w.info_label.isHidden()}
    return {'view': 'beside' if w.compare.on else ('eyes ' if w.eyes.single or (w.gallery_open and w.eyes.only) else '') + ('grid' if w.gallery_open else w.canvas.mode), 'page': w.pages.currentIndex(), 'photo': shot.title if shot else None,
            'selected': len(w._selected_photos()), 'photos': len(w.photos), 'steps': tuple(step.title for step in w.undo_history), 'redo': len(w.redo_history), 'mark': shot.catalog_mark if shot else None,
            'zoom': round(w.canvas.zoom, 2) if not w.gallery_open else tuple(p.zoom for p in w.compare.panes) if w.compare.on else None, 'full': w.isFullScreen(), 'focus': w.focus_mode,
            'panels': (w.folder_action.isChecked(), w.editor_action.isChecked(), w.filmstrip_action.isChecked()), 'album': w.album.name if w.album else None, 'said': w.status.text(),
            **{name: value for name, value in tools.items()}}


def main():
    reset()
    base[0] = len(w.undo_history)
    keys = []
    for action in w.findChildren(QAction):
        for key in action.shortcuts():
            keys.append((key.toString(), action))
    keys += [('Esc', None), ('Esc Esc', None), ('Return', None), ('Up', None), ('Down', None), ('Tab', None)]
    print(len(keys), 'keys', 'clashes', rigs.sys.modules['tone_relay.shortcuts'].clashes(w))
    for name in sys.argv[1:] or STATES:
        for key, action in keys:
            rig.where = f'{name} | {key}'
            reset()
            STATES[name]()
            rig.turn(.02) if name == 'export' else settle() if name not in ('held slider', 'dialog open') else rig.turn(.02)
            before = state()
            asked.clear()
            target = QApplication.focusWidget() or w
            for part in key.split() if key.startswith('Esc') else [key]:
                sequence = QKeySequence(part)[0]
                QTest.keyClick(target if target.isVisible() and target.window() is w else w, sequence.key(), sequence.keyboardModifiers())
            rig.turn(.03)
            if name == 'export':
                walk.look()
                during = state()
                exporting.go.set()
            if name == 'dialog open':
                dialog.one.reject()
                rig.hands = hands
            settle()
            if w.grade_knobs['exposure'].slider.isSliderDown():
                w.grade_knobs['exposure'].slider.setSliderDown(False)
            walk.look()
            after = during if name == 'export' else state()
            changed = {k: f'{before[k]} -> {after[k]}' if k != 'steps' else ' + '.join(after[k][len(before[k]):]) or f'{len(after[k]) - len(before[k])}' for k in after if before[k] != after[k]}
            what = action.text() if action is not None else ''
            print(f'{name:14} {key:14} {what:16} {changed} {asked or ""}', flush=True)
    print(f'{len(rig.faults)} faults')
    sys.stdout.flush()
    os._exit(0)


main()
