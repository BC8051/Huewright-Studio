"""角色色彩範本 on the page 參考追色 (3.2): the list, saving one from the photo that is shown, laying one on it or on many.

What a template is, its file and its fit are in colour_template.py. A template is chosen as the reference, like a photo or a LUT:
the buttons under the list then lay it on the photo or on all of them, the row 套用到 says on which parts, and the three sliders
how much of it. `ColourTemplates` is part of the main window, like `SinglePerson`.
"""
from collections import deque
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QVBoxLayout)

from . import colour_template, file_dialogs, match_region
from .batch import BatchReference
from .colour_template import SUFFIX, Template, TemplateError, Templates
from .i18n import exec_localized, listed, set_text, set_tooltip, tr
from .match_region import PARTS, TITLES
from .panel_widgets import Fold
from .widgets import label

TITLE = '角色色彩範本'
EVERYBODY, PERSON = '所有人', '第 {number} 人'
EMPTY = '把修好的照片存成範本，別張照片就能套用同樣的假髮、服裝和膚色。範本只存顏色，不含照片。'
APPLY, FIT = '套用範本', '分析並追色'
NOTES = {
    'ready': '按「套用範本」，把這張照片的{parts}調成「{name}」的顏色。',
    'other': '目前仍是之前的追色。按「套用範本」換成「{name}」。',
    'nothing': '這張照片沒有找到「{name}」裡的部位，沒有改動。',
    'keep_one': '範本要套用到至少一個部位。不要追色請按「清除目前追色」。',
    'again': '這張照片已套用這個範本。',
    'beside': '{parts}的範圍裡約 {share}% 可能是同色的背景或物品，也跟著變色。請放大看，不自然時取消那個部位。',
    'edge': '頭髮和服裝顏色很接近，兩者的分界可能不準。請放大看。',
    'paint': '臉上的妝和脖子、手臂的膚色差很多，沒有套用皮膚。要套用請按「皮膚」。',
    'paint_save': '臉上的妝和脖子、手臂的膚色差很多，先不勾皮膚。要存可以自己勾。',
}
SWATCH = QSize(66, 20)
ROWS = 5            # of the list that are seen at once


