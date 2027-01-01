"""Studio 2.5: copy a photo's settings by group and paste them onto other photos.

Owner 2026-12-23: "a shortcut like Ctrl C / Ctrl V (Command C / Command V) to copy the edits I made on this
photo, as in Lightroom: it asks which ones to copy, and they are pasted onto other photos." Before this the
application copied everything or nothing (Ctrl+Shift+C / Ctrl+Shift+V, which stay as they are).

Every setting of a photo belongs to exactly one group here (a test holds the lists to the dataclasses, so a
setting added later cannot be left out unnoticed). `chosen` gives the values a photo gets when some groups of
another photo's settings are pasted onto it.
"""
from dataclasses import fields, replace

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QPushButton,
                               QVBoxLayout)

from . import denoise_order, glow2, lens_checked, match_region, one_person, scene_effects, sky
from .color import Color
from .edit_state import EditSettings
from .frame_change import placed
from .imaging import Optics
from .raw_engine import COLOUR_FIELDS, RawOptions
from .retouch import METHOD as RETOUCH_METHOD, needs_method
from .widgets import label

# (id, title, on unless the user chose otherwise). Off at first: what is placed on one photo's picture and
# does not fit another photo without a look (masks, lights, strokes, the film base's sample), as in Lightroom.
GROUPS = (
    ('white_balance', '白平衡', True),
    ('tone', '曝光與影調', True),
    ('curves', '曲線與色階', True),
    ('colour', '顏色（飽和度、混色器、顏色分級、點顏色）', True),
    ('film', '底片風格', True),
    ('match', '追色', True),
    ('effects', '效果（柔光、暗角、顆粒、紋理、清晰度、去朦朧）', True),
    ('detail', '細節與 RAW 顯影（銳利化、雜訊、鏡頭校正、顯影方式）', True),
    ('portrait', '人像修飾', True),
    ('lens_blur', '鏡頭模糊', True),
    ('rays', '創意光束', True),
    ('sky', '換天空', False),
    ('scene_effects', '場景特效', False),
    ('crop', '裁切', False),
    ('geometry', '幾何', False),
    ('lighting', '打光（重新打光、棚燈、光束）', False),
    ('masks', '遮罩', False),
    ('strokes', '修補、筆刷與液化', False),
    ('negative', '負片轉換', False),
)
IDS = tuple(group[0] for group in GROUPS)
DEFAULT = frozenset(name for name, _, on in GROUPS if on)

# The settings of each group, by the object they live in.
GRADE = {
    'white_balance': ('warmth', 'tint', 'neutral_balance'),
    'tone': ('exposure', 'contrast', 'highlights', 'shadows', 'whites', 'blacks'),
    'curves': ('curves', 'levels'),
    'colour': ('saturation', 'vibrance', 'hsl', 'wheels', 'blending', 'balance', 'points'),
}
OPTICS = {
    'effects': ('glow', 'halation', 'radius', 'threshold', 'vignette', 'vignette_midpoint', 'vignette_feather',
                'texture', 'clarity', 'dehaze', 'grain', 'grain_size', 'bloom', 'bloom_threshold', 'bloom_knee',
                'bloom_radius', 'diffusion_mode', 'diffusion_amount', 'diffusion_radius', 'diffusion_scope',
                'diffusion_ring', 'glow_model'),
    'detail': ('denoise', 'denoise_detail', 'denoise_order'),
    'lighting': ('relight', 'relight_x', 'relight_y', 'relight_radius', 'relight_distance', 'relight_warmth',
                 'relight_shadows', 'studio_lights', 'light_shafts', 'light_model', 'light_ambient'),
    'masks': ('masks',),
    'lens_blur': ('lens',),
    'rays': ('rays',),
    'sky': ('sky',),
    'scene_effects': ('scene_effects',),
}
RAW = {
    'white_balance': ('wb_kelvin',),
    'detail': tuple(item.name for item in fields(RawOptions) if item.name not in ('wb_kelvin', 'distortion', 'lens_settled', *COLOUR_FIELDS)),
    'geometry': ('distortion',),            # (Lightroom's Distortion is a Geometry slider; it is kept with the develop)
}
# Whole settings of the photo.
WHOLE = {
    'detail': ('lens_kept',),
    'film': ('film',),
    'match': ('match', 'tone', 'chroma', 'skin', 'match_mode', 'fitted_mode', 'match_p1', 'match_guard',
              'match_regions'),
    'portrait': ('portrait',),
    'strokes': ('strokes',),
    'crop': ('crop',),
    'geometry': ('geometry',),
    'negative': ('negative',),
}
PARTS = (('grade', Color, GRADE), ('optics', Optics, OPTICS), ('raw', RawOptions, RAW))


def stored(value):
    """The groups a stored choice names ('tone,colour,...'), or the default when nothing usable is stored."""
    if not isinstance(value, str) or not value:
        return DEFAULT
    names = frozenset(name for name in value.split(',') if name in IDS)
    return names or DEFAULT


