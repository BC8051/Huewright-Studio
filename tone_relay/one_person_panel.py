"""人像修飾 and 參考追色 for one person of the photo (3.2): who is chosen, on the panel and on the photo.

What a person has of his own, and how he is found, is in one_person.py. Here is the part of the main window: `PersonRow`,
the line on top of a panel that says whom the sliders are for; `PersonMarks`, the numbers on the photo and the click that
chooses; and `SinglePerson`, which the window is made of like `MovedPhotos`: the window asks `_seen` for the retouch the sliders
show and hands `_kept` the retouch they are to give.
"""
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from . import match_region, one_person
from .i18n import _source, listed, set_text, set_tooltip, tr
from .portrait_v2 import studio as portrait_v2
from .reshape import BODY_CONTROLS, FACE_CONTROLS, _primary_face
from .widgets import label

EVERYBODY, PERSON, LOST = '所有人', '第 {number} 人', '找不到的人 {number}'
PICK, RELEASE = '點人選取', '還原成跟所有人一樣'
PICK_TIP = '按下後在照片上點一個人，下面的滑桿就只調這個人。再按一次收起號碼。'
WHOLE_TIP = '這是整張照片的設定，選「所有人」再調。'
NO_FACE_TIP, NO_SKIN_TIP = '這個人沒有找到臉，這項不會作用。', '這個人沒有找到皮膚，這項不會作用。'
BODY_TIP = '這裡的身形只調主要人物，選「所有人」再調。分人調身形請用「人像 V2（研究）」。'
NOTES = {
    'finding': '正在找出照片上的每個人…',
    'nobody': '沒有找到人。',
    'several': '這張照片有 {count} 張臉。按「點人選取」可以只修其中一個人。',
    'choose': '在照片上點一個人，或從選單選。',
    'here': '這裡沒有找到人。',
    'one': '滑桿只調{who}。目前和所有人一樣。',
    'own': '滑桿只調{who}。自己的設定：{names}。',
    'lost': '照片上找不到這個人，這些設定不會作用。可以還原，或重新點人再調。',
    'others': '{count} 個人有自己的設定。',
    'missing': '{count} 個人有自己的設定，其中 {lost} 個在照片上找不到，不會作用。',
    'no_face': '沒有找到臉（背面、面具或太小）：修痘、五官與臉型不會作用。',
    'nothing': '沒有找到臉和皮膚：人像修飾的滑桿都不會作用。',
    'shape': '「所有人」的五官比例只調主要人物（{who}）。',
    'shape_own': '主要人物（{who}）有自己的五官比例，要調請先選這個人。',
}
PORTRAIT_PAGE, MATCH_PAGE = 2, 0      # of `MainWindow.pages`
SKIN_ENOUGH = .0004         # of the frame: with less visible skin the skin sliders have nothing to work on


class PersonRow(QWidget):
    """Whom the sliders below are for."""
    chosen = Signal(object)         # a place, or None for everybody
    picking = Signal(bool)
    release = Signal()

    def __init__(self):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(5)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(label('調整對象'))
        self.who = QComboBox()
        self.who.addItem(EVERYBODY, None)
        self.who.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.who.setMinimumContentsLength(6)
        self.who.activated.connect(lambda _: self.chosen.emit(self.who.currentData()))
        row.addWidget(self.who, 1)
        self.pick = QPushButton(PICK)
        self.pick.setCheckable(True)
        set_tooltip(self.pick, PICK_TIP)
        self.pick.clicked.connect(self.picking)
        row.addWidget(self.pick)
        column.addLayout(row)
        self.note = label('', 'Meta', True)
        column.addWidget(self.note)
        self.back = QPushButton(RELEASE)
        self.back.clicked.connect(self.release)
        column.addWidget(self.back)
        self.note.hide()
        self.back.hide()

    def show_people(self, entries, place, note, own):
        """`entries`: [(title, place)]; `place`: the one chosen; `own`: whether he has something of his own."""
        texts = [(tr(title), where) for title, where in entries]
        if texts != [(self.who.itemText(i), self.who.itemData(i)) for i in range(self.who.count())]:
            self.who.clear()
            for text, where in texts:
                self.who.addItem(text, where)
        self.who.setCurrentIndex(max(0, next((i for i, (_, where) in enumerate(entries) if where == place), 0)))
        set_text(self.note, note)
        self.note.setVisible(bool(note))
        self.back.setVisible(own)