def swatches(colours, size=SWATCH, ratio=2.):
    """The colours of the three parts beside each other, 皮膚、頭髮、服裝; a frame where the template has none."""
    picture = QPixmap(round(size.width() * ratio), round(size.height() * ratio))
    picture.setDevicePixelRatio(ratio)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    side = (size.width() - 4 * (len(PARTS) - 1)) / len(PARTS)
    for index, part in enumerate(PARTS):
        colour = colours.get(part)
        painter.setPen(QPen(QColor('#4a4d52') if colour is None else QColor(255, 255, 255, 60), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush if colour is None else QColor(*colour))
        painter.drawRoundedRect(QRectF(index * (side + 4) + .5, .5, side - 1, size.height() - 1), 3, 3)
    painter.end()
    return picture


class SaveTemplate(QDialog):
    """The name, the parts and, when several people are on the photo, whose colours."""

    def __init__(self, parent, measured, who, name='', chosen=None):
        """`measured`: [(title of the person, {part: Colours}, whether the face is painted)]; `who`: the one to begin with.
        `chosen` None: all, but the skin only where the face is not painted."""
        super().__init__(parent)
        self.setWindowTitle('存成角色色彩範本')
        self.measured, self.wanted, self.own = measured, set(PARTS if chosen is None else chosen), chosen is not None
        column = QVBoxLayout(self)
        column.setSpacing(10)
        column.addWidget(label('名稱', 'Meta'))
        self.name = QLineEdit(name)
        self.name.setMaxLength(colour_template.NAME)
        self.name.setPlaceholderText('例如角色名')
        self.name.textChanged.connect(self._check)
        column.addWidget(self.name)
        self.who = QComboBox()
        for title, *_ in measured:
            self.who.addItem(title)
        self.who.setCurrentIndex(who)
        if len(measured) > 1:
            column.addWidget(label('取自', 'Meta'))
            column.addWidget(self.who)
        column.addWidget(label('要存的部位', 'Meta'))
        self.parts = {}
        for part in PARTS:
            row = QHBoxLayout()
            box = QCheckBox(TITLES[part])
            box.clicked.connect(self._chosen)
            colour = QLabel()
            row.addWidget(box, 1)
            row.addWidget(colour)
            column.addLayout(row)
            self.parts[part] = box, colour
        self.paint = label(NOTES['paint_save'], 'Meta', True)
        column.addWidget(self.paint)
        column.addWidget(label('顏色取自修好之後的畫面，包含目前的調色與追色。只存顏色，不含照片。', 'Meta', True))
        buttons = QDialogButtonBox()
        self.save = buttons.addButton('存成範本', QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton('取消', QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        column.addWidget(buttons)
        self.setMinimumWidth(330)
        self.who.currentIndexChanged.connect(self._show)
        self._show()

    def _chosen(self):
        self.own = True         # (what the user ticks stays, also for another person)
        self.wanted = {part for part, (box, _) in self.parts.items() if box.isChecked()} | (self.wanted - set(self._found()))
        self._check()

    def _found(self):
        return self.measured[self.who.currentIndex()][1]

    def _show(self):
        found, painted = self._found(), self.measured[self.who.currentIndex()][2]
        self.paint.setVisible(painted and 'skin' in found)
        for part, (box, colour) in self.parts.items():
            box.setEnabled(part in found)
            box.setChecked(part in found and part in self.wanted and (self.own or part != 'skin' or not painted))
            one = colour_template.swatch(found[part]) if part in found else None
            picture = QPixmap(34, 18)
            picture.fill(QColor(*one) if one else Qt.GlobalColor.transparent)
            colour.setPixmap(picture)
            set_tooltip(box, '' if part in found else '這張照片上沒有找到這個部位。')
        self._check()

    def _check(self):
        self.save.setEnabled(bool(colour_template.clean_name(self.name.text()) and self.taken()))

    def taken(self):
        """{part: Colours} that are to be kept."""
        found = self._found()
        return {part: found[part] for part, (box, _) in self.parts.items() if part in found and box.isChecked()}


class ColourTemplates:
    """Part of the main window."""

    def _init_templates(self, data_path):
        self.templates = Templates(Path(data_path) / 'colour-templates')
        self.template_items = None              # [Template] once the folder has been read
        self.template_fits = deque(maxlen=400)  # (match, what else it colours, what it was made for) of this session
        self.template_saving = False

    def _template_panel(self):
        fold = self.template_fold = Fold(TITLE, 'colour-templates', self.settings)
        self.template_hint = label(EMPTY, 'Meta', True)
        fold.addWidget(self.template_hint)
        listing = self.template_list = QListWidget()
        listing.setIconSize(SWATCH)
        listing.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        listing.setTextElideMode(Qt.TextElideMode.ElideRight)
        listing.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        listing.setAccessibleName(TITLE)
        listing.itemClicked.connect(self._template_clicked)
        listing.itemActivated.connect(self._template_clicked)
        listing.customContextMenuRequested.connect(self._template_menu)
        listing.hide()
        fold.addWidget(listing)
        row = QHBoxLayout()
        self.template_save = QPushButton('存成範本…')
        set_tooltip(self.template_save, '從這張照片修好之後的畫面，存下頭髮（假髮）、服裝和皮膚的顏色。')
        self.template_save.clicked.connect(lambda: self._save_template())
        self.template_more = QPushButton('管理')
        self.template_more.clicked.connect(lambda: self._template_menu(None))
        row.addWidget(self.template_save, 1)
        row.addWidget(self.template_more)
        fold.addLayout(row)
        return fold

    # --- the list
    def _load_templates(self, choose=None):
        """Read the folder on a worker. `choose`: the id of the template that becomes the reference."""
        self.template_items = self.template_items or []

        def loaded(result, error):
            if error:
                self._message(tr('無法讀取範本') + ' · ' + str(error))
                return
            items, problems = result
            self._show_templates(items)
            if problems:
                self._message(tr(f'略過 {len(problems)} 個損壞的範本檔案：') + listed(name for name, _ in problems[:3]))
            wanted = next((item for item in items if item.id == choose), None)
            if wanted is not None:
                self._choose_template(wanted)
            self._sync_templates()
        self._job(lambda _: self.templates.all(), loaded, busy=False)

    def _show_templates(self, items):
        self.template_items = items
        self.template_list.clear()
        for template in items:
            picture, icon = swatches(template.swatches()), QIcon()
            for mode in (QIcon.Mode.Normal, QIcon.Mode.Selected):       # (else the chosen one is tinted)
                icon.addPixmap(picture, mode)
            item = QListWidgetItem(icon, template.name)
            item.setData(Qt.ItemDataRole.UserRole, template)
            item.setToolTip(template.name)
            item.setSizeHint(QSize(0, SWATCH.height() + 12))
            self.template_list.addItem(item)
        rows = min(ROWS, len(items))
        self.template_list.setFixedHeight(rows * (SWATCH.height() + 12) + 2 * self.template_list.frameWidth() + 4)
        self.template_list.setVisible(bool(items))
        self.template_hint.setVisible(not items)

    def _template(self):
        """The template that is the reference, or None."""
        return self.reference if isinstance(self.reference, Template) and not self.reference_loading else None

    def _template_clicked(self, item):
        template = item.data(Qt.ItemDataRole.UserRole)
        if template is not self._template():
            self._choose_template(template)

    def _choose_template(self, template):
        """Make it the reference. No photo changes yet."""
        self.reference_epoch += 1
        self.reference, self.reference_file, self.reference_loading = template, None, False
        colours = template.swatches()
        self.ref_image.setPixmap(swatches(colours, QSize(150, 26)))
        set_text(self.ref_name, f'範本 · {template.name}')
        set_tooltip(self.ref_name, template.name)
        self.swatches.set_colors([list(colour) for colour in colours.values()])
        self._sync()

    def _drop_template(self):
        """The reference was a template that is gone."""
        self.reference_epoch += 1
        self.reference = self.reference_file = None
        set_text(self.ref_image, '選擇要模仿的色調')
        set_text(self.ref_name, '照片或 sRGB 3D LUT')
        set_tooltip(self.ref_name, '')
        self.swatches.set_colors([])
        self._sync()

    # --- which parts
    def _regions_shown(self, shot):
        """The parts of the photo the match is for, as the row 套用到 shows them: with a template at least one."""
        template, own = self._template(), shot.match_regions
        if template is None or shot.match is not None and not colour_template.only_parts(shot.match):
            return own
        return self._template_regions(shot, template)

    @staticmethod
    def _template_regions(shot, template):
        """The parts a template is laid on: those chosen on the photo, else all it has; of the person chosen there."""
        parts = [part for part in PARTS if part in template.parts]
        chosen = [part for part in parts if part in shot.match_regions]
        return match_region.at(chosen or parts, match_region.who(shot.match_regions))

    def _region_choice(self, shot, index):
        """The parts after a click on 整張 (0) or on one of them; None: refused, a template is for parts only."""
        shown = self._regions_shown(shot)
        chosen = {part for part in PARTS if part in shown} ^ {PARTS[index - 1]} if index else ()
        if not chosen and (colour_template.only_parts(shot.match) or shot.match is None and self._template() is not None):
            self._message(NOTES['keep_one'])
            return None
        return match_region.at(chosen, match_region.who(shot.match_regions))

    # --- on the photo
    def _apply_template(self):
        """分析並追色 with a template as the reference (`_match` has looked whether it can be done now)."""
        from .desktop import MatchRequest, PhotoChange
        shot, template, epoch = self.current, self.reference, self.reference_epoch
        regions = self._template_regions(shot, template)
        key = template, shot.grade, shot.film, match_region.who(regions)
        done = self._template_made(shot.match)
        if done is not None and done[2] == key and shot.match_regions == regions:
            self._message(NOTES['again'])
            return
        self._finish_drag_edit()
        revision = shot.match_revision
        request = self.matching[shot] = MatchRequest(epoch, self.undo_history[-1] if self.undo_history else None)
        work = self._template_fit(shot, regions, key)
        self._sync()

        def completed(result, error):
            if self.matching.get(shot) is not request:
                return
            del self.matching[shot]
            if epoch == self.reference_epoch and revision == shot.match_revision:
                if error:
                    if self.current is shot:
                        self._alert('無法套用範本', error)
                elif not result.parts:
                    if self.current is shot:
                        self._message(NOTES['nothing'].format(name=template.name))
                else:
                    self._finish_drag_edit()
                    laid = colour_template.without_paint(self._template_regions(shot, template), shot.match_regions, self._template_made(result)[3])
                    change = PhotoChange.apply(shot, match=result, match_p1=None, reference_epoch=epoch, fitted_mode=shot.match_mode,
                                               match_regions=laid)
                    if change is not None:
                        self._record_edit('套用角色色彩範本', (change,))
                    if self.current is shot:
                        self._queue_preview(1)
                        self._message(self._template_note(shot) or self._fit_note(shot))
            self._sync()
        self._job(work, completed)

    def _template_fit(self, shot, regions, key=None):
        """What a worker does to lay the template on the photo: gives the Match."""
        template, content = self.reference, (shot.photo.image, *self._render_snapshot(shot)[3:6])
        grade, film, who = shot.grade, shot.film, match_region.who(regions)
        strengths, own = (shot.tone / 100, shot.chroma / 100, shot.skin / 100), shot.match_regions

        def work(_status):
            found = match_region.on_photo(*content, strict=False).of(who)
            match = colour_template.fit(template, found, grade, film)
            paint = colour_template.painted(found)
            laid = colour_template.without_paint(regions, own, paint)
            self.template_fits.append((match, colour_template.beside(found, match, laid, strengths), key, paint))
            return match
        return work

    def _template_refit(self, shot):
        """The same for `_fit_parts`, after another person was chosen; None: the reference is no template."""
        return self._template_fit(shot, shot.match_regions) if self._template() is not None else None

    def _template_made(self, match):
        return next((item for item in reversed(self.template_fits) if item[0] is match), None) if match is not None else None

    def _template_note(self, shot):
        """The sentence under the buttons while it is about a template, else None."""
        if shot is None or shot.photo is None or shot in self.matching:
            return None
        template = self._template()
        if template is not None and shot.match is None:
            names = match_region.listed(self._template_regions(shot, template))
            return NOTES['ready'].format(parts=names, name=template.name)
        if template is not None and shot.reference_epoch != self.reference_epoch:
            return NOTES['other'].format(name=template.name)
        known = self._template_made(shot.match)
        if known is None:
            return None
        wanted = {*shot.match_regions, *(('edge',) if {'hair', 'clothes'} & set(shot.match_regions) else ())}
        spilt = {part: share for part, share in known[1].items() if part in wanted}
        paint = known[3] and 'skin' not in shot.match_regions and any(item.part == 'skin' for item in shot.match.parts)
        if not spilt and not paint:
            return None
        lines, parts = [self._fit_note(shot)], [part for part in PARTS if part in spilt]
        if parts:
            lines.append(NOTES['beside'].format(parts=match_region.listed(parts), share=round(100 * max(spilt[part] for part in parts))))
        if 'edge' in spilt:
            lines.append(NOTES['edge'])
        if paint:
            lines.append(NOTES['paint'])
        return '\n'.join(map(tr, lines))

    # --- on many
    @staticmethod
    def _batch_regions(reference, photo, match):
        """The parts a photo of a batch has got `match` on."""
        run = reference.pixels
        return run.regions_of(match) if isinstance(run, colour_template.ForBatch) else match_region.for_photo(reference.anchor.match_regions, photo.match_regions)

    def _template_batch(self, shot, anchor):
        """The BatchReference of 批次追色 and 批次匯出."""
        parts = match_region.at(self._template_regions(shot, self.reference), None)
        run = colour_template.ForBatch(self.reference, parts, (anchor.tone, anchor.chroma, anchor.protect))
        return BatchReference(run, shot.match_mode, replace(anchor, match_regions=parts), anchor.tone, anchor.chroma, anchor.protect)

    def _template_batch_notes(self, reference):
        """What the notice after a batch says about the photos that need a look: [text]."""
        run = reference.pixels if reference is not None else None
        if not isinstance(run, colour_template.ForBatch):
            return []
        lines = []
        if run.without:
            lines.append(tr(f'{len(run.without)} 張沒有找到範本裡的部位，沒有改動：') + _names(run.without))
        paint = [path for path, (*_, regions) in run.done.items() if 'skin' in run.regions and 'skin' not in regions]
        self.template_fits.extend((match, beside, None, path in paint) for path, (match, beside, _) in run.done.items())
        spilt = [path for path, (_, beside, _) in run.done.items() if beside]
        if paint:
            lines.append(tr(f'{len(paint)} 張臉上有妝，沒有套用皮膚：') + _names(paint))
        if spilt:
            lines.append(tr(f'{len(spilt)} 張有同色的地方，可能跟著變色或分界不準，請放大看：') + _names(spilt))
        return lines

    # --- saving
    def _save_template(self, replaced=None):
        """Measure the finished picture on a worker, then ask for the name. `replaced`: the template saved again."""
        shot = self.current
        if shot is None or shot.photo is None or self.template_saving:
            return
        self._finish_drag_edit()
        settled = (self.preview_pixels is not None and self.last_preview == self.preview_revision and not self.preview_running
                   and not self.preview_failed and shot.decoded_options == (shot.raw, shot.negative))
        if not settled or self._hover_film(shot) or self._trial_film(shot):
            self._message('預覽更新完再按一次「存成範本」。')
            return
        if self.mask_page.viewed(shot.optics) is not shot.optics:
            # (3.3: the picture on screen is without what the masks do; a template is of the finished photo)
            self._message('「隱藏全部效果」開著時量不到遮罩的效果。請先按「顯示全部效果」，預覽更新完再按一次「存成範本」。')
            return
        finished, base, snapshot = self.preview_pixels, self.preview_renderer.base, self._render_snapshot(shot)[3:6]
        image, analysis, version2 = shot.photo.image, shot.analysis, shot.portrait.v2 != type(shot.portrait.v2)()
        self.template_saving = True
        self._message('正在量這張照片的顏色…')
        self._sync_templates()

        def work(_status):
            # Portrait V2 may have moved the person away from the picture everything else is found on.
            found = match_region.look(base.image) if version2 and base is not None else match_region.on_photo(image, *snapshot, strict=False)
            return colour_template.measure_each(found, finished, image, analysis)

        def completed(result, error):
            self.template_saving = False
            self._sync_templates()
            if error:
                self._alert('無法存成範本', error)
                return
            measured, people = result
            if self.current is not shot:
                return                          # (another photo is shown: the question would be about that one)
            if not measured[0][1]:
                self._message('這張照片沒有找到頭髮、皮膚或服裝，不能存成範本。')
                return
            self._message('')
            self._ask_template(measured, self._whose(shot, measured, people), replaced)
        self._job(work, completed)

    def _whose(self, shot, measured, people):
        """The row of `measured` to begin with: the person who is chosen, else the largest one."""
        if people is None or len(measured) < 2:
            return 0
        place = match_region.who(shot.match_regions) or self._person()
        number = people.match((place,)).get(place) if place is not None else None
        if number is None:
            boxes = {number: people.persons[number].box for number, *_ in measured[1:]}
            number = max(boxes, key=lambda one: (boxes[one][2] - boxes[one][0]) * (boxes[one][3] - boxes[one][1]))
        return next((row for row, item in enumerate(measured) if item[0] == number), 0)

    def _ask_template(self, measured, who, replaced):
        titled = [(EVERYBODY if number is None else PERSON.format(number=number + 1), *rest) for number, *rest in measured]
        name, chosen = (replaced.name, tuple(replaced.parts)) if replaced is not None else ('', None)
        while True:
            dialog = SaveTemplate(self, titled, who, name, chosen)
            if exec_localized(dialog) != QDialog.DialogCode.Accepted:
                return
            name, chosen, who = colour_template.clean_name(dialog.name.text()), tuple(dialog.taken()), dialog.who.currentIndex()
            same = next((item for item in self.template_items or () if item.name.casefold() == name.casefold()), None)
            if same is None or same is replaced or self._ask_replace(name):
                break
        made = Template(name, dialog.taken())
        old = same or replaced
        if old is not None:
            made = replace(made, id=old.id)
        self._change_templates(lambda: self.templates.save(made), f'已存成範本「{name}」', choose=made.id)

    def _ask_replace(self, name):
        box = QMessageBox(QMessageBox.Icon.Question, '取代範本', f'已經有叫「{name}」的範本，要用這次的顏色取代嗎？已套用的照片不會變。', parent=self)
        yes = box.addButton('取代', QMessageBox.ButtonRole.AcceptRole)
        no = box.addButton('改名稱', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        exec_localized(box)
        return box.clickedButton() is yes

    def _change_templates(self, change, done, choose=None):
        """A change to the folder on a worker, then the list again."""
        def completed(_result, error):
            if error:
                self._alert('範本沒有存好', error)
            elif done:
                self._message(done)
            self._load_templates(choose if not error else None)
        self._job(lambda _: change(), completed)

    # --- 管理
    def _template_menu(self, point):
        item = self.template_list.itemAt(point) if point is not None else self.template_list.currentItem()
        template = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        ready = self.current is not None and self.current.photo is not None
        menu = QMenu(self)
        for title, act, on in (('改名…', self._rename_template, template is not None),
                               ('用目前照片重存…', self._save_template, template is not None and ready),
                               ('刪除', self._delete_template, template is not None),
                               (None, None, None),
                               ('匯出成檔案…', self._export_template, template is not None),
                               ('匯入檔案…', lambda _: self._import_templates(), True)):
            if title is None:
                menu.addSeparator()
                continue
            menu.addAction(title, lambda act=act: act(template)).setEnabled(on)
        place = (self.template_list.viewport().mapToGlobal(point) if point is not None
                 else self.template_more.mapToGlobal(self.template_more.rect().bottomLeft()))
        exec_localized(menu, place)

    def _rename_template(self, template):
        text, accepted = QInputDialog.getText(self, tr('範本改名'), tr('名稱'), text=template.name)
        name = colour_template.clean_name(text)
        if not accepted or not name or name == template.name:
            return
        self._change_templates(lambda: self.templates.save(replace(template, name=self.templates.free_name(name, template.id))),
                               '', choose=template.id if template is self._template() else None)

    def _delete_template(self, template):
        box = QMessageBox(QMessageBox.Icon.Question, '刪除範本', f'要刪除範本「{template.name}」嗎？已套用的照片不會變。', parent=self)
        yes = box.addButton('刪除', QMessageBox.ButtonRole.DestructiveRole)
        no = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        exec_localized(box)
        if box.clickedButton() is not yes:
            return
        if template is self._template():
            self._drop_template()
        self._change_templates(lambda: self.templates.remove(template), f'已刪除範本「{template.name}」')

    def _export_template(self, template):
        safe = ''.join('_' if char in '\\/:*?"<>|' else char for char in template.name).strip('. ') or 'template'
        folder = Path(self.settings.value('colour_template_folder') or Path.home())
        name, _ = file_dialogs.getSaveFileName(self, tr('匯出角色色彩範本'), str(folder / (safe + SUFFIX)), f'{tr(TITLE)} (*{SUFFIX})')
        if not name:
            return
        path = Path(name)
        path = path if path.suffix.lower() == SUFFIX else path.with_name(path.name + SUFFIX)
        self.settings.setValue('colour_template_folder', str(path.parent))

        def completed(_result, error):
            if error:
                self._alert('範本沒有存好', error)
            else:
                self._message(f'已匯出範本 {path.name}')
        self._job(lambda _: colour_template.write_file(path, template), completed)

    def _import_templates(self):
        folder = str(self.settings.value('colour_template_folder') or Path.home())
        names, _ = file_dialogs.getOpenFileNames(self, tr('匯入角色色彩範本'), folder, f'{tr(TITLE)} (*{SUFFIX})')
        if names:
            self.settings.setValue('colour_template_folder', str(Path(names[0]).parent))
            self._take_in_templates(tuple(map(Path, names)))

    def _take_in_templates(self, paths):
        def work(_status):
            taken, refused = [], []
            for path in paths:
                try:
                    taken.append(self.templates.take_in(path))
                except (TemplateError, OSError) as error:
                    refused.append((path.name, error))
            return taken, refused

        def completed(result, error):
            taken, refused = result if not error else ([], [('', error)])
            if refused:
                self._alert('有範本沒有匯入', '\n'.join(f'{name}：{tr(str(why))}' if name else str(why) for name, why in refused))
            if taken:
                self._message(f'已匯入 {len(taken)} 個範本')
            self._load_templates(taken[0].id if len(taken) == 1 else None)
        self._job(work, completed)

    # --- showing
    def _sync_templates(self):
        """The end of `_sync`."""
        if self.template_items is None and self.pages.currentIndex() == 0:
            self._load_templates()
        shot, template = self.current, self._template()
        ready = shot is not None and shot.photo is not None
        self.template_save.setEnabled(ready and not self.template_saving)
        row = next((index for index in range(self.template_list.count())
                    if self.template_list.item(index).data(Qt.ItemDataRole.UserRole) is template), -1)
        self.template_list.setCurrentRow(row)
        set_text(self.match_button, APPLY if template is not None else FIT)
        self.same_scene_toggle.setVisible(template is None)
        self.ref_image.setFixedHeight(150 if template is None else 42)      # (three colours need no room for a photo)
        # Whole photo, or a part the template does not have: nothing to lay on it.
        fixed = ready and (template is not None and shot.match is None or colour_template.only_parts(shot.match))
        fits = {item.part for item in shot.match.parts} if fixed and shot.match is not None else set(template.parts) if fixed else ()
        self.region_row.group.button(0).setEnabled(not fixed)
        for index, part in enumerate(PARTS, 1):
            self.region_row.group.button(index).setEnabled(not fixed or part in fits)


def _names(paths):
    names = [path.name for path in list(paths)[:6]]
    return '\n' + '\n'.join(names) + ('\n…' if len(paths) > 6 else '')