def chosen(source, target, groups):
    """The settings `target` (an EditSettings) gets when `groups` of `source` are pasted onto it: {name: value}
    for the settings of EditSettings that change hands. With every group it is `source.changes()`, save the lens
    correction where the target keeps its own (`_keeps_lens`). The method of a retouch: `portrait_for`; the version of
    glow, which effects and film look share: `glow2.pasted`; the order of noise reduction and AI selections:
    `denoise_order.pasted`."""
    groups = frozenset(groups)
    unknown = groups - set(IDS)
    if unknown:
        raise ValueError(f'unknown groups: {sorted(unknown)}')
    result = _taken(source, target, groups)
    if 'detail' in groups and _keeps_lens(source, target, groups):
        result['raw'] = replace(result['raw'], lens_correction=target.raw.lens_correction)
        result['lens_kept'] = target.lens_kept
    if 'detail' in groups:
        # (which list of lenses a photo knows is its own, until another correction is chosen for it)
        chosen_one = result['raw'].lens_correction != target.raw.lens_correction
        # (and the numbers are those of one photo's focal length and aperture: only a source that was chosen goes along)
        own = target.raw if source.raw.lens_profile.startswith('~') or not source.raw.lens_profile else replace(source.raw, lens_numbers='')
        result['raw'] = replace(result['raw'], lens_known=lens_checked.NOW if chosen_one else target.raw.lens_known,
                                lens_profile=own.lens_profile, lens_numbers=own.lens_numbers)
    if 'portrait' in groups:
        result['portrait'] = one_person.on_another(portrait_for(source.portrait, source if 'strokes' in groups else target), target.portrait)
    if 'match' in groups:
        result['match_regions'] = match_region.at(source.match_regions, None)       # (3.2: that one person is not on this photo)
    if groups & {'effects', 'film'}:
        optics = result.get('optics', target.optics)
        glowing = glow2.pasted(source, target, optics, result.get('film', target.film), 'effects' in groups, 'film' in groups)
        if glowing is not optics:
            result['optics'] = glowing
    if 'sky' in groups:
        result['optics'] = sky.on_another(result.get('optics', target.optics), target.optics)
    if 'scene_effects' in groups:
        result['optics'] = scene_effects.on_another(result.get('optics', target.optics), target.optics)
    if 'optics' in result:
        result['optics'] = denoise_order.pasted(source.optics, target.optics, result['optics'], 'detail' in groups)
    return result


def portrait_for(portrait, target):
    """3.1: another photo's portrait settings, with the strokes of `target`. Healed spots are drawn with the method in the
    portrait settings beside them (`Retouch.method`): settings that need none themselves (nothing is retouched, or only
    reshaped) leave it as it is there, or the spots of a photo of 3.0.1 would change without being asked for. A retouch
    takes its own along. 3.2: what is for single persons stays with the photo they are on (`one_person.on_another`)."""
    portrait = one_person.on_another(portrait, target.portrait)
    if needs_method(portrait, ()):
        return portrait
    return replace(portrait, method=target.portrait.method if needs_method(portrait, target.strokes) else RETOUCH_METHOD)


def _keeps_lens(source, target, groups):
    """3.1: whether the target's own lens correction stays although the develop settings are pasted. A photo edited
    before 3.1 has none for the sake of those edits (`EditSettings.lens_kept`). Nobody chose that: it does not
    switch another photo's correction off. And when things were placed on that photo's picture and stay there
    (masks, strokes, a crop), or it keeps a same-scene match of its own, the correction every photo starts
    with does not move the picture under them; one that was chosen for the source does."""
    if source.lens_kept or not target.lens_kept or source.raw.lens_correction != RawOptions().lens_correction:
        return source.lens_kept
    return _keeps_match(source, target, groups) or placed(replace(target, **_taken(EditSettings(), target, groups)))


def _keeps_match(source, target, groups):
    """Whether the target has a same-scene match and keeps it: it holds only with the develop settings it was made with, the
    lens correction among them. (Another photo's evidence is not pasted: `desktop._paste_photo_settings`.)"""
    def status(settings):
        return settings.match_p1.get('status') if settings.match_p1 is not None else None
    return status(target) == 'same-scene-paired' and ('match' not in groups or status(source) not in (None, 'cross-scene'))


def _taken(source, target, groups):
    result = {}
    for name, _, table in PARTS:
        taken = {field: getattr(getattr(source, name), field)
                 for group, names in table.items() if group in groups for field in names}
        if taken:
            result[name] = replace(getattr(target, name), **taken)
    for group, names in WHOLE.items():
        if group in groups:
            result.update({name: getattr(source, name) for name in names})
    return result


def _same(first, second):
    """Whether two settings are equal; a colour match holds arrays, which are equal only as the same object."""
    try:
        return bool(first == second)
    except ValueError:
        return first is second