class PersonMarks:
    """The numbers on the photo while a person can be chosen by a click. The canvas calls `paint`, `over` and `pick`."""

    def __init__(self, window):
        self.window = window

    def paint(self, painter, canvas):
        people, chosen = self.window._people_shown()
        if people is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = painter.font()
        font.setPixelSize(13)
        font.setBold(True)
        painter.setFont(font)
        for number, person in enumerate(people.persons):
            x0, y0, x1, y1 = person.box
            corners = [canvas._guide_pos(corner) for corner in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
            # (above the head as it is seen now, whatever way the photo is turned)
            middle = QPointF(sum(p.x() for p in corners) / 4, min(p.y() for p in corners) - 15)
            text = str(number + 1)
            width = max(22., QFontMetricsF(font).horizontalAdvance(text) + 12)
            tag = QRectF(middle.x() - width / 2, max(4., middle.y() - 11), width, 22)
            own = number == chosen
            if own:                             # the four corners round his face, or round what is seen of him
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for colour, line in ((QColor(16, 17, 19, 170), 4.), (QColor('#ffd08a'), 2.)):
                    painter.setPen(QPen(colour, line, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    for i, corner in enumerate(corners):
                        painter.drawPolyline(QPolygonF([corner + (corners[i - 1] - corner) * .22, corner,
                                                        corner + (corners[(i + 1) % 4] - corner) * .22]))
            painter.setPen(QPen(QColor(16, 17, 19, 200), 1.4))
            painter.setBrush(QColor('#ffd08a') if own else QColor(245, 243, 238, 225))
            painter.drawRoundedRect(tag, 11, 11)
            painter.setPen(QColor('#191817'))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def over(self, point):
        people, _ = self.window._people_shown()
        return people is not None and people.at(self.window._input_point(point)) is not None

    def pick(self, point):
        self.window._pick_person(self.window._input_point(point))


class SinglePerson:
    """Part of the main window."""

    def _init_people(self):
        self.person_chosen = None, None         # (photo, place) of the person 人像修飾 is for
        self.person_finding = set()             # photos whose persons are being told apart
        self.person_marks = PersonMarks(self)
        self.person_failed = None               # the photo or analysis with which it could not be done: not tried again by itself
        self.person_tips = {}                   # {slider: its own tooltip}, while another stands there

    def _person_row(self, match=False):
        row = PersonRow()
        row.chosen.connect(self._match_person if match else self._choose_person)
        row.picking.connect(self._pick_people)
        if match:
            self.match_person_row = row
        else:
            self.person_row = row
            row.release.connect(self._release_person)
        return row

    # --- who
    def _person(self):
        """The place of the person the sliders of 人像修飾 are for, or None: everybody."""
        shot, place = self.person_chosen
        return place if shot is not None and shot is self.current else None

    def _people(self):
        """The persons of the photo shown, once they are known."""
        shot = self.current
        return one_person.known(shot.analysis) if shot is not None and shot.photo is not None else None

    def _main_person(self, place):
        """Whether the person at a place is the one 五官比例 and portrait V2 are for when nobody is chosen: (, )."""
        shot, people = self.current, self._people()
        main = main_v2 = False
        if people is not None and place is not None:
            number = people.match((place,)).get(place)
            face = _primary_face(shot.analysis.faces, shot.analysis.pose)
            index = people.persons[number].face if number is not None else None
            main = index is not None and face is not None and np.array_equal(shot.analysis.faces[index], face)
        if place is not None and portrait_v2.research_enabled() and shot is not None and shot.photo is not None:
            found = portrait_v2.analysis_for(shot.photo.image, compute=False)
            if found is not None:
                person = found.standing((place,)).get(place)
                main_v2 = person is not None and any(person is other for other in found.targets('main'))
        return main, main_v2

    def _seen(self):
        """The retouch the sliders show: that of the person who is chosen, or everybody's."""
        place = self._person()
        return one_person.seen(self.current.portrait, place, *self._main_person(place))

    def _kept(self, shown):
        """The photo's retouch once the sliders show this."""
        place = self._person()
        return one_person.kept(self.current.portrait, place, shown, *self._main_person(place))

    def _moved(self, knob, everybody):
        """The photo's retouch after a slider was moved. `everybody`: as all sliders show it. For one person it is only the
        slider that was moved: the others may show a number that was rounded."""
        if self._person() is None:
            return self._kept(everybody)
        shown = self._seen()
        for name, control in self.retouch_knobs.items():
            if control is knob:
                shown = replace(shown, **{name: knob.value / 100})
        for name, control in self.shape_knobs.items():
            if control is knob:
                shown = replace(shown, shape=replace(shown.shape, **{name: knob.value / 100}))
        QTimer.singleShot(0, self, self._sync_people)       # (the note says what he has of his own)
        return self._kept(shown)

    # --- choosing
    def _pick_people(self, on):
        for row in (self.person_row, self.match_person_row):
            row.pick.setChecked(on)
        self.person_failed = None
        if on:
            self._find_people()
        self._sync()
        self._show_people()

    def _find_people(self):
        """Tell the persons apart, on a worker: once per photo, and only when somebody asks."""
        shot = self.current
        if shot is None or shot.photo is None or shot in self.person_finding or self._people() is not None:
            return
        if shot.analysis is None:
            if self.person_failed is not shot.photo and shot not in self.detecting:
                self.person_failed = shot.photo
                self._request_detection()       # (`_sync` comes here again when that is done)
            return
        analysis, image = shot.analysis, shot.photo.image
        if self.person_failed is analysis:
            return
        self.person_finding.add(shot)

        def completed(_result, error):
            self.person_finding.discard(shot)
            self.person_failed = analysis if error else None
            if error and self.current is shot:
                self._message(tr('無法找出照片上的人') + ' · ' + str(error))
                self.person_row.pick.setChecked(False)
                self.match_person_row.pick.setChecked(False)
            self._sync()
            self._show_people()
        self._job(lambda _: one_person.of(analysis, image), completed)

    def _pick_person(self, place):
        people = self._people()
        number = people.at(place) if people is not None else None
        if number is None:
            self._message(NOTES['here'])
            return
        place = people.persons[number].place
        stored = one_person.places(self.current.portrait)
        place = {there: known for known, there in people.match(stored).items()}.get(number, place)      # (the place he is stored under)
        if self.pages.currentIndex() == PORTRAIT_PAGE:
            self._choose_person(place)
        else:
            self._match_person(place)

    def _choose_person(self, place):
        self._finish_drag_edit()
        self.person_chosen = (self.current, place) if place is not None else (None, None)
        self._sync()
        self._refresh_mask()
        self.canvas.update()

    def _release_person(self):
        place = self._person()
        if place is not None and self._change_photo(RELEASE, portrait=one_person.released(self.current.portrait, place)):
            self._sync()
            self._queue_preview()

    def _match_person(self, place):
        """參考追色 on the parts of one person, or of everybody. The fit follows: it is made from his pixels."""
        shot = self.current
        parts = self._regions_shown(shot) if shot is not None else ()
        if not parts:
            return
        again = {}
        if shot.match is not None and shot.match.parts is not None and self.reference is not None and not self._match_outdated(shot):
            again['match'] = replace(shot.match, parts=None)
        if self._change_photo('追色範圍', match_regions=match_region.at(parts, place), **again):
            self._fit_parts(self.undo_history[-1])
            self._queue_preview(1)
        self._sync()
        self.canvas.update()

    # --- showing
    def _people_shown(self):
        """(People, number of the one who is chosen) for the marks on the photo; (None, None): no marks."""
        page = self.pages.currentIndex()
        here = page == PORTRAIT_PAGE and self.portrait_tabs.checkedId() != 3 or page == MATCH_PAGE
        people = self._people() if here and self.person_row.pick.isChecked() else None
        if people is None or self.current is None:
            return None, None
        place = self._person() if page == PORTRAIT_PAGE else match_region.who(self.current.match_regions)
        return people, people.match((place,)).get(place) if place is not None else None

    def _show_people(self):
        if self.person_chosen[0] is not self.current:
            self.person_chosen = None, None     # (a photo that was closed is not held)
        self.canvas.people = self.person_marks if self.person_row.pick.isChecked() else self.sky_panel.marks_shown()
        self.canvas.update()

    def _entries(self, people, stored):
        """[(title, place)] for the list, {place: title}."""
        found = people.match(stored) if people is not None else {}
        at = {number: place for place, number in found.items()}
        entries = [(EVERYBODY, None)]
        for number, person in enumerate(people.persons if people is not None else ()):
            entries.append((PERSON.format(number=number + 1), at.get(number, person.place)))
        lost = [place for place in stored if place not in found] if people is not None else []
        entries += [(LOST.format(number=number), place) for number, place in enumerate(lost, 1)]
        return entries, lost

    def _sync_people(self):
        """The rows on top of the two panels, and which sliders work for the person who is chosen. The end of `_sync`."""
        shot = self.current
        ready = shot is not None and shot.photo is not None
        people, place = self._people(), self._person()
        stored = one_person.places(shot.portrait) if ready else ()
        wanted = ready and (self.person_row.pick.isChecked() or bool(stored) and self.pages.currentIndex() == PORTRAIT_PAGE)
        if wanted and people is None:
            self._find_people()
        entries, lost = self._entries(people, tuple(sorted({*stored, *((place,) if place else ())})))
        titles = {where: title for title, where in entries}
        for row in (self.person_row, self.match_person_row):
            row.setEnabled(ready)
        self.person_row.show_people(entries, place, self._person_note(shot, people, place, stored, lost, titles) if ready else '',
                                    place is not None and place in stored)
        parts = match_region.clean(self._regions_shown(shot)) if ready else ()
        who = match_region.who(parts)
        entries, lost = self._entries(people, (who,) if who else ())
        note = '' if not parts else tr(NOTES['lost']) if who in lost else tr(NOTES['finding']) if shot in self.person_finding else ''
        self.match_person_row.setVisible(bool(parts))       # (the whole photo has no persons to choose from)
        self.match_person_row.show_people(entries if people is not None or who is None else [*entries, (PERSON.format(number='?'), who)],
                                          who, note, False)
        self._sync_person_sliders(people, place)

    def _person_note(self, shot, people, place, stored, lost, titles):
        if people is None:
            if shot in self.person_finding or self.person_row.pick.isChecked():
                return tr(NOTES['finding'])
            several = len(shot.analysis.faces) if shot.analysis is not None else 0
            return tr(NOTES['several'].format(count=several)) if several > 1 else ''
        if place is None:
            own = one_person.places(shot.portrait)
            lines = [NOTES['missing'].format(count=len(own), lost=len(lost)) if lost else NOTES['others'].format(count=len(own))] if own else []
            if not people.persons:
                lines = [NOTES['nobody']]
            elif self.portrait_tabs.checkedId() == 1 and len(people.persons) > 1:
                main = next((title for where, title in titles.items() if where is not None and self._main_person(where)[0]), None)
                if main is not None:
                    where = next(where for where, title in titles.items() if title == main)
                    lines.append(NOTES['shape_own' if where in dict(shot.portrait.shape.people) else 'shape'].format(who=main))
            return ' '.join(map(tr, lines)) if lines else tr(NOTES['choose']) if self.person_row.pick.isChecked() else ''
        if place in lost:
            return tr(NOTES['lost'])
        person = people.persons[people.match((place,))[place]] if place in people.match((place,)) else None
        names = self._own_names(shot.portrait, place)
        text = tr(NOTES['own'].format(who=titles[place], names=listed(map(tr, names))) if names else NOTES['one'].format(who=titles[place]))
        if person is not None and person.face is None:
            text += ' ' + tr(NOTES['no_face'] if person.skin > SKIN_ENOUGH else NOTES['nothing'])
        if self.portrait_tabs.checkedId() == 2:
            text += ' ' + tr(BODY_TIP)
        return text

    def _own_names(self, portrait, place):
        names = [self.retouch_knobs[name].name for name, _ in dict(portrait.people).get(place, ()) if name in self.retouch_knobs]
        names += [title for name, title in FACE_CONTROLS if name in dict(dict(portrait.shape.people).get(place, ()))]
        names += [knob.name for name, knob in self.portrait_v2_panel.knobs.items() if name in dict(dict(portrait.v2.people).get(place, ()))]
        names = list(dict.fromkeys(names))
        return [*names[:4], '…'] if len(names) > 5 else names

    def _sync_person_sliders(self, people, place):
        """A slider that cannot work for this person alone is grey and its tooltip says why."""
        number = people.match((place,)).get(place) if people is not None and place is not None else None
        person = people.persons[number] if number is not None else None
        reasons = {}
        if place is not None:
            face = person is not None and person.face is not None
            skin = person is not None and person.skin > SKIN_ENOUGH
            for name, knob in self.retouch_knobs.items():
                reasons[knob] = (WHOLE_TIP if name not in one_person.LOCAL else NO_FACE_TIP if name in one_person.OF_THE_FACE and not face
                                 else NO_SKIN_TIP if name in one_person.OF_THE_SKIN and not (face or skin) else '')
            for name, knob in self.shape_knobs.items():
                reasons[knob] = BODY_TIP if name in dict(BODY_CONTROLS) else '' if face else NO_FACE_TIP
            self.clothes_protection.setEnabled(False)
        for knob, tip in list(self.person_tips.items()):
            if not reasons.get(knob):
                knob.setEnabled(True)
                set_tooltip(knob, tip)
                del self.person_tips[knob]
        for knob, reason in reasons.items():
            if reason:
                if knob in self.retouch_knobs.values():     # (`_sync_shape_controls` sets the others every time)
                    self.person_tips.setdefault(knob, _source(knob, 'tooltip', knob.toolTip()))
                knob.setEnabled(False)
                set_tooltip(knob, reason)

    def _person_mask(self, mask):
        """The mask on screen, of the person who is chosen only."""
        people, place = self._people(), self._person()
        number = people.match((place,)).get(place) if people is not None and place is not None else None
        return mask if number is None else mask * people.share(number, mask.shape[:2])

    def _person_escape(self):
        if not self.person_row.pick.isChecked() or self._people_shown()[0] is None:
            return False
        self._pick_people(False)
        return True
