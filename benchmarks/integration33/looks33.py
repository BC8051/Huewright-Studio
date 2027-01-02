"""Pictures of what 3.3 added, and what in them is cut, lies over something else or is not in the language:
`python looks33.py LANGUAGE OUT [WIDTH HEIGHT]` (as `benchmarks/integration32/looks.py`, whose window and checks these are).

The mask page: the page for a new mask with everything open, 人物, a person's page (with the sentences of the coarser
outline), the list with components and every category open, the list floating, its menus; 設定檔 with the RAW look on a
JPEG; the five scopes. Two persons and the object model are stood in for (tests/test_mask_person33.py)."""
from dataclasses import replace
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'integration32'))
import types  # noqa: E402

# (looks.py is a script that walks through all of 3.2 when it is run: its window and its checks are taken without that walk)
_source = (HERE.parent / 'integration32' / 'looks.py').read_text(encoding='utf-8')
looks = types.ModuleType('looks')
looks.__file__ = str(HERE.parent / 'integration32' / 'looks.py')
exec(compile(_source[:_source.rindex('\nmain()')], looks.__file__, 'exec'), looks.__dict__)
code, rig, shoot, w, whole = looks.code, looks.rig, looks.shoot, looks.w, looks.whole

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QMenu  # noqa: E402

import test_mask_person33 as persons  # noqa: E402
from test_object_select33 import Decoder, Encoder, FILES  # noqa: E402
from tone_relay import colour_range, mask_people, object_select  # noqa: E402
from tone_relay.imaging import LightMask, MaskPart  # noqa: E402

page = w.mask_page


class Models(persons.GivenModels):
    addCleanup = staticmethod(lambda *_: None)
    fine = False                    # (the coarser outline: the page then says why, its longest text)


def masks(*some, row=0):
    w._change_photo('masks', optics=replace(w.current.optics, masks=some))
    w._sync_light_masks(row)
    rig.quiet(60)


def menu(name, button):
    """The menu of a button, looked at while it is open."""
    seen = []

    def hands(front):
        if isinstance(front, QMenu) and not seen:
            seen.append(1)
            rig.turn(.1)
            shoot(name, front)
            for under in front.findChildren(QMenu):
                if under.actions():
                    under.popup(front.mapToGlobal(QPoint(40, 40)))
                    rig.turn(.05)
                    shoot(f'{name}-{len(seen)}', under)
                    seen.append(1)
                    under.close()
        rig.put_away(front)
    rig.hands = hands
    button.click()
    rig.turn(.2)
    rig.hands = rig.put_away


def look_mask():
    looks.choose(0)
    w._open_fine('mask')
    rig.wait(lambda: isinstance(page.people(), tuple), 'the persons', 60)
    page.scenery_button.setChecked(True), page.range_button.setChecked(True)
    page.object_entry.button.click()
    rig.wait(lambda: not page.errand.waiting, 'the object model', 30)
    rig.turn(.1)
    whole('m-new')
    shoot('m-new-page', page.new_view)
    page.object_entry.put_down()
    page.people_row.buttons[0].click()
    rig.wait(lambda: not page.errand.waiting, 'the person', 60)
    rig.turn(.1)
    whole('m-person')
    shoot('m-person-page', page.person_view)
    page.leave_person()
    one, two = page.people()
    KINDS = mask_people.mask_for(one, ()).kind, mask_people.mask_for(two, ('hair', 'clothes')).kind
    masks(LightMask('linear', (.2, .2), (.7, .6), exposure=.6, feather=.4),
          LightMask(KINDS[0], (.5, .5), (.75, .5), feather=0., parts=(MaskPart(KINDS[1], 'subtract'), MaskPart('brush', 'add'),
                                                                      MaskPart(colour_range.mask_for((.8, .2, .2)).kind, 'intersect'))),
          LightMask('subject', (.5, .5), (.75, .5), feather=0., name='一個很長很長的遮罩名稱 A long mask name that does not fit', hidden=True),
          LightMask('radial', (.5, .5), (.8, .7), operation='subtract', operand='bright_range'), row=1)
    for fold in page.folds.values():
        fold.set_expanded(True)
    rig.turn(.2)
    whole('m-list')
    shoot('m-list-panel', page.list_panel)
    shoot('m-list-adjust', page.adjust_view)
    if page.scroll.horizontalScrollBar().maximum() > 0:
        print(f'WIDE {code} m-list: {page.scroll.horizontalScrollBar().maximum()} px to the side')
    for part in (2, 3, 0):                      # a brush, a colour, a person: what each component shows
        w.light_parts.setCurrentIndex(part)
        rig.turn(.1)
        shoot(f'm-part-{part}', page.adjust_view)
    w.light_picker.setCurrentRow(3)             # a mask of 2.4 with its 扣除 box
    rig.turn(.1)
    shoot('m-old-operand', page.adjust_view)
    w.light_picker.setCurrentRow(1)
    rig.turn(.1)
    row = page.list_panel.items[1]
    menu('m-menu-row', row.more)
    menu('m-menu-add', row.add)
    menu('m-menu-tint', page.swatch)
    page.set_all_off(True)
    shoot('m-all-off', page.list_panel)
    page.set_all_off(False)
    page.list_panel.set_floating(True)
    rig.turn(.2)
    whole('m-floating')
    shoot('m-floating-panel', page.list_panel)
    page.start_new()
    rig.turn(.1)
    whole('m-floating-new')
    page.show_list()
    page.list_panel.rename(1)
    rig.turn(.1)
    shoot('m-rename', page.list_panel)
    QTest.keyClick(w.windowHandle(), Qt.Key.Key_Escape)
    page.list_panel.set_floating(False)
    masks()


def look_edit():
    looks.choose(0)
    w._open_fine('profile') if 'profile' in w.fine_folds else w._change_page(1)
    rig.turn(.2)
    for name, fold in w.fine_folds.items():
        fold.set_expanded(name == 'profile')
    rig.turn(.2)
    whole('e-profile-jpeg')
    shoot('e-profile-fold', w.fine_folds['profile']) if 'profile' in w.fine_folds else None
    for index in range(w.scope_picker.count()):
        w.scope_picker.setCurrentIndex(index)
        rig.quiet(30)
        rig.turn(.2)
        shoot(f'e-scope-{index}', w.scopes.parentWidget())
    w.scope_picker.setCurrentIndex(0)
    seen = []

    def hands(front):
        if isinstance(front, QMenu) and not seen:
            seen.append(1)
            rig.turn(.1)
            shoot('e-canvas-menu', front)
        rig.put_away(front)
    rig.hands = hands
    QTest.mouseClick(w.canvas, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, w.canvas.rect().center())
    rig.turn(.3)
    rig.hands = rig.put_away


if __name__ == '__main__':
    models = Models()
    models.give_models()
    encoder, decoder = Encoder(), Decoder()
    for name, value in (('model_files', lambda: FILES), ('_open', lambda files: (encoder, decoder))):
        patch.object(object_select, name, value).start()
    looks.look_mask33, looks.look_edit33 = look_mask, look_edit
    import os
    os.environ.setdefault('ONLY', 'mask33,edit33')
    looks.main()