def modified(settings, plain=None):
    """The groups in which a photo's settings differ from those of a photo nobody has edited (`plain`,
    by default the settings every photo starts with)."""
    plain = EditSettings() if plain is None else plain
    if settings.raw.lens_profile.startswith('~'):       # (what the program found for the lens is no edit: lens_sources)
        settings = replace(settings, raw=replace(settings.raw, lens_profile=''))
    changed = set()
    for name, _, table in PARTS:
        mine, theirs = getattr(settings, name), getattr(plain, name)
        # (The version of glow says nothing alone: it is there for a glow slider, or for a film look, which is not 效果. Nor does
        # the order of the noise reduction, or the list of lenses a photo was edited with.)
        changed.update(group for group, names in table.items()
                       if not all(_same(getattr(mine, field), getattr(theirs, field)) for field in names
                                  if field not in ('glow_model', 'denoise_order', 'lens_known', 'lens_numbers')))
    changed.update(group for group, names in WHOLE.items()
                   if not all(_same(getattr(settings, field), getattr(plain, field)) for field in names))
    if not (settings.portrait.in_use or plain.portrait.in_use):
        changed.discard('portrait')         # (a photo of 3.0.1 whose retouch was set back to 0 still names its method)
    return frozenset(changed)


def own_changes(settings):
    """`modified`, for the choice of what to copy: without a lens correction that is only off because the photo was
    edited before 3.1 (`EditSettings.lens_kept`)."""
    if settings.lens_kept:
        settings = replace(settings, raw=replace(settings.raw, lens_correction=RawOptions().lens_correction), lens_kept=False)
    return modified(settings)


class CopySettingsDialog(QDialog):
    """Which groups of the current photo's settings to copy. `groups()` after it is accepted. `changed`: the
    groups in which the photo differs from an unedited one, for the button that checks only those (as
    Lightroom's "Modified")."""

    def __init__(self, parent, selected=DEFAULT, changed=frozenset()):
        super().__init__(parent)
        self.changed = frozenset(changed)
        self.setWindowTitle('複製設定')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(12)
        layout.addWidget(label('選擇要複製的設定；按 Ctrl+V（Mac 為 Command+V）貼到選取的照片。', 'Meta', True))
        grid = QGridLayout()
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(7)
        self.boxes = {}
        rows = (len(GROUPS) + 1) // 2
        for index, (name, title, _) in enumerate(GROUPS):
            box = QCheckBox(title)
            box.setChecked(name in selected)
            box.toggled.connect(self._sync)
            self.boxes[name] = box
            grid.addWidget(box, index % rows, index // rows)
        layout.addLayout(grid)
        row = QHBoxLayout()
        for text, state in (('全選', True), ('全不選', False)):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, state=state: self._all(state))
            row.addWidget(button)
        self.modified_button = QPushButton('只選有修改的')
        self.modified_button.clicked.connect(lambda: self._set(self.changed))
        self.modified_button.setEnabled(bool(self.changed))
        self.modified_button.setToolTip('只勾選這張照片上和預設不同的設定。' if self.changed else '這張照片沒有修改過的設定。')
        row.addWidget(self.modified_button)
        defaults = QPushButton('預設選擇')
        defaults.clicked.connect(lambda: self._set(DEFAULT))
        row.addWidget(defaults)
        row.addStretch(1)
        layout.addLayout(row)
        self.even = QCheckBox()             # 3.2: shown when the window offers it (`offer_even`)
        self.even_note = label('', 'Meta', True)
        for widget in (self.even, self.even_note):
            widget.hide()
            layout.addWidget(widget)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.copy_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.copy_button.setText('複製設定')
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.copy_button.setDefault(True)
        self._sync()

    def offer_even(self, title, hint, on):
        """The choice what happens after a paste (even_faces.py), below the groups."""
        self.even.setText(title)
        self.even.setToolTip(hint)
        self.even.setChecked(on)
        self.even.show()

    def _set(self, names):
        for name, box in self.boxes.items():
            box.setChecked(name in names)

    def _all(self, state):
        self._set(IDS if state else ())

    def _sync(self):
        self.copy_button.setEnabled(bool(self.groups()))

    def groups(self):
        return frozenset(name for name, box in self.boxes.items() if box.isChecked())


def complete():
    """For the test: every setting of the photo and of its grouped parts is in exactly one group."""
    problems = []
    for name, kind, table in PARTS:
        listed = [field for names in table.values() for field in names]
        # (one that makes no two different is no setting, nor are the colours a photo's camera has)
        have = [item.name for item in fields(kind) if item.compare and item.name not in COLOUR_FIELDS]
        if sorted(listed) != sorted(have):
            problems.append((name, sorted(set(have) - set(listed)), sorted(set(listed) - set(have)),
                             sorted({field for field in listed if listed.count(field) > 1})))
    whole = [name for names in WHOLE.values() for name in names] + [name for name, _, _ in PARTS]
    have = [item.name for item in fields(EditSettings)]
    if sorted(whole) != sorted(have):
        problems.append(('photo', sorted(set(have) - set(whole)), sorted(set(whole) - set(have)), []))
    used = set(WHOLE) | {group for _, _, table in PARTS for group in table}
    if used != set(IDS):
        problems.append(('groups', sorted(set(IDS) - used), sorted(used - set(IDS)), []))
    return problems
