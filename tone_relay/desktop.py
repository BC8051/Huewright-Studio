"""Huewright's native Qt desktop application."""
from collections import deque
from concurrent.futures import CancelledError, ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field, replace
from threading import Event, Lock
import atexit
import faulthandler
import logging
import os
from pathlib import Path
import sqlite3
import zlib
from datetime import datetime
import sys
import threading
import traceback
from time import monotonic, strftime, time_ns

os.environ.setdefault('OMP_NUM_THREADS', '4')
os.environ.setdefault('OPENBLAS_NUM_THREADS', '2')

import cv2
import numpy as np
from PIL import ImageCms
from PySide6.QtCore import (QByteArray, QDir, QEvent, QItemSelectionModel, QObject, QPoint, QRunnable, QSettings, QSignalBlocker,
                            QSize,
                            QStandardPaths, Qt, QThreadPool, QTimer, QUrl, Signal, Slot)
from PySide6.QtGui import (QAction, QActionGroup, QColor, QCursor, QDesktopServices, QIcon, QImage,
                           QKeySequence, QPixmap)
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QComboBox,
                               QDialog, QDialogButtonBox, QFileDialog, QFileSystemModel, QFrame,
                               QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar,
                               QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QSplitter, QStackedWidget, QTabBar, QTreeView,
                               QVBoxLayout, QWidget)
from shiboken6 import isValid

from . import __build__, __release__, __version__
from .adobe import is_camera_raw, later_sidecar_settings, packet_settings, save_raw_sidecar, xml_text
from . import bright_spots, brush_wheel, colour_range
from .batch import (BatchPhoto, BatchProgress, BatchReference, BatchResult, SameSceneBatch, export_groups,
                    process_batch)
from .color import (Color, GradeWheel, Match, PointColor, as_float, build_cube, fit_match,
                    neutral_balance, palette, point_color_mask, rgb_to_lab)
from .color_gpu import accelerator
from . import lens_gpu
from . import photo_grid
from .libraw_threads import xtrans_passes
from .raw_develop import stage_times
from .curves import CHANNELS, IDENTITY, Levels
from .denoise import backend_label, denoise_key
from .depth import DEPTH_KINDS, ready as depth_ready
from .develop_dialog import DevelopDialog
from .edit_state import CatalogMark, EditSettings, EditStore, catalog_busy, file_signature, look_digest
from . import cameras, copy_settings, shortcuts
from . import colour_mist, denoise_order, glow2, light_scene, look_thumbnail, mask_grade, one_person
from .shortcuts import LightroomCommands
from .photoshop import beside as beside_their_photos
from .photoshop_window import PhotoshopTrip
from .social_window import SocialSheets
from .eye_view import Eyes
from .card_import_dialog import CardImport
from .client_proof_dialog import ClientProof
from .compare_view import Compare
from .capture_line import CaptureLine
from .fuji_panel import CameraColours, FujiPanel
from .camera_updates_panel import DownloadedColours
from .crop import crop_pixels
from .geometry import Geometry, apply_pixels as apply_geometry
from .crop_tool import CropCommands, PAGE as CROP_PAGE
from .copy_settings import CopySettingsDialog
from .even_faces import EvenFaces
from .photo_filter import Elided, PhotoFilter
from .exports import ADOBE_DOWNLOAD, Formats, find_adobe, find_dnglab, planned_tails, safe_stem
from .export_presets import VersionNames
from .export_simple import FOLDER_NOTE, TAKE_REFERENCE, TAKE_REFERENCE_TIP, SimpleExportDialog, as_exported, chosen_folder, interface as export_interface
from .failures import UnsupportedRaw, describe
from .film import BUILTINS, CATEGORIES, PAPERS, Film, import_preset, preset_files
from .film_negative import Negative
from .grade_choices import HueSwatches, MaskThumbnails, mask_shape, mask_type_icon
from .mask_page import MASK_PAGE, MaskPage
from . import mask_numbers
from .group_view import Groups
from .grade_widgets import ColorScopes, ColorWheel, CurveEditor, ScopeData
from . import file_dialogs, former_name, one_window, scene
from .sidecar import Names, Row, find, unseen
from .xmp_history import VersionsDialog, XmpHistory
from .ai_masks import AI_MASK_LABELS, FINE_LOST, SCENE_KINDS
from .memory_budget import recent_bytes
from .imaging import (BRUSH_STROKES, LightMask, MaskPart, Optics, PHOTO_EXTS, Photo, RAW_EXTS, load_photo,
                      is_photo, quick_kelvin_preview, quick_preview, resize_photo, thumbnail_photo)
from .thumbnail_cache import ThumbnailCache
from .i18n import (DEFAULT_LANGUAGE, LANGUAGES, combo_label, exec_localized, listed, localize,
                   set_language, set_text, set_tooltip, tr)
from .lut_input import CubeLook, read_cube
from .model_dialog import ModelDialog
from .model_store import REGISTRY, configure_store
from .narrow_rows import FitTexts, NarrowRow, SignButton, halves, side_by_side, whole
from .output_dialog import OutputFinishControls, stored as stored_value
from .portrait_pose import lower_leg_segments
from . import live_view
from . import zone_scope
from . import pointer_rgb
from .ui_watch import StallWatch
from .preview import PreviewProgress, PreviewRenderer
from . import camera_updates, lens_sources, raw_denoise
from .raw_denoise_ui import RawDenoiseRow
from .raw_engine import CLEAN_FIELDS, LEGACY, LOOK_FIELDS, SHADE_FIELDS, RawOptions
from .removal import spot_selection
from .removal_panel import RemovalPanel
from .reshape import (BODY_CONTROLS, FACE_CONTROLS, Reshape, chest_available, clothes_held, facing_away, length_legs,
                      pose_guides, protected_clothing)
from . import eye_veins, face_form, skin_steps
from .retouch import METHOD as RETOUCH_METHOD
from .retouch import (Analysis, Retouch, Stroke, analyze, analyze_pose, has_retouch, needs_method,
                      skin_selection)
from .scene_match import ReferenceGroup, combine_scenes, sample_scene
from . import same_scene
from .content_guard import ContentGuard, TEXT as GUARD_TEXT, missing_models
from . import match_region, match_report, quit_reason
from .album_panel import Albums
from .history_panel import HistoryPanel
from .lens_panel import LensCorrection
from .moved_photos import MovedPhotos
from .open_rules_dialog import OpenRules
from .photo_copies import file_of, number_of
from .virtual_copies import VirtualCopies, title_of
from .beside import SCAN, SettingsBeside
from .closing import WorkAtClose
from .rays_final import RaysAtFileQuality
from .parts_final import PartsAtFileQuality
from .lens_blur_panel import LensPanel, transfer
from .creative_rays_panel import RaysPanel
from .one_person_panel import SinglePerson
from .colour_template import Template
from .colour_template_panel import ColourTemplates
from .eye_look_panel import EyeLooks
from .scene_effects import facing
from .scene_effects_panel import EffectsPanel
from .sky_panel import SkyPanel
from .portrait_v2_panel import PortraitV2Panel
from .panel_widgets import EdgeToggle, Fold, QuickLook, Segmented, SubHead, hue_track, track
from .portrait_v2 import studio as portrait_v2
from .lens_analysis import pin_models
from .light_gizmo import LightGizmo
from .studio_controls import StudioControls, entry_open
from .tool_search import ToolSearch
from .update_center import UpdateCenter
from .widgets import (Canvas, DetailImage, Histogram, Knob, Palette, RowLabel, STYLE, guard_wheel, label, menu_action, photo_image,
                      photo_pixmap, reduced_image, release_button, thumbnail_icon)
from .workspace_style import WORKSPACE_STYLE
from .workspace import Rail, SOURCES, TOOLS, WORKSPACE_MODE_STYLE
from .presets import PRESET_THUMB, expand_preset, preset_preview, preset_sample

ASSETS = Path(__file__).with_name('assets')
PREVIEW = 1560
# 2.5: a HiDPI fit view is drawn from the half-size frame the preview decode already made (Photo.wide) while the
# photo shows at most this fraction of that frame's pixels; beyond it the photo is developed at full size.
# X-T5: from the half-size frame 42.5 dB against the full-size frame at 2200 px wide, 40.5 dB at 3000 px.
WIDE_VIEW = .8
# 2.8: a closing window stops the work under way at its next step and waits this long for what cannot be stopped in
# the middle (a native develop, a model start); then it closes and the program ends without it (see _leave). The
# catalog and a file the user asked for get the second time.
CLOSE_WAIT, CLOSE_WAIT_FILES = 4., 60.
CLOSE_SAVES = 3         # catalog saves that may fail in a closing window before the user is asked
WARM_DELAY = 1500       # ms a photo rests before its full-size frame is developed in the background
FLIPPING = .35          # s between two photos that are chosen: the user is going through them
REST_ON_PHOTO = 180     # ms he stays on one before it is developed then
# 2.8: thumbnails of photos whose settings changed without being shown are drawn in the background, one at a
# time, after the editor has been quiet for LOOK_QUIET ms; each render that had to stop because work began
# doubles the wait (up to LOOK_QUIET_MOST), a finished one sets it back.
LOOK_QUIET = 600
LOOK_QUIET_MOST = 4800
GUARD_CONTROLS = (('strength', '全局追色強度'), ('protection', '區域保護強度'), ('person', '人物及膚色'),
                  ('hair', '頭髮'), ('clothes', '衣物'), ('sky', '天空'), ('vegetation', '植被'),
                  ('neutral', '中性灰'), ('dark', '深色'), ('saturated', '高飽和材質'))
LOCAL_MASK_LABELS = type(AI_MASK_LABELS)({'linear': '線性漸層', 'radial': '放射漸層', 'brush': '筆刷', **AI_MASK_LABELS})
LOCAL_MASK_LABELS.open = AI_MASK_LABELS.open        # 3.3: the kinds that name what they select (a person, a colour, a thing)
# 2.8: what a component does to the mask it belongs to, and the sign it has in the list of components
MASK_PART_MODE_LABELS = (('add', '加入', '＋'), ('subtract', '減去', '－'), ('intersect', '相交', '∩'))
RESET_PHOTO_TITLE = '重設所有設定'
PROFILE_RAW_FIELDS = 'look', 'adaptive'     # 3.3: what of the RAW options the reset of 設定檔 owns (not 細節's any more)
# 3.3: under 顯影風格 (設定檔) while it cannot be chosen.
LOOK_NOT_RAW = '顯影風格只用於 RAW 照片。這張是相機或其他程式已經顯影好的影像（JPEG、HEIF、TIFF 等），所以不能選。'
LOOK_OTHER_ENGINE = '顯影風格只用於以 Legacy 顯影的 RAW 照片。'
REDEVELOPING_NOTE = '照片正在重新顯影，完成後再按一次「分析並追色」。'
DENOISE_BOTH_NOTE = 'AI RAW 降噪與 AI 降噪同時開啟：兩者效果會疊加，畫面容易變軟、像沒對到焦。建議一次只用其中一種。'
CAMERA_JPEG_ONLY = '相機 JPEG，不能當 RAW 編輯'        # over a RAW this version cannot unpack (3.0.1)
CANNOT_OPEN = '無法開啟這張照片'                       # (and for one without a JPEG inside)
CLOTHES_HELD_NOTE = '這張照片的{names}被衣物覆蓋，衣物保護開啟時滑桿沒有作用。'
CLOTHES_HELD_OFF = '這張照片關閉衣物保護'
METHOD_NOTE = '這張照片沿用先前版本的人像修飾，畫面與當時相同。'
METHOD_RENEW = '改用新版人像修飾'
GLOW_NOTE = '這張照片沿用先前版本的光暈，畫面與當時相同：彩色的燈不發光，紅暈的顏色固定。'
GLOW_RENEW = '改用新版光暈'
GLOW_RENEW_TIP = ('保留滑桿設定，照片的樣子會改變：彩色的燈有自己顏色的光暈，紅暈只出現在暗處的強光周圍。'
                  '可使用復原回到原有光暈。')
MIST_TIP = ('藍柔、橘柔、綠柔仿彩色的柔光濾鏡，依公開的對照照片模擬，和實際的濾鏡不完全相同。'
            '藍柔：柔光強，暗部帶一點藍並變淡，整體色偏輕。橘柔：整張染成暖橘，柔光弱，黑色仍然紮實。綠柔：整張淡綠，藍天偏青，柔光弱。')
MIST_NOTES = {'mist_blue': '柔光強，暗部帶一點藍並變淡，整體色偏輕。強度 50 約等於一片濾鏡，100 約等於兩片疊用。',
              'mist_orange': '整張染成暖橘，柔光弱，黑色仍然紮實。強度 50 約等於一片濾鏡，100 約等於兩片疊用。',
              'mist_green': '整張淡綠，藍天偏青，柔光弱。強度 50 約等於一片濾鏡，100 約等於兩片疊用。'}
CLOTHES_HELD_TIP = '衣物保護開啟時，這張照片的這個部位被衣物覆蓋，滑桿不會改變畫面。'
NO_FACE_NOTE = '這張照片找不到看得清楚的臉，五官比例無法調整。'
BACK_VIEW_TIP = '人物背對鏡頭，照片裡看不到胸部，這個滑桿不適用。胸圍寬度仍可調整。'
IMAGE_GLOBS = ' '.join(f'*{x}' for x in sorted(PHOTO_EXTS)) + ' *.HIF'
FILTER = f'影像檔案 ({IMAGE_GLOBS});;所有檔案 (*)'
REFERENCE_FILTER = f'參考照片或 LUT ({IMAGE_GLOBS} *.cube *.CUBE);;全部 (*)'
HUES = ['紅', '橘', '黃', '綠', '青', '藍', '紫', '洋紅']
MATCH_MODES = [
    ('跨場景 · 保留原場景色', 'scene'),
    ('整體色盤 · 主體與背景', 'distribution'),
    ('像素對應 · 同一構圖', 'aligned'),
]
WHOLE_PHOTO = '整張'
REGION_TIP = ('只追選取的部位，可以多選：參考照的頭髮對這張照片的頭髮，其他部位也一樣。皮膚不含眼睛，服裝包括配件和道具。'
              '部位固定用「整體色盤」的做法。匯出的 .cube 和 Adobe 設定檔裡仍是整張的追色。')
# 2.8.0 QA: with no face the panel said 分析完成，可預覽皮膚遮罩 and most sliders silently did nothing.
NO_FACE_NOTE = '這張照片沒有找到臉：眼睛、牙齒、嘴唇、腮紅、黑眼圈與修痘不會作用；膚質滑桿只作用在辨識到的皮膚上。'
SKIN_PRESETS = [
    ('自然紋理', (.26, .08, .0)),
    ('一般磨皮', (.46, .17, .0)),
    ('冷白皮', (.41, .21, .68)),
    ('柔焦磨皮', (.73, .16, .0)),
]
FACE_PRESETS = [
    ('自然比例', {'face_width': -.10, 'jaw': -.12, 'eyes': .12}),
    ('俐落輪廓', {'cheeks': -.16, 'jaw': -.23, 'chin': .14, 'nose': -.08}),
    ('Cosplay 大眼', {'face_width': -.18, 'jaw': -.20, 'eyes': .38, 'eye_spacing': .08, 'chin': -.08}),
]
BRUSHES = [
    ('瀏覽與比較', None, '拖曳分割線，比較處理前後。'),
    ('AI 污點移除', 'ai_remove', '點一下、刷過污點，或畫一圈把它圍住（圈內全部重建）。放開後用 LaMa 重建紋理。'),
    ('去雜毛 · 保護筆刷', 'hair_keep', '在要保留的髮絲、配件或背景細節刷過。'),
    ('修復／背景雜物', 'heal', '在小瑕疵或背景雜物上塗刷，以周圍的影像填補。'),
    ('仿製／背景雜物', 'clone', '先按住 Alt／Option 點選乾淨處，再刷過要移除的區域。'),
    ('去紅眼筆刷', 'pupil', '刷過閃光燈造成的紅色瞳孔。'),
    ('局部提亮', 'dodge', '刷過需要提亮的區域。'),
    ('局部壓暗', 'burn', '刷過需要壓暗的區域。'),
    ('牙齒美白', 'teeth', '以小筆刷塗在牙齒上。'),
    ('液化推拉', 'liquify', '沿著要移動的方向短拖，調整筆刷範圍內的輪廓。'),
]

class RelativeWarmthKnob(Knob):
    """Keep the previous patch's fractional precision, in relative units."""
    SCALE = 1000

    def __init__(self):
        super().__init__('暖度偏移', -100*self.SCALE, 100*self.SCALE, divisor=self.SCALE)
        self.slider.setSingleStep(self.SCALE)
        self.slider.setPageStep(10*self.SCALE)
        self.box.setSingleStep(1)
        self.box.setDecimals(2)            # shown to 0.01 so the value fits the common column; the slider keeps 0.001
        set_tooltip(self.box, '顯影後的相對暖度；0 為不額外調色。不是 RAW 色溫。')

    def set_value(self, value):
        with QSignalBlocker(self.slider), QSignalBlocker(self.box):
            self.slider.setValue(round(value*self.SCALE))
            self._show(self.slider.value()/self.SCALE)

    @property
    def value(self):
        return self.slider.value()/self.SCALE


@dataclass(eq=False)
class Edit:
    path: Path
    entry: QListWidgetItem
    photo: Photo | None = None
    grade: Color = field(default_factory=Color)
    optics: Optics = field(default_factory=Optics)
    portrait: Retouch = field(default_factory=Retouch)
    analysis: Analysis | None = None
    strokes: tuple[Stroke, ...] = ()
    match: Match | None = None
    tone: int = 65
    chroma: int = 85
    skin: int = 40
    reference_epoch: int = -1
    match_mode: str = 'scene'
    fitted_mode: str | None = None
    match_revision: int = 0
    signature: tuple[int, int] | None = None
    settings_ready: bool = False
    catalog_mark: CatalogMark = CatalogMark()
    film: Film = field(default_factory=Film)
    raw: RawOptions = LEGACY
    negative: Negative = Negative()
    match_p1: dict | None = None
    match_guard: ContentGuard | None = None
    crop: tuple = (0., 0., 1., 1.)      # crop.py: the window of the photo that is shown and exported
    geometry: Geometry = Geometry()     # geometry.py: turns, mirror, straighten, perspective (before the crop)
    lens_kept: bool = False             # 3.1: edited before its lens could be corrected (EditSettings.lens_kept)
    match_regions: tuple[str, ...] = () # 3.3: the parts of the person the match is for (match_region.PARTS); (): all
    # Settings that produced the cached Photo (not necessarily the current
    # target while a Kelvin edit is being rendered).
    decoded_options: tuple[RawOptions, Negative] | None = None
    # As Shot comparison source, independent of the current Kelvin edit.
    compare_photo: Photo | None = None
    # 2.8: the settings `compare_photo` was developed with (`_comparison_options` of the settings of that moment).
    # When the noise amounts change beside a Kelvin edit or the AI noise reduction, it is developed again; before,
    # the old frame stayed and was later taken for the developed photo itself.
    compare_options: tuple | None = None
    # 2026-12-24: the badge and the thumbnail of an edited photo. `edited`: the settings are not the plain ones;
    # `edit_stamp` counts the changes of the settings in this session, `thumb_stamp` is the count the thumbnail
    # shows (they differ while the thumbnail is out of date).
    edited: bool = False
    edit_stamp: int = 0
    thumb_stamp: int = -1
    # 2.8: the thumbnail was made from the photo's settings (its preview, the picture kept of exactly these
    # settings, or a background render) and not from the file alone. An edited photo whose thumbnail is up to
    # date but plain is what the background render looks for (MainWindow._background_look).
    thumb_look: bool = False
    gone: bool = False                  # 3.2: a virtual copy that is not there (deleted, or not made yet): virtual_copies.py
    given_look: bool = False            # 3.2: not edited, and not plain: it looks as the rules made it (open_rules_dialog.py)

    @property
    def drawn(self):
        """Its thumbnail is made with its settings, not from the file alone."""
        return self.edited or self.given_look

    @property
    def file(self):
        """The file to read: `path`, but for a virtual copy, whose path is none."""
        return file_of(self.path)

    @property
    def title(self):
        return title_of(self.path)


def _same_frame(before, after):
    """True when two RAW settings differ only in what leaves the photo's geometry and analysis valid: the white
    balance and the develop's noise amounts. The canvas, zoom and scopes then stay while it is developed again."""
    return replace(before, wb_kelvin=after.wb_kelvin, **_clean_amounts(after)) == after


def _clean_amounts(raw):
    """The settings of the develop's cleaning steps (noise amounts, hot-site strength) in some RAW options, and of the manual
    vignetting: a change of them moves nothing in the picture."""
    return {name: getattr(raw, name) for name in (*CLEAN_FIELDS, 'ai_denoise', *LOOK_FIELDS, *SHADE_FIELDS)}


def _shade_changed(before, after):
    """Whether two (RAW options, negative) differ in the manual vignetting."""
    return (before is not None and after is not None and before[0] is not None and after[0] is not None
            and any(getattr(before[0], name) != getattr(after[0], name) for name in SHADE_FIELDS))


def _comparison_options(options):
    """What the 原圖 side is developed with: the other develop settings kept, the camera's As Shot white balance and,
    since 2.8, no AI RAW noise reduction (the owner set it to 80 and the picture was "exactly like the original":
    both sides had it, so the comparison showed nothing of the one effect of the develop the user asks for)."""
    raw, negative = options
    return replace(raw, wb_kelvin=0, ai_denoise=0.), negative


@dataclass
class PhotoChange:
    shot: Edit
    before: dict
    after: dict

    @classmethod
    def apply(cls, shot, **values):
        before, after = {}, {}
        for name, value in values.items():
            previous = getattr(shot, name)
            # Match can contain NumPy arrays. Reuse its identity for comparisons.
            if previous is value or (name != 'match' and previous == value):
                if name == 'raw' and value.lens_settled != previous.lens_settled:       # (does not count when two are compared)
                    shot.raw = replace(previous, lens_settled=value.lens_settled)
                continue
            before[name] = previous
            after[name] = value
            setattr(shot, name, value)
        return cls(shot, before, after) if after else None

@dataclass(frozen=True)
class HistoryEntry:
    title: str
    changes: tuple[PhotoChange, ...]

@dataclass(frozen=True)
class MatchRequest:
    reference_epoch: int
    previous_edit: HistoryEntry | None
    # The step that chose the parts of the person, when the match is only fitted for them (`_fit_parts`): what comes of
    # it belongs to that step.
    joins: HistoryEntry | None = None

class FullFrame:
    """One photo developed at full size, once, for whoever asks first (the zoomed view or the warm-up); the
    other waits for the same frame instead of developing the photo again."""

    def __init__(self, path, options):
        self.path, self.options = path, options
        self.pixels = None
        self._lock = Lock()
        self._watch = None              # the `progress` of the caller that asked last, also while it waits

    def get(self, progress=None):
        """`progress(*event)` is told about the develop also when another caller (the warm-up) runs it: with the
        AI RAW noise reduction a frame takes minutes the first time, and the zoomed view said nothing meanwhile.
        Only the caller that develops can stop it by raising from `progress`."""
        if progress is not None:
            self._watch = progress

        def report(*event):
            watch = self._watch
            if watch is progress:
                if progress is not None:
                    progress(*event)
            elif watch is not None:
                try:
                    watch(*event)
                except Exception:       # noqa: BLE001 - the one waiting gave up; the frame is still wanted
                    self._watch = None

        try:
            with self._lock:
                if self.pixels is None:
                    began = monotonic()
                    self.pixels = load_photo(self.path, raw_options=self.options[0], negative=self.options[1],
                                             progress=report).image
                    _perf_develop('full-size develop', self.pixels, monotonic() - began)
                return self.pixels
        finally:
            if progress is not None and self._watch is progress:
                self._watch = None


class TaskSignals(QObject):
    result = Signal(int, object, str)
    progress = Signal(int, object)

class Task(QRunnable):
    def __init__(self, key, run, stopped=None):
        """`stopped`: an Event; once it is set, the next progress report raises and so ends the work."""
        super().__init__()
        self.key = key
        self.work = run
        self.stopped = stopped
        self.signals = TaskSignals()

    def _report(self, event):
        if self.stopped is not None and self.stopped.is_set():
            raise CancelledError('視窗正在關閉')
        self._emit('progress', event)

    def _emit(self, name, *values):
        try:
            if isValid(self.signals):
                getattr(self.signals, name).emit(self.key, *values)
        except RuntimeError:
            if isValid(self.signals):
                raise

    @Slot()
    def run(self):
        try:
            value = self.work(self._report)
        except Exception as error:
            self._emit('result', None, describe(error))
        else:
            self._emit('result', value, '')

def button(text, action=None, role='', checkable=False):
    result = QPushButton(text)
    if role:
        result.setObjectName(role)
    result.setCheckable(checkable)
    if action is not None:
        result.clicked.connect(action)
    return result

def section(text):
    return label(text, 'Section')

def page(title, subtitle):
    contents = QWidget()
    layout = QVBoxLayout(contents)
    layout.setContentsMargins(16, 15, 15, 18)
    layout.setSpacing(9)
    layout.addWidget(label(title, 'Heading'))
    if subtitle:
        layout.addWidget(label(subtitle, 'Muted', True))
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(contents)
    return scroll, layout

def line():
    divider = QFrame()
    divider.setFixedHeight(1)
    divider.setStyleSheet('background: #343638;')
    return divider

def combo(entries):
    widget = QComboBox()
    widget.setMinimumContentsLength(12)
    for title, data in entries:
        widget.addItem(title, data)
    return widget

def usable_folder(stored, fallback):
    """A folder from the preferences if it is one and is there, else `fallback`. A damaged preferences file gives
    anything; a network folder that wants a login makes Path.is_dir raise."""
    try:
        if isinstance(stored, str) and stored and os.path.isdir(stored):
            return stored
    except (OSError, ValueError):
        pass
    return str(fallback)


READ_HERE = 64              # up to this many photos the window waits for what the catalog has of them (.5 to 5 ms each)
READ_WAIT = .3              # and for so many seconds at most: on a network drive the rest of it goes on in the background


def _unread(paths, known, signatures):
    """The photos the catalog is asked for: those not opened yet (`known`: path -> file signature) and those whose
    file was changed since. `signatures`: of the files that are there now."""
    return tuple(path for path in paths if path in signatures and known.get(path) != signatures[path])


def _stored_settings(catalog, paths, wait=15.):
    """The edits and marks the catalog has of `paths`. A catalog that stays locked for `wait` seconds or cannot be
    read is an error: taken for "no edits" (until 2.8), the photos opened without them and the next change
    overwrote them."""
    if catalog is None:
        return {}, {}
    try:
        return catalog.read_many(paths, wait), catalog.read_marks(paths, wait)
    except (sqlite3.Error, OSError) as error:
        logging.warning('Catalog cannot be read: %s', error)
        if catalog_busy(error):
            raise ValueError('照片設定正被其他程式使用。為了不覆蓋先前的編輯，照片沒有開啟，請稍後再試。') from error
        raise ValueError(f'為了不覆蓋先前的編輯，照片沒有開啟。請稍後再試，或重新啟動程式。\n{describe(error)}') from error


def _signatures(paths):
    """path -> file_signature, without the files that are gone."""
    found = {}
    for path in paths:
        try:
            found[path] = file_signature(path)
        except OSError:
            continue
    return found


def _save_records(catalog, edits, marks):
    """Write the waiting edits and marks (path -> record) to the catalog, on a worker. A failure of the catalog
    itself is raised (everything is tried again); a record that cannot be stored at all must not hold up the
    others for good: then each goes on its own, and the photos of those that failed are returned."""
    try:
        catalog.save_many(tuple(edits.values()), marks=tuple(marks.values()))
        return []
    except (sqlite3.Error, OSError):
        raise
    except Exception:           # noqa: BLE001 - a value that cannot be encoded
        rejected = []
        for path in dict.fromkeys((*edits, *marks)):
            try:
                catalog.save_many([edits[path]] if path in edits else (), marks=[marks[path]] if path in marks else ())
            except (sqlite3.Error, OSError):
                raise
            except Exception as error:      # noqa: BLE001
                rejected.append(path)
                logging.warning('Settings of %s cannot be stored: %s', path.name, str(error)[:200])
        return rejected


class BatchActivity(QDialog):
    def __init__(self, parent, title, total, cancellation):
        super().__init__(parent)
        self.cancellation = cancellation
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumWidth(390)
        layout = QVBoxLayout(self)
        self.detailed = label('準備照片…', wrap=True)
        self.bar = QProgressBar()
        self.bar.setRange(0, total)
        self.stop = button('停止後續照片', self._cancel)
        layout.addWidget(self.detailed)
        layout.addWidget(self.bar)
        layout.addWidget(self.stop)
        localize(self)                  # (shown, not asked with `exec_localized`)

    def _cancel(self):
        self.cancellation.set()
        self.stop.setDisabled(True)
        set_text(self.detailed, '正在完成已開始的照片，接著停止。')

    def reject(self):
        self._cancel()

    def set_progress(self, event):
        # (the photo's name on the first line, what is done with it on the second)
        self.detailed.setText('\n'.join(tr(text) for text in event.text.split('\n')))
        self.bar.setValue(event.done)

class ExportDialog(QDialog):
    switch_once = False     # 3.2: several versions are the simple window's; 一次匯出多個版本 goes there this once

    def __init__(self, window, shot, folder, converter, *, batch=(), reference_ready=False,
                 paired=False, stylize_portraits=False):
        super().__init__(window)
        self.shot = shot
        self.batch = bool(batch)
        self.switch_to = None               # 'simple' when the user asked for the other export dialog instead
        self.take_reference = None
        self.take_portrait = None
        entries = batch or (shot,)
        self.needs_converter = any(
            p.path.suffix.lower() in RAW_EXTS - {'.dng'} and
            (p.photo is None or p.photo.is_raw) for p in entries
        )
        self.converter = converter or find_adobe()
        title = '批次匯出照片' if self.batch else '匯出至 Lightroom'
        self.setWindowTitle(title)
        self.resize(610, 700)
        self.setMinimumSize(510, 470)
        shell = QVBoxLayout(self)
        body = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        shell.addWidget(scroll, 1)
        main = QVBoxLayout(body)
        main.setContentsMargins(5, 4, 10, 8)
        main.setSpacing(9)
        head = QHBoxLayout()
        head.addWidget(label(title, 'Heading'), 1)
        head.addWidget(button('一次匯出多個版本…', self.to_versions, 'Quiet'))
        main.addLayout(head)
        if self.batch:
            main.addWidget(label(f'處理清單中的 {len(entries)} 張照片。', 'Muted'))
            self.take_reference = QCheckBox(TAKE_REFERENCE)
            set_tooltip(self.take_reference, TAKE_REFERENCE_TIP)
            self.take_reference.setEnabled(reference_ready)
            self.take_reference.setChecked(reference_ready)
            main.addWidget(self.take_reference)
            if paired and reference_ready:
                main.addWidget(label('用目前選中的原圖和參考照片配對，將同一色彩校正套用整批。', 'Muted', True))
            self.take_portrait = QCheckBox('逐張偵測並套用目前的人像與塑形設定')
            self.take_portrait.setEnabled(stylize_portraits)
            main.addWidget(self.take_portrait)
            main.addWidget(section('檔名後綴'))
            self.filename = QLineEdit('_Huewright')
        else:
            self.filename = QLineEdit(shot.path.stem + '_Huewright')
            main.addWidget(section('檔名'))
        main.addWidget(self.filename)
        self.folder = QLineEdit(str(folder))
        self.folder.hide()                  # (3.3: asked for when the export is started, as in the simple window)
        main.addWidget(label(FOLDER_NOTE, 'Meta', True))
        main.addWidget(line())
        main.addWidget(section('匯出格式'))
        raw_sources = [
            p.photo.is_raw if p.photo is not None else p.path.suffix.lower() in RAW_EXTS
            for p in entries
        ]
        is_raw = any(raw_sources)
        edited_pixels = any(has_retouch(p.portrait, p.strokes) or p.optics.active for p in entries)
        self.raw = QCheckBox('保留 RAW 的 DNG ＋ Lightroom 描述檔')
        self.raw.setEnabled(is_raw)
        self.raw.setChecked(is_raw)
        main.addWidget(self.raw)
        main.addWidget(label('保留感光元件取樣，內嵌 Adobe 設定與全域描述檔。', 'Muted', True))
        self.embed = QCheckBox('一併封存來源 RAW 原檔（檔案較大）')
        self.embed.setEnabled(self.needs_converter)
        main.addWidget(self.embed)
        self.editable = QCheckBox('可續編 DNG · 封裝底圖與設定')
        self.editable.setChecked(not self.batch and not is_raw and not edited_pixels)
        main.addWidget(self.editable)
        self.linear = QCheckBox('16-bit 線性 DNG · 含全部修飾')
        self.linear.setChecked(not self.batch and edited_pixels)
        self.tiff = QCheckBox('16-bit TIFF · 含全部修飾')
        self.tiff.setChecked(self.batch and (edited_pixels or not all(raw_sources)))
        if self.take_portrait is not None:
            self.take_portrait.toggled.connect(lambda enabled: self.tiff.setChecked(True) if enabled else None)
        self.png = QCheckBox('PNG · 16-bit 無損')
        self.jpeg = QCheckBox('JPEG · 高品質')
        self.webp = QCheckBox('WebP · 8-bit')
        self.psd = QCheckBox('PSD · 16-bit 平面影像')
        grid = QGridLayout()
        for index, check in enumerate((self.linear, self.tiff, self.png, self.psd, self.jpeg, self.webp)):
            grid.addWidget(check, index//2, index%2)
        main.addLayout(grid)
        self.cube_box = QCheckBox('3D .cube · 追色和全域調色')
        main.addWidget(self.cube_box)
        if edited_pixels:
            main.addWidget(label('在 Adobe 保留磨皮、塑形與局部光影時，請選含全部修飾的輸出。', 'Muted', True))
        pixels = window.preview_pixels if shot is window.current else None
        if pixels is None and shot.photo is not None:
            pixels = shot.photo.image
        if pixels is not None:
            pixels = as_exported(pixels, shot)
        self.finish = OutputFinishControls(window.settings, pixels)
        main.addWidget(self.finish)
        worker_row = QHBoxLayout()
        worker_row.addWidget(label('平行工作', 'Section'))
        self.worker_picker = combo([(f'{count} 個', count) for count in range(1, 5)])
        count = stored_value(window.settings, 'export_workers', 2)
        self.worker_picker.setCurrentIndex(max(0, min(3, count-1)))
        worker_row.addWidget(self.worker_picker, 1)
        main.addLayout(worker_row)
        if self.needs_converter and not find_dnglab():
            main.addWidget(button('指定 Adobe DNG Converter…', self.pick_converter, 'Quiet'))
            main.addWidget(button('下載 Adobe DNG Converter',
                                  lambda: QDesktopServices.openUrl(QUrl(ADOBE_DOWNLOAD)), 'Quiet'))
            self.converter_status = label(self.converter or '尚未找到 RAW 轉換器。', 'Muted', True)
            main.addWidget(self.converter_status)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        set_text(controls.button(QDialogButtonBox.StandardButton.Ok), '開始匯出')
        controls.button(QDialogButtonBox.StandardButton.Ok).setObjectName('Primary')
        set_text(controls.button(QDialogButtonBox.StandardButton.Cancel), '取消')
        controls.accepted.connect(self.ask_folder)
        controls.rejected.connect(self.reject)
        footer = QHBoxLayout()
        footer.addWidget(button('簡潔匯出介面…', self.to_simple, 'Quiet'))
        footer.addStretch(1)
        footer.addWidget(controls)
        shell.addLayout(footer)

    def to_simple(self):
        self.switch_to = 'simple'
        self.reject()

    def to_versions(self):
        self.switch_once = True
        self.to_simple()

    def ask_folder(self):
        if chosen_folder(self):
            self.check()

    def pick_converter(self):
        result, _ = file_dialogs.getOpenFileName(self, tr('選擇 Adobe DNG Converter'))
        if result:
            self.converter = result
            set_text(self.converter_status, result)

    def check(self):
        folder = Path(self.folder.text()).expanduser()
        self.formats = Formats(self.raw.isChecked(), self.linear.isChecked(), self.tiff.isChecked(),
                               self.cube_box.isChecked(), self.embed.isEnabled() and self.embed.isChecked(),
                               self.editable.isChecked(), self.png.isChecked(), self.jpeg.isChecked(),
                               self.webp.isChecked(), self.psd.isChecked())
        self.workers = self.worker_picker.currentData()
        if (not self.batch and not self.filename.text().strip()) or not self.folder.text().strip() or not os.path.isdir(folder):
            QMessageBox.warning(self, tr('請檢查匯出位置'), tr('請填寫檔名與已存在的資料夾。'))
            return
        if not self.formats.any_output:
            QMessageBox.warning(self, tr('請選擇格式'), tr('至少勾選一種匯出格式。'))
            return
        if self.formats.raw_dng and self.needs_converter and not (self.converter or find_dnglab()):
            QMessageBox.warning(self, tr('需要 RAW 轉換器'), tr('請安裝或指定 Adobe DNG Converter。'))
            return
        if (self.finish.edge.value() or self.finish.mark.isChecked()
                or self.finish.sharpening().active) and not self.formats.flattened:
            QMessageBox.warning(self, tr('請選擇格式'), tr('請勾選支援尺寸、銳化或浮水印的輸出格式。'))
            return
        try:
            mark = self.finish.watermark()
        except (OSError, ValueError, ImageCms.PyCMSError) as error:
            QMessageBox.warning(self, tr('匯出浮水印'), tr(describe(error)))
            return
        if not self.batch:
            # Said here and not after the whole export has been computed (a taken name is never written over).
            try:
                stem = safe_stem(self.filename.text())
                taken = any(os.path.lexists(folder / (stem + tail)) for tail in planned_tails(self.formats))
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, tr('請檢查匯出位置'), tr(describe(error)))
                return
            if taken:
                QMessageBox.warning(self, tr('請檢查匯出位置'), tr('同名檔案已存在。請更換匯出檔名，原檔仍保留。'))
                return
        self.formats = replace(self.formats, long_edge=self.finish.edge.value(), watermark=mark,
                               sharpening=self.finish.sharpening(), encoding=self.finish.encoding(),
                               space=self.finish.output_space.space(), smooth=self.finish.smooth.isChecked())
        self.finish.save()
        self.accept()

class MainWindow(LightroomCommands, CropCommands, HistoryPanel, Albums, OpenRules, MovedPhotos, VirtualCopies, SettingsBeside, WorkAtClose, EvenFaces, PhotoFilter,
                 SocialSheets, PhotoshopTrip, CameraColours, RaysAtFileQuality, PartsAtFileQuality, LensCorrection, DownloadedColours, SinglePerson,
                 ColourTemplates, EyeLooks, QMainWindow):
    def __init__(self, *, settings=None, data_dir=None):
        super().__init__()
        guard_wheel()       # scrolling a panel does not change the sliders and lists the pointer crosses
        self.setWindowTitle('拾色 RAW · Huewright')
        self.setMinimumSize(1030, 670)
        self.resize(1380, 865)
        self.setAcceptDrops(True)
        self.settings = settings if settings is not None else former_name.settings()
        self.language = set_language(self.settings.value('ui_language', DEFAULT_LANGUAGE, type=str))
        self.updates = UpdateCenter(self, automatic=settings is None)
        self.updates.colours.changed.connect(self._camera_colours_changed)
        self.focus_mode = False
        self.filter_shown = False           # rating and tag filter row above the photo strip
        self.rail_tool = 'edit'             # the tool of the right rail that is open
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.preview_pool = QThreadPool(self)
        self.preview_pool.setMaxThreadCount(1)
        # 3.0: a repair (LaMa takes up to minutes) has a thread of its own. In `preview_pool` the next photo's preview
        # waited behind it, so a change of photo had to stop the repair; now it goes on and is applied when done.
        self.repair_pool = QThreadPool(self)
        self.repair_pool.setMaxThreadCount(1)
        self.live_pool = QThreadPool(self)
        self.live_pool.setMaxThreadCount(1)
        self.detail_pool = QThreadPool(self)
        self.detail_pool.setMaxThreadCount(1)
        self.thumbnail_pool = QThreadPool(self)
        # beta.2: thumbnails decode in parallel (I/O and libjpeg/LibRaw/libheif work), leaving a core for the editor.
        self.thumbnail_pool.setMaxThreadCount(max(1, min(4, (os.cpu_count() or 2) - 1)))
        self.quick_pool = QThreadPool(self)
        self.quick_pool.setMaxThreadCount(1)
        self.warm_pool = QThreadPool(self)          # full-size frames developed ahead of a zoom (2.5)
        self.warm_pool.setMaxThreadCount(1)
        # 2.8: the catalog saves have a thread of their own. In `pool` they waited behind a batch and another long
        # job for minutes; whatever ended the program in that time took the edits with it.
        self.save_pool = QThreadPool(self)
        self.save_pool.setMaxThreadCount(1)
        data_path = Path(data_dir) if data_dir is not None else former_name.data_folder()
        self._start_sidecars(data_path)     # 3.1: the settings go into a file beside each photo (beside.py)
        if sys.platform == 'darwin':
            # Keep GUI-side metadata probes off small default Qt worker stacks.
            for pool in (self.pool, self.preview_pool, self.repair_pool, self.live_pool, self.detail_pool, self.thumbnail_pool,
                         self.quick_pool, self.warm_pool, self.save_pool, self.sidecar_pool):
                pool.setStackSize(8 * 1024 * 1024)
        self.models = configure_store(data_path / 'models')
        self.models_checked = False         # the installed models' files were read once (see _check_models)
        self.depth_asked = False            # that of the depth model was, before the others (_ask_depth)
        self.models_awaited = False         # the model library opens as soon as they were
        from .lens_analysis import configure_analysis_cache
        configure_analysis_cache(data_path / 'lens-analysis')
        raw_denoise.configure_cache(data_path / 'raw-denoise')
        lens_sources.configure(data_path / 'lens-profiles')
        camera_updates.configure(data_path / 'camera-colours')
        self.thumb_cache = ThumbnailCache(data_path / 'thumbnails')
        self.facts_folder = data_path / 'facts'             # 3.2: how the photos were taken (photo_filter.py)
        self.eyes = Eyes(self, data_path / 'eyes')          # 3.1: the grid and the single view on the eyes
        self.compare = Compare(self)                        # 3.2: two photos side by side
        self.groups = Groups(self)                          # 3.2: similar photos, and eyes that may be shut
        self.card_import = CardImport(self, data_path / 'card-import.sqlite3')      # 3.2: photos from a memory card
        self.client_proof = ClientProof(self, data_path / 'client-selections.sqlite3')      # 3.2: a page for the client, and what comes back
        portrait_v2.configure_models(data_path)
        self.film_dir = data_path / 'film-presets'
        self._init_templates(data_path)     # 3.2: 角色色彩範本 (colour_template.py)
        self.user_films = {}
        self.film_dir_loaded = False
        favorites = self.settings.value('film_favorites', [], type=list)
        self.film_favorites = set(favorites)
        self.catalog_error = ''             # why there is no catalog, or why the last save into it failed
        self.catalog_told = None            # the damaged catalog the user has been told of
        self.stored_told = set()            # the photos whose stored settings could not be shown, as told to the user
        self.sidecar_looked, self.sidecar_differs = set(), {}   # photos whose .xmp was compared; those that differ
        # 3.0: Qt's own file window in place of the system's, where that one ends the program (file_dialogs.py)
        self.drawn_icons = self.system_icons = None
        self.xmp_history = XmpHistory(data_path / 'xmp-history.sqlite3')     # the .xmp files that were replaced
        file_dialogs.set_own(self.settings.value('own_file_dialogs', False, type=bool))
        try:
            self.catalog = EditStore(data_path / 'photo-edits.sqlite3')
        except (OSError, sqlite3.Error) as error:
            self.catalog = None
            self.catalog_error = describe(error)
        self.pending_saves = {}
        self.pending_marks = {}
        self.save_jobs = set()              # the catalog saves under way
        self.save_failures = 0              # saves that failed since the last one that worked
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self._save_catalog)
        self.jobs = {}
        self.next_job = 0
        # How long the interface thread could not run, and what was running (see ui_watch).
        self.ui_watch = StallWatch(self._activity, self, record=_crash_file)
        try:
            from .libraw_threads import omp_runtime, wavefront
            _perf(f'RAW develop: {os.cpu_count()} CPUs, OpenMP {"on" if omp_runtime() is not None else "off"}, '
                  f'parallel X-Trans schedule {"yes" if wavefront() else "no"}, X-Trans passes {xtrans_passes()}')
        except Exception:      # noqa: BLE001 - a diagnostic line must not stop the window
            pass
        self.export_job = None
        self.batch_job = None
        self.batch_progress = None
        self.batch_cancel = None
        self.closing = False
        self.closed = False                 # the window was closed for good: nothing starts on its own any more
        self.close_stop = Event()           # set when the window begins to close: ends every job at its next step
        self.close_began = 0.
        self.close_asking = False           # a question about closing is on screen
        self._start_closing()               # 3.2: the repairs a closing window asks about (closing.py)
        self._start_rays()                  # 3.2: light beams at the file's quality behind the preview (rays_final.py)
        self._start_parts()                 # 3.2: and a match on parts of the person (parts_final.py)
        self.file_jobs = set()              # jobs that write a file the user asked for, outside of exports
        self.close_timer = QTimer(self)
        self.close_timer.setInterval(250)
        self.close_timer.timeout.connect(lambda: self.close() if self._jobs_may_be_left() else None)
        self.spot_abort = None
        self.pending_spot = None
        self.spot_message = ''
        self.busy_jobs = set()
        self.grade_tints = []               # the last overlays over the photo (_grade_tint)
        self.photos = []
        self.display_paths = ()
        self.photo_index = {}
        self.catalogued, self.moved_asked = set(), set()     # moved_photos: photos with a record; looked up already
        self._start_prints()                # 3.2: and what they look like, for those size and time do not tell apart
        self._start_copies()                # 3.2: several versions of a photo
        self._start_albums()                # 3.2: photos of any folders under a name
        self._start_rules()                 # 3.2: what photos get that are opened for the first time
        self.lens_copy_source = None        # the photo the copied settings are of
        self.imported_paths = {}
        self.folder = None
        self.folder_request = 0
        self.folder_hidden = {}
        self.settings_clipboard = None
        self.clipboard_groups = None        # the groups of copy_settings that were copied; None: everything
        self.thumbnail_requested = set()
        self.thumbnail_running = 0
        self.quick_looks = {}
        self.quick_pending = set()
        self.loaded_previews = deque()
        self.gallery_open = False
        self.thumbnail_timer = QTimer(self)
        self.thumbnail_timer.setSingleShot(True)
        self.thumbnail_timer.timeout.connect(self._visible_thumbnails)
        # 2.8: the thumbnail of an edited photo that was not shown with its settings, drawn in the background.
        self.background_looks = os.environ.get('TONERELAY_BACKGROUND_THUMBS', '1') != '0'
        self.look_timer = QTimer(self)
        self.look_timer.setSingleShot(True)
        self.look_timer.timeout.connect(self._background_look)
        self.look_job = None                # (photo, Event that stops it) of the render under way
        self.look_failed = set()            # photos whose render failed: not tried again in this window
        self.look_skipped = {}              # photo -> edit_stamp of settings that are not drawn in the background
        self.look_quiet = False             # the editor was idle at the last look: the next one may start
        self.look_wait = LOOK_QUIET
        self.current = None
        self.reference = None
        self.reference_file = None
        self.reference_epoch = 0
        self.reference_loading = False
        self.file_digests = {}
        self.digests_asked = set()          # (path, signature) of the originals being read for their digest
        self.fit_note_cache = None      # (match, pixels, settings, text) of the last sentence under 分析並追色
        self.reference_parts = {}       # {reference_epoch: match_region.Reference} of the loaded reference
        self.fit_alternatives = {}      # id(cross-scene match) -> (that match, its 整體色盤 fit): match_report.note
        self.loading = set()
        self.load_stops = {}        # 3.3: photo -> Event: it was only passed, its development is given up
        self.load_waiting = None    # the photo that is developed once the user stays on it (it counts as being loaded)
        self.passed_at = 0.         # when another photo was chosen last
        self.load_timer = QTimer(self)
        self.load_timer.setSingleShot(True)
        self.load_timer.timeout.connect(self._load_chosen)
        # Photos whose last load failed. The read-ahead leaves them alone (it used to ask for the same file again
        # as soon as it had failed, without end); choosing the photo tries again.
        self.load_failed = set()
        self.unsupported = {}           # path -> why this RAW is shown as the camera's JPEG only (3.0.1)
        self.matching = {}
        self.detecting = set()
        self.preview_running = False
        self.live_running = False
        self.live_revision = -1
        self.preview_revision = 0
        self.last_preview = -1
        self.preview_failed = False
        self.preview_abort = None
        self.detail_abort = None
        self.stage_clock = None
        self.preview_pixels = None
        # 2.8: the histogram is of the picture as the canvas shows it (geometry, crop). `histogram_frame`: the
        # photo and the sample of its whole developed frame it was last given; `histogram_key`: the geometry
        # and crop it shows that sample through (see _follow_histogram).
        self.histogram_frame = None
        self.histogram_key = None
        self.histogram_turned = None        # (sample, geometry, that sample through the geometry)
        self.detail_source = None
        self.detail_target = None
        self.detail_revision = -1
        self.detail_failed = False
        self.detail_level = None            # 'wide' (Photo.wide) or 'full': what detail_source is
        self.detail_block = None            # (shot, revision) whose step up to full size failed or was stopped
        self.full_frames = {}               # (path, (raw, negative)) -> FullFrame of the photo on screen
        self.warming = False
        # Headless runs (tests, package checks) do not develop frames nobody asked for; a test sets this itself.
        self.warm_full = (os.environ.get('TONERELAY_WARM_FULL', '1') != '0' and (os.cpu_count() or 1) >= 4
                          and QApplication.platformName() not in ('offscreen', 'minimal'))
        self.redraw_light_index = None
        # 2.8: a gradient drawn or moved on the photo is shown while the button is held. `light_drag`: the photo
        # and its optics before that drag (Esc, or a drag too short to be a gradient, goes back to them).
        self.light_drag = None
        self._light_gesture = object()      # what _change_photo takes those steps for: one history entry a drag
        self._light_inputs = None           # (what they were prepared from, the mattes `coverage` takes)
        self.light_part_mode = None         # 'add' / 'subtract' / 'intersect' while a gradient is drawn as a component
        self._light_row_of = None           # the photo whose masks the list shows
        self._light_parts_of = None         # (photo, row) of the mask the list of components shows
        accelerator.set_enabled(self.settings.value('color_compute', 'auto') != 'cpu')
        # 2026-12-18 owner decision: the Lens Blur GPU option is shelved (RTX 3080 and M4 both slower than
        # the CPU). Always off, whatever an earlier test build stored; TONERELAY_LENS_GPU=1 still works for development.
        lens_gpu.set_enabled(False)
        from . import lens_blur as _lens_blur
        _lens_blur.PARALLEL_TILES[0] = self.settings.value('lens_parallel', True, type=bool)
        # 運算 › 富士 RAW 快速顯影 (one LibRaw pass). On by default since 2.8 (owner decision 2026-12-24); the
        # develop reads the environment, so batch and export follow it too, and a value set outside the application
        # is left as it is. The trial builds kept the choice under 'raw/xtrans_fast', where "never chosen" and
        # "off" looked the same: that key is no longer read.
        if not self.settings.value('raw/xtrans_one_pass', True, type=bool):
            os.environ['TONERELAY_XTRANS_PASSES'] = '3'
        self.auto_demo_path = None
        self.clone_point = None
        self.display_warp = None
        self.display_hair = None
        self.display_ai_mattes = {}
        self.film_draft = None
        self.film_hover = None                  # (shot, Film) shown while the pointer rests on a preset
        self.v2_preparing = None                # editor frame Portrait V2 is analysing on a worker
        self.v2_repairing = False               # Portrait V2 background repair on a worker
        self.status_base = '就緒'
        self.syncing = False
        self.hsl_group = 0
        self.undo_history = deque(maxlen=100)
        self.redo_history = []
        self.drag_edit = None
        self.letting_go = False             # (see _let_go)
        self.tool_waiting = None            # (photo, what to do) of a tool key pressed while it was being opened
        self.header_fitted = None           # what the header's controls were last fitted to (_header_state)
        self.preview_renderer = PreviewRenderer(defer_v2=True, keep_going=True)
        self.live_renderer = PreviewRenderer(live=True)
        self.scope_renderer = PreviewRenderer(live=True)    # 2.8: the scopes of a zoomed-in drag frame
        self.live_pace = live_view.Pace()
        self.live_display = live_view.DisplaySource()
        self.live_cube = None               # (settings key, cube) of the newest interactive frame
        self.live_based = None              # (full-size base, tile, device-pixel base) for other stages
        self.live_exact = False             # the interactive frame on screen is the settled result
        self.detail_mattes = None           # (full-size BaseFrame, its AI mattes) from the last full-size render
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self._start_preview)
        self.live_timer = QTimer(self)
        self.live_timer.setSingleShot(True)
        self.live_timer.timeout.connect(self._start_live_preview)
        self.detail_timer = QTimer(self)
        self.detail_timer.setSingleShot(True)
        self.detail_timer.timeout.connect(self._start_detail)
        self.warm_timer = QTimer(self)
        self.warm_timer.setSingleShot(True)
        self.warm_timer.timeout.connect(self._warm_full)
        self._init_people()
        self._build()
        self._menu()
        # The window opens on the edit tools, with the folder panel put away unless it was left open.
        folders = self.settings.value('workspace/simple/folders')
        if folders is None and self.settings.value('workspace/mode') == 'classic':
            # Who used the classic workspace (2.4 to 2.8) had the folders open at the left unless they were put
            # away: the first start without that workspace keeps them as they were left.
            self.settings.setValue('workspace/simple/folders', self.settings.value(
                'workspace/classic/folders', self.settings.value('workspace/folders', True, type=bool), type=bool))
        self.folder_action.setChecked(self.settings.value('workspace/simple/folders', False, type=bool))
        panel = self.editor_action.isChecked()
        self._change_page(1)
        if not panel:                       # (opening a page shows the panel: it stays put away if it was left so)
            self._set_panel_preference('editor', False)
        self._sync_rail()
        self._sync_workspace()
        self._fit_header()
        self._sync()
        localize(self)
        if self.catalog is None or self.catalog.recovered is not None:
            QTimer.singleShot(0, self._tell_catalog)

    def _build(self):
        shell = QWidget()
        shell.setObjectName('Shell')
        layout = QVBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.setCentralWidget(shell)

        header = QFrame()
        header.setObjectName('Top')
        top = QHBoxLayout(header)
        top.setContentsMargins(18, 9, 16, 10)
        top.setSpacing(9)
        logo = QLabel()
        pix = QPixmap(str(ASSETS / 'huewright-512.png'))
        logo.setPixmap(pix.scaled(31, 31, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation))
        top.addWidget(logo)
        self.header, self.brand_label = header, label('拾色 RAW', 'Brand')
        header.installEventFilter(self)                  # refit when its contents change size (language)
        top.addWidget(self.brand_label)
        top.addSpacing(8)
        self.search_button = button('搜尋工具…', self._search_tools)
        self.search_button.setObjectName('ToolSearchButton')
        top.addWidget(self.search_button)

        def segmented(entries, role, chosen):
            frame = QFrame()
            frame.setObjectName('Segmented')
            row = QHBoxLayout(frame)
            row.setContentsMargins(3, 3, 3, 3)
            row.setSpacing(2)
            group = QButtonGroup(self)
            group.setExclusive(True)
            for index, text in enumerate(entries):
                item = button(text, role=role, checkable=True)
                if text == '兩張並排':                  # 3.2: a sign alone where the row is too narrow (_fit_header)
                    item = SignButton(text, side_by_side)
                    item.setObjectName(role)
                    item.setCheckable(True)
                group.addButton(item, index)
                row.addWidget(item)
            group.idClicked.connect(chosen)
            return frame, group

        self.view_switch, self.view_group = segmented(('格狀', '單張', '比較', '兩張並排'), 'ViewSegment', self._view_chosen)
        top.addSpacing(10)
        top.addWidget(self.view_switch)
        top.addStretch(1)
        self.toolbar_undo = button('復原', self._undo, 'Quiet')
        self.toolbar_redo = button('重做', self._redo, 'Quiet')
        top.addWidget(self.toolbar_undo)
        top.addWidget(self.toolbar_redo)
        self.batch_export_button = button('批次匯出…', self._export_batch)
        top.addWidget(self.batch_export_button)
        self.export_button = button('匯出…', self._export, 'Primary')
        self.export_button.setMinimumWidth(96)
        top.addWidget(self.export_button)
        layout.addWidget(header)

        workspaces = QFrame()
        workspaces.setObjectName('WorkspaceTabs')
        tabs = QHBoxLayout(workspaces)
        tabs.setContentsMargins(9, 4, 9, 4)
        tabs.setSpacing(3)
        self.folder_toggle = button('◧', lambda shown: self._set_panel_preference('folders', shown), 'PanelToggle', True)
        self.folder_toggle.setAccessibleName('顯示或隱藏照片資料夾')
        tabs.addWidget(self.folder_toggle)
        tabs.addSpacing(6)
        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        for index, name in enumerate(('參考追色', '細部調色', '人像修飾', '預設集', '光學效果', 'AI 移除與修復', '鏡頭模糊',
                                       '創意光束', '裁切', '遮罩')):
            tab = button(name, role='WorkspaceTab', checkable=True)
            if index == 6:
                set_tooltip(tab, '實驗性：尚未達到 Lightroom 散景水準，請謹慎使用。')
            self.nav.addButton(tab, index)
            tabs.addWidget(tab)
        self.nav.button(0).setChecked(True)
        self.nav.idClicked.connect(self._change_page)
        tabs.addStretch(1)
        self.focus_button = button('專注檢視', self._set_focus_view, 'Quiet', checkable=True)
        set_tooltip(self.focus_button, '暫時收起側欄與縮圖，放大照片工作區。')
        tabs.addWidget(self.focus_button)
        self.editor_toggle = button('◨', lambda shown: self._set_panel_preference('editor', shown), 'PanelToggle', True)
        self.editor_toggle.setAccessibleName('顯示或隱藏調整面板')
        tabs.addWidget(self.editor_toggle)
        # Never shown: the tab row of the classic workspace, which went in 2.8 (owner, 2026-12-26). Its buttons still
        # say which page is open and are how the rest of the program opens one.
        self.workspace_tabs = workspaces
        workspaces.setVisible(False)
        layout.addWidget(workspaces)

        body = QHBoxLayout()
        body.setContentsMargins(9, 8, 9, 8)
        body.setSpacing(0)
        layout.addLayout(body, 1)
        self.workspace_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.workspace_splitter.setChildrenCollapsible(False)
        self.workspace_splitter.setHandleWidth(8)
        # Photo sources on the left edge, tools on the right edge (tone_relay.workspace).
        self.left_rail = Rail(SOURCES)
        self.left_rail.buttons['photos'].clicked.connect(self._set_gallery)
        self.left_rail.buttons['folders'].clicked.connect(lambda shown: self._set_panel_preference('folders', shown))
        self.left_rail.buttons['filter'].clicked.connect(self._set_filter_shown)
        self.left_rail.buttons['models'].setCheckable(False)
        self.left_rail.buttons['models'].clicked.connect(lambda: self._model_center())
        for key, hint in (('photos', '所有已加入照片的格狀檢視'), ('folders', '顯示或隱藏照片資料夾（F7）'),
                          ('filter', '顯示或隱藏星等與標籤篩選'), ('models', '模型庫')):
            set_tooltip(self.left_rail.buttons[key], hint)
        body.addWidget(self.left_rail)
        body.addWidget(self.workspace_splitter, 1)
        self.tool_rail = Rail(TOOLS)
        self.rail_group = QButtonGroup(self)
        self.rail_group.setExclusive(True)
        for key, _, _ in TOOLS:
            self.rail_group.addButton(self.tool_rail.buttons[key])
            self.tool_rail.buttons[key].clicked.connect(lambda _=False, name=key: self._rail_tool(name))
        # The rail has short names; the tip gives the full one.
        for key, hint in (('edit', '細部調色'), ('crop', '裁切、旋轉與幾何（C）'), ('presets', '設定檔與預設集'), ('match', '參考追色'), ('portrait', '人像修飾'),
                          ('remove', 'AI 移除與修復'), ('mask', 'AI 遮罩'), ('optics', '光學效果'), ('rays', '創意光束')):
            set_tooltip(self.tool_rail.buttons[key], hint)
        set_tooltip(self.tool_rail.buttons['blur'], '鏡頭模糊（實驗性）：尚未達到 Lightroom 散景水準，請謹慎使用。')
        body.addWidget(self.tool_rail)

        left = QFrame()
        left.setObjectName('Side')
        left.setMinimumWidth(175)
        left.setMaximumWidth(370)
        rail = QVBoxLayout(left)
        rail.setContentsMargins(12, 14, 12, 12)
        rail.setSpacing(9)
        rail.addWidget(section('照片資料夾'))
        rail.addWidget(button('＋ 加入照片', self.open_photos))
        folder_actions = QHBoxLayout()
        folder_actions.addWidget(button('選擇資料夾…', self.open_folder), 1)
        folder_actions.addWidget(button('↑', self._parent_folder, 'Quiet'))
        rail.addLayout(folder_actions)
        self.folder_model = QFileSystemModel(self)
        self.folder_model.setFilter(QDir.Filter.Dirs | QDir.Filter.Drives | QDir.Filter.NoDotAndDotDot)
        start_folder = Path.home()          # (the folders of the last session: open_last_folder)
        self.folder_tree = QTreeView()
        self.folder_tree.setObjectName('Folders')
        self.folder_tree.setModel(self.folder_model)
        self._folder_icons()
        self.folder_tree.setRootIndex(self.folder_model.setRootPath(str(start_folder)))
        self.folder_tree.setHeaderHidden(True)
        self.folder_tree.setAnimated(False)
        self.folder_tree.setAccessibleName('照片資料夾')
        for column in range(1, 4):
            self.folder_tree.hideColumn(column)
        self.folder_tree.clicked.connect(self._folder_clicked)
        self.folder_tree.activated.connect(self._folder_clicked)
        self.folder_model.directoryLoaded.connect(self._highlight_folder)
        rail.addWidget(self.folder_tree, 1)
        rail.addWidget(button('查看已加入照片', self._show_imported, 'Quiet'))
        self.folder_panel = self._build_steps(left)         # (3.2: the steps of the history take its place when asked for)
        self.workspace_splitter.addWidget(self.folder_panel)

        stage = QFrame()
        stage.setObjectName('Stage')
        workspace = QVBoxLayout(stage)
        workspace.setContentsMargins(0, 0, 0, 0)
        workspace.setSpacing(0)
        self.stage_stack = QStackedWidget()
        self.canvas = Canvas()
        self.canvas.wheel_tool = lambda event: brush_wheel.wheel(self, event)
        self.canvas.installEventFilter(self)                # (its repaints tell the histogram what is shown)
        self.canvas.stroke_done.connect(self._add_stroke)
        self.canvas.sample_chosen.connect(self._clone_selected)
        self.canvas.color_picked.connect(self._sample_point_color)
        self.canvas.light_mask_drawn.connect(self._drawn_light_mask)
        self.canvas.light_mask_drawing.connect(self._drawing_light_mask)
        self.canvas.light_mask_moving.connect(self._moving_light_mask)
        self.canvas.light_mask_moved.connect(self._moved_light_mask)
        self.canvas.stroke_moved.connect(lambda points: self._light_stroke(points, False)
                                         if self.canvas.brush == 'light' and self.current else None)
        self.canvas.grade_tool_cancelled.connect(self._cancel_grade_tool)
        self.canvas.photos_dropped.connect(self.add_files)
        self.canvas.zoom_changed.connect(self._zoom_changed)
        empty = QWidget()
        empty.setObjectName('Pane')
        empty.setAcceptDrops(True)
        empty.dragEnterEvent = self.canvas.dragEnterEvent
        empty.dropEvent = self.canvas.dropEvent
        centered = QVBoxLayout(empty)
        centered.setContentsMargins(20, 20, 20, 20)
        centered.setSpacing(11)
        centered.addStretch()
        mark = QLabel()
        mark.setPixmap(pix.scaled(58, 58, Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation))
        centered.addWidget(mark, 0, Qt.AlignmentFlag.AlignHCenter)
        centered.addWidget(label('載入要處理的照片', 'EmptyTitle'), 0, Qt.AlignmentFlag.AlignHCenter)
        drop_hint = label('拖入照片，或從電腦選取 RAW、JPEG 或 TIFF。', 'Muted', True)
        drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        centered.addWidget(drop_hint)
        centered.addSpacing(10)
        centered.addWidget(button('選擇照片…', self.open_photos, 'Primary'), 0, Qt.AlignmentFlag.AlignHCenter)
        centered.addWidget(button('先試用示範', self.open_demo, 'Quiet'), 0, Qt.AlignmentFlag.AlignHCenter)
        centered.addWidget(button('快速上手', self._quick_start, 'Quiet'), 0, Qt.AlignmentFlag.AlignHCenter)
        centered.addStretch()
        self.stage_stack.addWidget(empty)
        self.stage_stack.addWidget(self.canvas)
        self.gallery = QListView()
        self.gallery.setObjectName('Filmstrip')
        self.gallery.setAccessibleName('照片格狀檢視')
        self.gallery.setViewMode(QListView.ViewMode.IconMode)
        self.gallery.setMovement(QListView.Movement.Static)
        self.gallery.setFlow(QListView.Flow.LeftToRight)
        self.gallery.setWrapping(True)
        self.gallery.setResizeMode(QListView.ResizeMode.Adjust)
        self.gallery.setGridSize(QSize(176, 160))
        self.gallery.setIconSize(QSize(154, 118))
        self.gallery.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.gallery.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.gallery.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.gallery.customContextMenuRequested.connect(lambda pos: self._photo_context_menu(pos, self.gallery))
        self.gallery.activated.connect(lambda _: self._set_gallery(False))      # Return / Enter
        self.gallery_pressed = None
        self.gallery.viewport().installEventFilter(self)                        # double-click: _open_from_gallery
        self.gallery.installEventFilter(self)                                   # Return / Enter on a Mac
        self.gallery.verticalScrollBar().valueChanged.connect(self._queue_thumbnails)
        self.gallery.verticalScrollBar().rangeChanged.connect(self._queue_thumbnails)
        self.gallery.verticalScrollBar().valueChanged.connect(self.eyes.scrolled)
        self.gallery.verticalScrollBar().rangeChanged.connect(lambda *_: self.eyes.reorder())
        self.stage_stack.addWidget(self.gallery)
        self.quick_look = QuickLook()
        self.stage_stack.addWidget(self.quick_look)
        self.stage_stack.addWidget(self.eyes.build_view())
        self.stage_stack.addWidget(self.compare.build_view())
        workspace.addWidget(self.stage_stack, 1)
        # Lightroom-style edge arrows: hide or bring back the folder list, the adjustment panel and the film strip.
        self.edge_left = EdgeToggle('left', self.stage_stack)
        self.edge_left.clicked.connect(lambda: self._set_panel_preference('folders', not self.folder_action.isChecked()))
        self.edge_right = EdgeToggle('right', self.stage_stack)
        self.edge_right.clicked.connect(lambda: self._set_panel_preference('editor', not self.editor_action.isChecked()))
        self.edge_bottom = EdgeToggle('bottom', self.stage_stack)
        self.edge_bottom.clicked.connect(
            lambda: self._set_panel_preference('filmstrip', not self.filmstrip_action.isChecked()))

        toolbar = QFrame()
        toolbar.setObjectName('Footer')
        tools = QHBoxLayout(toolbar)
        tools.setContentsMargins(8, 6, 8, 6)
        tools.setSpacing(4)
        self.gallery_toggle = button('格狀檢視', self._set_gallery, 'Tab', checkable=True)
        set_tooltip(self.gallery_toggle, '切換整個資料夾的照片格狀檢視與單張修圖。')
        tools.addWidget(self.gallery_toggle)
        self.gallery_toggle.setVisible(False)       # (the header has grid / photo / compare; kept for the shortcut)
        self.photo_controls = QWidget()
        photo_tools = QHBoxLayout(self.photo_controls)
        photo_tools.setContentsMargins(0, 0, 0, 0)
        photo_tools.setSpacing(4)
        tools.addWidget(self.photo_controls, 1)
        self.modes = QButtonGroup(self)
        self.modes.setExclusive(True)
        for index, (title, sign) in enumerate((('原圖', whole), ('比較', halves), ('效果', None))):
            b = button(title, role='Tab', checkable=True)
            if sign is not None:                        # (3.2: a sign alone where the row is too narrow, below)
                b = SignButton(title, sign)
                b.setObjectName('Tab')
                b.setCheckable(True)
            b.setContentsMargins(0, 0, 0, 0)
            self.modes.addButton(b, index)
            photo_tools.addWidget(b)
        self.modes.button(2).setChecked(True)        # a photo opens showing the edit; compare is one click away
        self.canvas.mode = 'after'
        self.modes.idClicked.connect(self._set_view)
        for index, description in enumerate(('顯示目前照片的原圖。', '在照片上拖曳分割線，比對原圖與效果。', '顯示套用全部編輯後的照片。')):
            set_tooltip(self.modes.button(index), description)
        photo_tools.addStretch(1)
        photo_tools.addWidget(button('−', lambda: self.canvas.zoom_to(self.canvas.zoom / 1.25), 'Quiet'))
        self.zoom_text = button('適合視窗', self.canvas.fit, 'Quiet')
        photo_tools.addWidget(self.zoom_text)
        photo_tools.addWidget(button('＋', lambda: self.canvas.zoom_to(self.canvas.zoom * 1.25), 'Quiet'))
        native = button('100%', self.canvas.actual_size)
        set_tooltip(native, '每個原始像素對應一個螢幕像素')
        photo_tools.addWidget(native)
        self.photo_controls_fit = NarrowRow(self.photo_controls, photo_tools, (self.modes.button(1), self.modes.button(0)))
        tools.addWidget(self.eyes.build_view_bar(), 1)      # (in its place while the single view shows the eye)
        tools.addWidget(self.compare.build_bar(), 1)
        workspace.addWidget(toolbar)

        self.preview_activity = QFrame()
        self.preview_activity.setObjectName('Footer')
        activity = QHBoxLayout(self.preview_activity)
        activity.setContentsMargins(10, 4, 10, 4)
        activity.setSpacing(10)
        self.preview_caption = label('', 'Meta')
        self.preview_bar = QProgressBar()
        self.preview_bar.setFixedSize(108, 5)
        self.preview_bar.setTextVisible(False)
        self.preview_bar.setAccessibleName('目前照片處理進度')
        activity.addWidget(self.preview_caption)
        activity.addWidget(self.preview_bar)
        activity.addStretch(1)
        self.stop_preview = button('取消', self._cancel_preview_work, 'Quiet')
        self.retry_preview = button('重試', lambda: self._queue_preview(1), 'Quiet')
        self.stop_preview.hide()
        self.retry_preview.hide()
        activity.addWidget(self.stop_preview)
        activity.addWidget(self.retry_preview)
        workspace.addWidget(self.preview_activity)
        # The row keeps one height and its place whether or not it (or its buttons) is shown. In 2.4.0 it grew by
        # 8 px while a render could be cancelled and vanished between photos, so the photo above was re-fitted
        # (visibly resized) at the start and end of every drag.
        self.stop_preview.show()
        self.preview_activity.setFixedHeight(self.preview_activity.sizeHint().height())
        self.stop_preview.hide()
        policy = self.preview_activity.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.preview_activity.setSizePolicy(policy)
        self.preview_activity.hide()

        self.list = QListWidget()
        self.list.setObjectName('Filmstrip')
        self.list.setAccessibleName('來源照片')
        self.list.setFixedHeight(111)
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setFlow(QListView.Flow.LeftToRight)
        self.list.setWrapping(False)
        self.list.setGridSize(QSize(118, 90))
        self.list.setIconSize(QSize(102, 62))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.gallery.setModel(self.list.model())
        self.gallery.setSelectionModel(self.list.selectionModel())
        self.gallery_cells = photo_grid.install(self.gallery)     # whole-cell items; pictures centred
        self.strip_cells = photo_grid.StripCells(self.list)       # the "edited" badge on the film strip
        self.list.setItemDelegate(self.strip_cells)
        self.list.currentRowChanged.connect(self._select)
        self.list.itemSelectionChanged.connect(self._sync_photo_menu)
        self.follow_timer = QTimer(self)                    # (after the click: the view sets the two in turn)
        self.follow_timer.setSingleShot(True)
        self.follow_timer.timeout.connect(self._follow_selection)
        self.list.itemSelectionChanged.connect(lambda: self.follow_timer.start(0))
        self.list.currentRowChanged.connect(lambda _row: self.follow_timer.start(0))
        self.list.customContextMenuRequested.connect(self._photo_context_menu)
        self.list.horizontalScrollBar().valueChanged.connect(self._queue_thumbnails)
        self.list.horizontalScrollBar().rangeChanged.connect(self._queue_thumbnails)
        self.strip_status = Elided('已加入照片')
        self.strip_status.setContentsMargins(9, 3, 8, 3)
        self.catalog_bar = QWidget()
        self.catalog_bar.setObjectName('CatalogBar')
        catalog_layout = QVBoxLayout(self.catalog_bar)
        catalog_layout.setContentsMargins(0, 2, 0, 3)
        catalog_layout.setSpacing(3)
        strip_row = QHBoxLayout()
        strip_row.setSpacing(8)
        strip_row.addWidget(self.strip_status, 1)
        self._build_photo_filter(strip_row, self.facts_folder)
        self.groups.build(strip_row)
        self.strip_signs = self.groups.button, self.facts_button, self.sort_button      # (what gives up its words first)
        strip_row.addWidget(self.eyes.build_grid_bar())     # 只看眼睛 (in the grid)
        catalog_layout.addLayout(strip_row)
        self.strip_fit = NarrowRow(self.catalog_bar, strip_row, self.strip_signs, without=(self.strip_status,))
        filter_row = QHBoxLayout()
        filter_row.setContentsMargins(8, 0, 8, 0)
        self.rating_filter = combo([('所有星等', 0), *((f'★ {n} 以上', n) for n in range(1, 6))])
        self.rating_filter.setAccessibleName('星等篩選')
        self.tag_filter = QLineEdit()
        self.tag_filter.setPlaceholderText('篩選標籤')
        self.flag_filter = combo([('所有旗標', None), ('已留用', 1), ('未加旗標', 0), ('已排除', -1)])
        self.flag_filter.setAccessibleName('旗標篩選')
        # 2.8: edited or not (Edit.edited, the rule of the badge). See _follow_edit_filter for what an edit
        # made while the filter is on does to the list.
        self.edit_filter = combo([('已編輯與未編輯', None), ('已編輯', True), ('未編輯', False)])
        self.edit_filter.setAccessibleName('編輯狀態篩選')
        set_tooltip(self.edit_filter, '只顯示已編輯或未編輯的照片。正在編輯或選取的照片不會因為編輯而馬上從清單消失；'
                                      '再選一次這個項目可重新整理清單。')
        self.edit_filter.currentIndexChanged.connect(self._filter_catalog)
        self.edit_filter.activated.connect(self._apply_edit_filter)        # (the same entry chosen again)
        self.edit_filter_timer = QTimer(self)
        self.edit_filter_timer.setSingleShot(True)
        self.edit_filter_timer.timeout.connect(self._follow_edit_filter)
        self.flag_filter.currentIndexChanged.connect(self._filter_catalog)
        self.rating_filter.currentIndexChanged.connect(self._filter_catalog)
        self.tag_filter.textChanged.connect(self._filter_catalog)
        filter_row.addWidget(self.flag_filter)
        filter_row.addWidget(self.edit_filter)
        filter_row.addWidget(self.rating_filter)
        filter_row.addWidget(self.tag_filter, 1)
        filter_row.setSpacing(4)
        self.filter_fit = FitTexts(self.catalog_bar, (self.flag_filter, self.edit_filter, self.rating_filter, self.tag_filter),    # 3.3
                                   room=lambda: FitTexts.widest(self.workspace_splitter, stage, self.catalog_bar))
        catalog_layout.addLayout(filter_row)
        workspace.addWidget(self.catalog_bar)
        workspace.addWidget(self.list)
        self.workspace_splitter.addWidget(stage)

        right = QFrame()
        self.editor_panel = right
        right.setObjectName('Side')
        right.setMinimumWidth(330)
        right.setMaximumWidth(640)
        sidebar = QVBoxLayout(right)
        sidebar.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._match_panel())
        self.glow_notes = []                # (note, button, for the film panel) of `_glow_note`
        self.pages.addWidget(self._fine_panel())
        self.pages.addWidget(self._retouch_panel())
        self.pages.addWidget(self._film_panel())
        self.pages.addWidget(self._optical_effects_panel())
        self.removal = RemovalPanel(self)
        self.pages.addWidget(self.removal)
        lens_page, layout_lens = page('鏡頭模糊（實驗性）', '')
        notice = label('實驗性功能：散景效果尚未達到 Lightroom 的水準，人物髮絲與身體邊緣可能被誤模糊。'
                       '請放大檢查後再匯出，必要時用清晰／模糊筆刷修正。', 'Notice', True)
        layout_lens.addWidget(notice)
        self.lens_panel = LensPanel(self)
        layout_lens.addWidget(self.lens_panel)
        layout_lens.addStretch()
        self.pages.addWidget(lens_page)
        rays_page, layout_rays = page('創意光束', '丁達爾與體積光效果（P8 引擎），每盞光源可獨立設定色溫或自訂顏色。')
        self.rays_panel = RaysPanel(self)
        layout_rays.addWidget(self.rays_panel)
        layout_rays.addStretch()
        self.pages.addWidget(rays_page)
        self.pages.addWidget(self._geometry_panel())        # page 8 (crop_tool.PAGE): crop, turns, Geometry
        self.pages.addWidget(self.mask_page)                # page 9 (mask_page.MASK_PAGE)
        if hasattr(self, 'studio_controls'):
            self.canvas.light_gizmo = LightGizmo(self)
            self.lamp_fold.toggled.connect(lambda _: self.canvas.light_gizmo._refresh())
        self.canvas.geometry_changed.connect(self._show_lights_turned)
        sidebar.addWidget(self.pages)
        self.workspace_splitter.addWidget(right)
        self.workspace_splitter.setStretchFactor(1, 1)
        self.workspace_splitter.setSizes([210, 788, 362])
        saved = self.settings.value('workspace/splitter')
        if isinstance(saved, QByteArray):
            self.workspace_splitter.restoreState(saved)
        # Drag the folder list's edge all the way left to put it away; ◧ or F7 brings it back.
        self.workspace_splitter.setCollapsible(0, True)
        self.workspace_splitter.setCollapsible(2, True)
        self.workspace_splitter.splitterMoved.connect(self._splitter_moved)

        footer = QFrame()
        footer.setObjectName('Footer')
        bar = QHBoxLayout(footer)
        bar.setContentsMargins(13, 4, 13, 4)
        self.file_status = label('尚未載入照片', 'Meta')
        self.file_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status = RowLabel('就緒', 'Meta')       # (it holds the height of this row)
        self.engine_status = label(accelerator.label(), 'Meta')
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(74)
        # As high as the row is without it. It comes and goes with every piece of work, and each time the row grew by 5 px (8 on
        # a Mac) and the photo above was fitted anew.
        self.progress.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Ignored)
        self.progress.hide()
        bar.addWidget(self.file_status, 1)
        bar.addWidget(self.updates.badge)
        bar.addWidget(self.engine_status)
        bar.addWidget(self.progress)
        self.lens_export_stop = QPushButton('取消鏡頭模糊匯出')
        self.lens_export_stop.hide()
        self.lens_export_stop.clicked.connect(self._cancel_lens_export)
        self.lens_export_abort = None
        bar.addWidget(self.lens_export_stop)
        bar.addWidget(self.status)
        layout.addWidget(footer)

    def _optical_effects_panel(self):
        view, controls = page('光學效果', '打光、輝光與光學擴散。' if entry_open() else '輝光與光學擴散。')
        if entry_open():
            controls.addWidget(self._lamp_panel())
        self.sky_panel = SkyPanel(self)
        controls.addWidget(self.sky_panel)
        self.effects_panel = EffectsPanel(self)
        controls.addWidget(self.effects_panel)
        controls.addWidget(label('輝光', 'Section'))
        self._glow_note(controls)
        for key, text, minimum, maximum, default in (
                ('bloom', '多尺度輝光', 0, 100, 0),
                ('bloom_threshold', '高光門檻', 1, 95, 42),
                ('bloom_knee', '輝光柔化區間', 0, 100, 35),
                ('bloom_radius', '擴散半徑', 0, 100, 45)):
            knob = Knob(text, minimum, maximum, default, suffix='%')
            self._bind_edit_knob(knob, self._grade_changed)
            self.optical_knobs[key] = knob
            controls.addWidget(knob)
        controls.addWidget(section('光學擴散'))
        self.diffusion_mode = combo([('黑柔擴散', 'black_mist'), ('藍柔', 'mist_blue'), ('橘柔', 'mist_orange'), ('綠柔', 'mist_green'),
                                     ('微光擴散', 'glimmer'), ('Orton 柔焦', 'orton')])
        self.diffusion_mode.setAccessibleName('擴散效果')
        set_tooltip(self.diffusion_mode, MIST_TIP)
        self.mist_note = label('', 'Meta', True)        # (藍柔, 橘柔 and 綠柔: what the chosen one does)
        self.mist_note.hide()
        self.diffusion_scope = combo([('整張照片', ''), *((label, name) for name, label in AI_MASK_LABELS.items())])
        self.diffusion_scope.setAccessibleName('擴散範圍')
        for picker in (self.diffusion_mode, self.diffusion_scope):
            picker.currentIndexChanged.connect(self._diffusion_changed)
        for widget in (self.diffusion_mode, self.mist_note, self.diffusion_scope):
            controls.addWidget(widget)
        for key, title, default in (('diffusion_amount', '擴散強度', 0), ('diffusion_radius', '擴散半徑', 35),
                                    ('diffusion_ring', '彩色光環', 0)):
            knob = Knob(title, 0, 100, default, suffix='%')
            self._bind_edit_knob(knob, self._grade_changed)
            self.optical_knobs[key] = knob
            controls.addWidget(knob)
        self.ring_knob = self.optical_knobs['diffusion_ring']
        set_tooltip(self.ring_knob, '畫面裡有單獨一個強光源（例如太陽）時，繞著它的彩色光環；大小跟著擴散半徑。沒有強光源，或有好幾個一樣亮的，就不會出現。')
        self.ring_knob.hide()
        controls.addSpacing(8)
        reset = button('重設光學效果', lambda: self._reset_grade_group('optical'), 'Quiet')
        if entry_open():
            set_tooltip(reset, '重設輝光與光學擴散。燈光請用「多光源」標題旁的重設。')
        controls.addWidget(reset)
        controls.addStretch()
        return view

    def _glow_note(self, layout, film=False):
        """The note and the button for a photo whose glow is of version 1 (glow2.py), in each place that has a slider for it."""
        note, renew = label(GLOW_NOTE, 'Meta', True), button(GLOW_RENEW, self._renew_glow, 'Quiet')
        set_tooltip(renew, GLOW_RENEW_TIP)
        for item in (note, renew):
            item.hide()
            layout.addWidget(item)
        self.glow_notes.append((note, renew, film))

    def _sync_glow_note(self):
        shot = self.current
        former = shot is not None and shot.photo is not None and glow2.former(shot.optics, shot.film)
        for note, renew, film in self.glow_notes:
            shown = former and (not film or shot.film.halation > 0)     # (the film panel: for the halation of the film)
            note.setVisible(shown)
            renew.setVisible(shown)

    def _renew_glow(self):
        """Version 2 of glow for a photo that had glow before there was one. Only on request: the picture changes."""
        if self.current and self._change_photo(GLOW_RENEW, optics=replace(self.current.optics, glow_model=glow2.VERSION)):
            self._sync()
            self._queue_preview()

    def _lamp_panel(self):
        """多光源, where it was until 2.3.2 (studio_controls.ENTRY). The old single light and the old light shafts have no
        controls; photos that have them are drawn with them as before."""
        fold = self.lamp_fold = Fold('多光源', 'lamps', self.settings, reset=self._reset_lamps)
        self.lamp_model_hint = label('沒有安裝深度模型：燈光不會隨表面起伏，也沒有影子。', 'Meta', True)
        self.lamp_model_button = button('開啟模型庫…', self._model_center)
        self.studio_controls = StudioControls()
        self.studio_controls.lamps_only()
        self.studio_controls.changed.connect(self._change_lamps)
        self.studio_controls.gesture_finished.connect(self._finish_drag_edit)
        self.studio_controls.ask_depth = self._ask_depth
        self.studio_controls.snap.clicked.connect(self._snap_lamp)
        for widget in (self.lamp_model_hint, self.lamp_model_button, self.studio_controls):
            fold.addWidget(widget)
        return fold

    def _change_lamps(self, title, knob, changes):
        if self.current is not None and self._change_photo(title, knob=knob, optics=replace(self.current.optics, **changes)):
            self.studio_controls.display(self.current.optics)
            self._queue_preview()

    def _reset_lamps(self):
        self._let_go()
        if self.current is not None and self.current.photo is not None and not self.current.optics.studio_lights:
            self._message('這個類別沒有需要重設的調整')
            return
        self._change_lamps('重設多光源', None, {'studio_lights': (), 'light_model': 1, 'light_ambient': 0.})

    def _ask_depth(self):
        """Whether there is a depth model, for a lamp that is added before the models were checked (5 s after the start): it
        had no depth and no shadow for good. Only that one file is read (0.15 s for 99 MB), not all of them."""
        self.depth_asked = True
        return self._lamp_depth()

    def _lamp_depth(self):
        """Whether the lamps have a depth model, and the note of the panel when it is known that they have none."""
        # (which model is installed is known once their files were read, on a worker: `_check_models`)
        known = self.models_checked or self.depth_asked
        there = known and self.models.active('depth') is not None
        for widget in (self.lamp_model_hint, self.lamp_model_button):
            widget.setVisible(known and not there)
        return there

    def _sync_lamps(self, photo_ready, optics):
        self.studio_controls.set_depth_available(self._lamp_depth())
        self.studio_controls.show_turned(self.current.geometry if self.current is not None else Geometry())
        self.studio_controls.setEnabled(photo_ready)
        self.studio_controls.display(optics)

    def _match_panel(self):
        view, controls = page('參考追色', '選一張參考照片，追目前照片或套用整批。')
        # Studio 2.4: the reference block lives on this page only (no longer under the folder list).
        reference = Fold('參考照片', 'reference', self.settings)
        self.ref_image = label('選擇要模仿的色調', 'Muted', True)
        self.ref_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.ref_image.setFixedHeight(150)
        self.ref_image.setStyleSheet('background: #151617; border: 1px solid #2f3134; border-radius: 4px;')
        reference.addWidget(self.ref_image)
        self.ref_name = label('照片或 sRGB 3D LUT', 'Meta', True)
        reference.addWidget(self.ref_name)
        ref_actions = QHBoxLayout()
        ref_actions.addWidget(button('選擇參考照或 LUT…', self.open_reference), 1)
        ref_actions.addWidget(button('示範照片', self.open_demo, 'Quiet'))
        reference.addLayout(ref_actions)
        controls.addWidget(reference)
        controls.addWidget(self._template_panel())
        self.mode_combo = combo(MATCH_MODES)
        set_tooltip(self.mode_combo, '跨場景會保留來源物件的色相。整體色盤會把參考的色彩分布套到主體和背景。')
        self.mode_combo.currentIndexChanged.connect(self._match_mode_changed)
        controls.addWidget(self.mode_combo)
        controls.addWidget(label('套用到', 'Meta'))
        self.region_row = Segmented((WHOLE_PHOTO, *match_region.TITLES.values()), '套用到')
        self.region_row.group.setExclusive(False)       # (the parts go together; `_sync` shows what is chosen)
        set_tooltip(self.region_row, REGION_TIP)
        self.region_row.changed.connect(self._region_clicked)
        controls.addWidget(self.region_row)
        controls.addWidget(self._person_row(match=True))
        self.same_scene_toggle = QCheckBox('同場景精準追色')
        set_tooltip(self.same_scene_toggle, '參考照是同一張照片（重新裁切、縮放、先前的編輯或重新調色）時，'
                    '逐像素對位後擬合色表。完全相同的參考不改色；不是同一張照片時改用一般追色。')
        self.same_scene_toggle.setChecked(self.settings.value('color_same_scene', True, type=bool))
        self.same_scene_toggle.toggled.connect(self._same_scene_toggled)
        controls.addWidget(self.same_scene_toggle)
        self.guard_toggle = QCheckBox(GUARD_TEXT['mode'])
        set_tooltip(self.guard_toggle, GUARD_TEXT['explain'])
        self.guard_toggle.toggled.connect(self._guard_toggled)
        controls.addWidget(self.guard_toggle)
        self.guard_box = QWidget()
        guard_layout = QVBoxLayout(self.guard_box)
        guard_layout.setContentsMargins(0, 0, 0, 0)
        self.guard_note = label(GUARD_TEXT['explain'], 'Meta', True)
        guard_layout.addWidget(self.guard_note)
        defaults = ContentGuard()
        self.guard_knobs = {}
        for name, title in GUARD_CONTROLS:
            knob = Knob(title, 0, 100, round(getattr(defaults, name) * 100), suffix='%')
            self._bind_edit_knob(knob, self._guard_changed)
            self.guard_knobs[name] = knob
            guard_layout.addWidget(knob)
        self.guard_box.setVisible(False)
        controls.addWidget(self.guard_box)
        actions = QHBoxLayout()
        self.match_button = button('分析並追色', self._match, 'Primary')
        self.match_batch_button = button('批次追色', self._match_batch)
        actions.addWidget(self.match_button, 1)
        actions.addWidget(self.match_batch_button)
        controls.addLayout(actions)
        self.match_note = label('先載入來源與參考照片。', 'Meta', True)
        controls.addWidget(self.match_note)
        controls.addWidget(line())
        self.tone = Knob('亮度匹配', 0, 100, 65, suffix='%')
        self.chroma = Knob('色彩匹配', 0, 100, 85, suffix='%')
        self.protect = Knob('保護膚色', 0, 100, 40, suffix='%')
        for knob in (self.tone, self.chroma, self.protect):
            self._bind_edit_knob(knob, self._tone_changed)
            controls.addWidget(knob)
        controls.addWidget(button('清除目前追色', self._clear_match, 'Quiet'))
        controls.addWidget(line())
        controls.addWidget(section('參考色盤'))
        self.swatches = Palette()
        controls.addWidget(self.swatches)
        controls.addWidget(section('效果直方圖'))
        self.histogram = Histogram()
        controls.addWidget(self.histogram)
        controls.addStretch()
        return view

    def _fine_panel(self):
        """The edit page: histogram, then the categories of Lightroom's cloud edit panel as collapsible sections —
        設定檔, 亮度 (tone, with the curve inside), 顏色 (white balance, vibrance, saturation, with the mixer and
        colour grading inside), 效果, 細節 — and 遮罩. The look is Huewright's own."""
        view, controls = page('細部調色', '')
        controls.setSpacing(4)
        self.scope_picker = combo([('RGB 直方圖', 'histogram'), ('亮度波形', 'waveform'),
                                   ('RGB 分列波形', 'parade'), ('向量色相圖', 'vector'), ('明暗分區', 'zones')])
        self.scopes = ColorScopes()
        self.scopes.zone_hovered.connect(self._refresh_grade_overlay)      # 3.3: the zone under the pointer, on the photo
        self.scope_picker.currentIndexChanged.connect(lambda: self.scopes.set_mode(self.scope_picker.currentData()))
        controls.addWidget(self.scopes)
        self.capture_line = CaptureLine()                   # 3.2: how the photo was taken
        self.pointer_rgb = pointer_rgb.Watch(self, self.canvas)     # 3.3: R G B under the pointer, in that line
        self.pointer_rgb.show_on(self.capture_line)
        controls.addWidget(self.capture_line)
        self.fuji_panel = FujiPanel(self.capture_line, self.settings)       # 3.2: what a Fujifilm camera was set to
        self.fuji_panel.wanted.connect(self._take_camera_colours)
        controls.addWidget(self.fuji_panel)
        next_line = QHBoxLayout()
        self.clipping_toggle = QCheckBox('亮暗溢位')
        set_tooltip(self.clipping_toggle, '藍色顯示純黑像素，紅色顯示達到上限的色彩通道。')
        self.clipping_toggle.toggled.connect(self._refresh_grade_overlay)
        self.clipping_toggle.toggled.connect(self.scopes.set_clip_shown)       # 3.3: the histogram's corner triangles
        self.scopes.clip_clicked.connect(self.clipping_toggle.toggle)
        self.clip_readout = label('', 'Meta')
        next_line.addWidget(self.clipping_toggle)
        next_line.addStretch()
        next_line.addWidget(self.clip_readout)
        controls.addLayout(next_line)
        controls.addWidget(self.scope_picker)
        controls.addSpacing(6)

        # Logical state kept for the overlay and tool-search code (not shown): which group is "active".
        self.fine_tabs = QTabBar()
        self.color_tools = QTabBar()
        for title in ('光線', '曲線', '色彩', '效果', '遮罩'):
            self.fine_tabs.addTab(title)
        for title in ('基礎', '混色', '色輪', '點色'):
            self.color_tools.addTab(title)
        self.fine_tabs.hide()
        self.color_tools.hide()
        self.fine_blocks = []
        self.color_blocks = []
        self.grade_knobs = {}
        self.fine_folds = {}

        self.fine_parents = {}

        def fold(key, title, reset=None, expanded=True, parent=None):
            """A category of the edit panel, or with `parent` a sub-category inside one."""
            box = Fold(title, key, self.settings, expanded=expanded, reset=reset, nested=parent is not None)
            box.toggled.connect(lambda on, k=key: self._fine_fold_toggled(k, on))
            self.fine_folds[key] = box
            if parent is None:
                self.fine_blocks.append(box)
                controls.addWidget(box)
            else:
                self.fine_parents[key] = parent.key
                parent.addWidget(box)
            return box

        def basic(group, items):
            for key, name, limit in items:
                knob = Knob(name, -limit, limit, divisor=100 if key == 'exposure' else 1)
                self.grade_knobs[key] = knob
                self._bind_edit_knob(knob, self._grade_changed)
                group.addWidget(knob)

        self.optical_knobs = {}

        def optical(group, items):
            for key, name, default, lo, hi in items:
                knob = Knob(name, lo, hi, default, suffix='' if lo < 0 else '%')
                self._bind_edit_knob(knob, self._grade_changed)
                self.optical_knobs[key] = knob
                group.addWidget(knob)

        # The categories are the ones of Lightroom's cloud edit panel: 設定檔, 亮度, 顏色, 效果, 細節 (then 遮罩).
        # Each has a 重設 on its header that puts back that category only.
        # ---------------------------------------------------------------- 設定檔
        profile = fold('profile', '設定檔', reset=self._reset_profile)
        self._look_controls(profile)        # 3.3: 顯影與自適應色彩, then 底片與匯入的設定檔
        self._profile_controls(profile)

        # ---------------------------------------------------------------- 亮度
        light = fold('light', '亮度', reset=lambda: self._reset_grade_group('light'))
        basic(light, [('exposure', '曝光度', 500), ('contrast', '對比', 100),
                      ('highlights', '亮部', 100), ('shadows', '陰影', 100),
                      ('whites', '白色', 100), ('blacks', '黑色', 100)])
        curve = fold('curve', '曲線', reset=lambda: self._reset_grade_group('curve'), expanded=False, parent=light)
        self.curve_channel = combo(list(zip(('亮度', 'RGB', '紅色', '綠色', '藍色'), CHANNELS)))
        self.curve_editor = CurveEditor()
        self.curve_channel.currentIndexChanged.connect(self._sync_curve)
        self.curve_editor.changed.connect(self._curve_changed)
        self.curve_editor.finished.connect(self._finish_drag_edit)
        curve.addWidget(self.curve_channel)
        curve.addWidget(self.curve_editor)
        curve.addWidget(button('重設目前曲線', lambda: self._set_curve(IDENTITY), 'Quiet'))
        curve.addWidget(SubHead('色階'))
        self.level_knobs = {}
        for key, name, lo, hi, default in (
                ('black', '輸入黑點', 0, 99, 0), ('white', '輸入白點', 1, 100, 100),
                ('gamma', '中間調', 10, 350, 100), ('output_black', '輸出黑點', 0, 100, 0),
                ('output_white', '輸出白點', 0, 100, 100)):
            control = Knob(name, lo, hi, default, divisor=100 if key == 'gamma' else 1)
            self.level_knobs[key] = control
            self._bind_edit_knob(control, self._levels_adjusted)
            curve.addWidget(control)
        curve.addWidget(button('重設目前色階', self._reset_levels, 'Quiet'))


        # ---------------------------------------------------------------- 顏色
        color = fold('color', '顏色', reset=lambda: self._reset_grade_group('color'))
        color.addWidget(SubHead('白平衡', reset=lambda: self._reset_grade_group('wb')))
        self.neutral_button = button('白平衡選取工具', self._arm_neutral_picker, checkable=True)
        neutral_row = QHBoxLayout()
        set_tooltip(self.neutral_button, '在照片上點一下中性灰或白色；顯影後校色，不改寫 RAW Kelvin。')
        neutral_row.addWidget(self.neutral_button, 1)
        neutral_row.addWidget(button('原始設定', self._reset_neutral, 'Quiet'))
        color.addLayout(neutral_row)
        self.as_shot_temp = label('拍攝時色溫（As Shot）：—', 'Meta', wrap=True)
        self.as_shot_source = label('載入 RAW 後顯示相機白平衡資料。', 'Meta', wrap=True)
        color.addWidget(self.as_shot_temp)
        color.addWidget(self.as_shot_source)
        temperature_knob = RelativeWarmthKnob()
        track(temperature_knob, '#4f7fd6', '#c9c9c9', '#e0b744')
        self.grade_knobs['warmth'] = temperature_knob
        self._bind_edit_knob(temperature_knob, self._grade_changed)
        color.addWidget(temperature_knob)
        self.kelvin_knob = Knob('色溫', 2000, 15000, 5600, suffix=' K')
        track(self.kelvin_knob, '#4f7fd6', '#c9c9c9', '#e0b744')
        self.kelvin_knob.box.setSingleStep(50)
        self.kelvin_knob.slider.setSingleStep(50)
        self.kelvin_knob.slider.setPageStep(500)
        set_tooltip(self.kelvin_knob.box, 'RAW 目標色溫；雙擊滑桿回到拍攝時白平衡。')
        self._bind_edit_knob(self.kelvin_knob, self._kelvin_changed)
        self.kelvin_knob.hide()
        color.addWidget(self.kelvin_knob)
        self.kelvin_note = label('', 'Meta', wrap=True)
        color.addWidget(self.kelvin_note)
        basic(color, [('tint', '色調', 100)])
        track(self.grade_knobs['tint'], '#4fb55a', '#c9c9c9', '#c64fc0')
        basic(color, [('vibrance', '細節飽和度', 100), ('saturation', '飽和度', 100)])
        track(self.grade_knobs['vibrance'], '#7d7d7d', '#d1a24c')
        track(self.grade_knobs['saturation'], '#7d7d7d', '#d8574f')
        mixer = fold('mixer', '混色器', reset=lambda: self._reset_grade_group('mixer'), expanded=False, parent=color)
        self.mixer_mode = Segmented(('色相', '飽和度', '明亮度', '全部'), '混色器')
        self.mixer_mode.changed.connect(self._show_mixer)
        mixer.addWidget(self.mixer_mode)
        self.mixer_knobs = {}
        self.mixer_heads = []
        for component, (title, lo, hi, suffix) in enumerate((('色相', -60, 60, '°'), ('飽和度', -100, 100, ''),
                                                              ('明亮度', -100, 100, ''))):
            head = SubHead(title)
            self.mixer_heads.append(head)
            mixer.addWidget(head)
            for band, name in enumerate(HUES):
                knob = Knob(name, lo, hi, suffix=suffix)
                hue_track(knob, band, component)
                self._bind_edit_knob(knob, self._grade_changed)
                self.mixer_knobs[band, component] = knob
                mixer.addWidget(knob)
        # The earlier one-colour-at-a-time picker stays as state for code that reads it.
        self.hue_picker = HueSwatches(HUES)
        self.hue_picker.hide()
        self.hue_label = section('')
        self.hue_label.hide()
        self.hsl_knobs = [self.mixer_knobs[0, c] for c in range(3)]
        point_box = QWidget()
        point = QVBoxLayout(point_box)
        point.setContentsMargins(0, 8, 0, 0)
        point.setSpacing(7)
        self.color_blocks = [None, mixer, None, point_box]
        mixer.addWidget(point_box)
        self._point_controls(point)
        self._show_mixer(0)

        grading = fold('grading', '顏色分級', reset=lambda: self._reset_grade_group('grading'), expanded=False,
                       parent=color)
        self.wheel_picker = combo([(name, i) for i, name in enumerate(('陰影', '中間調', '亮部', '整體'))])
        self.wheel_picker.hide()
        self.wheel_picker.currentIndexChanged.connect(self._sync_wheel)
        self.wheel_mode = Segmented(('陰影', '中間調', '亮部', '整體'), '顏色分級')
        self.wheel_mode.changed.connect(self.wheel_picker.setCurrentIndex)
        grading.addWidget(self.wheel_mode)
        self.color_wheel = ColorWheel()
        self.color_wheel.changed.connect(self._wheel_dragged)
        self.color_wheel.finished.connect(self._finish_drag_edit)
        grading.addWidget(self.color_wheel)
        self.wheel_knobs = {}
        for key, name, minimum, maximum, suffix in (
                ('hue', '色相', 0, 359, '°'), ('saturation', '飽和度', 0, 100, '%'),
                ('luminance', '明亮度', -100, 100, '%')):
            knob = Knob(name, minimum, maximum, suffix=suffix)
            self._bind_edit_knob(knob, self._wheel_adjusted)
            self.wheel_knobs[key] = knob
            grading.addWidget(knob)
        self.grading_knobs = {}
        for key, name, minimum, default in (('blending', '混合', 0, 50), ('balance', '平衡', -100, 0)):
            knob = Knob(name, minimum, 100, default, suffix='%')
            self._bind_edit_knob(knob, self._wheel_adjusted)
            self.grading_knobs[key] = knob
            grading.addWidget(knob)


        # ---------------------------------------------------------------- 效果
        effects = fold('effects', '效果', reset=lambda: self._reset_grade_group('effects'), expanded=False)
        optical(effects, [('texture', '紋理', 0, -100, 100), ('clarity', '清晰度', 0, -100, 100),
                          ('dehaze', '去朦朧', 0, -100, 100)])
        effects.addWidget(SubHead('暗角'))
        optical(effects, [('vignette', '總量', 0, -100, 100), ('vignette_midpoint', '中點', 50, 0, 100),
                          ('vignette_feather', '羽化', 60, 0, 100)])
        effects.addWidget(SubHead('顆粒'))
        optical(effects, [('grain', '總量', 0, 0, 100), ('grain_size', '大小', 40, 0, 100)])
        for key, full in (('vignette', '暗角總量'), ('vignette_midpoint', '暗角中點'), ('vignette_feather', '暗角羽化'),
                          ('grain', '顆粒總量'), ('grain_size', '顆粒大小')):
            self.optical_knobs[key].name = full           # history / accessibility say which slider moved
            self.optical_knobs[key].slider.setAccessibleName(full)
            self.optical_knobs[key].box.setAccessibleName(full)
        effects.addWidget(SubHead('柔光與光暈'))
        self._glow_note(effects)
        optical(effects, [('glow', '柔光', 0, 0, 100), ('halation', '暖色光暈', 0, 0, 100),
                          ('radius', '擴散半徑', 45, 0, 100), ('threshold', '高光門檻', 64, 10, 90)])

        # ---------------------------------------------------------------- 細節
        detail = fold('detail', '細節', reset=lambda: self._reset_grade_group('detail'), expanded=False)
        detail.addWidget(SubHead('顯影'))
        # 3.0.1: a camera without colours of its own says here whose it has (cameras.Calibration.note).
        self.camera_note = label('', 'Notice', True)
        self.camera_note.hide()
        detail.addWidget(self.camera_note)
        # The settings of the RAW develop (raw_develop, raw_clean). As in Lightroom: sharpening at 40, luminance
        # noise off and colour noise at 25 by default; the hot-site strength works like Capture One's Single Pixel;
        # false-colour suppression has no counterpart there (Lightroom shows no control for it).
        # (3.3: 顯影風格 and 自適應強度 are in the fold 設定檔 now: `_look_controls`.)
        self._lens_controls(detail)         # 鏡頭校正 (lens_panel.py)
        self.noise_knobs = {'adaptive': self.adaptive_knob}
        for field, name, top, default, tip in (
                ('sharpen', '銳利化', 150, 40, '顯影時的銳利化。雜訊以下的細節不會被加強；0 為關閉。'),
                ('ai_denoise', 'AI RAW 降噪', 100, 0, '用 AI 模型去除 RAW 的雜訊，保留細紋理。建議 70 到 100；0 為關閉。'
                                                    '第一次套用要計算一次，之後調整強度很快。'),
                ('luma_noise', '亮度雜訊減少', 100, 0, '減少顆粒狀的亮度雜訊。數值越高畫面越平滑，細微紋理也會變少。'),
                ('colour_noise', '顏色雜訊減少', 100, 25, '去除暗部與高 ISO 的彩色雜點；亮度細節不變。0 為關閉。'),
                ('false_colour', '偽色抑制', 100, 50, '去除細紋理上的彩色雜點（去馬賽克產生的偽色）；亮度細節不變。'
                                                     '紋理上極細的彩色細節（亮片、單根色線）會變成周圍的顏色；0 為關閉。'),
                ('hot_pixels', '熱點去除', 100, 25, '修補感光元件上單獨發亮的點（熱點）。數值越高越容易判定為熱點，'
                                                   '極細小的光點也可能被當成熱點；0 為關閉。')):
            if field == 'ai_denoise':
                detail.addWidget(SubHead('雜色減少'))
            knob = Knob(name, 0, top, default, suffix='%')
            knob.changed.connect(lambda knob=knob: self._raw_noise_changed(knob))
            knob.slider.sliderReleased.connect(lambda knob=knob: self._raw_noise_changed(knob, released=True))
            set_tooltip(knob, tip)
            self.noise_knobs[field] = knob
            detail.addWidget(knob)
            if field == 'ai_denoise':
                self.raw_denoise_row = RawDenoiseRow(self)
                detail.addWidget(self.raw_denoise_row)
        self.noise_note = label('相機 RAW（Legacy 顯影）適用；放開滑桿後重新顯影。', 'Meta', True)
        detail.addWidget(self.noise_note)
        optical(detail, [('denoise', 'AI 降噪', 0, 0, 100), ('denoise_detail', '細節保留', 50, 0, 100)])
        set_tooltip(self.optical_knobs['denoise'], 'FFDNet。拖曳後處理照片。適用於 JPEG 與已顯影的 RAW。')
        set_tooltip(self.optical_knobs['denoise_detail'], 'AI 降噪去掉的細節還回多少：蕾絲、髮絲等有紋理的地方還回細節，'
                                                           '其他地方還回一點細顆粒，避免塗抹感。0 為完全不還回。')
        # 2.8: both denoisers on one photo add up and soften it (measured 2026-12-24 on the owner's photo: the
        # 1.5 to 4 px band drops only with both on). Both stay; this line says so while both are above 0.
        self.denoise_both_note = label(DENOISE_BOTH_NOTE, 'Notice', True)
        self.denoise_both_note.hide()
        detail.addWidget(self.denoise_both_note)
        for knob in (self.noise_knobs['ai_denoise'], self.optical_knobs['denoise']):
            # (after the knobs' own handlers, so the photo's settings are already the new ones)
            knob.changed.connect(self._sync_denoise_note)
            knob.slider.sliderReleased.connect(self._sync_denoise_note)
        self.denoise_status = label('AI 降噪待使用', 'Meta')
        detail.addWidget(self.denoise_status)
        detail.addWidget(label('輸出銳利化在「匯出…」設定。', 'Meta', True))

        # ---------------------------------------------------------------- 遮罩
        # 3.3: a page of its own (mask_page.py), which places the controls of `_light_mask_controls` and
        # `_light_wheel_controls`; the fold 遮罩 that stood here is gone.
        self.mask_page = MaskPage(self)
        controls.addSpacing(8)
        controls.addWidget(button('重設細部調色', self._reset_grade, 'Quiet'))
        controls.addStretch()
        self._update_active_group()
        return view

    def _look_controls(self, group):
        """3.3: the look of the RAW develop, the first row of 設定檔 (before: 細節 › 顯影). Only the place is new: the
        settings (`RawOptions.look`, `adaptive`), what is stored and the picture are what they were; the film, LUT
        or XMP profile below is applied on top of it as before."""
        group.addWidget(SubHead('顯影與自適應色彩'))
        self.look_combo = combo([('標準', 'standard'), ('自適應色彩（依這張照片決定）', 'adaptive'),
                                 ('場景曝光（亮度比照 Lightroom）', 'scene'),
                                 ('場景曝光＋保護亮部（色版不頂到上限）', 'scene_soft'),
                                 ('場景曝光＋壓低亮部（只有飽和處是白）', 'scene_wide'),
                                 ('3.0 之前（跟隨相機 JPEG 的亮度）', 'camera')])
        self.look_combo.activated.connect(self._raw_look_changed)
        set_tooltip(self.look_combo, '標準：亮度跟隨相機 JPEG，暗部較深、高光較亮、顏色隨對比加強。'
                                     '自適應色彩：分析這張照片的明暗、主體與天空，各處自動調整亮度和顏色，當作修圖的起點；其他滑桿不會動。'
                                     '三種「場景曝光」：同樣的曝光在每張照片都顯影成同樣的亮度（中間調與 Lightroom 預設一致）。'
                                     '「亮度比照 Lightroom」的亮部最亮，鮮豔的亮色與強光比「標準」更容易頂到全白；'
                                     '「保護亮部」沒有色版頂到上限，白色停在 253，亮部的顏色留得較多、略暗；'
                                     '「壓低亮部」每張照片的亮部都壓低，只有感光元件飽和處才是白色，亮部最暗、反差較平。'
                                     '「3.0 之前」是舊版的顯影色調，用來對照或維持舊照片的樣子。')
        look_row = QHBoxLayout()
        look_row.addWidget(label('顯影風格'))
        look_row.addWidget(self.look_combo, 1)
        group.addLayout(look_row)
        # The strength of the look 自適應色彩 (adaptive_tone), shown while the photo has it.
        self.adaptive_knob = Knob('自適應強度', 0, 200, 100, suffix='%')
        set_tooltip(self.adaptive_knob, '自適應色彩的強度。100 是分析的建議，0 等於「標準」，超過 100 會加強。')
        self.adaptive_knob.changed.connect(lambda: self._raw_noise_changed(self.adaptive_knob))
        self.adaptive_knob.slider.sliderReleased.connect(lambda: self._raw_noise_changed(self.adaptive_knob, released=True))
        self.adaptive_knob.hide()
        group.addWidget(self.adaptive_knob)
        # Why it cannot be chosen: the look is a setting of the RAW develop.
        self.look_note = label('', 'Meta', True)
        self.look_note.hide()
        group.addWidget(self.look_note)
        group.addWidget(SubHead('底片與匯入的設定檔'))

    def _profile_controls(self, group):
        """設定檔 row: the same looks as the preset page (built-in films, imported .cube LUTs and
        Lightroom/Camera Raw .xmp profiles), applied with an amount."""
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(label('設定檔'))
        self.profile_picker = QComboBox()
        self.profile_picker.setAccessibleName('設定檔')
        self.profile_picker.setMinimumContentsLength(10)
        self.profile_picker.activated.connect(self._profile_chosen)
        row.addWidget(self.profile_picker, 1)
        browse = button('瀏覽…', self._import_films, 'Quiet')
        set_tooltip(browse, '匯入 sRGB 3D .cube LUT 或 Lightroom／Camera Raw .xmp 設定檔')
        row.addWidget(browse)
        group.addLayout(row)
        self.profile_amount = Knob('總量', 0, 100, 100, suffix='%')
        self._bind_edit_knob(self.profile_amount, lambda control: self._update_film('設定檔總量', control,
                                                                                     amount=control.value / 100))
        group.addWidget(self.profile_amount)

    def _fill_profiles(self):
        if not hasattr(self, 'profile_picker'):
            return
        presets = [*BUILTINS.values(), *self.user_films.values()]
        keys = [None] + [p.key for p in presets]
        if [self.profile_picker.itemData(i) for i in range(self.profile_picker.count())] != keys:
            with QSignalBlocker(self.profile_picker):
                self.profile_picker.clear()
                self.profile_picker.addItem('無（原始顯影）', None)
                for preset in presets:
                    self.profile_picker.addItem(f'{preset.title} · {preset.category}', preset.key)
                localize(self.profile_picker)       # (which keeps the names for another change of the language)
        shot = self.current
        film = shot.film if shot else Film()
        with QSignalBlocker(self.profile_picker):
            self.profile_picker.setCurrentIndex(max(0, self.profile_picker.findData(film.preset.key if film.preset else None)))
        self.profile_picker.setEnabled(bool(shot and shot.photo))
        self.profile_amount.setEnabled(bool(shot and shot.photo and film.preset))
        self.profile_amount.set_value(film.amount * 100 if film.preset else 100)

    def _profile_chosen(self, index):
        shot = self.current
        if shot is None or shot.photo is None or self.syncing:
            return
        key = self.profile_picker.itemData(index)
        if key is None:
            self._clear_film()
            return
        preset = next((p for p in (*BUILTINS.values(), *self.user_films.values()) if p.key == key), None)
        if preset is None or (shot.film.preset is not None and shot.film.preset.key == key):
            return
        self._finish_drag_edit()
        if self._change_photo(preset.title, film=Film.for_preset(preset)):
            self._sync_film()
            self._fill_profiles()
            self._queue_preview(1)

    def _fine_fold_toggled(self, key, on):
        self._let_go()
        self._cancel_grade_tool()
        self._update_active_group()
        self._refresh_grade_overlay()

    def _update_active_group(self):
        """Keep the logical 'active group' used by overlays: the lowest open section wins."""
        folds = self.fine_folds

        def shown(key):                     # a sub-category shows only while its category is open
            parent = self.fine_parents.get(key)
            return folds[key].expanded and (parent is None or folds[parent].expanded)
        if self.mask_page.shown():         # 3.3: the masks have a page of their own
            tab = 4
        elif shown('mixer'):
            tab = 2
        elif shown('curve'):
            tab = 1
        else:
            tab = 0
        with QSignalBlocker(self.fine_tabs), QSignalBlocker(self.color_tools):
            self.fine_tabs.setCurrentIndex(tab)
            self.color_tools.setCurrentIndex(3 if shown('mixer') else 0)

    def _show_mixer(self, mode):
        for (band, component), knob in self.mixer_knobs.items():
            knob.setVisible(mode == 3 or component == mode)
        for component, head in enumerate(self.mixer_heads):
            head.setVisible(mode == 3)

    def _sync_mixer(self):
        hsl = self.current.grade.hsl if self.current else ((0., 0., 0.),) * len(HUES)
        for (band, component), knob in self.mixer_knobs.items():
            knob.set_value(hsl[band][component] * (60, 100, 100)[component])

    def _open_fine(self, key):
        """Open one develop section (tool search) and scroll it into view."""
        if key == 'mask':                   # 3.3: a page of its own
            self._change_page(MASK_PAGE)
            return
        box = self.fine_folds[key]
        if key in self.fine_parents:
            self.fine_folds[self.fine_parents[key]].set_expanded(True)
        box.set_expanded(True)
        self._change_page(1)
        self.pages.currentWidget().ensureWidgetVisible(box.header, 0, 10)

    # What each category and sub-category of the edit page owns (Color fields, then Optics fields).
    GRADE_GROUPS = {
        'light': ('exposure', 'contrast', 'highlights', 'shadows', 'whites', 'blacks', 'curves', 'levels'),
        'color': ('warmth', 'tint', 'neutral_balance', 'vibrance', 'saturation', 'hsl', 'points', 'wheels',
                  'blending', 'balance'),
        'effects': ('texture', 'clarity', 'dehaze', 'vignette', 'vignette_midpoint', 'vignette_feather', 'grain',
                    'grain_size', 'glow', 'halation', 'radius', 'threshold'),
        'detail': ('denoise', 'denoise_detail'),
        'mask': ('masks',),
        'optical': ('bloom', 'bloom_threshold', 'bloom_knee', 'bloom_radius', 'diffusion_mode', 'diffusion_amount',
                    'diffusion_radius', 'diffusion_ring', 'diffusion_scope'),
        # sub-categories
        'wb': ('warmth', 'tint', 'neutral_balance'),
        'tone': ('exposure', 'contrast', 'highlights', 'shadows', 'whites', 'blacks'),
        'mixer': ('hsl',), 'curve': ('curves', 'levels'), 'grading': ('wheels', 'blending', 'balance'),
    }
    GRADE_GROUP_TITLES = {'light': '亮度', 'color': '顏色', 'effects': '效果', 'detail': '細節', 'mask': '遮罩',
                          'optical': '光學效果', 'wb': '白平衡', 'tone': '色調', 'mixer': '混色器', 'curve': '曲線',
                          'grading': '顏色分級'}

    def _reset_grade_group(self, group):
        """Put one category back to its defaults; every other adjustment of the photo stays."""
        shot = self.current
        if shot is None or shot.photo is None:
            return
        self._let_go()
        self._cancel_grade_tool()
        default, plain = Color(), Optics()
        names = self.GRADE_GROUPS[group]
        grade = replace(shot.grade, **{n: getattr(default, n) for n in names if hasattr(default, n)})
        optics = replace(shot.optics, **{n: getattr(plain, n) for n in names
                                         if not hasattr(default, n) and hasattr(plain, n)})
        changes = dict(grade=grade, optics=optics)
        if group in ('wb', 'color') and shot.raw.wb_kelvin:
            changes['raw'] = replace(shot.raw, wb_kelvin=0)
        if group == 'detail':
            # (3.3, owner 2027-01-02: the look went to 設定檔 and is reset there, `_reset_profile`; 重設細部調色 still takes it.)
            changes['raw'] = replace(shot.raw, **{name: value for name, value in _clean_amounts(LEGACY).items()
                                                  if name not in PROFILE_RAW_FIELDS})
        verb = tr('重設')
        # (A category is called what its header says: '效果' alone is the edited view, 'Edited' in English.)
        name = (self.fine_folds[group].header.text()[3:] if group in self.fine_folds
                else tr(self.GRADE_GROUP_TITLES[group]))
        title = verb + ('' if verb == '重設' or ord(verb[-1]) > 0x2e7f else ' ') + name
        if self._change_photo(title, **changes):
            self._sync()
            self._queue_preview()
        else:
            self._message('這個類別沒有需要重設的調整')

    def _point_controls(self, layout):
        layout.addWidget(section('點選顏色'))
        self.point_picker = combo([])
        self.point_picker.currentIndexChanged.connect(self._sync_point_controls)
        layout.addWidget(self.point_picker)
        self.sample_point_button = button('從原圖取色', self._arm_point_picker, checkable=True)
        self.remove_point_button = button('移除', self._remove_point_color)
        row = QHBoxLayout()
        row.addWidget(self.sample_point_button, 1)
        row.addWidget(self.remove_point_button)
        layout.addLayout(row)
        self.show_point_range = QCheckBox('預覽選色範圍')
        self.show_point_range.toggled.connect(self._refresh_grade_overlay)
        layout.addWidget(self.show_point_range)
        self.point_knobs = {}
        for key, name, lo, hi, default, suffix in (
                ('hue_shift', '色相偏移', -90, 90, 0, '°'),
                ('saturation_shift', '飽和度', -100, 100, 0, '%'),
                ('luminance_shift', '明度', -100, 100, 0, '%'),
                ('hue_range', '色相範圍', 6, 100, 35, '°'),
                ('chroma_range', '色度範圍', 2, 32, 12, '%'),
                ('luminance_range', '明度範圍', 6, 65, 24, '%')):
            control = Knob(name, lo, hi, default, suffix=suffix)
            self.point_knobs[key] = control
            self._bind_edit_knob(control, self._point_adjusted)
            layout.addWidget(control)

    def _light_mask_controls(self, layout):
        self.light_kind = combo([(name, kind) for kind, name in LOCAL_MASK_LABELS.items()])
        self.light_kind.setAccessibleName('新遮罩類型')
        for i, kind in enumerate(LOCAL_MASK_LABELS):
            self.light_kind.setItemIcon(i, mask_type_icon(kind))
        self.add_light_button = button('新增遮罩', lambda checked: self._arm_light_mask(checked, False), checkable=True)
        creation = QHBoxLayout()
        creation.addWidget(self.light_kind, 1)
        creation.addWidget(self.add_light_button)
        layout.addLayout(creation)
        self.light_picker = MaskThumbnails()
        self.light_picker.currentRowChanged.connect(self._sync_light_controls)
        self.light_picker.setVisible(False)
        layout.addWidget(self.light_picker)
        self.redraw_light_button = button('重畫', lambda checked: self._arm_light_mask(checked, True), checkable=True)
        self.remove_light_button = button('移除', self._remove_light_mask)
        self.show_light_range = QCheckBox('顯示遮罩')
        self.show_light_range.toggled.connect(self._refresh_grade_overlay)
        row = QHBoxLayout()
        row.addWidget(self.show_light_range, 1)
        row.addWidget(self.redraw_light_button)
        row.addWidget(self.remove_light_button)
        layout.addLayout(row)
        # 2.8 (owner 2026-12-24: "as in Lightroom, every mask can be added to and subtracted from: I select the
        # person, and brush away what I do not want"): the selected mask is its own shape and then its
        # components; 加入 / 減去 / 相交 put one more after them (a brush, a gradient or an AI selection). The
        # component chosen in the list is the one 羽化, 反轉遮罩 and the handles on the photo belong to.
        self.light_parts = combo([])
        self.light_parts.setAccessibleName('遮罩組成')
        self.light_parts.currentIndexChanged.connect(self._light_part_chosen)
        layout.addWidget(self.light_parts)
        parts = QHBoxLayout()
        self.part_buttons = {}
        for mode, name, _ in MASK_PART_MODE_LABELS:
            control = button(name)
            menu = QMenu(control)
            for kind, title in LOCAL_MASK_LABELS.items():
                action = menu.addAction(mask_type_icon(kind), title)
                action.triggered.connect(lambda _=False, mode=mode, kind=kind: self._add_light_part(mode, kind))
            control.setMenu(menu)
            self.part_buttons[mode] = control
            parts.addWidget(control)
        self.remove_part_button = button('移除組成', self._remove_light_part)
        parts.addWidget(self.remove_part_button)
        layout.addLayout(parts)
        brush = QHBoxLayout()
        self.light_brush_button = button('塗抹', self._arm_light_brush, checkable=True)
        self.light_brush_erase = QCheckBox('擦除')
        set_tooltip(self.light_brush_erase, '塗抹時改為擦掉；按住 Alt／Option 塗抹也是擦除。')
        brush.addWidget(self.light_brush_button)
        brush.addWidget(self.light_brush_erase, 1)
        layout.addLayout(brush)
        self.light_brush_size = Knob('筆刷大小', 5, 300, 40, divisor=10, suffix='%')
        self.light_brush_size.changed.connect(self._light_brush_sized)
        layout.addWidget(self.light_brush_size)
        self.light_status = label('', 'Meta', True)
        layout.addWidget(self.light_status)
        self.invert_light = QCheckBox('反轉遮罩')
        self.invert_light.toggled.connect(lambda: self._light_adjusted())
        layout.addWidget(self.invert_light)
        self.light_operation = combo([('單一遮罩', 'none'), ('聯集', 'union'),
                                      ('交集', 'intersection'), ('扣除', 'subtract')])
        self.light_operation.setAccessibleName('遮罩組合')
        self.light_operand = combo([(name, kind) for kind, name in AI_MASK_LABELS.items()])
        self.light_operand.setAccessibleName('組合遮罩')
        for control in (self.light_operation, self.light_operand):
            control.currentIndexChanged.connect(lambda: self._light_adjusted())
            layout.addWidget(control)
        self.light_exposure = Knob('曝光 EV', -400, 400, 50, divisor=100)
        self.light_feather = Knob('羽化', 0, 100, 70, suffix='%')
        self.light_knobs = {'exposure': self.light_exposure}
        for key, name in (('contrast', '對比'), ('highlights', '亮部'), ('shadows', '陰影'),
                          ('saturation', '飽和度'), ('temperature', '色溫'), ('tint', '色調'),
                          ('texture', '紋理'), ('clarity', '清晰度')):
            self.light_knobs[key] = Knob(name, -100, 100, suffix='%')
        for control in (*self.light_knobs.values(), self.light_feather):
            self._bind_edit_knob(control, self._light_adjusted)
            layout.addWidget(control)

    def _light_wheel_controls(self, group):
        """顏色分級 of the selected mask (mask_grade.py), as the panel of the whole photo has it."""
        self.light_grading = Fold('顏色分級', 'mask_grading', self.settings, expanded=False, nested=True,
                                  reset=self._reset_light_wheels)
        self.light_grading.toggled.connect(lambda _: self._let_go())
        group.addWidget(self.light_grading)
        self.light_wheel_range = Segmented(('陰影', '中間調', '亮部', '整體'), '遮罩顏色分級')
        self.light_wheel_range.changed.connect(self._sync_light_wheel)
        self.light_wheel = ColorWheel()
        self.light_wheel.setAccessibleName('遮罩顏色分級色輪')
        self.light_wheel.changed.connect(self._light_wheel_dragged)
        self.light_wheel.finished.connect(self._finish_drag_edit)
        self.light_wheel_knobs = {}
        for control in (self.light_wheel_range, self.light_wheel):
            self.light_grading.addWidget(control)
        for key, name, minimum, maximum, suffix in (
                ('hue', '色相', 0, 359, '°'), ('saturation', '飽和度', 0, 100, '%'), ('luminance', '明亮度', -100, 100, '%')):
            knob = self.light_wheel_knobs[key] = Knob(name, minimum, maximum, suffix=suffix)
            self._bind_edit_knob(knob, self._light_wheel_adjusted)
            self.light_grading.addWidget(knob)

    def _film_panel(self):
        view, controls = page('設定檔與預設集', '')
        # Built-in film looks, imported .cube LUTs and imported .xmp profiles and presets in one browser, each
        # with a small preview of the current photo. Files and folders can be dropped anywhere on this page.
        self.film_page = view
        view.setAcceptDrops(True)
        view.dragEnterEvent = self._preset_drag
        view.dragMoveEvent = self._preset_drag
        view.dropEvent = self._preset_drop
        source_frame = QFrame()
        source_frame.setObjectName('Segmented')
        source_row = QHBoxLayout(source_frame)
        source_row.setContentsMargins(3, 3, 3, 3)
        source_row.setSpacing(2)
        self.film_source = QButtonGroup(self)
        self.film_source.setExclusive(True)
        for index, text in enumerate(('全部', '內建底片', '我的匯入')):
            item = button(text, role='ViewSegment', checkable=True)
            self.film_source.addButton(item, index)
            source_row.addWidget(item, 1)
        self.film_source.button(0).setChecked(True)
        self.film_source.idClicked.connect(self._filter_films)
        controls.addWidget(source_frame)
        self.film_search = QLineEdit()
        self.film_search.setPlaceholderText('搜尋底片、品牌或編號')
        self.film_filter = combo([('所有預設', ''), ('★ 收藏', 'favorites'),
                                  *((category, category) for category in CATEGORIES)])
        controls.addWidget(self.film_search)
        controls.addWidget(self.film_filter)
        import_row = QHBoxLayout()
        import_row.addWidget(button('匯入檔案…', self._import_films, 'Primary'), 1)
        import_row.addWidget(button('匯入資料夾…', self._import_film_folder), 1)
        controls.addLayout(import_row)
        controls.addWidget(label('支援 .cube（3D LUT）與 .xmp（設定檔、預設集）。也可以把檔案或資料夾拖進這裡。', 'Meta', True))
        self.film_list = QListWidget()
        self.film_list.setObjectName('PresetGrid')
        self.film_list.setAccessibleName('底片預設')
        self.film_list.setViewMode(QListView.ViewMode.IconMode)
        self.film_list.setMovement(QListView.Movement.Static)
        self.film_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.film_list.setWrapping(True)
        self.film_list.setWordWrap(True)
        self.film_list.setIconSize(QSize(*PRESET_THUMB))
        self.film_list.setGridSize(QSize(PRESET_THUMB[0] + 12, PRESET_THUMB[1] + 40))
        self.film_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.film_list.setUniformItemSizes(True)
        self.film_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.film_list.setFixedHeight(3 * (PRESET_THUMB[1] + 40) + 10)
        self.film_list.verticalScrollBar().valueChanged.connect(lambda *_: self.film_thumb_timer.start())
        controls.addWidget(self.film_list)
        self.film_thumbs = {}               # preset key -> QIcon for the photo in film_thumb_photo
        self.film_thumb_photo = None
        self.film_thumb_job = None
        self.film_thumb_timer = QTimer(self)
        self.film_thumb_timer.setSingleShot(True)
        self.film_thumb_timer.setInterval(120)
        self.film_thumb_timer.timeout.connect(self._start_film_thumbs)
        self.film_credit = label('', 'Meta', True)
        controls.addWidget(self.film_credit)
        library_actions = QHBoxLayout()
        self.film_favorite = button('收藏', self._toggle_film_favorite)
        library_actions.addWidget(self.film_favorite)
        self.film_expand = button('展開成滑桿', self._expand_preset)
        set_tooltip(self.film_expand, '把這份 .xmp 預設集的數值套到細部調色的滑桿，之後每一項都能再調。'
                                      '內含色表的 .xmp、.cube 與內建底片只能當固定外觀。')
        library_actions.addWidget(self.film_expand, 1)
        controls.addLayout(library_actions)
        self.film_trial = QCheckBox('選取時在目前照片試看')
        controls.addWidget(self.film_trial)
        self.film_hover_toggle = QCheckBox('游標停在縮圖上時，直接在照片預覽')
        self.film_hover_toggle.setChecked(self.settings.value('presets/hover_preview', True, type=bool))
        self.film_hover_toggle.toggled.connect(self._film_hover_allowed)
        set_tooltip(self.film_hover_toggle, '不用點選：游標移到預設集上，照片就顯示套用後的樣子；移開即恢復。不會改動照片。')
        controls.addWidget(self.film_hover_toggle)
        self.film_apply = button('套用到目前', lambda: self._apply_film(False), 'Primary')
        self.film_apply_batch = button('套用到選取照片', lambda: self._apply_film(True))
        controls.addWidget(button('底片轉正與 RAW 顯影…', self._develop_options, 'Quiet'))
        apply_row = QHBoxLayout()
        apply_row.addWidget(self.film_apply, 1)
        apply_row.addWidget(self.film_apply_batch, 1)
        controls.addLayout(apply_row)
        controls.addWidget(line())
        self.film_current = label('', 'Section', True)
        controls.addWidget(self.film_current)
        self.film_clear = button('清除底片效果', self._clear_film, 'Quiet')
        self.film_paper = QComboBox()
        self.film_paper.setAccessibleName('輸出相紙')
        self.film_paper.currentIndexChanged.connect(self._set_film_paper)
        self.film_controls = QWidget()
        printing = QVBoxLayout(self.film_controls)
        printing.setContentsMargins(0, 0, 0, 0)
        printing.setSpacing(8)
        self.film_knobs = {}
        fields = (
            ('amount', '套用強度', 0, 100, 100, 1, '%'),
            ('exposure', '底片曝光', -200, 200, 0, 100, ' EV'),
            ('cyan', '青色濾光', -100, 100, 0, 1, '%'),
            ('magenta', '洋紅濾光', -100, 100, 0, 1, '%'),
            ('yellow', '黃色濾光', -100, 100, 0, 1, '%'),
            ('halation', '紅色光暈', 0, 100, 0, 1, '%'),
            ('grain', '底片顆粒', 0, 100, 0, 1, '%'),
            ('grain_size', '顆粒尺寸', 0, 100, 40, 1, '%'),
            ('vignette', '暗角', 0, 100, 0, 1, '%'),
        )
        for key, title, lo, hi, default, divisor, unit in fields:
            if key == 'cyan':
                printing.addWidget(section('相紙與放大機濾光'))
                printing.addWidget(self.film_paper)
            knob = Knob(title, lo, hi, default, divisor=divisor, suffix=unit)
            self._bind_edit_knob(knob, lambda control, prop=key: self._edit_film(control, prop))
            printing.addWidget(knob)
            self.film_knobs[key] = knob
            if key == 'halation':
                self._glow_note(printing, film=True)
        controls.addWidget(self.film_controls)
        controls.addWidget(self.film_clear)
        controls.addStretch()
        self.film_list.currentItemChanged.connect(self._film_browsed)
        self.film_list.setMouseTracking(True)
        self.film_list.itemEntered.connect(self._film_hovered)
        self.film_list.viewport().installEventFilter(self)          # pointer leaves: the hover preview ends
        self.film_hover_timer = QTimer(self)
        self.film_hover_timer.setSingleShot(True)
        self.film_hover_timer.setInterval(70)                       # sweeping across the grid does not render each
        self.film_hover_timer.timeout.connect(self._film_hover_show)
        self.film_hover_pending = None
        self.film_hover_title = None           # the preset under the pointer, named in the status line
        self.film_trial.toggled.connect(self._film_browsed)
        self.film_search.textChanged.connect(self._filter_films)
        self.film_filter.currentIndexChanged.connect(self._filter_films)
        self._filter_films()
        return view

    def _selected_film(self):
        item = self.film_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _filter_films(self, *_):
        previous = self._selected_film()
        query = self.film_search.text().casefold().replace('24-60', '2460').split()
        group = self.film_filter.currentData()
        source = self.film_source.checkedId()          # 0 all, 1 built-in, 2 imported
        select = None
        with QSignalBlocker(self.film_list):
            self.film_list.clear()
            for preset in (*BUILTINS.values(), *self.user_films.values()):
                favorite = preset.key in self.film_favorites
                if group and (not favorite if group == 'favorites' else preset.category != group):
                    continue
                if source and (source == 2) != preset.key.startswith('user-'):
                    continue
                fields = f'{preset.title} {preset.category} {preset.credit}'.casefold()
                if not all(term in fields for term in query):
                    continue
                item = QListWidgetItem(('★ ' if favorite else '') + tr(preset.title))
                item.setToolTip(f'{tr(preset.title)}\n{tr(preset.category)} · {tr(preset.credit)}')
                item.setData(Qt.ItemDataRole.UserRole, preset)
                item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
                item.setIcon(self.film_thumbs.get(preset.key) or self._blank_preset_icon())
                self.film_list.addItem(item)
                if previous is not None and previous.key == preset.key:
                    select = item
            self.film_list.setCurrentItem(select or self.film_list.item(0))
        self._film_browsed()
        self.film_thumb_timer.start()

    # ------------------------------------------------------------------ preset browser: previews, import, sliders
    def _blank_preset_icon(self):
        icon = getattr(self, '_preset_blank', None)
        if icon is None:
            pixmap = QPixmap(*PRESET_THUMB)
            pixmap.fill(QColor('#232427'))
            icon = self._preset_blank = self._preset_icon(pixmap)
        return icon

    @staticmethod
    def _preset_icon(pixmap):
        icon = QIcon(pixmap)
        icon.addPixmap(pixmap, QIcon.Mode.Selected)      # the selected preview keeps its colours (no highlight tint)
        return icon

    def _film_thumb_source(self):
        """(token, small sRGB16 image) the previews are made from: the current photo, else a neutral chart."""
        shot = self.current
        if shot is not None and shot.photo is not None:
            return shot.photo, shot.photo.image
        return None, None

    def _start_film_thumbs(self):
        """Fill in previews for the presets in view, a batch at a time, on a worker."""
        if self.film_thumb_job is not None or self.pages.currentIndex() != 3 or self.closing:
            return
        token, image = self._film_thumb_source()
        if token is not self.film_thumb_photo:
            self.film_thumb_photo = token
            self.film_thumbs.clear()
            blank = self._blank_preset_icon()
            for row in range(self.film_list.count()):
                self.film_list.item(row).setIcon(blank)
        grid = self.film_list.gridSize()
        first = max(0, self.film_list.indexAt(QPoint(grid.width() // 2, grid.height() // 2)).row())
        rows = [*range(first, self.film_list.count()), *range(first)]
        wanted = []
        for row in rows:
            preset = self.film_list.item(row).data(Qt.ItemDataRole.UserRole)
            if preset.key not in self.film_thumbs:
                wanted.append(preset)
                if len(wanted) == 24:
                    break
        if not wanted:
            return

        def work(_):
            sample = preset_sample(image)
            return [(preset.key, preset_preview(sample, preset)) for preset in wanted]

        def done(result, error):
            self.film_thumb_job = None
            if error or self.closing:
                return
            if token is self._film_thumb_source()[0]:
                for key, picture in result:
                    self.film_thumbs[key] = self._preset_icon(QPixmap.fromImage(picture))
                for row in range(self.film_list.count()):
                    item = self.film_list.item(row)
                    icon = self.film_thumbs.get(item.data(Qt.ItemDataRole.UserRole).key)
                    if icon is not None:
                        item.setIcon(icon)
            self.film_thumb_timer.start()

        self.film_thumb_job = self._job(work, done, busy=False)

    def _import_film_folder(self):
        folder = file_dialogs.getExistingDirectory(self, tr('匯入資料夾內的 LUT／XMP'))
        if folder:
            self._import_preset_paths((Path(folder),))

    def _import_preset_paths(self, paths):
        files = preset_files(paths)
        if files:
            self._load_film_files(files, keep_copy=True)
        else:
            self._message('沒有找到 .cube 或 .xmp 檔案')

    def _preset_drag(self, event):
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def _preset_drop(self, event):
        paths = tuple(Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile())
        if paths:
            event.acceptProposedAction()
            self._import_preset_paths(paths)

    def _expand_preset(self):
        """Apply an imported .xmp preset as slider values (細部調色) in place of one fixed look."""
        preset = self._selected_film()
        shot = self.current
        if preset is None or not preset.expandable or shot is None or shot.photo is None:
            return
        self._finish_drag_edit()
        grade, optics = expand_preset(preset, shot.grade, shot.optics)
        # The same file applied as a fixed look as well would count twice.
        film = Film() if shot.film.preset is not None and shot.film.preset.key == preset.key else shot.film
        if self._change_photo(f'{preset.title}（滑桿）', grade=grade, optics=optics, film=film):
            with QSignalBlocker(self.film_trial):
                self.film_trial.setChecked(False)
            self.film_draft = None
            self._cancel_grade_tool()
            self._sync()
            self._queue_preview(1)
            self._message(f'已把「{preset.title}」展開成滑桿，可在細部調色繼續調整')
        else:
            self._message('這份預設集的數值已經套用在滑桿上')

    def _toggle_film_favorite(self):
        preset = self._selected_film()
        if preset is not None:
            self.film_favorites.symmetric_difference_update((preset.key,))
            self.settings.setValue('film_favorites', sorted(self.film_favorites))
            self._filter_films()

    def _film_browsed(self, *_):
        if not self.film_trial.isChecked():
            self.film_draft = None
        self._sync_film()
        if self.current and self.pages.currentIndex() == 3:
            self._queue_preview(1)

    # ---- hover preview: the pointer on a preset shows it on the photo; nothing is applied or stored
    def _film_hovered(self, item):
        if not self.film_hover_toggle.isChecked():
            return
        self.film_hover_pending = item.data(Qt.ItemDataRole.UserRole)
        self.film_hover_timer.start()

    def _film_hover_show(self):
        preset, shot = self.film_hover_pending, self.current
        if (preset is None or shot is None or shot.photo is None or self.pages.currentIndex() != 3
                or self.gallery_open or self.drag_edit is not None):
            return                              # (leaving the list clears the pending preset: see eventFilter)
        if self.film_hover is not None and self.film_hover[0] is shot and self.film_hover[1].preset.key == preset.key:
            return
        applied = shot.film.preset is not None and shot.film.preset.key == preset.key
        changed = (self.film_hover is not None) or not applied
        self.film_hover = None if applied else (shot, Film.for_preset(preset))
        self.film_hover_title = preset.title
        self._sync_film()
        if changed:
            self._queue_preview(1)

    def _film_hover_end(self):
        """The pointer left the presets (or the page or photo changed): the photo shows its own edit again."""
        self.film_hover_timer.stop()
        self.film_hover_pending = None
        shown, named = self.film_hover is not None, self.film_hover_title is not None
        self.film_hover = None
        self.film_hover_title = None
        if named:
            self._sync_film()
        if shown and self.current is not None and not self.gallery_open:
            self._queue_preview(1)

    def _film_hover_allowed(self, on):
        self.settings.setValue('presets/hover_preview', on)
        if not on:
            self._film_hover_end()

    def _hover_film(self, shot):
        hover = self.film_hover
        if hover is None or hover[0] is not shot or self.pages.currentIndex() != 3:
            return None
        return hover[1]

    def _trial_film(self, shot):
        if self.pages.currentIndex() != 3 or not self.film_trial.isChecked():
            return None
        chosen = self._selected_film()
        if chosen is not None and (shot.film.preset is None or shot.film.preset.key != chosen.key):
            draft = self.film_draft
            if draft is None or draft[0] is not shot or draft[1].preset.key != chosen.key:
                draft = self.film_draft = (shot, Film.for_preset(chosen))
            return draft[1]
        return None

    def _sync_film_buttons(self):
        if not hasattr(self, 'film_apply_batch'):
            return
        preset = self._selected_film()
        idle = self.batch_job is None and self.export_job is None
        self.film_favorite.setEnabled(preset is not None)
        self.film_expand.setEnabled(bool(preset and preset.expandable and self.current and self.current.photo and idle))
        set_text(self.film_favorite, '取消收藏' if preset and preset.key in self.film_favorites else '收藏')
        self.film_apply.setEnabled(bool(preset and self.current and self.current.photo and idle))
        self.film_apply_batch.setEnabled(bool(preset and idle and self._selected_photos()))

    def _sync_film(self):
        self._sync_film_buttons()
        shown = self._selected_film()
        count = self.film_list.count()
        set_text(self.film_credit, f'{count} 款 · {shown.credit}' if shown else '沒有符合的底片預設')
        shot = self.current
        trial = self._trial_film(shot) if shot else None
        state = (trial or shot.film) if shot else Film()
        preset = state.preset
        hovered = self.film_hover_title if self.pages.currentIndex() == 3 else None
        set_text(self.film_current, f'預覽 · {hovered}' if hovered else
                                  f'試看 · {trial.preset.title}' if trial else
                                  f'已套用 · {preset.title}' if preset else '尚未套用底片預設')
        self.film_controls.setEnabled(bool(shot and shot.photo and preset))
        self.film_clear.setEnabled(bool(shot and shot.photo and shot.film.preset))
        paper_ids = preset.papers if preset else ('stock',)
        if tuple(self.film_paper.itemData(i) for i in range(self.film_paper.count())) != paper_ids:
            with QSignalBlocker(self.film_paper):
                self.film_paper.clear()
                for paper in paper_ids:
                    self.film_paper.addItem(PAPERS[paper], paper)
                localize(self.film_paper)
        with QSignalBlocker(self.film_paper):
            self.film_paper.setCurrentIndex(self.film_paper.findData(state.paper))
        for key, knob in self.film_knobs.items():
            knob.default = round(getattr(Film.for_preset(preset), key) * 100) if preset else knob.default
            knob.set_value(getattr(state, key) * 100)
        if self._film_thumb_source()[0] is not self.film_thumb_photo:
            self.film_thumb_timer.start()          # another photo: the previews are of the old one

    def _edit_film(self, knob, prop):
        self._update_film(knob.name, knob, **{prop: knob.value / 100})

    def _set_film_paper(self, *_):
        self._update_film('底片輸出相紙', paper=self.film_paper.currentData())

    def _update_film(self, title, knob=None, **changes):
        shot = self.current
        if shot is None or self.syncing or not self.film_controls.isEnabled():
            return
        trial = self._trial_film(shot)
        current = trial or shot.film
        if current.preset is None:
            return
        film = replace(current, **changes)
        if film == current:
            return
        if trial is not None:
            self.film_draft = (shot, film)
            self._queue_preview()
        elif self._change_photo(title, knob=knob, film=film):
            # (the amount has a slider here and one under 設定檔: the other one follows)
            for control in (self.profile_amount, self.film_knobs['amount']):
                control.set_value(film.amount * 100)
            self._queue_preview()

    def _reset_profile(self):
        """重設 of the fold 設定檔 (3.3, owner 2027-01-02): the film or imported profile AND the look of the RAW develop with
        its strength, in one step. (清除底片效果 and the entry 無 of the list take the film only, as before.)"""
        shot = self.current
        if shot is None or shot.photo is None:
            return
        self._let_go()
        verb = tr('重設')
        title = verb + ('' if verb == '重設' or ord(verb[-1]) > 0x2e7f else ' ') + self.fine_folds['profile'].header.text()[3:]
        plain = {name: getattr(LEGACY, name) for name in PROFILE_RAW_FIELDS}
        if self._change_photo(title, film=Film(), raw=replace(shot.raw, **plain)):
            self.film_draft = None
            with QSignalBlocker(self.film_trial):
                self.film_trial.setChecked(False)
            self._sync_film()
            self._sync()
            self._queue_preview(1)
        else:
            self._message('這個類別沒有需要重設的調整')

    def _clear_film(self):
        if self._change_photo('清除底片效果', film=Film()):
            self.film_draft = None
            with QSignalBlocker(self.film_trial):
                self.film_trial.setChecked(False)
            self._sync_film()
            self._fill_profiles()
            self._queue_preview(1)

    def _apply_film(self, selected):
        preset = self._selected_film()
        if preset is None:
            return
        self._finish_drag_edit()
        shot = self.current
        trial = self._trial_film(shot) if shot else None
        film = trial or (shot.film if shot and shot.film.preset and shot.film.preset.key == preset.key
                         else Film.for_preset(preset))
        if selected:
            changes = []
            for photo in self._selected_photos():
                self._read_external_settings(photo)
                change = PhotoChange.apply(photo, film=film,
                                           optics=glow2.settled(photo.optics, film, photo.optics, photo.film))
                if change is not None:
                    changes.append(change)
            if changes:
                self._record_edit(preset.title, changes)
                self._message(f'已套用至 {len(changes)} 張照片')
        else:
            self._change_photo(preset.title, film=film)
        with QSignalBlocker(self.film_trial):
            self.film_trial.setChecked(False)
        self.film_draft = None
        self._sync_film()
        self._sync_glow_note()              # (a look with halation on a photo whose glow is of version 1)
        self._fill_profiles()
        self._queue_preview(1)

    def _import_films(self):
        paths, _ = file_dialogs.getOpenFileNames(self, tr('匯入底片預設'), '',
                                               tr('LUT／XMP (*.cube *.CUBE *.xmp *.XMP)'))
        if paths:
            self._load_film_files(tuple(map(Path, paths)), keep_copy=True)

    def _load_film_files(self, paths, *, keep_copy):
        def read(_):
            loaded, problems = {}, []
            for path in paths:
                if path.suffix.lower() not in ('.cube', '.xmp'):
                    continue
                try:
                    preset = import_preset(path)
                    if keep_copy:
                        self.film_dir.mkdir(parents=True, exist_ok=True)
                        destination = self.film_dir / (preset.key + path.suffix.lower())
                        if not destination.exists():
                            pending = destination.with_suffix(f'.{time_ns()}.part')
                            try:
                                pending.write_bytes(path.read_bytes())
                                pending.replace(destination)
                            finally:
                                pending.unlink(missing_ok=True)
                    loaded[preset.key] = preset
                except (OSError, ValueError) as error:
                    problems.append(f'{path.name} · {tr(describe(error))}')
            return loaded, problems

        def done(result, error):
            if error:
                self._message('載入底片預設失敗 · ' + error[:120])
                return
            presets, problems = result
            self.user_films.update(presets)
            self._fill_profiles()
            if keep_copy and presets:
                self.film_search.clear()
                self.film_filter.setCurrentIndex(0)
                self.film_source.button(2).setChecked(True)
                self._message(f'已匯入 {len(presets)} 款預設')
            self._filter_films()
            if keep_copy and problems:
                self._alert('有預設未能匯入', '\n'.join(problems[:12]))

        self._job(read, done, busy=keep_copy)

    def _retouch_panel(self):
        view, controls = page('人像修飾', '依皮膚遮罩、五官和人體關節微調局部。')
        controls.addWidget(self._person_row())
        self.detect_button = button('偵測主要人物', lambda: self._request_detection(body=True, force=True), 'Primary')
        controls.addWidget(self.detect_button)
        self.face_status = label('尚未分析目前照片。', 'Meta', True)
        controls.addWidget(self.face_status)
        self.method_note = label(METHOD_NOTE, 'Meta', True)
        self.method_renew = button(METHOD_RENEW, self._renew_retouch, 'Quiet')
        for item in (self.method_note, self.method_renew):
            item.hide()
            controls.addWidget(item)
        self.mask_toggle = QCheckBox('顯示遮罩')
        self.mask_toggle.toggled.connect(self._mask_toggled)
        self.retouch_mask_picker = combo([('皮膚', 'skin'), ('待去雜毛', 'flyaway'), ('人物', 'body'),
                                          ('骨架與塑形定位', 'pose'), ('衣物保護區', 'clothes')])
        self.retouch_mask_picker.currentIndexChanged.connect(self._mask_toggled)
        mask_row = QHBoxLayout()
        mask_row.addWidget(self.mask_toggle)
        mask_row.addWidget(self.retouch_mask_picker, 1)
        controls.addLayout(mask_row)
        controls.addWidget(line())
        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self.portrait_tabs = QButtonGroup(self)
        self.portrait_blocks = []
        groups = []
        v2_row = QHBoxLayout()
        for index, title in enumerate(('膚質', '五官與妝感', '身形', '筆刷', '人像 V2（研究）')):
            option = button(title, role='Tab', checkable=True)
            self.portrait_tabs.addButton(option, index)
            (tabs if index < 4 else v2_row).addWidget(option, 1)
            block = QWidget()
            items = QVBoxLayout(block)
            items.setContentsMargins(0, 2, 0, 0)
            items.setSpacing(8)
            block.setVisible(index == 0)
            self.portrait_blocks.append(block)
            groups.append(items)
        controls.addLayout(tabs)
        controls.addLayout(v2_row)
        for block in self.portrait_blocks:
            controls.addWidget(block)
        self.portrait_tabs.button(0).setChecked(True)
        self.portrait_tabs.idClicked.connect(self._portrait_page_changed)
        skin, face, body, brush, v2_page = groups
        self.portrait_v2_panel = PortraitV2Panel(self)
        v2_page.addWidget(self.portrait_v2_panel)
        self._portrait_last_page = 0
        self._style_portrait_v2_tab()                 # grey until the user has read and accepted the model terms
        self.portrait_v2_switch = QAction(self)       # owner shortcut, not in any menu
        self.portrait_v2_switch.setShortcut(QKeySequence('Ctrl+Alt+Shift+P'))
        self.portrait_v2_switch.triggered.connect(self._toggle_portrait_v2_research)
        self.addAction(self.portrait_v2_switch)
        self.retouch_knobs = {}
        self.shape_knobs = {}

        def effects(layout, items):
            for key, title in items:
                knob = Knob(title, 0, 100, suffix='%')
                self._bind_edit_knob(knob, self._retouch_changed)
                self.retouch_knobs[key] = knob
                layout.addWidget(knob)

        def reshape_controls(layout, items):
            for key, title in items:
                knob = Knob(title, 0 if key == 'contour' else -100, 100)
                self._bind_edit_knob(knob, self._retouch_changed)
                self.shape_knobs[key] = knob
                layout.addWidget(knob)

        skin.addWidget(section('磨皮預設'))
        self.skin_preset_picker = combo([(name, spec) for name, spec in SKIN_PRESETS])
        self.skin_preset_picker.setCurrentIndex(1)
        preset_row = QHBoxLayout()
        preset_row.addWidget(self.skin_preset_picker, 1)
        preset_row.addWidget(button('套用', self._apply_skin_preset))
        skin.addLayout(preset_row)
        skin.addWidget(section('皮膚與瑕疵'))
        effects(skin, (('smooth', '紋理磨皮'), ('skin_even', '均勻明暗'), ('skin_relief', '皮膚立體'),
                       ('local_dodge', 'AI 局部加亮'), ('local_burn', 'AI 局部壓暗'),
                       ('face_form', '臉部立體'), ('cool_skin', '冷白皮'), ('redness', '退紅斑'), ('acne', '修痘'),
                       ('shine', '壓油光'), ('hand_soft', '手部柔膚')))
        set_tooltip(self.retouch_knobs['face_form'], '只用明暗加強額頭、鼻樑、顴骨與下顎的立體感，臉型不變。和「AI 局部加亮／壓暗」相反：那兩項是把皮膚變平均。')
        self.form_note = label('', 'Meta', True)
        self.form_note.hide()
        skin.insertWidget(skin.indexOf(self.retouch_knobs['face_form']) + 1, self.form_note)
        skin.addWidget(section('背景與衣服'))
        effects(skin, (('backdrop', '棚拍清斑'), ('backdrop_even', '背景平整'), ('cloth_even', '衣服平整')))
        set_tooltip(self.retouch_knobs['backdrop_even'], '撫平單色背景布或紙的皺褶與明暗不均。人物不動；背景不是單色平面時不會作用。')
        set_tooltip(self.retouch_knobs['cloth_even'], '減輕衣服上的皺褶，保留織紋、縫線與深的褶。設計的淺褶也會變淡，請依照片調整。')
        skin.addWidget(section('頭髮'))
        effects(skin, (('flyaway', 'AI 去雜毛'), ('hair_search', '偵測範圍'), ('hair_protect', '髮型保護'),
                       ('hair_blend', '背景融合'), ('hair_grain', '顆粒補償'), ('hair_light', '頭髮增亮')))
        skin.addWidget(button('套用自然人像', self._portrait_preset, 'Quiet'))

        face.addWidget(section('五官比例'))
        self.face_preset = combo(FACE_PRESETS)
        face_presets = QHBoxLayout()
        face_presets.addWidget(self.face_preset, 1)
        face_presets.addWidget(button('套用', self._apply_face_preset))
        face.addLayout(face_presets)
        reshape_controls(face, FACE_CONTROLS)
        face.addWidget(button('重設五官比例', lambda: self._reset_shape(FACE_CONTROLS), 'Quiet'))
        face.addWidget(section('彩妝與細節'))
        effects(face, (('eye_light', '提亮雙眼'), ('eye_detail', '眼睛清晰'), ('eye_white', '淡眼白紅'),
                       ('eye_veins', '眼白血絲'), ('under_eye_tone', '淡黑眼圈'), ('under_eye_relief', '淡眼袋'),
                       ('redeye', '去紅瞳'), ('teeth_white', '牙齒美白'), ('lips', '唇色'),
                       ('blush', '腮紅'), ('eye_makeup', '眼妝')))
        set_tooltip(self.retouch_knobs['eye_veins'], '只去掉眼白上的紅色血管，眼白的明暗與虹膜、睫毛、眼線不動。整片泛紅請用「淡眼白紅」。')
        self.veins_note = label('', 'Meta', True)
        self.veins_note.hide()
        face.insertWidget(face.indexOf(self.retouch_knobs['eye_veins']) + 1, self.veins_note)
        face.addWidget(self._eye_look_panel(effects))

        body.addWidget(section('胸部與胸圍'))
        controls_by_name = {name: (name, title) for name, title in BODY_CONTROLS}
        reshape_controls(body, (controls_by_name['bust_width'], controls_by_name['bust']))
        body.addWidget(section('頭身比例'))
        reshape_controls(body, BODY_CONTROLS[:5])
        body.addWidget(section('肩頸與上身'))
        reshape_controls(body, tuple(controls_by_name[name] for name in
                                    ('neck', 'neck_length', 'shoulders', 'shoulder_line', 'arms', 'waist', 'waist_length')))
        effects(body, (('collar_light', '鎖骨提亮'),))
        body.addWidget(section('臀腿'))
        self.clothes_protection = QCheckBox('腿部塑形時保護裙襬與衣物')
        set_tooltip(self.clothes_protection, '固定裙襬與連到上腿的布料。分開辨識到的襪靴可隨小腿調整。')
        self.clothes_protection.setChecked(True)
        self.clothes_protection.toggled.connect(self._protection_changed)
        body.addWidget(self.clothes_protection)
        self.clothes_held_now = ()
        self.clothes_note = label('', 'Meta', True)
        self.clothes_note.hide()
        body.addWidget(self.clothes_note)
        self.clothes_off = button(CLOTHES_HELD_OFF, lambda: self.clothes_protection.setChecked(False), 'Quiet')
        self.clothes_off.hide()
        body.addWidget(self.clothes_off)
        reshape_controls(body, tuple(controls_by_name[name] for name in ('hips', 'hip_lift', 'thighs', 'calves', 'legs')))
        body.addWidget(button('重設身形', lambda: self._reset_shape(BODY_CONTROLS), 'Quiet'))

        self.brush_picker = combo([(item[0], item[1]) for item in BRUSHES])
        self.brush_picker.currentIndexChanged.connect(self._brush_selected)
        brush.addWidget(self.brush_picker)
        self.brush_hint = label(BRUSHES[0][2], 'Meta', True)
        brush.addWidget(self.brush_hint)
        self.retry_spot = button('重試污點修復', self._run_spot)
        self.stop_spot = button('取消修復', self._stop_spot, 'Quiet')
        for action in (self.retry_spot, self.stop_spot):
            action.hide()
            brush.addWidget(action)
        self.brush_radius = Knob('筆刷半徑', 1, 130, 12, divisor=10, suffix='%')
        self.brush_strength = Knob('筆刷強度', 1, 100, 90, suffix='%')
        self.brush_radius.changed.connect(self._brush_selected)
        brush.addWidget(self.brush_radius)
        brush.addWidget(self.brush_strength)
        row = QHBoxLayout()
        self.undo_button = button('復原', self._undo)
        row.addWidget(self.undo_button)
        row.addWidget(button('重設修飾', self._reset_retouch, 'Quiet'))
        brush.addLayout(row)
        controls.addStretch()
        return view

    def _menu(self):
        file = self.menuBar().addMenu('檔案')
        commands = [
            ('加入照片…', 'Ctrl+O', self.open_photos),
            ('從記憶卡匯入…', '', self.card_import.open),
            ('選擇參考照片…', 'Ctrl+Shift+O', self.open_reference),
            ('開啟示範照片', '', self.open_demo),
            ('匯出…', 'Shift+E', self._export),
            ('以上次的設定匯出', 'Ctrl+E', self._export_previous),
            ('批次匯出…', 'Ctrl+Shift+E', self._export_batch),
            ('批次追色', '', self._match_batch),
            ('客戶選片…', '', self.client_proof.make),
            ('貼上客戶的選片…', '', lambda: self.client_proof.take()),
        ]
        for title, key, action in commands:
            item = QAction(title, self)
            if key:
                item.setShortcut(QKeySequence(key))
            item.triggered.connect(action)
            file.addAction(item)
        file.addAction('較早的 XMP 版本…', self._xmp_versions)
        file.addSeparator()
        self.own_dialogs_action = file.addAction('使用 Huewright 自己的檔案視窗')
        self.own_dialogs_action.setCheckable(True)
        self.own_dialogs_action.setChecked(file_dialogs.own())
        self.own_dialogs_action.setToolTip('開啟或選擇檔案時程式會自己結束的電腦請開啟：改用程式內建的檔案視窗和資料夾圖示，'
                                           '不載入其他軟體裝在 Windows 檔案總管裡的外掛。')
        self.own_dialogs_action.triggered.connect(self._set_own_dialogs)
        self.own_dialogs_action.setVisible(_WINDOWS)        # (the reports are of Windows; the setting works anywhere)
        edit = self.menuBar().addMenu('編輯')
        self.undo_action = QAction('復原', self)
        self.undo_action.setShortcuts(QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(self._undo)
        edit.addAction(self.undo_action)
        self.redo_action = QAction('重做', self)
        self.redo_action.setShortcuts(QKeySequence.StandardKey.Redo)
        self.redo_action.triggered.connect(self._redo)
        edit.addAction(self.redo_action)
        photos = self.menuBar().addMenu('照片')
        photos.addAction('選擇資料夾…', self.open_folder)
        photos.addAction('上一層資料夾', self._parent_folder)
        self.develop_action = photos.addAction('RAW 顯影與底片轉正…', self._develop_options)
        self._build_camera_colours(photos)
        photos.addSeparator()
        self.rating_menu = photos.addMenu('照片評分')
        for rating in range(6):
            title = '清除評分' if not rating else f'★ {rating}'
            self.rating_menu.addAction(title, lambda checked=False, r=rating: self._set_photo_mark(rating=r))
        self.tag_action = menu_action(photos, '設定標籤…', self._tag_photos)
        self.select_all_action = QAction('選取全部照片', self)
        self.select_all_action.setShortcuts(QKeySequence.StandardKey.SelectAll)
        self.select_all_action.triggered.connect(self.list.selectAll)
        # Ctrl+C asks which groups of settings to copy, as Lightroom does (Command+C on a Mac: Qt maps Ctrl to
        # it). A text field that has the keyboard keeps Ctrl+C and Ctrl+V for its text: it claims them before
        # the window's shortcuts are looked at.
        self.copy_some_action = QAction('複製設定…', self)
        self.copy_some_action.setShortcut(QKeySequence('Ctrl+C'))
        self.copy_some_action.triggered.connect(self._choose_photo_settings)
        self.copy_action = QAction('複製目前照片的全部設定', self)
        self.copy_action.setShortcut(QKeySequence('Ctrl+Shift+C'))
        self.copy_action.triggered.connect(lambda: self._copy_photo_settings())
        self.paste_action = QAction('貼到選取照片', self)
        self.paste_action.setShortcuts([QKeySequence('Ctrl+V'), QKeySequence('Ctrl+Shift+V')])
        self.paste_action.triggered.connect(self._paste_photo_settings)
        self._build_even_action()
        self.reset_photo_action = QAction(RESET_PHOTO_TITLE, self)
        self.reset_photo_action.triggered.connect(self._reset_selected_photos)
        self.remove_photo_action = QAction('從清單移除選取照片', self)
        self.remove_photo_action.triggered.connect(self._remove_selected)
        self.save_sidecar_action = QAction('儲存選取 RAW 的 XMP', self)
        self.save_sidecar_action.setShortcut(QKeySequence('Ctrl+Shift+S'))
        self.save_sidecar_action.triggered.connect(self._save_selected_sidecars)
        self.export_selected_action = QAction('匯出選取照片…', self)
        self.export_selected_action.triggered.connect(lambda: self._export_batch(only_selected=True))
        for action in (self.select_all_action, self.copy_some_action, self.copy_action, self.paste_action,
                       self.even_action, self.reset_photo_action, self.remove_photo_action, self.save_sidecar_action,
                       self.export_selected_action):
            photos.addAction(action)
        self.social_actions = (*self._build_photoshop_menu(photos), *self._build_social_menu(photos))
        photos.addSeparator()
        self._build_moved_menu(photos)
        view_menu = self.menuBar().addMenu('檢視')
        self.focus_action = view_menu.addAction('專注檢視')
        self.focus_action.setCheckable(True)
        self.focus_action.setShortcut(QKeySequence('Ctrl+Alt+F'))
        self.focus_action.triggered.connect(self._set_focus_view)
        self.folder_action = view_menu.addAction('顯示照片資料夾')
        self.editor_action = view_menu.addAction('顯示調整面板')
        self.filmstrip_action = view_menu.addAction('顯示底部照片列')
        self.filmstrip_action.setShortcut(QKeySequence('F6'))
        self.folder_action.setShortcut(QKeySequence('F7'))
        self.editor_action.setShortcut(QKeySequence('F8'))
        for action, key in ((self.folder_action, 'folders'), (self.editor_action, 'editor'),
                            (self.filmstrip_action, 'filmstrip')):
            action.setCheckable(True)
            action.setChecked(self.settings.value(f'workspace/{key}', True, type=bool))
            action.triggered.connect(lambda shown, name=key: self._set_panel_preference(name, shown))
        view_menu.addMenu(self.sort_menu)
        view_menu.addMenu(self.groups.menu)
        self.grid_action = view_menu.addAction('格狀檢視')
        self.grid_action.setCheckable(True)
        self.grid_action.setShortcut(QKeySequence('Ctrl+Shift+G'))
        self.grid_action.triggered.connect(self._set_gallery)
        compute = self.menuBar().addMenu('運算')
        self.compute_group = QActionGroup(self)
        mode = self.settings.value('color_compute', 'auto')
        for title, key in (('自動選擇 GPU', 'auto'), ('使用 CPU', 'cpu')):
            action = QAction(title, self.compute_group)
            action.setCheckable(True)
            action.setChecked(mode == key)
            action.triggered.connect(lambda _checked, value=key: self._set_compute_mode(value))
            compute.addAction(action)
        compute.addSeparator()
        self.lens_parallel_action = compute.addAction('鏡頭模糊平行處理（依可用記憶體自動調整）')
        self.lens_parallel_action.setCheckable(True)
        self.lens_parallel_action.setChecked(self.settings.value('lens_parallel', True, type=bool))
        self.lens_parallel_action.setToolTip('同時處理多個區塊，結果逐像素相同。只在可用記憶體足夠時加開區塊；'
                                             '記憶體不足時自動改回一次一塊，單一區塊失敗會單獨重算。')
        self.lens_parallel_action.triggered.connect(self._set_lens_parallel)
        self.xtrans_fast_action = compute.addAction('富士 RAW 快速顯影（放大與匯出較快）')
        self.xtrans_fast_action.setCheckable(True)
        self.xtrans_fast_action.setChecked(xtrans_passes() == 1)
        self.xtrans_fast_action.setToolTip('富士 X-Trans 的原尺寸顯影使用單趟運算：放大到 100% 與匯出約快四成，'
                                           '細紋理的顆粒會有極小差異。一般大小的預覽與其他相機不受影響。'
                                           '預設開啟；關閉後改用三趟運算。')
        self.xtrans_fast_action.triggered.connect(self._set_xtrans_fast)
        compute.addSeparator()
        compute.addAction('開啟模型庫…', self._model_center)
        language_menu = self.menuBar().addMenu('語言')
        self.language_group = QActionGroup(self)
        for code, title in LANGUAGES:
            action = QAction(title, self.language_group)
            action.setCheckable(True)
            action.setChecked(code == self.language)
            action.triggered.connect(lambda _checked, code=code: self._select_language(code))
            language_menu.addAction(action)
        help_menu = self.menuBar().addMenu('說明')
        self.search_action = help_menu.addAction('修圖工具搜尋', self._search_tools)
        self.search_action.setShortcuts([QKeySequence('Ctrl+K'), QKeySequence('Ctrl+F')])
        shortcut = self.search_action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        set_tooltip(self.search_button, f'搜尋工具並開啟對應面板（{shortcut}）')
        help_menu.addAction('快速上手', self._quick_start)
        help_menu.addAction(self.updates.action)
        help_menu.addSeparator()
        about = QAction('關於拾色 RAW', self)
        about.triggered.connect(lambda: QMessageBox.information(
            self, tr('關於拾色 RAW'), f'Huewright Studio {__release__} · Build {__build__}\n\n'
            + tr('照片與修飾在本機處理。')))
        help_menu.addAction(about)
        # The keys of Lightroom (shortcuts.COMMANDS), once the menus' own actions exist.
        shortcuts.install(self, photos, edit, help_menu, view_menu)
        self._build_step_actions(edit, view_menu)
        self._build_album_actions(photos, view_menu)

    def _splitter_moved(self, *_):
        sizes = self.workspace_splitter.sizes()
        for index, key, action in ((0, 'folders', self.folder_action), (2, 'editor', self.editor_action)):
            if sizes[index] == 0 and action.isChecked() and not self.focus_mode:
                self._set_panel_preference(key, False)

    def _set_panel_preference(self, panel, shown):
        self._let_go()                      # (a slider hidden while it is held would never hear of the release)
        action = {'folders': self.folder_action, 'editor': self.editor_action,
                  'filmstrip': self.filmstrip_action}[panel]
        if self.focus_mode and not shown:
            # Focus view hides the panel whatever its setting says, and what asks here (F6 / F7 / F8, the arrow at
            # the photo's edge, the open tool of the rail) goes by the setting: it switched the setting off behind
            # the hidden panel and nothing was seen. Asked for in focus view, a panel comes back.
            shown = True
        action.setChecked(shown)
        if shown and panel != 'filmstrip':
            index, width = (0, 210) if panel == 'folders' else (2, 362)
            sizes = self.workspace_splitter.sizes()
            if sizes[index] < 120:          # collapsed by dragging: reopen at a usable width
                sizes[1] = max(300, sizes[1] - (width - sizes[index]))
                sizes[index] = width
                self.workspace_splitter.setSizes(sizes)
        self.settings.setValue('workspace/simple/folders' if panel == 'folders' else f'workspace/{panel}', shown)
        if shown and self.focus_mode:
            self._set_focus_view(False)
        else:
            self._sync_workspace()

    # ------------------------------------------------------------------ header, rails, panels (tone_relay.workspace)
    def _fit_header(self):
        """A narrow window drops, in this order, the name beside the logo, the words of 兩張並排, then the header's undo / redo, batch export
        and tool search (all stay in the menus with their shortcuts) before a control is squeezed. English needs about 200 px more than Chinese, and fonts differ
        by platform.

        Asked for by a LayoutRequest only when something differs (eventFilter): the fit itself asks for a layout."""
        side = self.view_group.button(3)            # (3.2: 兩張並排, which keeps its place as a sign)
        optional = [(self.brand_label,), (side,), (self.toolbar_undo, self.toolbar_redo),
                    (self.batch_export_button,), (self.search_button,)]
        row, room = self.header.layout(), self._header_room
        row.invalidate()
        cost = [sum(room(item) + row.spacing() for item in group) if group[0] is not side else side.saving() for group in optional]
        gone = lambda item: item.short if item is side else item.isHidden()
        need = row.minimumSize().width() + sum(c for group, c in zip(optional, cost) if gone(group[0]))
        for index in range(row.count()):
            item = row.itemAt(index)
            if item.widget() is not None and not item.widget().isHidden():
                need += max(0, room(item.widget()) - item.minimumSize().width())
        for group, width in zip(optional, cost):
            shown = need <= self.width()            # the header spans the window; its own width lags a resize
            if not shown:
                need -= width
            for item in group:
                if item is side:
                    side.set_short(not shown)
                elif item.isHidden() == shown:
                    item.setVisible(shown)
        self.header_fitted = self._header_state()

    @staticmethod
    def _header_room(item):                 # a style's min-width lets a layout shrink a button below its text
        return max(item.sizeHint().width(), item.minimumSizeHint().width(), item.minimumWidth())

    def _header_state(self):
        """What the fit goes by: the window's width, and which controls the header shows and how wide they are."""
        row = self.header.layout()
        items = [row.itemAt(index).widget() for index in range(row.count())]
        return self.width(), tuple((item.isHidden(), self._header_room(item)) for item in items if item)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_header()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Paint and watched is getattr(self, 'canvas', None):
            self._follow_histogram()        # the canvas draws another crop or geometry: the histogram follows
        elif kind == QEvent.Type.MouseButtonPress and watched is getattr(self, 'canvas', None):
            # Work on the picture that starts no job (a crop handle, a brush stroke, moving the view): the
            # background thumbnail gives way to it too.
            self._stop_look()
            self.eyes.canvas_pressed(event)
        elif kind == QEvent.Type.MouseButtonRelease and watched is getattr(self, 'canvas', None):
            self.eyes.canvas_released(event)
        if (kind == QEvent.Type.LayoutRequest and watched is getattr(self, 'header', None)
                and hasattr(self, 'export_button') and self._header_state() != self.header_fitted):
            # (Only when something is different: the fit itself asks for a layout, whose request came back here.
            # The header was laid out again for ever, a hundred times a second and more, also in an idle window.)
            self._fit_header()
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick) and (
                getattr(self, 'gallery', None) is not None and watched is self.gallery.viewport()
                and event.button() == Qt.MouseButton.LeftButton):
            plain = not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
                                             | Qt.KeyboardModifier.MetaModifier)
            index = self.gallery.indexAt(event.position().toPoint())
            under = self.photos[index.row()] if index.isValid() and index.row() < len(self.photos) else None
            if plain and self.groups.pressed(self.gallery, index, event.position().toPoint()):
                return True                     # (the number of a group: folded, or opened)
            if kind == QEvent.Type.MouseButtonPress:
                self.gallery_pressed = under
            elif plain and self._open_from_gallery(under):
                return True
        elif (kind == QEvent.Type.KeyPress and watched is getattr(self, 'gallery', None)
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.gallery_open
                and not event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
                and self.gallery.currentIndex().isValid()):
            # (Qt's lists on macOS take Return for "rename", not for "open": the key did nothing there.)
            self._set_gallery(False)
            return True
        elif kind == QEvent.Type.Leave and getattr(self, 'film_hover_timer', None) is not None and (
                watched is self.film_list.viewport()):
            self._film_hover_end()
        return super().eventFilter(watched, event)

    def _open_from_gallery(self, under):
        """A double-click in the grid opens the photo that was pressed. Qt's own handling gives up when the list
        was rebuilt or re-laid between the two clicks (its pressed index no longer matches), which left the grid
        showing; this goes by the photo, not by the view's internal index."""
        shot = self.gallery_pressed if any(self.gallery_pressed is s for s in self.photos) else under
        self.gallery_pressed = None
        if shot is None:
            return False
        row = next(i for i, s in enumerate(self.photos) if s is shot)
        if self.list.currentRow() != row or len(self.list.selectedItems()) != 1:
            self.list.setCurrentRow(row, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self._set_gallery(False)
        return True

    def _set_filter_shown(self, shown):
        self.filter_shown = bool(shown)
        self._sync_workspace()

    def _rail_tool(self, key):
        """A tool of the right rail: open its page. The open tool's button puts the panel away and back."""
        index = next(page for name, _, page in TOOLS if name == key)
        again = key == self.rail_tool and self.pages.currentIndex() == index
        self.rail_tool = key
        if again and key == 'mask' and self.editor_action.isChecked():
            self._change_page(1)                # 3.3: the button of the mask page again leaves it, as in Lightroom
        elif again:
            self._set_panel_preference('editor', not self.editor_action.isChecked())
        else:
            if not self.editor_action.isChecked():
                self._set_panel_preference('editor', True)
            self._change_page(index)
        self._sync_rail()

    def _sync_rail(self):
        index = self.pages.currentIndex()
        if next(page for name, _, page in TOOLS if name == self.rail_tool) != index:
            self.rail_tool = next(name for name, _, page in TOOLS if page == index)
        with QSignalBlocker(self.rail_group):
            self.tool_rail.buttons[self.rail_tool].setChecked(True)

    def _view_chosen(self, index):
        """Header switch: 0 grid, 1 one photo (edited), 2 compare (before and after), 3 two photos side by side."""
        if index == 3:
            self.compare.enter()
            return
        if index == 0:
            self._set_gallery(True)
            return
        self._show_single()
        if (self.canvas.mode == 'split') != (index == 2):
            self.modes.button(1 if index == 2 else 2).click()
        self._sync_view_switch()

    def _sync_view_switch(self):
        chosen = 3 if self.compare.on else 0 if self.gallery_open else 2 if self.canvas.mode == 'split' else 1
        with QSignalBlocker(self.view_group):
            self.view_group.button(chosen).setChecked(True)
        for index in (1, 2):
            self.view_group.button(index).setEnabled(self.current is not None)
        self.view_group.button(0).setEnabled(bool(self.photos) or self.gallery_open)
        self.view_group.button(3).setEnabled(len(self.photos) > 1 or self.compare.on)

    def _set_focus_view(self, enabled):
        self._let_go()
        self.focus_mode = enabled
        self.focus_button.setChecked(enabled)
        self.focus_action.setChecked(enabled)
        self._sync_workspace()

    def _sync_workspace(self):
        self.folder_panel.setVisible(self.folder_action.isChecked() and not self.focus_mode)
        self.editor_panel.setVisible(self.editor_action.isChecked() and not self.focus_mode)
        for toggle, action, key in ((self.folder_toggle, self.folder_action, 'F7'),
                                    (self.editor_toggle, self.editor_action, 'F8')):
            with QSignalBlocker(toggle):
                toggle.setChecked(action.isChecked() and not self.focus_mode)
            set_tooltip(toggle, tr('隱藏照片資料夾' if toggle is self.folder_toggle else '隱藏調整面板')
                        + f'（{key}）' if toggle.isChecked() else
                        tr('顯示照片資料夾' if toggle is self.folder_toggle else '顯示調整面板') + f'（{key}）')
        strip = self.filmstrip_action.isChecked()
        # (With a filter that lets no photo through the filter bar is what brings them back: it was hidden then, and
        # every photo was gone until the program was started again.)
        filtered_out = bool(self.display_paths) and not self.photos
        self.catalog_bar.setVisible(filtered_out or bool(self.photos) and (
            self.gallery_open or (strip and not self.focus_mode)) and (
                self.filter_shown or self.gallery_open or bool(self.facts_wanted.count)))
        for key, on in (('photos', self.gallery_open), ('folders', self.folder_panel.isVisibleTo(self)),
                        ('filter', self.filter_shown)):
            with QSignalBlocker(self.left_rail.buttons[key]):
                self.left_rail.buttons[key].setChecked(bool(on))
        self.left_rail.buttons['photos'].setEnabled(bool(self.photos) or self.gallery_open)
        self._sync_view_switch()
        self.list.setVisible(bool(self.photos) and strip and not self.focus_mode and not self.gallery_open)
        self.edge_left.set_open(self.folder_panel.isVisibleTo(self))
        self.edge_right.set_open(self.editor_panel.isVisibleTo(self))
        self.edge_bottom.set_open(strip and not self.focus_mode)
        self.edge_bottom.setVisible(bool(self.photos) and not self.gallery_open)
        set_tooltip(self.edge_left, tr('隱藏照片資料夾' if self.folder_panel.isVisibleTo(self) else '顯示照片資料夾') + '（F7）')
        set_tooltip(self.edge_right, tr('隱藏調整面板' if self.editor_panel.isVisibleTo(self) else '顯示調整面板') + '（F8）')
        set_tooltip(self.edge_bottom, tr('隱藏底部照片列' if strip and not self.focus_mode else '顯示底部照片列') + '（F6）')
        if self.eyes.single and not self.eyes.view_bar.isVisibleTo(self):
            # As high as the row it takes the place of, or the photo moves. Measured now: where the window is built the buttons
            # have no style yet (8 px less than shown on a Mac).
            for control in self.photo_controls.findChildren(QWidget):
                control.ensurePolished()
            self.photo_controls.layout().invalidate()
            self.eyes.view_bar.setFixedHeight(self.photo_controls.height() if self.photo_controls.isVisible() else
                                              self.photo_controls.sizeHint().height())
        self.photo_controls.setVisible(self.current is not None and not self.gallery_open and not self.eyes.single)
        self.eyes.view_bar.setVisible(self.eyes.single)
        self.eyes.grid_bar.setVisible(self.gallery_open)
        self.gallery_toggle.setEnabled(bool(self.photos) or self.gallery_open)
        self.grid_action.setEnabled(self.gallery_toggle.isEnabled())
        self.compare.sync_workspace()
        self._sync_side()
        self.mask_page.place()

    def _quick_start(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('快速上手')
        dialog.resize(560, 620)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        for title, hint in (
                ('開啟照片', '拖曳 RAW 或其他影像到視窗。使用格狀檢視瀏覽資料夾，雙擊一張照片開始修圖。'),
                ('只看眼睛', '按 Y：格狀檢視每格只顯示眼睛，單張檢視直接到眼睛，可用左右鍵換照片。'),
                ('找到工具', '點擊上方的搜尋工具，可直接跳到裁切、曲線、降噪或人物移除。按 ? 可看全部快捷鍵。'),
                ('認識視窗', '修圖工具在右緣，一次開一個面板，再按一次就收起。左緣是照片、資料夾、篩選與模型庫。'),
                ('裁切與校正', '按 C 開啟裁切。同一頁可以旋轉、拉直，並用 Upright 校正歪斜的水平線與建築。'),
                ('調整 RAW 細節', '在「編輯 › 設定檔」選擇顯影風格；在「編輯 › 細節」調整銳利化、降噪與鏡頭校正。'),
                ('套用預設集', '在預設集面板匯入 .cube 或 .xmp（可拖曳檔案或整個資料夾）。縮圖是目前照片套用後的樣子；.xmp 預設集可以展開成滑桿再細調。'),
                ('套用到其他照片', '按 Ctrl+C（Mac 為 ⌘C）選擇要複製的設定，選取其他照片後按 Ctrl+V 貼上。'),
                ('查看與復原', '使用原圖、比較與效果檢查變更。雙擊滑桿恢復預設值，使用上方復原與重做逐步調整。'),
                ('匯出複本', '在匯出面板設定畫質、大小與浮水印。Huewright 將編輯儲存在目錄中，來源照片保持原樣。')):
            layout.addWidget(label(title, 'Section'))
            layout.addWidget(label(hint, 'Muted', True))
        layout.addStretch(1)
        layout.addWidget(button('開始修圖', dialog.accept, 'Primary'), 0, Qt.AlignmentFlag.AlignRight)
        localize(dialog)                    # (the English lines are longer: two of them were cut off)
        dialog.resize(560, max(620, layout.totalHeightForWidth(560)))
        exec_localized(dialog)

    def _search_tools(self):
        search = ToolSearch(self)
        accepted, chosen = search.exec(), search.selection
        search.deleteLater()
        if accepted:
            self._open_tool(chosen)

    def _open_tool(self, key):
        actions = {
            'open': self.open_photos,
            'grid': lambda: self._set_gallery(True) if self.photos else self._message('先加入照片以開啟格狀檢視。'),
            'eyes': lambda: self.eyes.open_grid() if self.photos else self._message('先加入照片以開啟格狀檢視。'),
            'side_by_side': self.compare.enter,
            'similar': lambda: self.groups.set_on(True) if self.photos else self._message('先加入照片以開啟格狀檢視。'),
            'card_import': self.card_import.open,
            'client_proof': self.client_proof.make,
            'client_return': self.client_proof.take,
            'models': self._model_center,
            'updates': self.updates.show_center,
            'negative': self._develop_options,
            'steps': self._show_side_steps,
            'open_rules': self._rules_dialog,
            'albums': self._show_albums,
            'export': self._export,
        }
        if key in actions:
            actions[key]()
            return

        fine = {'exposure': 'light', 'curve': 'curve', 'hsl': 'mixer', 'denoise': 'detail', 'mask': 'mask',
                'grading': 'grading', 'effects': 'effects', 'look': 'profile'}
        if key in fine:
            self._open_fine(fine[key])
        elif key in ('skin', 'hair', 'body'):
            self._change_page(2)
            self.portrait_tabs.button(2 if key == 'body' else 0).click()
            if key == 'hair':
                self.pages.currentWidget().ensureWidgetVisible(self.retouch_knobs['flyaway'], 0, 40)
        elif key == 'crop':
            self._change_page(8)
        elif key == 'lens':
            self._change_page(6)
        elif key == 'rays':
            self._change_page(7)
        elif key == 'optical':
            self._change_page(4)
        elif key == 'sky':
            self._change_page(4)
            self.sky_panel.set_expanded(True)
            self.pages.currentWidget().ensureWidgetVisible(self.sky_panel.header, 0, 10)
        elif key == 'scene_effects':
            self._change_page(4)
            self.effects_panel.set_expanded(True)
            self.pages.currentWidget().ensureWidgetVisible(self.effects_panel.header, 0, 10)
        elif key == 'lamps' and self.canvas.light_gizmo is not None:
            self._change_page(4)
            self.lamp_fold.set_expanded(True)
            self.pages.currentWidget().ensureWidgetVisible(self.lamp_fold.header, 0, 10)
        elif key in ('people', 'brush', 'box', 'heal', 'clone', 'background'):
            self._change_page(5)
            self.removal.choose(key)
        elif key in ('match', 'film'):
            self._change_page(0 if key == 'match' else 3)

    def _select_language(self, code):
        self.language = set_language(code)
        self.settings.setValue('ui_language', self.language)
        localize(self)
        self.updates.retranslate()
        self.removal.retranslate()
        self.lens_panel.refresh_backend()
        self.quick_look.retranslate()
        self.capture_line.retranslate()
        self.mask_page.retranslate()
        for shot in self.photo_index.values():
            if number_of(shot.path):
                self._mark_label(shot)
        self.fuji_panel.retranslate()
        for shot in self.photos:
            if shot.path in self.unsupported:
                shot.entry.setToolTip(tr(self.unsupported[shot.path]))
        self._sync()                                # (texts put together from several: undo, tips, notes, masks)
        if self.current is not None and self.current.photo is not None and not self.gallery_open:
            self._show_file_status(self.current)
        self._refresh_light_thumbnails()
        self._filter_films()                        # (the names in the preset list)
        self.canvas.update()
        self.eyes.retranslate()
        self.compare.retranslate()
        self.groups.retranslate()
        self.card_import.retranslate()
        self._facts_retranslate()

    def _activity(self):
        """What the background is doing, for the stall watch: the running jobs' functions and the status line."""
        names = sorted({getattr(task.work, '__qualname__', '?').replace('MainWindow.', '').replace('.<locals>', '')
                        for task, *_ in self.jobs.values()})
        status = getattr(self, 'status', None)
        return f"{', '.join(names) or 'idle'} | {status.text() if status is not None else ''}"

    def _job(self, work, complete, busy=True, *, pool=None, progress=None, writes_file=False):
        self._stop_look()                   # the editor has work to do: the background thumbnail gives way
        self.next_job += 1
        key = self.next_job
        task = Task(key, work, self.close_stop)
        task.signals.result.connect(self._job_done, Qt.ConnectionType.QueuedConnection)
        task.signals.progress.connect(self._job_progress, Qt.ConnectionType.QueuedConnection)
        self.jobs[key] = (task, complete, progress)
        if writes_file:
            self.file_jobs.add(key)
        if busy:
            self.busy_jobs.add(key)
            self.progress.show()
        (self.pool if pool is None else pool).start(task)
        return key

    @Slot(int, object, str)
    def _job_done(self, key, result, error):
        item = self.jobs.pop(key, None)
        self.busy_jobs.discard(key)
        self.file_jobs.discard(key)
        if self.closed:
            return                          # (a job the window did not wait for)
        self.progress.setVisible(bool(self.busy_jobs))
        if self.closing:
            if key in self.save_jobs and item is not None:
                item[1](result, error)      # (what could not be saved is asked about before the window goes)
            if not self.jobs:
                self.close()
        elif item is not None:
            item[1](result, error)
            self._close_when_done()

    @Slot(int, object)
    def _job_progress(self, key, event):
        if self.closing:
            return
        if key == self.export_job:
            set_text(self.status, str(event))
        elif key == self.batch_job and isinstance(event, BatchProgress):
            if self.batch_cancel.is_set():
                set_text(self.status, '處理完目前照片後停止…')
            else:
                self.batch_progress.set_progress(event)
                set_text(self.status, event.text.splitlines()[0])
        elif key in self.jobs and self.jobs[key][2] is not None:
            self.jobs[key][2](event)

    def _message(self, text):
        if self.export_job is None and self.batch_job is None:
            set_text(self.status, text)

    def _alert(self, title, error):
        self._message(title)
        box = QMessageBox(QMessageBox.Icon.Warning, title, error, parent=self)
        exec_localized(box)

    def _tell_catalog(self):
        """The catalog cannot be used, or was damaged and has been made again: say so once, not nothing."""
        if self.catalog is None:
            self._alert('無法使用照片設定資料庫', '這次的修改在關閉程式後不會保留。請確認磁碟空間和資料夾權限，再重新啟動。'
                        + (f'\n{self.catalog_error}' if self.catalog_error else ''))
        elif self.catalog.recovered is not None and self.catalog.recovered is not self.catalog_told:
            self.catalog_told = aside, kept = self.catalog.recovered
            name = aside.name
            if self.catalog.refilled is not None:       # (3.0: what the daily copy still had)
                copy, count = self.catalog.refilled
                day = copy.stem[-10:]
                self._alert('照片設定資料庫已修復', f'資料庫檔案損壞，已重新建立並取回 {kept} 張照片的設定，'
                            f'另外從 {day} 的備份補回 {count} 張。損壞的檔案保留為「{name}」。')
            else:
                self._alert('照片設定資料庫已修復', f'資料庫檔案損壞，已重新建立並取回 {kept} 張照片的設定。'
                            f'損壞的檔案保留為「{name}」。')

    def _set_own_dialogs(self, on):
        on = bool(on)
        self.settings.setValue('own_file_dialogs', on)
        file_dialogs.set_own(on)
        self.own_dialogs_action.setChecked(on)
        self._folder_icons()
        self._message('已改用 Huewright 自己的檔案視窗' if on else '已改回系統的檔案視窗')

    def _folder_icons(self):
        """The folder list asks the system for every folder's icon, which loads the same extensions as its file
        window: with the program's own file window it draws its own."""
        model = getattr(self, 'folder_model', None)
        if model is None:
            return
        if file_dialogs.own():
            if self.drawn_icons is None:
                self.system_icons, self.drawn_icons = model.iconProvider(), file_dialogs.DrawnIcons()
            model.setIconProvider(self.drawn_icons)
        elif self.drawn_icons is not None:
            model.setIconProvider(self.system_icons)

    def _backup_catalog(self):
        """The day's copy of the catalog (five are kept), on the thread of the saves: called a moment after the
        program has started."""
        if self.catalog is None or self.closing or self.closed:
            return
        catalog, stop = self.catalog, self.close_stop.is_set
        self._job(lambda report: catalog.backup(stop=stop), lambda made, error: None, busy=False, pool=self.save_pool)

    # Photos and folders can be dropped anywhere on the window. Only the picture itself took them before 2.8.1: in
    # the grid, where a folder opens, and on the photo strip nothing happened.
    def dragEnterEvent(self, event):
        self.canvas.dragEnterEvent(event)

    def dropEvent(self, event):
        self.canvas.dropEvent(event)

    def open_photos(self):
        names, _ = file_dialogs.getOpenFileNames(self, tr('選擇來源照片'),
                                                self.settings.value('input_folder', str(Path.home())), tr(FILTER))
        if names:
            self.add_files(names)

    def add_files(self, names):
        incoming = [Path(name).resolve() for name in names]
        paths = tuple(dict.fromkeys(filter(is_photo, incoming)))
        if not paths:
            if (folder := next((p for p in incoming if os.path.isdir(p)), None)) is not None:
                self.browse_folder(folder, root=True)
                return
            self._message('拖入的檔案沒有支援的照片格式。')
            return
        known = {path: shot.signature for path, shot in self.photo_index.items()}

        def read(_=None, wait=15.):
            # (the files are asked once, for the catalog and for the photos alike; for many of them on a worker)
            signatures = _signatures(paths)
            stored = _stored_settings(self.catalog, _unread(paths, known, signatures), wait)
            self._facts_ahead(signatures)
            return *stored, signatures, self._look_beside(signatures, .12 if len(paths) <= READ_HERE else SCAN)

        work = read
        if len(paths) <= READ_HERE:
            # (3.1: on a thread of its own. What is read for a record can take long on a network drive, as the file of a
            # photo with edits of 3.0.0 does.)
            waiting = ThreadPoolExecutor(1)
            asked = waiting.submit(read, wait=.15)
            waiting.shutdown(wait=False)
            try:
                result = asked.result(READ_WAIT)
            except FutureTimeout:
                def work(_):
                    try:
                        return asked.result()
                    except ValueError:
                        return read()
            except ValueError:
                pass                        # (the catalog is locked: wait for it, but not here)
            else:
                self._add_photos(paths, *result)
                return

        def completed(result, error):
            if error:
                self._alert('無法讀取照片設定', error)
            else:
                self._add_photos(paths, *result)

        self._job(work, completed, busy=False)

    def _add_photos(self, paths, stored, marks, signatures=None, beside=((), ())):
        self._register_photos(paths, stored, marks, signatures)
        found, left = beside                # (the files beside them that say something else than the catalog)
        self._sidecars_found(found)
        self._tell_stored()
        first_new = next((path for path in paths if path not in self.imported_paths), paths[0])
        self.imported_paths.update(dict.fromkeys(paths))
        self.settings.setValue('input_folder', str(paths[0].parent))
        self._show_imported(first_new)
        rest = frozenset(left)
        self._look_for_moved([path for path in paths if path not in rest] if rest else paths)
        self._look_later(left)

    def _tell_stored(self):
        """What the last reading of the catalog could not show as it was saved: said in a box, once for a photo. The
        status line said it until the photo was loaded, a moment later."""
        if self.catalog is None:
            return
        notes = []
        for names, text in (
                ({str(path) for path in self.catalog.newer},
                 '有 {count} 張照片的編輯來自較新版本的 Huewright，部分新設定在這個版本無法顯示；請更新後再編輯，以免覆蓋。'),
                (self.catalog.unread, '有 {count} 張照片先前的編輯無法讀取，以未編輯的樣子開啟；原來的記錄會保留。')):
            untold = names - self.stored_told
            if untold:
                self.stored_told |= untold
                notes.append(tr(text.format(count=len(untold))))
        if notes:
            QTimer.singleShot(0, lambda: None if self.closing or self.closed
                              else self._alert('照片先前的編輯', '\n\n'.join(notes)))
        # 3.0 (owner, 2026-12-26): for photos whose file another program has changed since, the earlier edits can
        # be asked for all the same. They were only said to be kept, and nothing in the program could reach them.
        changed = set(self.catalog.changed) - self.stored_told
        if changed:
            self.stored_told |= changed
            QTimer.singleShot(0, lambda: self._offer_changed(changed))
        self._tell_catalog()

    def _offer_changed(self, names):
        if self.closing or self.closed or self.catalog is None:
            return
        paths = [shot.path for shot in self.photos if str(shot.path) in names and str(shot.path) in self.catalog.changed]
        count = len(paths) or len(names)
        text = tr(f'有 {count} 張照片的檔案在編輯之後被其他程式改過，先前的編輯、評分、旗標和標籤沒有套用；原來的記錄會保留。')
        if not paths:                       # (not in the list any more: said, as before)
            self._alert('照片先前的編輯', text)
        elif self._ask_changed(text):
            self._apply_changed(paths)

    def _ask_changed(self, text):
        box = QMessageBox(QMessageBox.Icon.Question, '照片先前的編輯', text, parent=self)
        box.setInformativeText('如果只是別的程式改了檔案裡的資訊（例如關鍵字、評分），可以照樣套用。'
                               '照片的內容或尺寸已經不同時，結果可能不對；套用後可以用復原取消。')
        apply = box.addButton('套用先前的編輯', QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton('不套用', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(leave)
        box.setEscapeButton(leave)
        exec_localized(box)
        return box.clickedButton() is apply

    def _apply_changed(self, paths):
        """The settings stored for an earlier state of these files, as one step that can be undone. Stored again
        with it, they are the settings of the files as they are now (the earlier record stays in the catalog).

        Rating, flag and tag come with them (what a photographer has picked stays with the photo, as in Lightroom),
        except on a photo that was given one since."""
        try:
            stored = self.catalog.read_changed(paths, .5)
            marks = self.catalog.read_changed_marks(paths, .5)
        except (sqlite3.Error, OSError) as error:
            self._alert('無法讀取照片設定', describe(error))
            return
        self._let_go()
        self._commit_crop()
        changes = []
        for path in dict.fromkeys((*stored, *marks)):
            shot = self.photo_index.get(path)
            if shot is None:
                continue
            values = {}
            if path in stored:
                self._invalidate_match(shot)
                shot.settings_ready = True
                values = stored[path].changes()
            if path in marks and shot.catalog_mark == CatalogMark():
                values['catalog_mark'] = marks[path]
            change = PhotoChange.apply(shot, **values)
            if change is not None:
                changes.append(change)
        if not changes:
            self._message('先前的編輯和現在的設定相同')
            return
        self._record_edit('套用先前的編輯', changes)
        self._marks_changed([change.shot for change in changes if 'catalog_mark' in change.after])
        self._sync()
        if self.current is not None and self.current.path in stored:
            if self.current.portrait.in_use:
                self._request_detection()
            if self.current.photo is not None:
                self._queue_preview(1)
        self._message(f'已套用 {len(changes)} 張照片先前的編輯，可復原。')

    def _tell_newer(self, shot):
        """The settings this photo brought along (its .xmp, or the XMP inside it) are of a newer version: said once,
        in the words used for such edits in the catalog. Until 3.0 only the catalog was looked at, and that is never
        where they come from: each version keeps its own."""
        name = str(shot.path)
        if name not in self.stored_told:
            self.stored_told.add(name)
            text = '有 {count} 張照片的編輯來自較新版本的 Huewright，部分新設定在這個版本無法顯示；請更新後再編輯，以免覆蓋。'
            QTimer.singleShot(0, lambda: None if self.closing or self.closed
                              else self._alert('照片先前的編輯', tr(text.format(count=1))))

    def _register_photos(self, paths, stored, marks, signatures=None):
        """`signatures`: of the files that are there, asked for on the worker that read the folder: each is a round
        trip to a network drive, and three thousand of them held the window for seconds."""
        signatures = _signatures(paths) if signatures is None else signatures
        self.thumb_cache.listed({path: signatures[path] for path in paths if signatures.get(path) is not None})
        for path in paths:
            signature = signatures.get(path)
            if signature is None:
                continue
            existing = self.photo_index.get(path)
            if existing is not None and existing.signature == signature:
                continue
            entry = QListWidgetItem(path.name)
            entry.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            shot = Edit(path, entry, signature=signature, catalog_mark=marks.get(path, CatalogMark()))
            self._mark_label(shot)
            if path in stored or path in marks:
                self.catalogued.add(path)
            if path in stored:
                PhotoChange.apply(shot, **stored[path].changes())
                shot.settings_ready = True
                self._mark_edited(shot)
            else:
                self._give_known(shot)      # (3.2: opened before, never edited)
            self.photo_index[path] = shot
            self._register_copies(shot)

    @staticmethod
    def _mark_label(shot):
        mark = shot.catalog_mark
        flag = {1: '⚑ ', -1: '✕ '}.get(mark.flag, '')            # Lightroom's picked and rejected flags
        shot.entry.setText(flag + (f'★{mark.rating} {shot.title}' if mark.rating else shot.title))
        place = f'{shot.file}\n{shot.title}' if number_of(shot.path) else str(shot.path)
        shot.entry.setToolTip(f'{place}\n{mark.tag}' if mark.tag else place)

    def _filter_catalog(self, *_):
        self._relist()

    def _set_photo_mark(self, **changes):
        changed = [PhotoChange.apply(shot, catalog_mark=replace(shot.catalog_mark, **changes))
                   for shot in self.compare.marking() or self._selected_photos()]
        changed = tuple(change for change in changed if change is not None)
        if changed:
            # One step of the history, as in Lightroom: Ctrl+Z after a wrong X took back an adjustment instead.
            self._let_go()
            title = '照片評分' if 'rating' in changes else '照片旗標' if 'flag' in changes else '照片標籤'
            self.undo_history.append(HistoryEntry(title, changed))
            self.redo_history.clear()
            self._sync_history()
            self._marks_changed([change.shot for change in changed])
            self.groups.tell([change.shot for change in changed])

    def _marks_changed(self, shots):
        """The rating, flag or tag of these photos has changed: their names in the list, the catalogue, the filter."""
        unkept = {}
        for shot in filter(self._is_listed, shots):
            self._mark_label(shot)
            if shot.signature is not None:
                moment = time_ns()
                (unkept if self.catalog is None else self.pending_marks)[shot.path] = (
                    shot.path, shot.signature, moment, shot.catalog_mark)
                if self.catalog is not None:
                    self.catalog.marked_at[shot.path] = moment
        if self.pending_marks:
            self._save_soon()
        elif unkept:                        # (there is no catalog: beside the photo they are kept all the same)
            self._write_beside({}, unkept, in_catalog=False)
        self.eyes.marks_changed()
        self.compare.update()
        if ((self.rating_filter.currentData() or 0) or self.tag_filter.text().strip()
                or self.flag_filter.currentData() is not None):
            if self.edit_filter.currentData() is None:
                self._filter_catalog()
            else:
                # (2.8: a photo the edit filter keeps while it is worked on does not leave because it is rated)
                self._relist_worked_on()

    def _tag_photos(self):
        selected = self._selected_photos()
        if not selected:
            return
        previous = selected[0].catalog_mark.tag
        tag, accepted = QInputDialog.getText(self, tr('設定照片標籤'), tr('標籤'), text=previous)
        if accepted:
            self._set_photo_mark(tag=xml_text(tag).strip()[:80].rstrip())

    def open_folder(self):
        base = str(self.folder or Path(self.settings.value('browse_root', str(Path.home()))))
        selected = file_dialogs.getExistingDirectory(self, tr('選擇照片資料夾'), base)
        if selected:
            self.browse_folder(Path(selected), root=True)

    def open_last_folder(self):
        """The folder of the last session, if it is still there, else the place the folder tree had. Asked on a
        worker: a network drive that is not connected answers after many seconds, and the application did not start
        until then - or not at all, when the answer was an error (a login the drive asks for)."""
        recent, root = self.settings.value('last_photo_folder'), self.settings.value('browse_root')

        def there(found, _error):
            if self.folder is not None or self.photos or not found:
                return
            if found[0]:
                self.browse_folder(Path(recent), root=True)
            elif found[1]:
                self.folder_tree.setRootIndex(self.folder_model.setRootPath(root))

        if recent or root:
            self._job(lambda _: tuple(bool(path) and os.path.isdir(path) for path in (recent, root)), there, busy=False)

    def _folder_clicked(self, index):
        self.browse_folder(Path(self.folder_model.filePath(index)))

    def _highlight_folder(self, loaded):
        if self.folder is not None and Path(loaded) in (self.folder, self.folder.parent):
            item = self.folder_model.index(str(self.folder))
            if item.isValid():
                self.folder_tree.setCurrentIndex(item)
                self.folder_tree.scrollTo(item)

    def _parent_folder(self):
        root = self.folder or Path(self.folder_model.rootPath())
        self.browse_folder(root.parent, root=True)

    def browse_folder(self, directory, *, root=False):
        directory = Path(directory).resolve()
        self.folder_request += 1
        request = self.folder_request
        self._message(f'讀取資料夾「{directory.name or directory}」…')
        catalog = self.catalog
        known = {path: shot.signature for path, shot in self.photo_index.items()}

        def scan(_):
            entries = tuple(directory.iterdir())
            paths = tuple(sorted((path.resolve() for path in entries if is_photo(path)),
                                 key=lambda path: (path.name.casefold(), str(path))))
            paths = tuple(dict.fromkeys(paths))
            signatures = _signatures(paths)
            stored = _stored_settings(catalog, _unread(paths, known, signatures))
            self._facts_ahead(signatures)
            names = {directory: Names(path.name for path in entries if path.suffix.lower() == '.xmp')}
            return paths, *stored, signatures, self._look_beside(signatures, SCAN, names)

        def completed(result, error):
            if request != self.folder_request:
                return
            if error:
                self._alert('無法讀取照片資料夾', error)
                return
            paths, stored, marks, signatures, (found, left) = result
            self._close_album()
            self.folder = directory
            self.settings.setValue('last_photo_folder', str(directory))
            if root:
                self.settings.setValue('browse_root', str(directory.parent))
                self.folder_tree.setRootIndex(self.folder_model.setRootPath(str(directory.parent)))
                self._highlight_folder(str(directory.parent))
            self._register_photos(paths, stored, marks, signatures)
            self._sidecars_found(found)
            self._set_gallery(True)
            hidden = {*self.folder_hidden.get(directory, ()), *self._deleted_paths()}
            self._display_photos(self._ordered(self._with_copies(beside_their_photos(path for path in paths if path not in hidden))))
            self._message(f'資料夾共 {len(self.photos)} 張照片')
            if self.catalog is not None:
                self._tell_stored()
                rest = frozenset(left)      # (made once: for each photo anew it held the window for seconds)
                self._look_for_moved([path for path in paths if path not in rest] if rest else paths)
            self._look_later(left)

        self._job(scan, completed, busy=False)

    def _show_imported(self, focus=None):
        self.folder_request += 1
        self._close_album()
        self.folder = None
        self._display_photos(self._ordered(self._with_copies(self.imported_paths)), focus=focus)

    def _filtered(self, paths, keep=()):
        """The photos of `paths` that pass the filter bar. `keep`: photos that stay even though their edit
        state no longer fits the edit filter (see _follow_edit_filter)."""
        minimum = self.rating_filter.currentData() or 0
        tag = self.tag_filter.text().strip()
        flag, edited = self.flag_filter.currentData(), self.edit_filter.currentData()
        photos = (self.photo_index[path] for path in paths if path in self.photo_index)
        return self.groups.shown([shot for shot in photos if shot.catalog_mark.matches(minimum, tag, flag)
                                  and (edited is None or shot.edited == edited or shot in keep) and self._facts_pass(shot)])

    def _apply_edit_filter(self, *_):
        """The edit filter chosen by hand, also the entry it already shows: the list is exactly the filter's
        again (photos kept by _follow_edit_filter leave)."""
        if self._filtered(self.display_paths) != self.photos:
            self._filter_catalog()

    def _follow_edit_filter(self):
        """The edit filter follows edits as they happen, except that a photo does not leave the list because
        of an edit while it is the photo on screen or selected: it would vanish from under the user in the
        middle of an edit (or just after a paste onto a selection). Such a photo stays, with its badge, and
        leaves when the list is next put together and it is no longer the one being worked on: at the next
        photo whose edit state changes, or when a filter or the folder is changed. Nothing moves during a
        slider drag."""
        if self.edit_filter.currentData() is None or self.closing or self.closed:
            return
        if self.drag_edit is not None:
            self.edit_filter_timer.start(200)       # (a drag ends; the timer does not outlive it)
            return
        self._relist_worked_on()

    def _relist_worked_on(self):
        """Put the list together again by the filter bar, with the photo on screen and the selected ones kept
        whatever their edit state (their rating, tag and flag still decide), and the selection as it was."""
        self._relist({shot for shot in (self.current, *self._selected_photos()) if shot is not None})

    def _relist(self, keep=()):
        """Put the list together again by the filter bar (`keep`: see `_filtered`). The photos that stay in it
        stay selected: with a filter on, rating several photos left only the one on screen selected."""
        selected, photos = self._selected_photos(), self._filtered(self.display_paths, keep)
        if photos == self.photos:
            return
        left = [shot for shot in selected if shot in photos]
        focus = left[0].path if left and self.current not in photos else None
        self._display_photos(self.display_paths, focus, keep)
        if not self.photos:
            self._message('沒有符合篩選條件的照片。')
        model = self.list.selectionModel()
        for shot in left:                           # the selection the user made stays his
            if shot is not self.current:
                model.select(self.list.model().index(self.photos.index(shot), 0),
                             QItemSelectionModel.SelectionFlag.Select)

    def _display_photos(self, paths, focus=None, keep=()):
        self._let_go()                      # (before the list changes: the drag is recorded on the photo it was on,
        self._commit_crop()                 # and a crop being drawn is kept when that photo leaves the list)
        self.display_paths = tuple(paths)
        previous = self.current
        target = focus if focus is not None else (previous.path if previous else None)
        photos = self._filtered(self.display_paths, keep)
        row = next((i for i, shot in enumerate(photos) if shot.path == target), None)
        if row is None:
            row = self._neighbour_row(photos)
        with QSignalBlocker(self.list):
            self.list.setCurrentRow(-1)     # (or it moves along with every photo taken away: .3 s for 2500)
            while self.list.count():
                self.list.takeItem(self.list.count()-1)
            self.photos = photos
            for shot in photos:
                self.list.addItem(shot.entry)
            self.list.setCurrentRow(row)
        if self.gallery_open and row >= 0:
            self.gallery.scrollTo(self.gallery.model().index(row, 0))
        if row == -1 or previous is not photos[row]:
            self._select(row)
        self._sync()
        self._queue_thumbnails()
        self.eyes.list_changed()
        self.compare.list_changed()
        self.groups.list_changed()
        self._facts_follow()

    def _neighbour_row(self, photos):
        """The row in `photos`, the list about to be shown, when the photo on screen is not in it (deleted,
        removed, or taken away by a filter): the nearest one that followed it, else the nearest one before it,
        as in Lightroom. The first photo when nothing of the former list is left (another folder)."""
        row = next((i for i, shot in enumerate(self.photos) if shot is self.current), None)
        if row is not None:
            rows = {id(shot): i for i, shot in enumerate(photos)}
            for shot in (*self.photos[row + 1:], *reversed(self.photos[:row])):
                if id(shot) in rows:
                    return rows[id(shot)]
        return 0 if photos else -1

    def _selected_photos(self):
        rows = sorted(self.list.row(item) for item in self.list.selectedItems())
        return [self.photos[row] for row in rows if 0 <= row < len(self.photos)]

    def _follow_selection(self):
        """The photo on screen is one of the selected ones, as in Lightroom: a Ctrl click that takes it out of the
        selection shows the nearest photo that is still selected. Before, it stayed on screen: ratings, flags and
        paste went to the photos selected beside it, and 匯出… exported the one that was not selected."""
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            self.follow_timer.start(30)     # (a selection being dragged open in the grid: when it is done)
            return
        rows = [self.list.row(item) for item in self.list.selectedItems()]
        current = self.list.currentRow()
        if rows and current >= 0 and current not in rows and not self.closing and not self.closed:
            nearest = min(rows, key=lambda row: (abs(row - current), -row))
            self.list.setCurrentRow(nearest, QItemSelectionModel.SelectionFlag.NoUpdate)

    def _sync_photo_menu(self):
        if not hasattr(self, 'copy_action'):
            return
        selected = self._selected_photos()
        idle = self.batch_job is None and self.export_job is None
        name = (self.folder.name or str(self.folder)) if self.folder else self.album.name if self.album else '已加入照片'
        away = self.groups.away()
        set_text(self.strip_status, f'{name} · {len(self.photos)} 張 · 已選 {len(selected)} · 收合 {away} 張' if away else
                 f'{name} · {len(self.photos)} 張 · 已選 {len(selected)}')
        # 2.8: 匯出… is for the selected photos, and says how many when there are several.
        set_text(self.export_button, f'匯出 {len(selected)} 張…' if len(selected) > 1 else '匯出…')
        set_tooltip(self.strip_status, str(self.folder) if self.folder else '')
        self.select_all_action.setEnabled(bool(self.photos))
        self.copy_action.setEnabled(bool(self.current and self.current.settings_ready))
        self.copy_some_action.setEnabled(self.copy_action.isEnabled())
        self.rating_menu.setEnabled(bool(selected))
        self.tag_action.setEnabled(bool(selected))
        self.paste_action.setEnabled(idle and bool(selected) and self.settings_clipboard is not None)
        self.reset_photo_action.setEnabled(idle and bool(selected))
        set_text(self.reset_photo_action, f'{RESET_PHOTO_TITLE}（{len(selected)} 張）' if len(selected) > 1
                                        else RESET_PHOTO_TITLE)
        self.remove_photo_action.setEnabled(idle and bool(selected))
        self.develop_action.setEnabled(idle and self.current is not None and self.current.photo is not None)
        self._sync_camera_colours(idle)
        self.export_selected_action.setEnabled(idle and bool(selected) and not self.matching)
        self.save_sidecar_action.setEnabled(idle and any(is_camera_raw(shot.path) and not number_of(shot.path) for shot in selected))
        self._sync_copies(selected, idle)
        self._sync_album(selected, idle)
        self._sync_social_menu(selected, idle)
        self._sync_photoshop_menu(selected, idle)
        self._sync_film_buttons()

    def _show_single(self):
        """The normal single view, from the grid or from the eye."""
        self._set_gallery(False)
        self.eyes.leave()

    def _set_gallery(self, enabled):
        self.compare.end()
        if self.gallery_open == enabled:
            return
        self._let_go()
        self._commit_crop()
        self.eyes.grid_opens(enabled)
        self.gallery_open = enabled
        self.gallery_toggle.setChecked(enabled)
        self.grid_action.setChecked(enabled)
        set_text(self.gallery_toggle, '單張檢視' if enabled else '格狀檢視')
        self._sync_workspace()
        if enabled:
            self.detail_timer.stop()
            self.warm_timer.stop()
            self.preview_activity.hide()
            self.detail_source = None
            self.detail_renderer = None
            self.detail_level = None
            self.full_frames = {}
            self.canvas.detail_before = self.canvas.detail_after = None
            self.stage_stack.setCurrentWidget(self.gallery)
            self.gallery.scrollTo(self.gallery.currentIndex())
            self.gallery.setFocus()
            self.eyes.reorder()
        else:
            self._select(self.list.currentRow())
        self._queue_thumbnails()

    def _photo_context_menu(self, position, view=None):
        view = self.list if view is None else view
        index = view.indexAt(position)
        item = self.list.item(index.row()) if index.isValid() else None
        if item is not None:
            if item.isSelected():
                self.list.setCurrentItem(item, QItemSelectionModel.SelectionFlag.NoUpdate)
            else:
                self.list.setCurrentItem(item, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self._sync_photo_menu()
        menu = QMenu(view)
        if view is self.gallery:
            self.eyes.cell_actions(menu, index, position)
        # (Its action, not `addMenu`: that made it a child of this menu, and it went with it. After the first right click on a
        # photo every change of the selection ended in an error, and the entries after it kept the state they had.)
        menu.addAction(self.rating_menu.menuAction())
        menu.addAction(self.tag_action)
        menu.addAction(self.key_actions['side_by_side'])
        self.groups.add_to(menu)
        for action in (self.select_all_action, self.copy_some_action, self.copy_action, self.paste_action,
                       self.even_action, self.reset_photo_action, self.key_actions['virtual_copy'], self.drop_copy_action,
                       self.to_album_action, self.from_album_action, self.to_folder_action,
                       self.remove_photo_action, self.save_sidecar_action, self.export_selected_action, *self.social_actions):
            menu.addAction(action)
        exec_localized(menu, view.viewport().mapToGlobal(position))

    def _choose_photo_settings(self):
        """Ctrl+C: ask which groups of the current photo's settings to copy (copy_settings); the choice is kept
        for the next time."""
        if self.current is None or not self.current.settings_ready:
            return
        self._commit_crop()
        dialog = CopySettingsDialog(self, copy_settings.stored(self.settings.value('copy/groups', '', type=str)),
                                    copy_settings.own_changes(EditSettings.from_edit(self.current)))
        self._even_offer(dialog)
        if exec_localized(dialog) != QDialog.DialogCode.Accepted:
            return
        groups = dialog.groups()
        self._set_even(dialog.even.isChecked())
        self.settings.setValue('copy/groups', ','.join(name for name in copy_settings.IDS if name in groups))
        self._copy_photo_settings(groups)

    def _copy_photo_settings(self, groups=None):
        """Keep the current photo's settings for pasting: all of them, or the given groups of copy_settings."""
        if self.current is None or not self.current.settings_ready:
            return
        self._let_go()
        self._commit_crop()
        self._finish_drag_edit()
        self.settings_clipboard = EditSettings.from_edit(self.current)
        self.clipboard_groups = None if groups is None or set(groups) == set(copy_settings.IDS) else frozenset(groups)
        self.lens_copy_source = self.current.path
        self._sync_photo_menu()
        self._message('已複製目前照片的全部設定' if self.clipboard_groups is None
                      else f'已複製 {len(self.clipboard_groups)} 類設定，按 Ctrl+V 貼到選取的照片')
        self._even_look()

    def _paste_photo_settings(self):
        if self.settings_clipboard is None or self.batch_job is not None or self.export_job is not None:
            return
        self._let_go()
        self._commit_crop()                 # (else a crop still being drawn would replace the pasted one)
        changes = []
        for shot in self._selected_photos():
            self._read_external_settings(shot)
            self._invalidate_match(shot)
            groups = self.clipboard_groups
            copied = copy_settings.chosen(self.settings_clipboard, EditSettings.from_edit(shot),
                                          copy_settings.IDS if groups is None else groups)
            if 'match_p1' in copied:                     # the colour match is among what was copied
                record = copied.pop('match_p1', None)
                if self.lens_copy_source is not None and shot.file == file_of(self.lens_copy_source):   # (or a virtual copy of it)
                    copied['match_p1'] = record
                elif record is not None and record.get('status') != 'cross-scene':
                    # A paired cube (or an identity decision) belongs to its own original:
                    # other photos keep their own match until they are analysed themselves.
                    for name in ('match', 'tone', 'chroma', 'skin', 'match_mode', 'fitted_mode', 'match_regions'):
                        copied.pop(name, None)
                else:
                    copied['match_p1'] = None
            if ((groups is None or 'lens_blur' in groups) and shot.path != getattr(self, 'lens_copy_source', None)):
                lens = transfer(copied['optics'].lens, shot.optics.lens)
                copied['optics'] = replace(copied['optics'], lens=pin_models(lens, self.models) if lens.enabled else lens)
            change = PhotoChange.apply(shot, **copied, reference_epoch=-1)
            if change is not None:
                shot.settings_ready = True
                changes.append(change)
        if changes:
            self._record_edit('貼上全部設定' if self.clipboard_groups is None else '貼上設定', changes)
            self._sync()
            if self.current and self.current.portrait.in_use:
                self._request_detection()
            self._queue_preview(1)
            self._message(f'已貼上 {len(changes)} 張照片的設定')
            self.groups.tell(self._selected_photos())
        self._even_out(self.undo_history[-1] if changes else None)

    def _sync_lens(self, *, previous=False):
        panel, current = self.lens_panel, self.current
        if not current or self.batch_job is not None or self.export_job is not None:
            return
        self._finish_drag_edit()
        targets = [s for s in self._selected_photos() if s is not current]
        source = current
        if previous:
            index = self.photos.index(current)
            if not index:
                return self._message('沒有上一張照片')
            source, targets = self.photos[index-1], [current]
            self._read_external_settings(source)
        if not targets:
            return self._message('請先選取其他照片')
        style = panel.style_sync.isChecked()
        interval = None
        if panel.range_sync.isChecked():
            if previous:
                s = source.optics.lens
                if s.mode != 'manual':
                    return self._message('上一張需先指定手動焦段')
                interval = s.low, s.high
            else:
                interval = panel.band.bounds
        elif not style:
            return self._message('請選取要同步的設定')
        changes = []
        for shot in targets:
            self._read_external_settings(shot)
            lens = transfer(source.optics.lens, shot.optics.lens, style=style, interval=interval)
            if lens.enabled:
                lens = pin_models(lens, self.models)
            change = PhotoChange.apply(shot, optics=replace(shot.optics, lens=lens))
            if change:
                changes.append(change)
        if changes:
            self._record_edit('同步鏡頭模糊', changes)
            self._sync()
            self._queue_preview(1)

    def _reset_selected_photos(self):
        selected = self._selected_photos()
        if not selected or self.batch_job is not None or self.export_job is not None:
            return
        self._let_go()
        self.removal.stop_for(selected)
        if self.current in selected:
            self._stop_spot()
        self._commit_crop()                 # (an open crop is kept first: closed after the reset it came back)
        defaults = EditSettings().changes()
        changes = []
        for shot in selected:
            self._read_external_settings(shot)
            self._invalidate_match(shot)
            if self.auto_demo_path == shot.path:
                self.auto_demo_path = None
            change = PhotoChange.apply(shot, **defaults, reference_epoch=-1)
            if change is not None:
                changes.append(change)
        if changes:
            self._record_edit(RESET_PHOTO_TITLE, changes)
        else:
            self._mark_saved(selected)
        # Keep the local defaults, including for editable DNGs with embedded adjustments.
        self._save_catalog()
        if self.current in selected:
            self._cancel_grade_tool()
            self.film_draft = None
            self.display_ai_mattes = {}
            self.display_hair = None
            self.display_warp = None
            with QSignalBlocker(self.film_trial), QSignalBlocker(self.mask_toggle):
                self.film_trial.setChecked(False)
                self.mask_toggle.setChecked(False)
            self._refresh_mask()
            if self.current.photo is not None:
                self.preview_pixels = self.current.photo.image
                self.canvas.after = photo_image(self.preview_pixels)
            self._queue_preview(1)
        self._sync()
        self._message(f'已重設 {len(selected)} 張照片的所有設定')
        self.groups.tell(selected)

    def _remove_selected(self):
        selected = self._selected_photos()
        if not selected or self.batch_job is not None or self.export_job is not None:
            return
        removed = self._along_with_copies(shot.path for shot in selected)
        if self.folder is not None:
            self.folder_hidden.setdefault(self.folder, set()).update(removed)
        else:
            for path in removed:
                self.imported_paths.pop(path, None)
        self._display_photos(path for path in self.display_paths if path not in removed)
        self._message(f'已從照片清單移除 {len(removed)} 張')

    def _mark_edited(self, shot):
        """The photo's settings have changed (or have just been read): keep its "edited" badge in step and have
        its thumbnail made again."""
        edited = bool(copy_settings.modified(EditSettings.from_edit(shot)))
        shot.given_look = edited and self._as_given(shot)
        edited = edited and shot.settings_ready and not shot.given_look
        if edited:
            self._settle_lens(shot)
        shot.edit_stamp += 1
        if edited != shot.edited:
            shot.edited = edited
            shot.entry.setData(photo_grid.EDITED_ROLE, True if edited else None)
            if self.edit_filter.currentData() is not None and not self.closing and not self.closed:
                self.edit_filter_timer.start(0)     # the list follows (see _follow_edit_filter)
        if self.look_job is not None and self.look_job[0] is shot:
            self._stop_look()               # the render under way is of the settings before this change
        if shot is self.current and hasattr(self, 'denoise_both_note'):
            self._sync_denoise_note()
        self._queue_thumbnails()

    def _own_look(self, shot):
        """True when the preview shows the photo's own settings: no preset being tried, no depth view."""
        # (3.3: nor with 「隱藏全部效果」 hiding what its masks do: that frame became the photo's thumbnail, kept on disk)
        return ((self._hover_film(shot) or self._trial_film(shot)) is None and not self.lens_panel.view_mode()
                and self.mask_page.viewed(shot.optics) is shot.optics)

    def _thumbnail_from_preview(self, shot, pixels):
        """The settled preview of the photo on screen is its thumbnail: at once, cropped as the photo is, and
        for an edited photo kept on disk so that the next session shows it too."""
        small = look_thumbnail.view(pixels, shot.geometry, shot.crop)
        shot.entry.setIcon(thumbnail_icon(small))
        shot.thumb_stamp = shot.edit_stamp
        shot.thumb_look = True
        if shot.drawn and shot.signature is not None:
            cache, path, signature, settings = self.thumb_cache, shot.path, shot.signature, EditSettings.from_edit(shot)
            self._job(lambda _: cache.put_look(path, signature, 168, small, look_digest(settings, path)),
                      lambda _result, _error: None, busy=False, pool=self.thumbnail_pool)

    def _queue_thumbnails(self, *_):
        if not self.thumbnail_timer.isActive() and not self.closing:
            self.thumbnail_timer.start(40 if self.thumbnail_running else 80)

    def _visible_thumbnails(self):
        """Visible thumbnails first, several jobs at once; then, one job at a time and only while no
        preview is rendering, the rest of the folder so the whole film strip and grid fill in (and the
        disk cache makes the next visit instant)."""
        view = self.gallery if self.gallery_open else self.list
        workers = self.thumbnail_pool.maxThreadCount()
        while self.thumbnail_running < workers:
            # A thumbnail is wanted where there is none, and where the settings have changed since it was made;
            # the photo on screen gets its own from the preview when that settles (_thumbnail_from_preview).
            shown = None if self.gallery_open or self.current is None or self.current.photo is None else self.current
            if (shown is not None and shown.thumb_stamp != shown.edit_stamp and self.preview_pixels is not None
                    and not self.preview_running and self.last_preview == self.preview_revision
                    and self.drag_edit is None and self._own_look(shown)):
                # A change that needs no new preview (a crop): the settled frame is still the photo.
                self._thumbnail_from_preview(shown, self.preview_pixels)
            missing = [(row, shot) for row, shot in enumerate(self.photos) if shot not in self.thumbnail_requested
                       and (shot.entry.icon().isNull() or (shot.thumb_stamp != shot.edit_stamp and shot is not shown))]
            if not missing:
                self._queue_looks()         # every thumbnail is up to date: the plain ones of edited photos next
                return
            viewport = view.viewport().rect() if view.isVisible() else None
            visible = [shot for row, shot in missing if viewport is not None
                       and viewport.intersects(view.visualRect(view.model().index(row, 0)))]
            if visible:
                shots = visible[:4]
            elif self.thumbnail_running or self.preview_running or self.loading:
                if not self.thumbnail_running:
                    self.thumbnail_timer.start(400)      # retry the background fill once the editor is idle
                return
            else:
                shots = [shot for _, shot in missing[:4]]
            self._start_thumbnails(shots)

    def _start_thumbnails(self, shots):
        self.thumbnail_requested.update(shots)
        self.thumbnail_running += 1
        cache = self.thumb_cache
        # An edited photo: the picture kept of exactly these settings, if there is one (else the plain one).
        work = [(shot, shot.path, shot.signature, EditSettings.from_edit(shot) if shot.drawn else None) for shot in shots]
        stamps = {shot: shot.edit_stamp for shot in shots}
        kept = set()                        # photos whose picture is the one kept of their settings

        def read(_):
            images = {}
            for shot, path, signature, settings in work:
                image = None
                if settings is not None:
                    image = cache.get_look(path, signature, 168, look_digest(settings, path))
                    if image is not None:
                        images[shot] = image
                        kept.add(shot)
                        continue
                image = cache.get(path, signature, 168)
                if image is None:
                    try:
                        image = thumbnail_photo(path, 168)
                    except Exception:
                        continue
                    cache.put(path, signature, 168, image)
                images[shot] = image
            return images

        def complete(images, error):
            self.thumbnail_running -= 1
            if not error:
                for shot, image in images.items():
                    if shot.entry.icon().isNull() or shot.thumb_stamp < stamps[shot]:
                        shot.entry.setIcon(thumbnail_icon(image, 168))
                        shot.thumb_stamp = stamps[shot]
                        shot.thumb_look = shot in kept
                    # Read again only if the settings have changed meanwhile; a photo that gave no picture
                    # stays "requested" and is not asked for again.
                    self.thumbnail_requested.discard(shot)
            self._queue_thumbnails()

        self._job(read, complete, busy=False, pool=self.thumbnail_pool)

    # 2.8: thumbnails of photos whose settings changed without being shown ------------------------------------
    def _editor_idle(self):
        """Nothing is being worked on: no job of any kind, no render or catalog save waiting for its timer, no
        drag, no export or batch, no mouse button held, no dialog open (the export and develop dialogs do their
        work outside the window's jobs)."""
        return not (self.closing or self.closed or self.jobs or self.loading or self.preview_running
                    or self.live_running or self.thumbnail_running or self.warming or self.detecting or self.matching
                    or self.drag_edit is not None or self.detail_target is not None
                    or self.export_job is not None or self.batch_job is not None
                    or self.preview_timer.isActive() or self.live_timer.isActive() or self.detail_timer.isActive()
                    or self.thumbnail_timer.isActive() or self.save_timer.isActive()
                    or QApplication.mouseButtons() != Qt.MouseButton.NoButton or self._dialog_open())

    def _dialog_open(self):
        """A dialog of this window is open (another window's dialog is not this window's work)."""
        widget = QApplication.activeModalWidget()
        while widget is not None and widget is not self:
            widget = widget.parentWidget()
        return widget is self

    def _look_wanted(self):
        """The next photo to draw in the background: edited, its thumbnail up to date but made from the file
        alone, not on screen (that photo's preview is its thumbnail), not failed before, and with settings that
        can be drawn cheaply (look_thumbnail.plan). A visible one first.

        This runs on the interface thread before every render, so the settings are looked at only where the
        answer is needed: for the visible photos and for the first one that is not (with 3000 photos waiting
        outside the view: 7 to 14 ms a look instead of 65 to 150 ms, measured on a two-core machine)."""
        shown = None if self.gallery_open else self.current
        view = self.gallery if self.gallery_open else self.list
        viewport = view.viewport().rect() if view.isVisible() else None
        first = None
        for row, shot in enumerate(self.photos):
            if (not shot.drawn or shot.thumb_look or shot.thumb_stamp != shot.edit_stamp or shot is shown
                    or shot.signature is None or shot in self.look_failed
                    or self.look_skipped.get(shot) == shot.edit_stamp):
                continue
            visible = viewport is None or viewport.intersects(view.visualRect(view.model().index(row, 0)))
            if first is not None and not visible:
                continue                    # (one that is not visible is already found)
            if look_thumbnail.plan(EditSettings.from_edit(shot))[0] is None:
                self.look_skipped[shot] = shot.edit_stamp       # (asked once for these settings)
                continue
            if visible:
                return shot
            first = shot
        return first

    def _queue_looks(self, soon=False):
        """Look for a thumbnail to draw in the background once the editor has been quiet for a while (`soon`:
        right away, after a render that was not disturbed)."""
        if (self.background_looks and not self.closing and not self.closed and self.look_job is None
                and not self.look_timer.isActive()):
            self.look_quiet = soon
            self.look_timer.start(30 if soon else self.look_wait)

    def _stop_look(self):
        """Work has begun (or the window is closing): the render under way stops at its next step."""
        if self.look_job is not None:
            self.look_job[1].set()

    def _background_look(self):
        """Draw one waiting thumbnail (see _look_wanted) in a pool job, if the editor has been idle since the
        last look; otherwise look again later, as long as a photo is waiting. A closed window does nothing."""
        if self.closing or self.closed or not self.background_looks or self.look_job is not None:
            return
        idle = self._editor_idle()
        shot = self._look_wanted()
        if shot is None:
            return                          # nothing waits: no timer runs until a photo's settings change
        if not (idle and self.look_quiet):
            self.look_quiet = idle
            self.look_timer.start(self.look_wait)
            return
        abort = Event()
        stamp, path, signature = shot.edit_stamp, shot.path, shot.signature
        settings, cache = EditSettings.from_edit(shot), self.thumb_cache

        def draw(_):
            small = look_thumbnail.render(path, settings, cancelled=abort.is_set)
            if not abort.is_set():
                cache.put_look(path, signature, look_thumbnail.SIDE, small, look_digest(settings, path))
            return small

        def drawn(small, error):
            self.look_job = None
            stopped = abort.is_set()
            if stopped:
                # Stopped for the editor's work: this photo waits, and the next try waits longer.
                self.look_wait = min(self.look_wait * 2, LOOK_QUIET_MOST)
            elif error or small is None:
                self.look_failed.add(shot)
                logging.info('Background thumbnail of %s failed: %s', path.name, (error or '')[:200])
            else:
                self.look_wait = LOOK_QUIET
                if shot.edit_stamp == stamp:
                    shot.entry.setIcon(thumbnail_icon(small))
                    shot.thumb_stamp = stamp
                    shot.thumb_look = True
            self._queue_looks(soon=not stopped)     # (the next one follows at once if nothing else has begun)

        self._job(draw, drawn, busy=False, pool=self.thumbnail_pool)
        self.look_job = shot, abort         # (after _job: starting any other job stops this one)

    def _cache_preview(self, shot):
        if shot in self.loaded_previews:
            self.loaded_previews.remove(shot)
        self.loaded_previews.append(shot)
        # The half-size frames (60 MB for 40 MP) stay with the photo on screen and the two loaded last (the
        # neighbours read ahead); an older photo that comes back is given its frame again by one preview decode.
        keep = [old for old in self.loaded_previews if old is not self.current][-2:]
        for old in self.loaded_previews:
            if old is not self.current and old not in keep and old not in self.loading:
                for photo in (old.photo, old.compare_photo):
                    if photo is not None:
                        photo.wide = None
        while len(self.loaded_previews) > 12:
            expired = next((old for old in self.loaded_previews if old is not self.current
                            and old not in self.loading and old not in self.detecting and old not in self.matching), None)
            if expired is None:
                break
            self.loaded_previews.remove(expired)
            expired.photo = None
            expired.compare_photo = None
            expired.decoded_options = None
            expired.analysis = None

    def _is_listed(self, shot):
        """Not a photo whose file was replaced by another picture since: Ctrl+Z back to a step from before that stored its
        settings and rating, and wrote them beside the new picture."""
        return self.photo_index.get(shot.path, shot) is shot

    def _mark_saved(self, shots):
        shots = tuple(shot for shot in shots if self._is_listed(shot))
        for shot in shots:
            self._mark_edited(shot)
        if self.catalog is None:
            self._write_beside({shot.path: (shot.path, shot.signature, time_ns(), EditSettings.from_edit(shot))
                                for shot in shots if shot.signature is not None}, {}, in_catalog=False)
            return
        for shot in shots:
            if shot.signature is not None:
                moment = time_ns()
                self.pending_saves[shot.path] = (shot.path, shot.signature, moment, EditSettings.from_edit(shot))
                self._copy_stored(shot, moment)
                # (An .xmp saved before this change is not a later one: a photo that was pasted to, its .xmp saved,
                # and pasted to again before it was ever opened was asked about as if from another computer.)
                self.catalog.saved_at[shot.path] = moment
        if self.pending_saves:
            self._save_soon()

    def _save_soon(self):
        """Save within .45 s. A further change does not put a save off again (each one did until 2.8: with an arrow
        key held on a slider, or edits in quick succession, nothing was stored until the first pause)."""
        if not self.save_timer.isActive() or self.save_timer.remainingTime() > 450:
            self.save_timer.start(450)

    def _save_catalog(self):
        if not self.pending_saves and not self.pending_marks:
            return
        edits, marks = dict(self.pending_saves), dict(self.pending_marks)
        self.pending_saves.clear()
        self.pending_marks.clear()

        def saved(rejected, error):
            self.save_jobs.discard(key)
            failed, self.catalog_error = self.save_failures, error
            if not error:
                self.save_failures = 0
                if rejected:
                    self._message('無法儲存本機照片設定')
                elif failed and not self.closing:
                    self._message('照片設定已儲存')
                self._tell_catalog()
                self._write_beside(edits, marks, failed=rejected or ())
                return
            # 2.8: a save that fails (the catalog locked by another program, a full disk) keeps its photos waiting
            # and is tried again. Until then it dropped them: the edits were on screen and gone in the next session.
            for waiting, held in ((self.pending_saves, edits), (self.pending_marks, marks)):
                for path, record in held.items():
                    waiting.setdefault(path, record)        # (a later change of the same photo stays)
            self.save_failures += 1
            logging.warning('Catalog save failed (%d in a row): %s', self.save_failures, error[:200])
            self._write_beside(edits, marks, in_catalog=False)
            if not self.closing:
                self._message('無法儲存本機照片設定，稍後會再試')
                self.save_timer.start(min(60, 2 ** min(self.save_failures, 6)) * 1000)

        key = self._job(lambda _: _save_records(self.catalog, edits, marks), saved, busy=False, pool=self.save_pool)
        self.save_jobs.add(key)

    def _save_selected_sidecars(self):
        if self.batch_job is not None or self.export_job is not None:
            return
        self._finish_drag_edit()
        selected = [(shot.path, EditSettings.from_edit(shot) if shot.settings_ready else None, self._stored_at(shot.path),
                     shot.catalog_mark if shot.catalog_mark != CatalogMark() or self._stored_at(shot.path)[1] else None)
                    for shot in self._selected_photos() if is_camera_raw(shot.path) and not number_of(shot.path)]
        if not selected:
            return

        history, ledger = self.xmp_history, self.sidecars

        def write(report):
            written, errors = [], []
            reserved = set()
            for path, settings, stored, mark in selected:
                key = str(path.with_suffix('.xmp')).casefold()
                if key in reserved:
                    errors.append(tr(f'{path.name} 和另一來源共用同名 XMP。'))
                    continue
                reserved.add(key)
                report(f'儲存 Adobe 設定 · {path.name}')
                try:
                    there, together = find(path), mark
                    if there is not None and not there.contents.damaged:    # (what its rating says and nobody has looked at yet)
                        new, _, together = unseen(path, there, mark, stored, ledger)
                        together = mark if not new or mark is None and together == CatalogMark() else together
                    written.append(save_raw_sidecar(path, settings or self._settings_brought(path) or EditSettings(),
                                                    history, together))
                    if together != mark:
                        continue                # (it comes in when the folder is opened next)
                    signature = file_signature(written[-1])
                    ledger.remember(path, signature)
                    if settings is not None and stored[0]:
                        ledger.note({path: Row(written[-1].name, signature, stored, mark)})
                except Exception as error:
                    errors.append(f'{path.name} · {tr(describe(error))}')
            return written, errors

        def complete(result, error):
            self.export_job = None
            self._sync()
            if error:
                self._alert('無法儲存 XMP', error)
            elif result[1]:
                self._alert(f'已儲存 {len(result[0])} 個 XMP', '\n'.join(result[1]))
            else:
                self._message(f'已在來源資料夾儲存 {len(result[0])} 個 Adobe XMP')

        self.export_job = self._job(write, complete, pool=self.sidecar_pool)
        self._sync()

    def _xmp_versions(self):
        """3.0: the .xmp files of the current photo that a save has replaced, and the way back to one of them
        (its settings as one step that can be undone, or the file itself under another name)."""
        shot = self.current
        if shot is None or shot.photo is None or self.batch_job is not None or self.export_job is not None:
            return
        if number_of(shot.path):
            self._message('虛擬副本沒有設定檔（XMP）')
            return
        self._finish_drag_edit()
        try:
            sidecar = self._file_of(shot.path)
            self.xmp_history.take_in(sidecar)
            versions = self.xmp_history.versions(sidecar)
        except (sqlite3.Error, OSError, ValueError) as error:
            self._alert('無法讀取較早的 XMP 版本', describe(error))
            return
        if not versions:
            self._message('這張照片沒有較早的 XMP 版本')
            return
        dialog = VersionsDialog(self, sidecar.name, versions)
        accepted = exec_localized(dialog) == QDialog.DialogCode.Accepted
        version, export = dialog.chosen, dialog.export
        if not accepted or version is None or self.current is not shot:
            return
        try:
            packet = self.xmp_history.packet(sidecar, version.saved)
        except (sqlite3.Error, OSError, zlib.error) as error:
            self._alert('無法讀取較早的 XMP 版本', describe(error))
            return
        if packet is None:
            return
        if export:
            when = datetime.fromtimestamp(version.written / 1e9).strftime('%Y%m%d-%H%M%S')
            name, _ = file_dialogs.getSaveFileName(self, tr('另存 XMP…'), str(sidecar.with_name(f'{sidecar.stem}_{when}.xmp')),
                                                   'XMP (*.xmp)')
            if name:
                try:
                    Path(name).write_bytes(packet)
                    self._message(f'已另存「{Path(name).name}」')
                except OSError as error:
                    self._alert('無法儲存 XMP', describe(error))
            return
        settings = packet_settings(packet, shot.path)
        if settings is None:
            self._alert('較早的 XMP 版本', '這個版本裡沒有可以套用的設定。可以用「另存為 XMP 檔…」取回檔案本身。')
        elif self._change_photo('套用較早的 XMP 版本', **settings.changes()):
            self._sync()
            if shot.portrait.in_use:
                self._request_detection()
            self._queue_preview(1)
            self._message('已套用較早的 XMP 版本，可復原。')
        else:
            self._message('這個版本和現在的設定相同')

    def open_reference(self):
        names, _ = file_dialogs.getOpenFileNames(self, tr('選擇一至八張參考照片或一個 sRGB LUT'),
                                               self.settings.value('input_folder', str(Path.home())), tr(REFERENCE_FILTER))
        if len(names) == 1:
            self._load_reference(Path(names[0]))
        elif names:
            paths = tuple(Path(name) for name in names)
            if len(paths) > 8 or any(path.suffix.lower() not in PHOTO_EXTS for path in paths):
                self._alert('無法建立參考組', '可選一至八張照片，或單獨選一個 LUT。')
                return
            dialog = QDialog(self)
            dialog.setWindowTitle('參考照片權重')
            entries = QGridLayout(dialog)
            controls = []
            for index, path in enumerate(paths):
                entries.addWidget(label(path.name, 'Meta'), index, 0)
                amount = QSpinBox()
                amount.setRange(0, 100)
                amount.setValue(100)
                amount.setSuffix('%')
                entries.addWidget(amount, index, 1)
                controls.append(amount)
            actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            actions.accepted.connect(dialog.accept)
            actions.rejected.connect(dialog.reject)
            entries.addWidget(actions, len(paths), 0, 1, 2)
            if exec_localized(dialog) == QDialog.DialogCode.Accepted:
                weights = tuple(amount.value() for amount in controls)
                if any(weights):
                    self._load_reference(paths[0], paths=paths, weights=weights)
                else:
                    self._message('參考組至少需一張照片的權重高於 0%')

    def open_demo(self):
        self.auto_demo_path = ASSETS / 'demo_source.jpg'
        self.add_files([str(self.auto_demo_path)])
        self._load_reference(ASSETS / 'demo_reference.jpg')

    def _load_reference(self, path, *, paths=(), weights=()):
        self.reference_epoch += 1
        epoch = self.reference_epoch
        self.reference_loading = True
        self._message('讀取參考照片…')
        self._sync()
        def loaded(result, error):
            if epoch != self.reference_epoch:
                return
            self.reference_loading = False
            if error:
                self._alert('無法開啟參考照片', error)
            else:
                self.reference, colors = result
                self.reference_file = path
                if isinstance(self.reference, CubeLook):
                    set_text(self.ref_image, f'{len(self.reference.table)}³ LUT\n{self.reference.name}')
                else:
                    preview = photo_pixmap(self.reference.image, 198)
                    self.ref_image.setPixmap(preview.scaled(198, 113, Qt.AspectRatioMode.KeepAspectRatio,
                                                             Qt.TransformationMode.SmoothTransformation))
                set_text(self.ref_name, f'{len(paths)} 張參考照片 · 跨場景' if paths else path.name)
                set_tooltip(self.ref_name, '\n'.join(f'{name.name} · {weight}%' for name, weight in zip(paths, weights))
                                         if paths else str(path))
                self.swatches.set_colors(colors)
                self._message('參考照片已載入')
            self._sync()
            self._maybe_demo()
        def read(_report):
            if paths:
                frames = tuple(load_photo(name, 960).image for name in paths)
                samples = tuple(sample_scene(frame) for frame in frames)
                columns = min(4, len(frames))
                sheet = np.zeros((100 * ((len(frames) + 3) // 4), 120 * columns, 3), np.uint16)
                for index, frame in enumerate(frames):
                    thumb = resize_photo(frame, 96)
                    h, w = thumb.shape[:2]
                    y, x = (index // 4) * 100 + (100 - h) // 2, (index % 4) * 120 + (120 - w) // 2
                    sheet[y:y+h, x:x+w] = thumb
                dominant = frames[max(range(len(frames)), key=weights.__getitem__)]
                return ReferenceGroup(combine_scenes(samples, weights), sheet, paths, weights), palette(dominant)
            if path.suffix.lower() == '.cube':
                look = read_cube(path)
                size = len(look.table)
                return look, palette(look.table.reshape(size, size*size, 3))
            photo = load_photo(path, PREVIEW)
            return photo, palette(photo.image)
        self._job(read, loaded)

    def _select(self, row):
        self._let_go()
        self._cancel_running_preview()
        self.preview_revision += 1
        self.preview_timer.stop()
        self.live_timer.stop()
        self.detail_timer.stop()
        self.warm_timer.stop()
        self.detail_source = None
        self.detail_renderer = None
        self.detail_revision = -1
        self.detail_level = self.detail_block = None
        self.full_frames = {}
        self.preview_failed = self.detail_failed = False
        self.preview_activity.hide()
        self.canvas.live_after = None
        self.live_cube = self.live_based = None
        self.live_exact = False
        self._cancel_grade_tool()
        self.preview_pixels = None
        self.scopes.set_data(None)
        self.curve_editor.histogram = None
        self.curve_editor.update()
        self.clip_readout.clear()
        shot = self.photos[row] if 0 <= row < len(self.photos) else None
        self.current = shot
        self._give_up_loads(shot)
        self.capture_line.show_row(self.photos, row)
        self.clone_point = None
        self.display_warp = None
        self.display_hair = None
        self.display_ai_mattes = {}
        self.film_draft = None
        self.film_hover = None
        self.film_hover_title = None
        self.canvas.source = None
        self.canvas.detail_before = None
        self.canvas.detail_after = None
        self.canvas.fit()
        self.canvas.mask = QPixmap()
        self.canvas.effect_mask = QPixmap()
        self.canvas.grade_overlay = QPixmap()
        self._sync()
        if self.eyes.selected(shot):
            return                          # (its eye is shown; the photo is opened when the user stays on it)
        if self.gallery_open:
            set_text(self.file_status, shot.title if shot is not None else '尚未載入照片')
            return
        if shot is None:
            self.canvas.set_images(QImage(), QImage())
            self.stage_stack.setCurrentIndex(0)
            return
        self._open_photo(shot)

    def _open_photo(self, shot):
        """Show the photo that was chosen: at once when it is still loaded, else as soon as it is."""
        if self._is_missing(shot):
            self._show_missing(shot)
            return
        if shot.photo is not None and (shot.compare_photo is None
                                       or shot.decoded_options != (shot.raw, shot.negative)
                                       or shot.compare_options != _comparison_options((shot.raw, shot.negative))):
            # Only a real selection change may discard a stale cached source.
            shot.photo = None
            shot.compare_photo = None
            shot.analysis = None
            shot.decoded_options = None
        if shot.photo is not None:
            self._show_photo(shot)
            if self.status.text() == tr('解碼來源照片…'):         # (left by a photo that was only passed)
                self._message('來源照片已載入')
            return
        if not self.eyes.single:
            self._show_quick_look(shot)
        self._show_preview_progress(PreviewProgress('解碼來源照片…'))
        if shot in self.loading:
            return
        self._message('解碼來源照片…')
        # 3.3: photos that are flipped through are not developed one after the other: until 3.2 each of them was, and the one the
        # user stopped at came last (owner, 2027-01-02: some 20 s). The first is begun at once, the next when he stays on one.
        passed, self.passed_at = monotonic() - self.passed_at, monotonic()
        if passed < FLIPPING:
            self.load_waiting = shot
            self.loading.add(shot)
            self.load_timer.start(REST_ON_PHOTO)
        else:
            self._load_source(shot)

    def _no_longer_waiting(self):
        self.load_timer.stop()
        waiting, self.load_waiting = self.load_waiting, None
        if waiting is not None:
            self.loading.discard(waiting)

    def _load_chosen(self):
        self._no_longer_waiting()
        shot = self.current
        if (shot is not None and shot.photo is None and shot not in self.loading and not self.gallery_open
                and not self.closing and not self.closed and not self._is_missing(shot)):
            self._load_source(shot)

    def _give_up_loads(self, chosen):
        """Another photo was chosen: those that are still being developed for a look at them, or ahead of one, give way to it."""
        self._no_longer_waiting()
        for shot, stop in self.load_stops.items():
            if shot is chosen:
                stop.clear()                # (chosen again before it was given up)
            else:
                stop.set()

    def _first_look(self, shot):
        pixmap = self.quick_looks.get(shot.path)
        if pixmap is None and not shot.entry.icon().isNull():
            pixmap = shot.entry.icon().pixmap(QSize(168, 168))
        return pixmap

    def _show_quick_look(self, shot):
        """Show something at once: the camera's embedded preview (cached), else the thumbnail, while the
        real decode runs. Display only; editing waits for the decoded photo."""
        pixmap = self._first_look(shot)
        self.quick_look.show_image(pixmap, '載入中…')
        self.stage_stack.setCurrentWidget(self.quick_look)
        if shot.path in self.quick_looks or shot.path in self.quick_pending:
            return
        self.quick_pending.add(shot.path)
        path, passed = shot.path, []

        def read(_):
            if self.current is None or self.current.path != path:       # (3.3: not of one that was only passed)
                passed.append(True)
                return None
            return quick_preview(path, 1600)

        def complete(image, error):
            self.quick_pending.discard(path)
            if (passed and self.current is not None and self.current.path == path and self.current.photo is None
                    and self.stage_stack.currentWidget() is self.quick_look):
                self._show_quick_look(self.current)         # (it was passed, and is here again)
                return
            shown = (self.current is not None and self.current.path == path and self.current.photo is None
                     and self.stage_stack.currentWidget() is self.quick_look)
            refused = shown and path in self.unsupported and self.current not in self.loading
            if error or image is None:
                if refused:
                    self._show_unsupported(self.current)        # (there is no JPEG: not to be called one)
                return
            pixmap = QPixmap.fromImage(QImage(image.data, image.shape[1], image.shape[0], image.strides[0],
                                              QImage.Format.Format_RGB888).copy())
            self.quick_looks[path] = pixmap
            while len(self.quick_looks) > 24:
                self.quick_looks.pop(next(iter(self.quick_looks)))
            if refused:
                self._show_unsupported(self.current)
            elif shown:
                self.quick_look.show_image(pixmap, '載入中…')

        self._job(read, complete, busy=False, pool=self.quick_pool)

    def _show_unsupported(self, shot):
        """The camera's JPEG of a RAW this version cannot unpack, saying what it is and why."""
        title = self._unsupported_title(shot)
        if not self.eyes.single:            # (the eye view has the same JPEG)
            self.quick_look.show_image(self._first_look(shot), title, self.unsupported[shot.path])
            self.stage_stack.setCurrentWidget(self.quick_look)
        self.eyes.sync_controls()
        self._message(title)
        self._show_file_status(shot)

    def _unsupported_title(self, shot):
        there = self._first_look(shot) is not None or shot.path in self.quick_pending
        return CAMERA_JPEG_ONLY if there else CANNOT_OPEN

    def _prefetch_neighbours(self):
        """beta.2: once the current photo is ready, decode the next (then previous) photo in the background
        so stepping through a folder does not wait. One at a time; skipped while anything else loads."""
        if (self.closing or self.closed or self.gallery_open or self.current is None or self.loading
                or self.preview_running or self.batch_job is not None or self.export_job is not None
                or self.eyes.flipping() or os.environ.get('TONERELAY_PREFETCH', '1') == '0'):
            return
        try:
            row = self.photos.index(self.current)
        except ValueError:
            return
        for neighbour in (row + 1, row - 1):
            if 0 <= neighbour < len(self.photos):
                shot = self.photos[neighbour]
                if shot.photo is None and shot not in self.loading and shot not in self.load_failed:
                    self._load_source(shot)
                    return

    def _load_source(self, shot):
        prefetch = shot is not self.current
        self.loading.add(shot)
        stop = self.load_stops[shot] = Event()
        given_up = []
        needs_metadata = not shot.settings_ready
        raw, negative = shot.raw, shot.negative
        newer = {}                  # what a newer version put into the settings the file brings along
        stored_at = None            # when the catalog's settings were stored: is the .xmp beside the RAW later?
        beside = self._beside_on()  # (3.1: the file beside the photo counts, see beside.py; else it is only compared)
        if not beside and not needs_metadata and self.catalog is not None and shot.path not in self.sidecar_looked:
            self.sidecar_looked.add(shot.path)
            stored_at = self.catalog.saved_at.get(shot.path)

        found = []

        def going():
            if stop.is_set():
                given_up.append(True)
                raise CancelledError('已換到別張照片')

        def read(report):
            going()
            metadata = self._settings_brought(shot.path, newer) if needs_metadata else None
            outside = later_sidecar_settings(shot.path, stored_at)
            if beside:
                found.extend(self._look_beside([shot.path], 5.)[0])
            options = (metadata.raw, metadata.negative) if metadata is not None else (raw, negative)
            def decode(pair):
                began = monotonic()
                loaded = load_photo(shot.path, PREVIEW, raw_options=pair[0], negative=pair[1], keep_wide=True,
                                    progress=lambda *event: (going(), report(PreviewProgress(*event))))
                going()
                if loaded.is_raw:
                    _perf_develop('preview develop' + (' (ahead of the view)' if prefetch else ''), loaded.image,
                                  monotonic() - began)
                return loaded
            try:
                photo = decode(options)
            except UnsupportedRaw as reason:
                return reason
            original_options = _comparison_options(options)
            # A saved Kelvin edit must never become the comparison baseline.
            original = photo if original_options == options else decode(original_options)
            return photo, original, metadata, options, outside

        def loaded(result, error):
            self.loading.discard(shot)
            if self.load_stops.get(shot) is stop:
                del self.load_stops[shot]
            if given_up:
                if stored_at is not None:
                    self.sidecar_looked.discard(shot.path)      # (not compared yet)
                self._sidecars_found(found)
                if self.current is shot:
                    self._load_chosen()
                elif self.current is not None and self.current.photo is not None:
                    QTimer.singleShot(0, self._prefetch_neighbours)
                return
            self.load_failed.discard(shot)
            if isinstance(result, UnsupportedRaw):
                # Not a fault of the file, and nothing to click away: the camera's JPEG stays on the stage, and
                # under it why it cannot be edited.
                self.load_failed.add(shot)
                self.unsupported[shot.path] = str(result)
                shot.entry.setToolTip(tr(self.unsupported[shot.path]))
                if self.current is shot and not self.gallery_open:
                    self.preview_activity.hide()
                    self._show_unsupported(shot)
            elif error:
                self.load_failed.add(shot)
                self.unsupported.pop(shot.path, None)
                shot.entry.setToolTip(tr(error))
                if self.current is shot and not self.gallery_open:
                    if not self.eyes.single:
                        self.stage_stack.setCurrentIndex(0)
                    self._show_preview_progress(PreviewProgress('照片載入失敗'), active=False)
                    self._alert('無法開啟這張照片', error)
            else:
                self.unsupported.pop(shot.path, None)
                photo, original, metadata, options, outside = result
                if outside is not None and shot.settings_ready and not outside.says_the_same(EditSettings.from_edit(shot)):
                    self.sidecar_differs[shot] = outside
                if not shot.settings_ready:
                    if metadata is not None:
                        PhotoChange.apply(shot, **metadata.changes())
                        if newer:
                            self._tell_newer(shot)
                    shot.settings_ready = True
                    self._mark_edited(shot)
                self._sidecars_found(found)
                if (shot.raw, shot.negative) != options:
                    if self.current is shot and not self.gallery_open:
                        self._select(self.photos.index(shot))
                    return
                shot.photo = photo
                shot.compare_photo = original
                shot.compare_options = _comparison_options(options)
                shot.decoded_options = options
                self._note_lens(shot)
                self._cache_preview(shot)
                if not shot.drawn:              # (an edited photo keeps the thumbnail that shows its edits)
                    shot.entry.setIcon(thumbnail_icon(photo.image, 168))
                    shot.thumb_stamp = shot.edit_stamp
                    shot.thumb_look = False
                if self.current is shot and not self.gallery_open:
                    self._show_photo(shot)
                    self._message('來源照片已載入')
                    self._tell_rules(shot)
            self._sync()
            self._maybe_demo()
            if self.current is not shot:
                QTimer.singleShot(0, self._prefetch_neighbours)
        self._job(read, loaded, busy=not prefetch, progress=lambda event: self._show_preview_progress(event)
                  if self.current is shot and not self.gallery_open else None)

    def _show_photo(self, shot):
        self._cache_preview(shot)
        # Set the As Shot side only on selection. The edited side is separate,
        # including immediately after loading a previously saved Kelvin edit.
        original = shot.compare_photo
        assert original is not None
        self.canvas.set_images(photo_image(original.image), photo_image(shot.photo.image),
                               shot.photo.size)
        self.stage_stack.setCurrentWidget(self.eyes.view if self.eyes.single else self.canvas)
        self.eyes.photo_shown(shot)
        self._show_file_status(shot)
        self._refresh_mask()
        self._queue_preview(10)
        self._show_people()
        if self.pages.currentIndex() == 2:
            self._portrait_page_changed(self.portrait_tabs.checkedId())
        if shot.portrait.in_use:
            self._request_detection()
        self._maybe_demo()
        if self.tool_waiting is not None:
            QTimer.singleShot(0, self, lambda: self._take_up_waiting_tool(shot))    # (when the panel is in step too)
        if shot in self.sidecar_differs:
            QTimer.singleShot(0, self, lambda: self._tell_sidecar(shot))

    def _show_file_status(self, shot):
        if shot is None or shot.photo is None:
            refused = shot is not None and shot.path in self.unsupported and shot not in self.loading
            set_text(self.file_status, '正在載入來源照片' if shot in self.loading else
                     f'{shot.title}   ·   {tr(self._unsupported_title(shot))}' if refused else
                     shot.title if shot is not None and self.gallery_open else '尚未載入照片')     # (the grid opens none)
            set_tooltip(self.file_status, self.unsupported[shot.path] if refused else '')
            return
        w, h = shot.photo.size
        diag, note = shot.photo.diagnostics, shot.photo.camera_note
        engine = f'   ·   {diag.method}' if diag else ''
        if note:
            engine += '   ·   ' + tr(cameras.in_short(note))
        set_text(self.file_status, f'{shot.title}   ·   {w} × {h}   ·   {shot.path.suffix[1:].upper()}{engine}')
        set_tooltip(self.file_status, note or (diag.fallback if diag else ''))

    def _tell_sidecar(self, shot):
        """The .xmp beside this RAW was stored after the settings shown here and says something else (saved on
        another computer): said once a session, when the photo is shown, with the choice of which to keep."""
        if (self.closing or self.closed or self.current is not shot or self.gallery_open or shot.photo is None
                or self.batch_job is not None or self.export_job is not None):
            return                              # (said the next time the photo is shown)
        outside = self.sidecar_differs.pop(shot, None)
        if outside is None or outside.says_the_same(EditSettings.from_edit(shot)):
            return
        if self._ask_sidecar(shot):
            # (Another photo can be shown by now: a folder that was still being read is there. It got the settings.)
            self._let_go()
            self._commit_crop()
            self._invalidate_match(shot)
            change = PhotoChange.apply(shot, **outside.changes())
            if change is not None:
                self._record_edit('讀取 XMP 的設定', (change,))
                self._sync()
                if self.current is shot:
                    if shot.portrait.in_use:
                        self._request_detection()
                    if shot.photo is not None:
                        self._queue_preview(1)
                self._message('已改用 XMP 的設定，可復原。')
        else:
            self._keep_mine(shot)               # stored again, now: this .xmp is not asked about a second time

    def _ask_sidecar(self, shot):
        box = QMessageBox(QMessageBox.Icon.Question, '照片的 XMP 和這裡的編輯不同',
                          tr(f'「{shot.path.name}」旁邊的 XMP 是在這裡的編輯之後儲存的，內容不同。'), parent=self)
        box.setInformativeText('可能是在另一台電腦上修改後存的。目前顯示的是這台電腦上的編輯。')
        use = box.addButton('改用 XMP 的設定', QMessageBox.ButtonRole.AcceptRole)
        keep = box.addButton('保留這裡的編輯', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(keep)
        exec_localized(box)
        return box.clickedButton() is use

    def _read_external_settings(self, shot):
        """The settings of a photo that has not been opened yet (a batch, a paste, a selection of several)."""
        if not shot.settings_ready:
            newer = {}
            state = self._settings_brought(shot.path, newer)
            if state is not None:
                PhotoChange.apply(shot, **state.changes())
                if newer:
                    self._tell_newer(shot)
            shot.settings_ready = True
            self._opened_by_rules(shot)

    def _maybe_demo(self):
        if self.auto_demo_path and self.current and self.current.photo and self.reference and not self.reference_loading:
            if self.current.path == self.auto_demo_path and self.reference_file == ASSETS / 'demo_reference.jpg':
                self.auto_demo_path = None
                self.current.match_mode = 'aligned'
                self._sync()
                self._match()

    def _sync(self):
        shot = self.current
        ready = shot is not None and shot.photo is not None
        self._sync_crop()
        self.syncing = True
        wb = shot.photo.as_shot_wb if ready else None
        if wb is not None:
            approx = '約 ' if wb.estimated else ''
            set_text(self.as_shot_temp, f'拍攝時色溫（As Shot）：{approx}{wb.kelvin} K')
            set_text(self.as_shot_source, wb.source + ('；估算值，可能與 Lightroom 不同。' if wb.estimated
                                                     else '；相機記錄的色溫設定。'))
        else:
            set_text(self.as_shot_temp, '拍攝時色溫（As Shot）：—')
            set_text(self.as_shot_source, '載入 RAW 後顯示相機白平衡資料。' if not ready else
                                        ('此 RAW 無可用的色溫資料或相機色彩矩陣。' if shot.photo.is_raw else
                                         '此影像已顯影；不推測 RAW 拍攝色溫。'))
        # A true Kelvin control is only available when capture calibration is valid.
        adjustable = bool(wb is not None and wb.adjustable)
        self.kelvin_knob.setVisible(adjustable)
        self.grade_knobs['warmth'].setVisible(not adjustable)
        pending_unsupported = bool(ready and shot.photo.is_raw and shot.raw.wb_kelvin and not adjustable)
        self.kelvin_note.setVisible(adjustable or bool(wb is not None) or pending_unsupported)
        if adjustable:
            target = shot.raw.wb_kelvin or wb.kelvin
            low = min(2000, wb.kelvin, target)
            high = max(15000, wb.kelvin, target)
            with QSignalBlocker(self.kelvin_knob.slider), QSignalBlocker(self.kelvin_knob.box):
                self.kelvin_knob.slider.setRange(low, high)
                self.kelvin_knob.box.setRange(low, high)
                self.kelvin_knob.default = wb.kelvin
                self.kelvin_knob.set_value(target)
            note = '拖曳：快速色溫預覽（近似）；放開：RAW 精確重新顯影。' 
            if abs(shot.grade.warmth) > 1e-8:
                note += ' 已保留舊版暖度；第一次修改色溫時會移除舊暖度。'
            if shot.grade.neutral_balance != (1., 1., 1.) or abs(shot.grade.tint) > 1e-8:
                note += ' 滴管／色調仍屬額外顯影後校色。'
            set_text(self.kelvin_note, note)
        elif pending_unsupported:
            set_text(self.kelvin_note, '指定的 RAW 色溫無法套用；目前以拍攝白平衡顯影。請重設白平衡。')
        elif wb is not None:
            set_text(self.kelvin_note, '此 RAW 缺少有效色彩校準；只提供相對暖度調整。')
        else:
            set_text(self.kelvin_note, '')
        idle = self.export_job is None and self.batch_job is None
        ready_reference = self.reference is not None and not self.reference_loading
        self.mode_combo.setVisible(not isinstance(self.reference, (CubeLook, Template)))
        group_reference = isinstance(self.reference, ReferenceGroup)
        self.mode_combo.setEnabled(not group_reference)
        self.region_row.setEnabled(bool(ready))
        self.export_button.setEnabled(bool(ready) and idle)
        self.batch_export_button.setEnabled(bool(self.photos) and idle and not self.matching)
        self.match_button.setEnabled(bool(ready and ready_reference and idle and shot not in self.matching))
        self.match_batch_button.setEnabled(bool(self.photos and ready_reference and idle and not self.matching))
        self.detect_button.setEnabled(bool(ready) and shot not in self.detecting)
        self._sync_history()
        self._sync_photo_menu()
        analysis = shot.analysis if ready else None
        lower_legs, length = self._sync_shape_controls(shot, analysis)
        if shot:
            self.mode_combo.setCurrentIndex(self.mode_combo.findData('scene' if group_reference else shot.match_mode))
            shown = self._regions_shown(shot)
            for index, part in enumerate((None, *match_region.PARTS)):
                self.region_row.group.button(index).setChecked(part in shown or (not index and not shown))
            self.tone.set_value(shot.tone)
            self.chroma.set_value(shot.chroma)
            self.protect.set_value(shot.skin)
            guard = shot.match_guard
            with QSignalBlocker(self.guard_toggle):
                self.guard_toggle.setChecked(guard is not None)
            self.guard_box.setVisible(guard is not None)
            for name, knob in self.guard_knobs.items():
                knob.set_value(round(getattr(guard or ContentGuard(), name) * 100))
            missing = missing_models() if guard is not None and guard.spatial else ()
            set_text(self.guard_note, GUARD_TEXT['missing'].format(names=listed(missing)) if missing
                     else GUARD_TEXT['explain'])
            for field_name, knob in self.grade_knobs.items():
                knob.set_value(getattr(shot.grade, field_name) * 100)
            for field_name, knob in self.optical_knobs.items():
                knob.set_value(getattr(shot.optics, field_name) * 100)
            for field_name, knob in self.noise_knobs.items():
                knob.set_value(round(getattr(shot.raw, field_name) * 100))
            self.look_combo.setCurrentIndex(max(0, self.look_combo.findData(shot.raw.look)))
            seen = self._seen()
            for field_name, knob in self.retouch_knobs.items():
                knob.set_value(getattr(seen, field_name) * 100)
            self.portrait_v2_panel.display(seen.v2)
            self._sync_mixer()
        for block in self.fine_blocks:
            block.setEnabled(ready)
        applies = bool(ready and shot.photo.is_raw and shot.raw.engine == 'legacy')
        for knob in (*self.noise_knobs.values(), self.look_combo):
            knob.setEnabled(applies)
        self.adaptive_knob.setVisible(applies and shot.raw.look == 'adaptive')
        set_text(self.look_note, '' if applies or not ready else LOOK_NOT_RAW if not shot.photo.is_raw else LOOK_OTHER_ENGINE)
        self.look_note.setVisible(bool(ready and not applies))
        self.noise_note.setVisible(not applies)
        self.raw_denoise_row.setEnabled(applies)
        self.raw_denoise_row.refresh(shot.raw.ai_denoise if applies else 0.)
        self._sync_denoise_note()
        note = shot.photo.camera_note if ready else ''
        set_text(self.camera_note, note)
        self.camera_note.setVisible(bool(note))
        self._sync_lens_correction(shot, ready, applies)
        self._fill_profiles()
        self._sync_curve()
        self._sync_wheel()
        self._sync_points()
        self._sync_light_masks()
        self._sync_optics(ready)
        self._sync_film()
        if not ready:
            self._show_file_status(shot)
        self._sync_match_note()
        if shot in self.detecting:
            set_text(self.face_status, '正在偵測人像與可用的關節位置…')
        elif analysis is not None:
            count = len(analysis.faces)
            if self.portrait_tabs.checkedId() == 2 and analysis.pose_checked:
                if analysis.pose is None:
                    person = analysis.person is not None and np.mean(analysis.person >= .50) > .008
                    set_text(self.face_status, '已偵測人物。可用皮膚遮罩與筆刷，身形關節不足。' if count or person else
                                             '未找到清楚的人物，可使用局部筆刷。')
                elif not lower_legs:
                    set_text(self.face_status, '已找到主要人物。畫面中可辨識的膝蓋與小腿不足。')
                elif not length:
                    set_text(self.face_status, '可調小腿寬度。腿長需要同一側的髖部與可用腿段。')
                elif length[0].cropped:
                    set_text(self.face_status, '可調小腿寬度與可見腿長。裁切邊緣會保持固定。')
                else:
                    set_text(self.face_status, '已定位主要人物，可調整身形比例。')
            elif self.portrait_tabs.checkedId() == 1 and not count:
                # 2.8.0: every 五官比例 slider was grey on a photo without a detected face, and nothing said why.
                set_text(self.face_status, NO_FACE_NOTE)
            else:
                bare = skin_steps.faces_without_skin(analysis) if shot.portrait.method >= RETOUCH_METHOD else 0
                set_text(self.face_status, NO_FACE_NOTE if not count else f'已建立人物遮罩 · {count} 張臉' if not bare else
                         f'已建立人物遮罩 · {count} 張臉，其中 {bare} 張太小或被遮住，膚質滑桿不會作用')
        else:
            set_text(self.face_status, '尚未分析目前照片。')
        self._sync_method_note()
        self._sync_veins_note()
        self._sync_people()
        self._sync_templates()
        self.syncing = False
        self._portrait_v2_prepare()             # the V2 tab is open on this photo: analyse it now
        self._sync_workspace()
        self.removal.sync()
        self.eyes.sync()
        self.compare.sync()

    def _change_page(self, index):
        self._let_go()
        if self.focus_mode:
            self._set_focus_view(False)
        if not self.editor_action.isChecked():
            self.editor_action.setChecked(True)
            self._set_panel_preference('editor', True)
        if self.gallery_open and self.current:
            self._set_gallery(False)
        self.eyes.leave()                   # (a tool works on the photo, not on the camera's JPEG)
        film_was_visible = self.pages.currentIndex() == 3
        if index != 3 and film_was_visible:
            self._film_hover_end()
        if index == CROP_PAGE and self.pages.currentIndex() != CROP_PAGE:
            self.crop_return = self.pages.currentIndex()
        self.crop_page = index == CROP_PAGE      # (the crop tool opens on whatever photo is shown on its page)
        self._cancel_grade_tool()
        self.nav.button(index).setChecked(True)
        if index != 6:
            self.lens_panel.choose(None)
            if self.lens_panel.viz.isChecked():
                self.lens_panel.viz.setChecked(False)
                self._queue_preview(1)
        if index != 7:
            self.rays_panel.leave()
        self.pages.setCurrentIndex(index)
        self.mask_page.page_changed()
        self._sync_crop()
        self._sync_rail()
        self._portrait_page_changed(self.portrait_tabs.checkedId())
        self.removal.sync()
        self.canvas.update()
        self._refresh_grade_overlay()
        if index == 3:
            self.film_thumb_timer.start()
        if index == 3 and not self.film_dir_loaded:
            self.film_dir_loaded = True
            if os.path.isdir(self.film_dir):
                self._load_film_files(tuple(sorted(self.film_dir.iterdir())), keep_copy=False)
        if index == 3 or film_was_visible:
            self._queue_preview(1)

    def _style_portrait_v2_tab(self):
        """Portrait V2 is an opt-in research feature: its tab stays visible but greyed until the user accepts the
        research models' terms (owner decision 2026-12-18). Clicking the grey tab opens those terms."""
        button = self.portrait_tabs.button(4)
        on = portrait_v2.research_enabled()
        set_text(button, '人像 V2（研究）' if on else '人像 V2（研究・需同意授權）')
        button.setStyleSheet('' if on else 'color: palette(mid);')
        set_tooltip(button, '研究功能：已同意模型授權。' if on else
                    '研究功能，預設關閉。點選後會先顯示研究模型的授權；同意後才下載並啟用。')

    def _toggle_portrait_v2_research(self):
        """Owner shortcut and the panel's "turn off" button: switch the research feature without the dialog."""
        on = portrait_v2.set_research_flag(not portrait_v2.research_enabled())
        self._style_portrait_v2_tab()
        if not on and self.portrait_tabs.checkedId() == 4:
            self.portrait_tabs.button(0).click()
        set_text(self.status, '人像 V2（研究）已啟用：人像修飾 › 人像 V2。' if on else '人像 V2（研究）已關閉。')

    # ---- Portrait V2: what does not depend on the sliders is made ahead, what is slow follows the edit (2.5)
    def _portrait_v2_open(self):
        return (self.pages.currentIndex() == 2 and self.portrait_tabs.checkedId() == 4
                and portrait_v2.research_enabled())

    def _portrait_v2_prepare(self):
        """With the V2 tab open on a photo: analyse it and run the matting network now, on a worker, instead of
        inside the first settled preview after the first drag (when the user is waiting to see the edit)."""
        shot = self.current
        if (shot is None or shot.photo is None or self.gallery_open or self.closing or self.v2_preparing is not None
                or not (self._portrait_v2_open() or shot.portrait.v2.active)):
            return
        source, scope = shot.photo.image, shot.portrait.v2.scope
        try:
            if portrait_v2.missing() or portrait_v2.prepared(source, scope):
                return
        except Exception:       # noqa: BLE001 - a broken model store shows up when the tool is used
            return
        self.v2_preparing = source
        self.portrait_v2_panel.refresh()

        def work(_):
            return portrait_v2.prepare(source, scope)

        def complete(_, error):
            self.v2_preparing = None
            if self.closing:
                return
            if error:
                logging.getLogger(__name__).warning('Portrait V2 preparation failed: %s', error[:200])
            self.portrait_v2_panel.refresh()
            now = self.current
            if now is shot and shot.photo is not None and shot.photo.image is source:
                self._refresh_mask()
            elif not error:
                self._portrait_v2_prepare()          # the photo changed meanwhile
        self._job(work, complete, busy=False)

    def _portrait_v2_repair(self, shot):
        """The settled preview showed the edit over the smooth background estimate: repair what the edit reveals
        (LaMa, seconds per window) on a worker and render again when it is there."""
        waiting = self.preview_renderer.v2_waiting
        if waiting is None or self.v2_repairing or self.closing:
            return
        found, edit = waiting
        self.v2_repairing = True
        self.portrait_v2_panel.refresh()

        def work(_):
            return portrait_v2.repair_background(found, edit)

        def complete(_, error):
            self.v2_repairing = False
            if self.closing:
                return
            if error:
                logging.getLogger(__name__).warning('Portrait V2 background repair failed: %s', error[:200])
            self.portrait_v2_panel.refresh()
            now = self.current
            if now is not None and now.photo is not None and now.portrait.v2.active and not self.gallery_open:
                self._queue_preview()                # also picks up another edit's windows, if the user went on
        self._job(work, complete, busy=False)

    def _refresh_mask_v2(self, shot):
        """顯示遮罩 on the V2 tab: what V2 found (people, hair, skin, clothing, skeleton and face outline, stray
        hair), as the first-generation tool shows its own."""
        canvas = self.canvas
        canvas.show_mask = False
        canvas.pose_guides = ((), ())
        image = shot.photo.image
        found = portrait_v2.analysis_for(image, compute=False)
        if found is None:
            self._portrait_v2_prepare()
            canvas.update()
            return
        layer = portrait_v2.mask_layer(found, self.retouch_mask_picker.currentData(), image.shape[:2],
                                       shot.portrait.v2.scope, frame=image)
        if layer is not None and layer[0] == 'guides':
            canvas.pose_guides = layer[1], layer[2]
        elif layer is not None:
            h, w = image.shape[:2]
            color, opacity = {'body': ((168, 183, 246), 125), 'hair': ((190, 140, 255), 135),
                              'skin': ((74, 219, 196), 108), 'clothes': ((241, 174, 101), 130),
                              'flyaway': ((250, 174, 94), 195)}[self.retouch_mask_picker.currentData()]
            pixels = np.zeros((h, w, 4), np.uint8)
            pixels[..., :3] = color
            pixels[..., 3] = (np.clip(layer[1], 0, 1) * opacity).astype(np.uint8)
            canvas.mask = canvas.effect_mask = QPixmap.fromImage(
                QImage(pixels.data, w, h, pixels.strides[0], QImage.Format.Format_RGBA8888).copy())
            canvas.show_mask = True
        canvas.update()

    V1_MASKS = (('皮膚', 'skin'), ('待去雜毛', 'flyaway'), ('人物', 'body'), ('骨架與塑形定位', 'pose'),
                ('衣物保護區', 'clothes'))

    def _fill_mask_picker(self, v2):
        """The mask list is the open tab's: the first-generation tool's five, or what V2 analyses."""
        entries = tuple((name, key) for key, name in portrait_v2.MASKS) if v2 else self.V1_MASKS
        picker = self.retouch_mask_picker
        if [picker.itemData(i) for i in range(picker.count())] == [key for _, key in entries] and (
                picker.property('v2') == v2):
            return
        chosen = picker.currentData()
        with QSignalBlocker(picker):
            picker.clear()
            for name, key in entries:
                picker.addItem(name, key)
            picker.setProperty('v2', v2)
            localize(picker)
            index = picker.findData(chosen if not v2 or chosen != 'skin' else 'body')
            picker.setCurrentIndex(max(0, index if index >= 0 else picker.findData('body')))

    def _portrait_page_changed(self, index):
        if index == 4 and not portrait_v2.research_enabled():
            if not self.portrait_v2_panel.request_consent():
                self.portrait_tabs.button(self._portrait_last_page).setChecked(True)
                return
            portrait_v2.set_research_flag(True)
            self._style_portrait_v2_tab()
            QTimer.singleShot(0, self.portrait_v2_panel.start_download)
        self._portrait_last_page = index
        for row, block in enumerate(self.portrait_blocks):
            block.setVisible(row == index)
        self._fill_mask_picker(index == 4)
        self._brush_selected()
        self._refresh_mask()
        if self.pages.currentIndex() == 2 and index != 4 and (index in (1, 2) or self.mask_toggle.isChecked()):
            self._request_detection(body=self._portrait_wants_pose())
        self._sync()
        self._portrait_v2_prepare()

    def _portrait_wants_pose(self):
        return self.pages.currentIndex() == 2 and (
            self.portrait_tabs.checkedId() == 2 or (
                self.mask_toggle.isChecked() and self.retouch_mask_picker.currentData() in ('body', 'pose', 'clothes')))

    def _sync_shape_controls(self, shot, analysis):
        face = analysis is not None and bool(len(analysis.faces))
        pose = analysis.pose if analysis is not None else None
        can_shoulder = pose is not None and pose.visible(11, 12)
        can_hip = pose is not None and pose.visible(23, 24)
        lower = lower_leg_segments(pose)
        length = length_legs(lower)
        torso = can_shoulder and can_hip
        availability = {
            **dict.fromkeys((name for name, _ in FACE_CONTROLS), face),
            **dict.fromkeys(('head',), face),
            **dict.fromkeys(('neck','neck_length','shoulders','shoulder_line'), can_shoulder),
            **dict.fromkeys(('body','torso','contour','waist','waist_length','hips','hip_lift'), torso),
            'bust_width': chest_available(pose),
            'bust': chest_available(pose) and not facing_away(pose),
            'height': bool(length and not length[0].cropped),
            'legs': bool(length),
            'arms': pose is not None and any(pose.visible(*pair) for pair in ((11,13),(13,15),(12,14),(14,16))),
            'thighs': pose is not None and any(pose.visible(*pair) for pair in ((23,25),(24,26))),
            'calves': bool(lower),
        }
        protect = shot.portrait.shape.protect_clothes if shot else True
        held = self._clothes_held(shot, analysis) if protect else ()
        shape = self._seen().shape if shot else Reshape()
        for name, knob in self.shape_knobs.items():
            knob.setEnabled(availability[name])
            knob.set_value(getattr(shape, name) * 100)
            set_tooltip(knob, CLOTHES_HELD_TIP if name in held else
                        BACK_VIEW_TIP if name == 'bust' and facing_away(pose) else '')
        self.clothes_protection.setEnabled(shot is not None)
        self.clothes_protection.setChecked(protect)
        names = [title for name, title in BODY_CONTROLS if name in held and availability.get(name)]
        set_text(self.clothes_note, CLOTHES_HELD_NOTE.format(names=listed(tr(name) for name in names)) if names else '')
        self.clothes_note.setVisible(bool(names))
        self.clothes_off.setVisible(bool(names))
        self.clothes_held_now = held
        return lower, length

    def _clothes_held(self, shot, analysis):
        """Leg sliders the garment protection freezes on this photo (cached per analysis)."""
        if shot is None or analysis is None or analysis.pose is None or shot.photo is None:
            return ()
        cached = getattr(self, '_held_cache', None)
        if cached is not None and cached[0] is analysis:
            return cached[1]
        try:
            held = clothes_held(shot.photo.image.shape[:2], analysis.pose, analysis.segments)
        except Exception:                   # noqa: BLE001 - a hint only; never block editing
            held = ()
        self._held_cache = analysis, held
        return held

    def _set_view(self, index):
        self.canvas.mode = ('before', 'split', 'after')[index]
        if index == 1:
            self.canvas.show_split()
        self.modes.button(index).setChecked(True)       # (the key \ showed the original with 效果 lit)
        self.canvas.update()
        self._sync_view_switch()

    def _zoom_changed(self, scale):
        if not hasattr(self, 'zoom_text'):
            return
        set_text(self.zoom_text, '適合視窗' if scale == 1 and not self.canvas.one_to_one
                              else f'{self.canvas.native_scale():.0%}')
        if (self.stage_stack.currentWidget() is self.canvas and self.current
                and self.current not in self.detecting and self.drag_edit is None
                and self.last_preview == self.preview_revision and not self.preview_failed):
            if not self._queue_detail():
                self._show_preview_ready()

    def _show_preview_progress(self, event, *, active=True, detail=False):
        if self.gallery_open:
            return
        stage = '原尺寸 · ' + event.stage if detail else event.stage
        text = stage
        if event.total:
            text += f' {event.completed} / {event.total}'
            key = self.preview_revision, detail, stage, event.total
            if self.stage_clock is None or self.stage_clock[0] != key or event.completed == 0:
                self.stage_clock = key, monotonic(), event.completed
            _, began, initial = self.stage_clock
            count = event.completed - initial
            if count > 0 and event.completed < event.total:
                remain = (monotonic() - began) * (event.total - event.completed) / count
                if remain >= 1:
                    text += f' · 本階段約剩 {round(remain)} 秒'
        set_text(self.preview_caption, text)
        self.preview_bar.setRange(0, event.total)
        if event.total:
            self.preview_bar.setValue(event.completed)
        self.preview_bar.setVisible(active)
        self.stop_preview.setVisible(active and (self.preview_abort is not None or self.detail_abort is not None))
        self.retry_preview.setVisible(not active and (self.preview_failed or self.detail_failed))
        self.preview_activity.show()

    def _cancel_running_preview(self):
        for abort in (self.preview_abort, self.detail_abort, self.rays_stop, self.parts_stop):
            if abort is not None:
                abort.set()

    def _cancel_preview_work(self):
        self._cancel_running_preview()
        self._show_preview_progress(PreviewProgress('等待目前運算停止…'))
        self.stop_preview.hide()

    def _show_preview_ready(self):
        self._sync_veins_note()
        QTimer.singleShot(250, self._prefetch_neighbours)
        self.warm_timer.start(WARM_DELAY)
        detail = self.canvas.needs_detail() and self._detail_full()
        text = ('原尺寸預覽失敗' if self.detail_failed else '原尺寸預覽完成') if detail else '預覽處理完成'
        shot = self.current
        if shot is not None and shot.photo is not None and shot.photo.ai_missing:
            # 2.8: said where the eye is, not only under the slider: this picture is without the noise reduction.
            text += ' · AI RAW 降噪未套用（模型未安裝）'
        for note in self._skipped_notes():
            # 3.0: this picture is without an effect whose model is missing or cannot run; said where the eye is.
            text += ' · 未套用 · ' + note
        if shot is not None and any(set(mask.ai_kinds) & self.display_ai_mattes.get('_lost', frozenset())
                                    for mask in shot.optics.masks if mask.active):
            # 3.0 (owner): a mask of this photo was made by the coarser network; the fine model is damaged or gone.
            text += ' · ⚠️ AI 遮罩改用較粗略的模型（精細主體模型損壞或遺失，請到模型庫修復）'
        self._show_preview_progress(PreviewProgress(text), active=False)

    def _skipped_notes(self):
        """What the settled preview left out because a model is not installed or could not run
        (`PreviewRenderer.render`: `mattes['_skipped']`), one sentence each."""
        skipped = self.display_ai_mattes.get('_skipped') or {}
        notes = []
        if 'relight' in skipped:
            notes.append('AI 打光：' + skipped['relight'][:120])
        if 'repair' in skipped:
            notes.append('AI 移除：' + skipped['repair'][:120])
        if 'sky' in skipped or self.display_ai_mattes.get('_sky_note'):
            notes.append('換天空：' + (skipped.get('sky') or self.display_ai_mattes['_sky_note'])[:120])
        if 'scene_effects' in skipped:
            notes.append('場景特效：' + skipped['scene_effects'][:120])
        if 'parts' in skipped:
            notes.append('部位追色：' + skipped['parts'][:120])
        if 'lens' in skipped:
            why = skipped['lens'][:120]
            notes.append(why if why.startswith('鏡頭模糊') else '鏡頭模糊：' + why)
        shot = self.current
        if '_skipped' in self.display_ai_mattes and shot is not None:
            # An AI mask without its selection had no effect and only its own panel said why.
            failed = self.display_ai_mattes.get('_failed', {})
            for kind in dict.fromkeys(kind for mask in shot.optics.masks if mask.active for kind in mask.ai_kinds):
                if self.display_ai_mattes.get(kind) is not None:
                    continue
                made_by = {'background': 'subject', 'depth_far': 'depth_near'}.get(kind, kind)
                why = (failed.get(made_by, '')[:120]
                       or ('需要下載 Depth Anything V2 Small' if kind in DEPTH_KINDS and not depth_ready() else
                           '需要下載 EoMT Small' if kind in SCENE_KINDS[1:] and scene.model_file() is None else ''))
                if why:
                    notes.append(f'{AI_MASK_LABELS[kind]}遮罩：{why}')
        return notes

    def _preview_event(self, shot, revision, event, *, detail=False):
        if (self.current is shot and revision == self.preview_revision and self.drag_edit is None
                and shot not in self.detecting and (not detail or self.canvas.needs_detail())):
            self._show_preview_progress(event, detail=detail and self._detail_full())

    def _detail_full(self):
        """Whether the sharp frame of this view is (or will be) the full-size one, for the status wording."""
        shot = self.current
        return (self.detail_level == 'full' and self.detail_source is not None) or (
            shot is not None and shot.photo is not None and self._needs_full(shot))

    def _queue_detail(self):
        pending = (not self.closing and not self.gallery_open and self.current is not None
                and self.stage_stack.currentWidget() is self.canvas
                and self.drag_edit is None and self.canvas.needs_detail()
                and self.current not in self.detecting and not self.preview_failed
                and self.last_preview == self.preview_revision
                and (self.detail_revision != self.preview_revision or self._detail_short()))
        if pending and self.detail_target != (self.current, self.preview_revision):
            if self.detail_target is None and not self.detail_timer.isActive():
                self.detail_timer.start(115)
            self._show_preview_progress(PreviewProgress('等待原尺寸渲染…' if self._detail_full()
                                                        else '等待預覽渲染…'))
        return pending

    def _needs_full(self, shot):
        """Whether the view shows more of the photo than its half-size frame holds (or there is none)."""
        photo, compare = shot.photo, shot.compare_photo
        if photo is None or photo.wide_shape is None or (compare is not None and compare.wide_shape is None):
            return True
        return self.canvas.exceeds(photo.wide_shape, WIDE_VIEW)

    def _detail_short(self):
        """The sharp view is drawn from the half-size frame and now shows more than that frame holds."""
        shot = self.current
        return (self.detail_level == 'wide' and shot is not None and shot.photo is not None
                and self.detail_block != (shot, self.preview_revision) and self._needs_full(shot))

    def _full_frame(self, shot, options):
        """The shared full-size frame of the photo on screen for these develop options (interface thread)."""
        wanted = {(shot.path, pair) for pair in ((shot.raw, shot.negative),
                                                 _comparison_options((shot.raw, shot.negative)))}
        self.full_frames = {key: frame for key, frame in self.full_frames.items() if key in wanted}
        return self.full_frames.setdefault((shot.path, options), FullFrame(shot.path, options))

    def _warm_full(self):
        """Develop the resting photo at full size in the background, so that zooming in does not wait for it.

        Only for a photo whose sharp view comes from the half-size frame: before 2.5 a HiDPI view developed
        every opened photo at full size at once, so this is that work, later and only for photos that stay."""
        shot = self.current
        if (not self.warm_full or self.closing or self.gallery_open or shot is None or shot.photo is None
                or shot.photo.wide_shape is None or self.stage_stack.currentWidget() is not self.canvas):
            return
        options = shot.raw, shot.negative
        frames = [self._full_frame(shot, pair) for pair in dict.fromkeys((options, _comparison_options(options)))]
        frames = [frame for frame in frames if frame.pixels is None]
        if not frames or self.warming:
            return                              # done, or under way (its end looks again)
        width, height = shot.photo.size
        free = recent_bytes()
        if (shot in self.loading or shot.decoded_options != options or self.drag_edit is not None
                or self.batch_job is not None or self.export_job is not None or self.preview_running
                or self.detail_target is not None):
            self.warm_timer.start(WARM_DELAY)   # busy now: look again when it has been quiet for a while
            return
        # LibRaw's working frames plus the result: about four RGB16 frames (40 MP: about 1 GB), and some room.
        if free is not None and free < width * height * 6 * 4 + 2**29:
            _perf(f'warm-up put off: {free / 2**20:.0f} MB of memory available, '
                  f'{(width * height * 6 * 4 + 2**29) / 2**20:.0f} MB wanted')
            self.warm_timer.start(WARM_DELAY * 8)   # the frame and the decoder's memory would not fit easily now
            return
        self.warming = True

        def work(_):
            began = monotonic()
            for frame in frames:
                frame.get()
            _perf(f'warm-up: {len(frames)} full-size frame(s) of {width}x{height} in {monotonic() - began:.2f} s; '
                  f'X-Trans passes {xtrans_passes()}')

        def done(_, error):
            self.warming = False
            if error:
                logging.warning('Full-size warm-up failed: %s', error[:200])
            elif not self.closing:
                self.warm_timer.start(WARM_DELAY)       # the photo may have changed meanwhile: look again

        self._job(work, done, busy=False, pool=self.warm_pool)

    def _start_detail(self):
        shot = self.current
        if (self.detail_target is not None or self.preview_running or self.closing or self.gallery_open
                or self.drag_edit is not None or shot is None or shot.photo is None or shot in self.detecting
                or not self.canvas.needs_detail() or self.last_preview != self.preview_revision or self.preview_failed):
            return
        revision = self.preview_revision
        if self.detail_revision == revision and not self._detail_short():
            return
        self.detail_target = shot, revision
        snapshot = self._render_snapshot(shot)[1:]
        lens_view = self.lens_panel.view_mode()
        frame_shape = shot.photo.size[::-1]
        options = shot.raw, shot.negative
        original_options = _comparison_options(options)
        # Two levels of sharp frame (2.5). 'wide': the half-size frame the preview decode made, enough while the
        # view shows at most WIDE_VIEW of its pixels (a HiDPI fit view) and no second develop. 'full': the photo
        # developed at full size, shared with the warm-up. A photo that has reached 'full' stays there.
        level = ('full' if (self.detail_level == 'full' and self.detail_source is not None) or self._needs_full(shot)
                 else 'wide')
        same = level == self.detail_level
        source = self.detail_source if same else None
        original = (self.canvas.detail_before.pixels
                    if same and self.canvas.detail_before is not None else None)
        renderer = (self.detail_renderer if same and self.detail_renderer is not None
                    else PreviewRenderer(scopes=False, defer_v2=True, keep_going=True, rays_final=True))
        if same:
            self.detail_renderer = renderer
        abort = self.detail_abort = Event()
        view = self.canvas.view()
        make_before = original is None
        photo, compare = shot.photo, shot.compare_photo
        wide = photo.wide, (compare.wide if compare is not None else None)
        frames = ({pair: self._full_frame(shot, pair) for pair in (options, original_options)}
                  if level == 'full' else {})

        ready = level == 'full' and frames[options].pixels is not None

        def work(report):
            def stage(event):
                if abort.is_set():
                    raise CancelledError('已取消預覽')
                report(event)
            regained = None
            began = monotonic()
            if level == 'full':
                def decode(pair):
                    stage(PreviewProgress('解碼來源照片…'))
                    return frames[pair].get(lambda *event: stage(PreviewProgress(*event)))
            else:
                def decode(pair):
                    # A photo that left the newest three gave its half-size frame back: one preview decode
                    # (not a full-size one) brings it again.
                    nonlocal regained
                    held = wide[0] if pair == options else wide[1]
                    if held is not None:
                        return held
                    stage(PreviewProgress('解碼來源照片…'))
                    again = load_photo(shot.path, PREVIEW, raw_options=pair[0], negative=pair[1], keep_wide=True,
                                       progress=lambda *event: stage(PreviewProgress(*event))).wide
                    if again is None:
                        raise ValueError('Half-size frame unavailable')
                    regained = {**(regained or {}), pair: again}
                    return again
            native = (source if source is not None else original
                      if original is not None and original_options == options else decode(options))
            if original is not None:
                before = original
            else:
                before = native if original_options == options else decode(original_options)
            developed = monotonic()
            # `origin`: per-photo analyses (Portrait V2) made for the preview serve this frame of the same photo.
            pixels, _, _, _, mattes = renderer.render(native, *snapshot, frame_shape=frame_shape, progress=stage,
                                                      lens_view=lens_view, lens_path=shot.file, origin=shot.photo.image)
            if abort.is_set():
                raise CancelledError('已取消預覽')
            rendered = monotonic()
            # Cut the tiles for the view the job started with here, off the interface thread: the sharp frame
            # then replaces the interactive one in a single paint instead of after a soft intermediate.
            before_detail = DetailImage(before) if make_before else None
            after_detail = before_detail if (pixels is before and before_detail is not None) else (
                DetailImage(pixels) if pixels is not before else None)
            for detail in (before_detail, after_detail):
                if detail is not None:
                    detail.prepare(*view)
            _perf(f'sharp view ({level}, {frame_shape[1]}x{frame_shape[0]}{", same frame as before" if same else ""}): '
                  f'frame {"was ready" if ready else "not ready"}, develop {developed - began:.2f} s, '
                  f'render {rendered - developed:.2f} s, tiles {monotonic() - rendered:.2f} s; '
                  f'X-Trans passes {xtrans_passes()}')
            return native, before_detail, after_detail, (renderer.base, mattes), regained

        def complete(output, error):
            self.detail_target = None
            self.detail_abort = None
            if (self.current is shot and not self.gallery_open
                    and revision == self.preview_revision and options == (shot.raw, shot.negative)):
                if not error and not abort.is_set():
                    self.detail_source, before, edited, self.detail_mattes, regained = output
                    self.detail_level, self.detail_renderer = level, renderer
                    for pair, pixels in (regained or {}).items():
                        for held, mine in ((photo, options), (compare, original_options)):
                            if held is not None and mine == pair and held.wide is None:
                                held.wide = pixels
                    if make_before and before is not None:
                        self.canvas.detail_before = before
                    # `edited` None: the edit leaves the frame untouched, so both sides share one image.
                    self.canvas.detail_after = edited if edited is not None else self.canvas.detail_before
                    self.canvas.update()
                self.detail_revision = revision
                self.detail_failed = bool(error)
                if (error or abort.is_set()) and not same:
                    self.detail_block = shot, revision      # do not start the same step up again by itself
                if error:
                    self._message('全解析預覽無法載入 · ' + error[:100])
                if abort.is_set():
                    self._show_preview_progress(PreviewProgress('已取消原尺寸預覽'), active=False)
                else:
                    self._show_preview_ready()
                    self._portrait_v2_repair(shot)           # the sharp frame is up: now the background repair
            self._queue_detail()

        self._job(work, complete, busy=False, pool=self.detail_pool,
                  progress=lambda event: self._preview_event(shot, revision, event, detail=True))

    def _match_mode_changed(self):
        if self.current and not self.syncing:
            self.current.match_mode = self.mode_combo.currentData()
            self._invalidate_match(self.current)
            self._sync()

    def _invalidate_match(self, shot):
        shot.match_revision += 1
        self.matching.pop(shot, None)

    def _sync_match_note(self):
        """The sentence under 分析並追色: what state the photo's match is in and, for a fitted match, how much it
        changes the photo and which control makes it stronger (match_report)."""
        shot = self.current
        ready = shot is not None and shot.photo is not None
        ref_is_lut = isinstance(self.reference, CubeLook)
        problem = self._same_scene_problem(shot) if ready else None
        if problem is not None and shot not in self.matching:
            set_text(self.match_note, same_scene.PROBLEM_TEXT[problem])
        elif not ready or not (self.reference or shot.match):
            set_text(self.match_note, '先載入來源與參考照片。')
        elif shot in self.matching:
            set_text(self.match_note, '正在分析參考色調…')
        elif (text := self._template_note(shot)) is not None:
            set_text(self.match_note, text)
        elif shot.match and shot.match_regions and not self._match_outdated(shot):
            set_text(self.match_note, self._fit_note(shot))
        elif (shot.match_p1 is not None and shot.reference_epoch == self.reference_epoch
              and not (shot.match_p1['status'] == 'cross-scene' and shot.match)):
            # (a record that only says "not the same photo" leaves the ordinary match: its amount is what to tell)
            set_text(self.match_note, self._same_scene_note(shot.match_p1))
        elif shot.match and self.reference and shot.reference_epoch != self.reference_epoch:
            set_text(self.match_note, '目前仍用上一組追色。可用新的參考照重新分析。')
        elif (shot.match and self.reference and not ref_is_lut and self._template() is None
              and shot.fitted_mode != ('scene' if isinstance(self.reference, ReferenceGroup) else shot.match_mode)):
            # (several references are always fitted cross-scene, whatever mode the photo had before: 2.8.0 then
            # asked to fit again for ever, and the button answered that the match was already applied)
            set_text(self.match_note, '按「分析並追色」重新擬合。')
        elif shot.match:
            set_text(self.match_note, self._fit_note(shot))
        else:
            fallback = '依目前 LUT 套用顏色。' if ref_is_lut else '按「分析並追色」開始。'
            set_text(self.match_note, fallback)

    def _match_outdated(self, shot):
        """Whether the loaded reference, or the mode, is another one than the photo's match was made with."""
        ref = self.reference
        return ref is not None and (shot.reference_epoch != self.reference_epoch or not isinstance(ref, (CubeLook, Template))
                                    and shot.fitted_mode != ('scene' if isinstance(ref, ReferenceGroup) else shot.match_mode))

    def _region_clicked(self, index):
        """整張, or one of the parts of the person on or off. A match that is there follows at once: it is fitted for the
        parts too when it was only fitted for the whole photo."""
        shot = self.current
        if shot is None or self.syncing:
            return
        chosen = self._region_choice(shot, index)
        if chosen is not None and self._change_photo('追色範圍', match_regions=chosen):
            self._fit_parts(self.undo_history[-1])
            self._queue_preview(1)
            if shot.match is not None and shot not in self.matching:
                self._message(self._fit_note(shot))
        self._sync()

    def _parts_of_reference(self):
        """Gives the parts of the loaded reference on a worker, found once."""
        epoch, ref, known = self.reference_epoch, self.reference, self.reference_parts

        def parts():
            found = known.get(epoch)
            if found is None:
                group = isinstance(ref, ReferenceGroup)
                images = tuple(load_photo(path, PREVIEW).image for path in ref.paths) if group else (ref.image,)
                found = match_region.Reference(images, ref.weights if group else None)
                known.clear()
                known[epoch] = found
            return found
        return parts

    def _fit_parts(self, step):
        """Fit the photo's match for the parts of the person as well, from the reference it was made with. The parts have
        the match of the whole photo until that is done, and keep it when that reference is not loaded any more.
        `step`: the step in the history that chose the parts; the fit becomes part of it."""
        shot = self.current
        whole = shot.match
        if (whole is None or whole.lut is not None or whole.parts is not None or not shot.match_regions
                or self.reference is None or self.reference_loading or self._match_outdated(shot)
                or isinstance(self.reference, CubeLook) or shot in self.matching or self.batch_job is not None
                or shot.decoded_options != (shot.raw, shot.negative)):
            return
        request = self.matching[shot] = MatchRequest(self.reference_epoch, None, step)
        revision, mode, where = shot.match_revision, shot.fitted_mode, self._parts_of_reference()
        content = shot.photo.image, *self._render_snapshot(shot)[3:6]           # (as the preview has them: found once)

        def completed(fitted, error):
            if self.matching.get(shot) is not request:
                return
            del self.matching[shot]
            if revision == shot.match_revision and shot.match is whole:
                if error:
                    if self.current is shot:
                        self._alert('無法擬合參考色調', error)
                else:
                    self._finish_drag_edit()
                    change = PhotoChange.apply(shot, match=fitted)
                    mine = next((c for entry in self.undo_history if entry is step for c in entry.changes if c.shot is shot), None)
                    if mine is None:
                        self._record_edit('追色範圍', (change,))
                    else:
                        mine.before.setdefault('match', whole)
                        mine.after['match'] = fitted
                        self._mark_saved((shot,))
                    if self.current is shot:
                        self._queue_preview(1)
                        self._message(self._fit_note(shot))
            self._sync()
        who = match_region.who(shot.match_regions)
        self._job(self._template_refit(shot) or (lambda _: match_region.fit(
            whole, match_region.on_photo(*content, strict=False).of(who), where(), mode)), completed)

    def _same_scene_toggled(self, checked):
        self.settings.setValue('color_same_scene', bool(checked))
        self._sync()

    def _file_digest(self, path):
        try:
            key = (path, file_signature(path))
        except OSError:
            return None
        digest = self.file_digests.get(key)
        if digest is None:
            try:
                digest = self.file_digests[key] = same_scene.file_sha256(path)
            except OSError:
                return None
        return digest

    def _file_digest_soon(self, path):
        """The digest if it is known; otherwise None, and it is worked out on a worker: reading a RAW whole held the
        window for a third of a second, on a network drive for much longer."""
        try:
            key = (path, file_signature(path))
        except OSError:
            return None
        if key in self.file_digests:
            return self.file_digests[key]
        if key not in self.digests_asked:
            self.digests_asked.add(key)

            def known(_digest, _error):
                shot = self.current
                if shot is not None and shot.file == path and self._same_scene_problem(shot):
                    self._sync()
                    self._queue_preview()
            self._job(lambda _: self._file_digest(path), known, busy=False)
        return None

    def _same_scene_problem(self, shot):
        """Until the original has been read once (_file_digest_soon) its size and time, which the catalog compares,
        stand for it; exports read it on their worker (_with_checked_match)."""
        record = shot.match_p1
        if record is None or record.get('status') != 'same-scene-paired':
            return None
        return same_scene.problem(record, shot.match, file_sha=self._file_digest_soon(shot.file),
                                  decode=same_scene.decode_digest(shot.raw, shot.negative))

    def _effective_match(self, shot):
        """The match to render: a same-scene record that no longer fits the original is refused."""
        return None if self._same_scene_problem(shot) else shot.match

    def _with_checked_match(self, photo):
        """A batch's photo with that refusal, on the batch's worker: the check reads the whole original for its
        SHA-256, and for a hundred RAW files the interface thread stood still until all of them were read."""
        record = photo.match_p1
        if record is None or record.get('status') != 'same-scene-paired':
            return photo
        problem = same_scene.problem(record, photo.match, file_sha=self._file_digest(photo.source),
                                     decode=same_scene.decode_digest(photo.raw, photo.negative))
        return replace(photo, match=None, match_p1=None) if problem else photo

    @staticmethod
    def _same_scene_note(record):
        status = record['status']
        if status == 'identity':
            return '參考與原圖是同一張照片且沒有調色，沒有可追的風格，照片未改色。'
        if status == 'cross-scene':
            return '不是同一張照片，已改用一般追色。'
        # (its measures - ECC, noise, residual - are in the record; the sentence is for the user)
        if 'cross-scene-ignored' in record['reasons']:
            return '參考是同一張照片，已精準套用它的色調；其他場景的參考沒有使用。'
        return '參考是同一張照片，已精準套用它的色調。可拖曳分割線比較。'

    def _match(self):
        shot, ref = self.current, self.reference
        if not (shot and shot.photo and ref) or shot in self.matching or self.reference_loading or self.batch_job is not None:
            return
        if shot.decoded_options != (shot.raw, shot.negative):
            # The photo is being developed again (a new white balance, another develop setting): the button is
            # lit, and 2.8.0 did nothing at all when it was pressed.
            self._message(REDEVELOPING_NOTE)
            return
        if self._template() is not None:
            self._apply_template()
            return
        epoch = self.reference_epoch
        mode = 'scene' if isinstance(ref, ReferenceGroup) else shot.match_mode
        precise = self.same_scene_toggle.isChecked() and not isinstance(ref, CubeLook)
        fitted = (shot.match is not None or shot.match_p1 is not None)
        regions = shot.match_regions
        unfitted = regions and shot.match is not None and shot.match.lut is None and shot.match.parts is None
        if (fitted and shot.reference_epoch == epoch and shot.fitted_mode == mode and not unfitted
                and (shot.match_p1 is not None) == precise):
            self._message('這張照片已套用目前的參考色調。')
            return
        self._finish_drag_edit()
        revision = shot.match_revision
        source = shot.photo.image
        source_path, decode = shot.file, same_scene.decode_digest(shot.raw, shot.negative)
        settings = (shot.tone / 100, shot.chroma / 100, shot.skin / 100)
        normalize_lut = isinstance(ref, CubeLook) and (shot.match is None or shot.match.lut is not ref)
        request = MatchRequest(epoch, self.undo_history[-1] if self.undo_history else None)
        alternatives = self.fit_alternatives
        where, content = self._parts_of_reference(), (source, *self._render_snapshot(shot)[3:6])
        self.matching[shot] = request
        self._sync()
        def completed(result, error):
            if self.matching.get(shot) is not request:
                return
            del self.matching[shot]
            if epoch == self.reference_epoch and revision == shot.match_revision:
                if error:
                    if self.current is shot:
                        self._alert('無法擬合參考色調', error)
                else:
                    self._finish_drag_edit()
                    match, record = result
                    strength = dict(tone=100, chroma=100, skin=0) if normalize_lut else {}
                    title = '套用 LUT' if isinstance(ref, CubeLook) else '參考追色'
                    if record is not None and record['status'] != 'cross-scene':
                        # Same photo: the paired cube is the whole look; identity keeps the original.
                        strength = dict(tone=100, chroma=100, skin=0) if match is not None else {}
                        title = '同場景追色'
                    change = PhotoChange.apply(shot, match=match, match_p1=record, reference_epoch=epoch,
                                               fitted_mode=mode, **strength)
                    if change is not None:
                        self._record_edit(title, (change,))
                    if self.current is shot:
                        if change is not None:
                            self._fit_parts(self.undo_history[-1])      # (parts chosen while it was being fitted)
                        self._queue_preview(1)
                        self._message(self._same_scene_note(record)
                                      if record is not None and record['status'] != 'cross-scene'
                                      else self._fit_note(shot))
            self._sync()
        def work(_status):
            if isinstance(ref, CubeLook):
                return Match(lut=ref), None
            record = None
            if precise:
                if isinstance(ref, ReferenceGroup):
                    frames = tuple(load_photo(path, PREVIEW).image for path in ref.paths)
                    files = tuple(same_scene.file_sha256(path) for path in ref.paths)
                    weights = ref.weights
                else:
                    frames, weights = (ref.image,), None
                    files = (same_scene.file_sha256(self.reference_file),) if self.reference_file else ()
                route = same_scene.analyse(source, frames, weights, files=files)
                record = same_scene.record(route, source, decode,
                                           self._file_digest(source_path) or same_scene.file_sha256(source_path))
                if route.status == 'same-scene-paired':
                    return same_scene.make_match(route), record
                if route.status == 'identity':
                    return None, record
            result = fit_match(source, ref.sample if isinstance(ref, ReferenceGroup) else ref.image, mode)
            build_cube(result, *settings)
            if regions:
                result = match_region.fit(result, match_region.on_photo(*content, strict=False).of(match_region.who(regions)),
                                          where(), mode)
                match_region.cubes(result, regions, *settings)
            if mode == 'scene' and not isinstance(ref, ReferenceGroup):
                # what the other mode would give for this pair, for the sentence under the button
                alternatives[id(result)] = result, match_report.alternative(source, ref.image)
                while len(alternatives) > 24:
                    alternatives.pop(next(iter(alternatives)))
            return result, record
        self._job(work, completed)

    def _guard_settings(self):
        return ContentGuard(**{name: knob.value / 100 for name, knob in self.guard_knobs.items()})

    def _guard_toggled(self, checked):
        self.guard_box.setVisible(checked)
        if self.syncing or not self.current:
            return
        guard = self._guard_settings() if checked else None
        if self._change_photo('柔和風格建議' if checked else '關閉柔和風格建議', match_guard=guard):
            self._queue_preview()
        self._sync()

    def _guard_changed(self, knob):
        if not self.guard_toggle.isChecked():
            return
        if self._change_photo(knob.name, knob=knob, match_guard=self._guard_settings()):
            self._queue_preview()

    def _tone_changed(self, knob):
        if self._change_photo(knob.name, knob=knob, tone=self.tone.value,
                              chroma=self.chroma.value, skin=self.protect.value):
            self._queue_preview()
            if not knob.slider.isSliderDown():      # during a drag the sentence waits for the release
                self._sync_match_note()

    def _clear_match(self):
        if self.current:
            self._invalidate_match(self.current)
            self._change_photo('清除追色', match=None, reference_epoch=-1, fitted_mode=None, match_p1=None)
            self._sync()
            self._queue_preview()

    def _hue_selected(self, index):
        self.hsl_group = index
        set_text(self.hue_label, f'{HUES[index]}色')
        values = self.current.grade.hsl[index] if self.current else (0., 0., 0.)
        for knob, value, gain in zip(self.hsl_knobs, values, (60, 100, 100)):
            knob.set_value(value * gain)

    def _kelvin_changed(self, knob):
        shot = self.current
        if self.syncing or not shot or not shot.photo:
            return
        wb = shot.photo.as_shot_wb
        if wb is None or not wb.adjustable:
            return
        target = int(knob.value)
        raw = replace(shot.raw, wb_kelvin=0 if target == wb.kelvin else target)
        # Old warmth was a post-render effect, not Kelvin. Preserve until
        # the user explicitly makes a new Kelvin edit, then remove it.
        grade = replace(shot.grade, warmth=0.)
        if self._change_photo('RAW 色溫', knob=knob, raw=raw, grade=grade):
            self._queue_preview()

    def _sync_denoise_note(self):
        """The line under the AI denoise is shown only while the photo on screen has both denoisers above 0: the
        AI RAW denoise (a RAW developed by the Legacy develop, where that slider applies) and the AI denoise."""
        shot = self.current
        both = bool(shot is not None and shot.photo is not None and shot.photo.is_raw and shot.raw.engine == 'legacy'
                    and shot.raw.ai_denoise > 0 and shot.optics.denoise > 0)
        if both == self.denoise_both_note.isHidden():
            self.denoise_both_note.setVisible(both)

    def _raw_noise_changed(self, knob, released=False):
        """The noise amounts belong to the RAW develop: the photo is developed again when the slider is let go
        or a value is entered, not while it moves."""
        shot = self.current
        if self.syncing or shot is None or shot.photo is None or (knob.slider.isSliderDown() and not released):
            return
        ai = self.noise_knobs['ai_denoise']
        if knob is ai and knob.value > 0 and shot.raw.ai_denoise <= 0 and not raw_denoise.available():
            wanted = knob.value / 100           # nothing to work with yet: offer the model, then come back to this
            self.syncing = True
            try:
                knob.set_value(0)
            finally:
                self.syncing = False
            self.raw_denoise_row.get_model(wanted)
            return
        raw = replace(shot.raw, **{name: control.value / 100 for name, control in self.noise_knobs.items()})
        if self._change_photo(knob.name, raw=raw):
            self.raw_denoise_row.refresh(raw.ai_denoise)
            self._queue_preview()

    def _set_raw_denoise(self, amount):
        """The model has just arrived: apply the strength that was asked for."""
        if self._change_photo('AI RAW 降噪', raw=replace(self.current.raw, ai_denoise=amount)):
            self._sync()
            self._queue_preview()

    def _raw_denoise_model_arrived(self):
        """The model is there now: the photo on screen, if it was developed without the noise reduction it asks
        for, is developed again (`_start_preview`); the others are when they are shown."""
        shot = self.current
        if (shot is not None and shot.photo is not None and shot.photo.ai_missing and raw_denoise.available()
                and not self.gallery_open and not self.closing and not self.closed):
            self._queue_preview(1)

    def _raw_look_changed(self, _index=None):
        """The rendering of the RAW develop (one of `raw_engine.LOOKS`) is a develop setting."""
        shot = self.current
        if self.syncing or shot is None or shot.photo is None or self.look_combo.currentData() == shot.raw.look:
            return
        look = self.look_combo.currentData()
        # (the strength belongs to the look: with another one it would only keep the photo marked as edited)
        if self._change_photo('顯影風格', raw=replace(shot.raw, look=look, adaptive=LEGACY.adaptive)):
            self.adaptive_knob.set_value(round(self.current.raw.adaptive * 100))
            self.adaptive_knob.setVisible(look == 'adaptive')
            self._queue_preview()

    def _grade_changed(self, knob):
        if not self.current or self.syncing:
            return
        values = {name:knob.value / 100 for name, knob in self.grade_knobs.items()}
        if self.current.photo and self.current.photo.as_shot_wb and self.current.photo.as_shot_wb.adjustable:
            values['warmth'] = self.current.grade.warmth
        hsl = tuple(tuple(self.mixer_knobs[band, c].value / (60, 100, 100)[c] for c in range(3))
                    for band in range(len(HUES)))
        grade = replace(self.current.grade, **values, hsl=hsl)
        optics = replace(self.current.optics, **{name:control.value / 100 for name, control in self.optical_knobs.items()})
        if self._change_photo(knob.name, knob=knob, grade=grade, optics=optics):
            self._queue_preview()

    def _reset_grade(self):
        if self.current is None:
            return
        plain = Optics()
        own = [name for group in ('effects', 'detail', 'mask') for name in self.GRADE_GROUPS[group]]
        optics = replace(self.current.optics, **{name: getattr(plain, name) for name in own})
        if self._change_photo('重設細部調色', grade=Color(), optics=optics,
                              raw=replace(self.current.raw, wb_kelvin=0, **_clean_amounts(LEGACY))):
            self._cancel_grade_tool()
            self._sync()
            self._queue_preview()

    def _set_compute_mode(self, value):
        self.settings.setValue('color_compute', value)
        accelerator.set_enabled(value == 'auto')
        self._sync_engine_status()
        self._queue_preview(1)

    def _set_xtrans_fast(self, on):
        """One LibRaw pass (the default since 2.8) or three for full-size X-Trans develops
        (docs/studio/RAW-EXPORT-SPEED-2.5.md).

        The preview is a half-size develop and does not change; full-size frames developed the other way do, so
        they are dropped and the photo is shown again."""
        on = bool(on)
        self.settings.setValue('raw/xtrans_one_pass', on)
        if on:
            os.environ.pop('TONERELAY_XTRANS_PASSES', None)
        else:
            os.environ['TONERELAY_XTRANS_PASSES'] = '3'
        self.xtrans_fast_action.setChecked(on)
        self.full_frames = {}
        if self.current is not None and not self.gallery_open:
            self._select(self.list.currentRow())
        self._message('富士 RAW 快速顯影已開啟' if on else '富士 RAW 快速顯影已關閉')

    def _set_lens_parallel(self, on):
        from . import lens_blur as _lens_blur
        self.settings.setValue('lens_parallel', bool(on))
        _lens_blur.PARALLEL_TILES[0] = bool(on)
        if getattr(self, 'lens_panel', None) is not None:
            self.lens_panel.refresh_backend()

    def _sync_engine_status(self):
        provider = self.display_ai_mattes.get('_relight_backend')
        backend = accelerator.label()
        set_text(self.engine_status, f'{backend} · 深度推論 {provider}' if provider else backend)
        set_tooltip(self.engine_status, accelerator.detail[:350] if accelerator.enabled else '')
        active = self.current is not None and self.current.optics.denoise > 0
        set_text(self.denoise_status, f'AI 降噪 · {backend_label(accelerator.enabled)}' if active else 'AI 降噪待使用')



    def _sync_curve(self):
        channel = self.curve_channel.currentData()
        grade = self.current.grade if self.current else Color()
        index = self.curve_channel.currentIndex()
        self.curve_editor.set_curve(index, getattr(grade.curves, channel))
        for key, control in self.level_knobs.items():
            control.set_value(getattr(grade.levels[index], key) * 100)

    def _curve_changed(self, points):
        self._set_curve(points, self.curve_editor if self.curve_editor.dragging else None)

    def _set_curve(self, points, gesture=None):
        if self.current is None:
            return
        curves = replace(self.current.grade.curves, **{self.curve_channel.currentData(): points})
        title = f'{combo_label(self.curve_channel)}曲線'
        if self._change_photo(title, gesture=gesture, grade=replace(self.current.grade, curves=curves)):
            self.curve_editor.set_curve(self.curve_channel.currentIndex(), points)
            self._queue_preview(35)

    def _set_levels(self, levels, knob=None):
        if self.current is None:
            return
        channels = list(self.current.grade.levels)
        channels[self.curve_channel.currentIndex()] = levels
        title = f'{combo_label(self.curve_channel)}色階'
        if self._change_photo(title, knob=knob, grade=replace(self.current.grade, levels=tuple(channels))):
            self._sync_curve()
            self._queue_preview(35)

    def _levels_adjusted(self, knob):
        values = {key: control.value for key, control in self.level_knobs.items()}
        if values['black'] >= values['white']:
            if knob is self.level_knobs['black']:
                values['white'] = values['black'] + 1
            else:
                values['black'] = values['white'] - 1
        if values['output_black'] > values['output_white']:
            if knob is self.level_knobs['output_black']:
                values['output_white'] = values['output_black']
            else:
                values['output_black'] = values['output_white']
        self._set_levels(Levels(**{key: value / 100 for key, value in values.items()}), knob)

    def _reset_levels(self):
        self._set_levels(Levels())

    def _sync_wheel(self):
        grade = self.current.grade if self.current else Color()
        wheel = grade.wheels[self.wheel_picker.currentIndex()]
        self.color_wheel.set_color(wheel.hue, wheel.saturation)
        for key, control in self.wheel_knobs.items():
            control.set_value(getattr(wheel, key) * (1 if key == 'hue' else 100))
        for key, control in self.grading_knobs.items():
            control.set_value(getattr(grade, key) * 100)

    def _wheel_dragged(self, hue, saturation):
        self.wheel_knobs['hue'].set_value(hue)
        self.wheel_knobs['saturation'].set_value(saturation * 100)
        self._wheel_adjusted(gesture=self.color_wheel if self.color_wheel.dragging else None)

    def _wheel_adjusted(self, knob=None, *, gesture=None):
        if not self.current or self.syncing:
            return
        wheel = GradeWheel(self.wheel_knobs['hue'].value, self.wheel_knobs['saturation'].value / 100,
                           self.wheel_knobs['luminance'].value / 100)
        wheels = list(self.current.grade.wheels)
        wheels[self.wheel_picker.currentIndex()] = wheel
        values = {key: control.value / 100 for key, control in self.grading_knobs.items()}
        grade = replace(self.current.grade, wheels=tuple(wheels), **values)
        title = f'{combo_label(self.wheel_picker)}顏色分級'
        if self._change_photo(title, knob=knob, gesture=gesture, grade=grade):
            self.color_wheel.set_color(wheel.hue, wheel.saturation)
            self._queue_preview()

    def _active_point_color(self):
        index = self.point_picker.currentIndex()
        points = self.current.grade.points if self.current else ()
        return points[index] if 0 <= index < len(points) else None

    def _sync_points(self, index=None):
        points = self.current.grade.points if self.current else ()
        if index is None:
            index = self.point_picker.currentIndex()
        with QSignalBlocker(self.point_picker):
            self.point_picker.clear()
            for position, point in enumerate(points, start=1):
                pixmap = QPixmap(14, 14)
                color = QColor(*point.swatch)
                pixmap.fill(color)
                self.point_picker.addItem(QIcon(pixmap), f'取色 {position} · {color.name().upper()}')
            self.point_picker.setCurrentIndex(max(0, min(index, len(points) - 1)) if points else -1)
        self._sync_point_controls()
        self.sample_point_button.setEnabled(len(points) < 8)

    def _sync_point_controls(self):
        point = self._active_point_color()
        self.remove_point_button.setEnabled(point is not None)
        self.show_point_range.setEnabled(point is not None)
        for key, control in self.point_knobs.items():
            control.setEnabled(point is not None)
            value = getattr(point, key) * (1 if key.startswith('hue') else 100) if point else control.default
            control.set_value(value)
        self._refresh_grade_overlay()

    def _cancel_grade_tool(self):
        self._commit_crop()                     # another tool, page or photo: an open crop is kept first
        given_up = self._light_drag_end(undo=True)      # a gradient half drawn or moved (Esc, another tool) is not kept
        self.tool_waiting = None
        self.light_part_mode = None
        if self.canvas.brush == 'light':        # the mask brush is a tool of this kind too
            self.canvas.brush = None
            self.canvas.stroke = []
            if self.canvas.drag_kind == 'brush':
                self.canvas.drag_kind = None
        self.canvas.pick_color = False
        self.canvas.draw_light = None
        self.canvas.light_start = self.canvas.light_end = None
        self.redraw_light_index = None
        if self.canvas.drag_kind in ('light_mask', 'light_edit'):
            self.canvas.drag_kind = None
        self.canvas.light_grab = self.canvas.light_edit = None
        for control in (self.neutral_button, self.sample_point_button, self.add_light_button, self.redraw_light_button,
                        self.light_brush_button):
            control.setChecked(False)
        self.canvas.unsetCursor()
        self.canvas.update()
        if given_up:
            self._refresh_grade_overlay()

    def keyPressEvent(self, event):
        # Esc puts the tool in hand down, whatever has the keyboard: a tool is taken up with a key or a button of
        # the panel, and the canvas has the focus only after a press on the photo. (The crop tool has its own Esc.)
        if event.key() == Qt.Key.Key_Escape and QApplication.activeModalWidget() is None:
            canvas = self.canvas
            if (canvas.pick_color or canvas.draw_light or canvas.brush == 'light' or canvas.drag_kind == 'light_edit'
                    or self.tool_waiting):
                self._cancel_grade_tool()
                return
            if self.lens_panel.tool is not None:
                self.lens_panel.choose(None)
                return
            if self.compare.escape() or self.eyes.escape() or self._person_escape() or self.sky_panel.escape():
                return
            if self.mask_page.escape():
                return
            if self.isFullScreen():             # (as F does; Lightroom's full screen is left with Esc too)
                self._toggle_full_screen()
                return
        super().keyPressEvent(event)

    def _arm_point_picker(self, checked):
        self._cancel_grade_tool()
        if checked and self.current and self.current.photo and len(self.current.grade.points) < 8:
            self.sample_point_button.setChecked(True)
            self.canvas.pick_color = 'point'
            self.canvas.setCursor(QCursor(Qt.CursorShape.CrossCursor))
            self.canvas.update()
            self._message('點一下原圖中的顏色。')

    def _sample_point_color(self, position):
        if not self.canvas.pick_color or not self.current or not self.current.photo:
            return
        source = self.current.photo.image
        h, w = source.shape[:2]
        x, y = min(round(position[0] * (w - 1)), w - 1), min(round(position[1] * (h - 1)), h - 1)
        patch = source[max(0, y - 2):y + 3, max(0, x - 2):x + 3]
        rgb = np.median(as_float(patch), axis=(0, 1))
        if self.canvas.pick_color == 'range':       # 3.3: 顏色範圍 of the mask page
            self.mask_page.colour_picked(position)
            return
        if self.canvas.pick_color == 'neutral':
            self._set_neutral_sample(rgb)
            return
        sample = PointColor.sample(rgb)
        points = self.current.grade.points + (sample,)
        self._cancel_grade_tool()
        if self._change_photo('取樣顏色', grade=replace(self.current.grade, points=points)):
            self._sync_points(len(points) - 1)
            self._message('已取色，可調整色相、飽和度與明度。')
            self._queue_preview(20)

    def _arm_neutral_picker(self, checked):
        self._cancel_grade_tool()
        if checked and self.current and self.current.photo:
            self.neutral_button.setChecked(True)
            self.canvas.pick_color = 'neutral'
            self.canvas.setCursor(QCursor(Qt.CursorShape.CrossCursor))
            self.canvas.update()
            self._message('點選原圖中應呈中性灰或白、且保有細節的位置。')

    def _set_neutral_sample(self, rgb):
        if float(rgb.min()) < .055 or float(rgb.max()) > .995:
            self._message('這個位置過黑或已溢位，請選另一處中性灰。')
            return
        self._cancel_grade_tool()
        grade = replace(self.current.grade, neutral_balance=neutral_balance(rgb))
        if self._change_photo('白平衡滴管', grade=grade):
            self._queue_preview(20)
            self._message('已套用中性白平衡。')

    def _reset_neutral(self):
        if self.current is not None:
            grade = replace(self.current.grade, neutral_balance=(1., 1., 1.), warmth=0., tint=0.)
            if self._change_photo('重設白平衡', grade=grade, raw=replace(self.current.raw, wb_kelvin=0)):
                self._sync()
                self._queue_preview()

    def _point_adjusted(self, knob):
        point = self._active_point_color()
        if point is None:
            return
        index = self.point_picker.currentIndex()
        values = {name: control.value / (1 if name.startswith('hue') else 100)
                  for name, control in self.point_knobs.items()}
        points = list(self.current.grade.points)
        points[index] = replace(point, **values)
        if self._change_photo('點選顏色', knob=knob, grade=replace(self.current.grade, points=tuple(points))):
            self._queue_preview()

    def _remove_point_color(self):
        index = self.point_picker.currentIndex()
        if self._active_point_color() is not None:
            points = self.current.grade.points
            grade = replace(self.current.grade, points=points[:index] + points[index + 1:])
            if self._change_photo('移除選色', grade=grade):
                self._sync_points()
                self._queue_preview()

    def _active_light_mask(self):
        index = self.light_picker.currentRow()
        masks = self.current.optics.masks if self.current else ()
        return masks[index] if 0 <= index < len(masks) else None

    def _refresh_light_thumbnails(self, index=None):
        shot = self.current
        masks = shot.optics.masks if shot else ()
        source = shot.photo.image if masks and shot.photo else None
        appearance = self.preview_pixels if source is not None and self.display_warp is not None else None
        # The selected mask stays selected while it is the same photo: the list goes by the frame, and a RAW that
        # was developed again (white balance, noise) has another one; the sliders were then the first mask's.
        if index is None and self._light_row_of is shot:
            index = self.light_picker.currentRow()
        self._light_row_of = shot
        self.light_picker.set_masks(masks, LOCAL_MASK_LABELS, source, self.display_ai_mattes, index,
                                    appearance=appearance)

    def _sync_light_masks(self, index=None):
        self._refresh_light_thumbnails(index)
        self.add_light_button.setEnabled(bool(self.current and self.current.photo and self.light_picker.count() < 12))
        self._sync_light_controls()

    def _light_part_index(self):
        """Which component of the selected mask is chosen: None for its own shape, else the index in its parts."""
        mask, index = self._active_light_mask(), self.light_parts.currentIndex() - 1
        return index if mask is not None and 0 <= index < len(mask.parts) else None

    def _light_shape(self):
        """The chosen component of the selected mask (the mask itself for its own shape), or None."""
        mask, part = self._active_light_mask(), self._light_part_index()
        return mask if part is None or mask is None else mask.parts[part]

    @staticmethod
    def _with_shape(mask, part, **changes):
        """`mask` with these values of its own shape (`part` None) or of that component."""
        if part is None:
            return replace(mask, **changes)
        parts = list(mask.parts)
        parts[part] = replace(parts[part], **changes)
        return replace(mask, parts=tuple(parts))

    def _sync_light_parts(self, mask):
        """The list of components shows the selected mask; the chosen one is kept while it is the same mask."""
        row = self.light_picker.currentRow() if mask is not None else None
        held = self._light_parts_of
        chosen = self.light_parts.currentIndex() if held is not None and held[0] is self.current and held[1] == row else 0
        self._light_parts_of = self.current, row
        names = []
        if mask is not None:
            names.append(tr(LOCAL_MASK_LABELS[mask.kind]))
            signs = {mode: sign for mode, _, sign in MASK_PART_MODE_LABELS}
            names += [f'{signs[part.mode]} {tr(LOCAL_MASK_LABELS[part.kind])}' for part in mask.parts]
        with QSignalBlocker(self.light_parts):
            if [self.light_parts.itemText(i) for i in range(self.light_parts.count())] != names:
                self.light_parts.clear()
                self.light_parts.addItems(names)
                for i, shape in enumerate((mask, *mask.parts) if mask is not None else ()):
                    self.light_parts.setItemIcon(i, mask_type_icon(shape.kind))
            self.light_parts.setCurrentIndex(min(max(0, chosen), len(names) - 1) if names else -1)

    def _light_part_chosen(self):
        if self.canvas.brush == 'light' or self.canvas.draw_light:
            self._cancel_grade_tool()               # the tool belonged to the component chosen before
        self._sync_light_controls()

    def _sync_light_controls(self):
        mask = self._active_light_mask()
        self._sync_light_parts(mask)
        shape = self._light_shape()
        controls = (*self.light_knobs.values(), self.light_feather, self.invert_light,
                    self.show_light_range, self.remove_light_button, self.light_parts)
        for control in controls:
            control.setEnabled(mask is not None)
        full = mask is not None and len(mask.parts) >= 16
        for control in self.part_buttons.values():
            control.setEnabled(mask is not None and not full)
        self.remove_part_button.setEnabled(self._light_part_index() is not None)
        painted = shape is not None and shape.kind == 'brush'
        for control in (self.light_brush_button, self.light_brush_erase, self.light_brush_size):
            control.setVisible(painted)
        if not painted and self.canvas.brush == 'light':
            self._cancel_grade_tool()
        # 重畫 draws the mask's own gradient again; a component that is a gradient is moved by its handles.
        self.redraw_light_button.setEnabled(mask is not None and shape is mask and mask.kind in ('linear', 'radial'))
        with QSignalBlocker(self.light_operation), QSignalBlocker(self.light_operand):
            self.light_operation.setCurrentIndex(self.light_operation.findData(mask.operation) if mask else 0)
            operand = self.light_operand.findData(mask.operand) if mask else -1
            self.light_operand.setCurrentIndex(max(0, operand))
        # 2.8: the one operand of 2.4 is kept for the masks that have one; new ones are put together above.
        legacy = bool(mask and mask.operation != 'none')
        self.light_operation.setVisible(legacy)
        self.light_operand.setVisible(legacy)
        self.light_operation.setEnabled(mask is not None)
        self.light_operand.setEnabled(legacy)
        self.light_exposure.default = 0 if mask and mask.is_ai else 50
        self.light_feather.default = 0 if shape is not None and shape.is_ai else 50 if shape is not mask else 70
        for key, knob in self.light_knobs.items():
            knob.set_value(getattr(mask, key) * 100 if mask else knob.default)
        self.light_feather.set_value(shape.feather * 100 if shape is not None else self.light_feather.default)
        self.light_grading.setEnabled(mask is not None)
        self._sync_light_wheel()
        with QSignalBlocker(self.invert_light):
            self.invert_light.setChecked(bool(shape is not None and shape.inverted))
        self.mask_page.sync()
        self._refresh_grade_overlay()

    def _arm_light_mask(self, checked, redraw):
        self._cancel_grade_tool()
        if not checked or not self.current or not self.current.photo:
            return
        mask = self._active_light_mask() if redraw else None
        if (redraw and (mask is None or mask.is_ai)) or (not redraw and len(self.current.optics.masks) >= 12):
            return
        kind = mask.kind if mask else self.light_kind.currentData()
        if kind in DEPTH_KINDS and not depth_ready():
            self._message('請先在模型庫安裝 Depth Anything V2 Small。')
            return
        if kind == 'brush':                         # 2.8: a mask that is painted; it is there at once, empty
            masks = (*self.current.optics.masks, LightMask('brush', (0., 0.), (1., 1.), feather=.5))
            if self._change_photo('筆刷遮罩', optics=replace(self.current.optics, masks=masks)):
                self._sync_light_masks(len(masks) - 1)
                self._arm_light_brush(True)
                self._queue_preview(1)
            return
        if kind in AI_MASK_LABELS:
            # 2.8: no feather on an AI selection, as in Lightroom: 28 % blurred its edge by some 20 px of a 40 MP photo.
            entry = LightMask(kind, (.5, .5), (.75, .5), exposure=0., feather=0.)
            masks = (*self.current.optics.masks, entry)
            if self._change_photo(f'建立{AI_MASK_LABELS[kind]}遮罩', optics=replace(self.current.optics, masks=masks)):
                self._sync_light_masks(len(masks) - 1)
                self.show_light_range.setChecked(True)
                self.modes.button(2).setChecked(True)
                self._set_view(2)
                self._queue_preview(1)
            return
        if mask is not None:
            self.redraw_light_index = self.light_picker.currentRow()
            self.redraw_light_button.setChecked(True)
        else:
            self.add_light_button.setChecked(True)
        self.canvas.draw_light = kind
        self.canvas.setCursor(QCursor(Qt.CursorShape.CrossCursor))
        self.modes.button(2).setChecked(True)
        self._set_view(2)
        instruction = ('從中心拖到橢圓邊緣。' if self.canvas.draw_light == 'radial'
                       else '從調整最強的位置拖向漸層終點。')
        self._message(instruction)

    # --- 2.8: a gradient is seen while it is drawn or moved (owner 2026-12-24: as in Lightroom) -----------
    # Until now a gradient was drawn blind: a dashed line, and the picture changed after the button was let go;
    # to correct it one ticked 顯示遮罩, pressed 重畫 and drew again. Now every step of the drag is an edit of the
    # photo under one gesture (as a slider's drag is): the drag preview shows the adjustment, the coverage is
    # tinted over it while the button is held, and the handles of the selected gradient are moved where they
    # lie. One history entry a drag. The strokes of the mask brush are painted the same way.
    LIGHT_OVERLAY_SIDE = 420            # px of the coverage tint while a gradient is held (scaled by the canvas)

    def _light_drag_step(self, index, start, end, kind=None, *, part=None, mode=None, strokes=None, angle=None):
        """One step of that drag, on mask `index` of the optics the drag began with. Its own gradient (a new mask
        of `kind` when there is none) or its component `part` runs from `start` to `end`; with `mode`, a new
        component of `kind` does; with `strokes`, its brush (`part`, or its own) has these strokes; with `angle`, the
        ellipse is turned that far. The mask
        as it is now."""
        shot = self.current
        if self.light_drag is None or self.light_drag[0] is not shot:
            self.light_drag = shot, shot.optics
        masks = list(self.light_drag[1].masks)
        title = '局部遮罩調整'
        turn = dict(angle=angle) if angle is not None else dict(angle=0.) if kind is not None else {}     # (drawn again: upright)
        if strokes is not None:
            masks[index] = self._with_shape(masks[index], part, strokes=strokes)
            shape, title = None, '遮罩筆刷'
        elif mode is not None:
            masks[index] = replace(masks[index], parts=(*masks[index].parts, MaskPart(kind, mode, start, end)))
            shape, title = masks[index].parts[-1], '遮罩組成'
        elif part is not None:
            masks[index] = self._with_shape(masks[index], part, start=start, end=end, **turn)
            shape = masks[index].parts[part]
        elif index >= len(masks):
            index = len(masks)
            masks.append(LightMask(kind, start, end))
            shape = masks[index]
        else:
            shape = masks[index] = replace(masks[index], start=start, end=end, **turn)
        if kind is not None and mode is None:
            title = '線性漸層' if shape.kind == 'linear' else '放射漸層'
        if self._change_photo(title, gesture=self._light_gesture, optics=replace(shot.optics, masks=tuple(masks))):
            self._queue_preview()
        self.canvas.light_outline = shape
        self.canvas.grade_overlay = self._light_tint(masks[index], self.LIGHT_OVERLAY_SIDE)
        self.canvas.update()
        return masks[index]

    def _light_drag_end(self, undo=False):
        """The button was let go (or, `undo`, the drag is given up: the photo is as it was before it)."""
        held, self.light_drag = self.light_drag, None
        if held is None:
            return False
        shot, before = held
        mine = self.drag_edit is not None and self.drag_edit[0] is self._light_gesture
        if undo and mine and self.current is shot and shot.optics != before:
            self._change_photo(self.drag_edit[1], gesture=self._light_gesture, optics=before)
        if mine:
            self._finish_drag_edit()
        return True

    def _light_matte_inputs(self, mask):
        """`mask.matte_inputs` of the photo's AI selections, kept while the mask asks for the same ones: a
        gradient moved or a stroke painted does not soften them again at every step."""
        if not mask.ai_kinds:
            return mask.matte_inputs({})
        mattes = self.display_ai_mattes
        used = tuple(mattes.get(kind) for kind in mask.ai_kinds)
        key = (mask.kind, mask.feather, mask.operation, mask.operand,
               tuple((part.kind, part.feather) for part in mask.parts))
        held = self._light_inputs
        if held is None or held[0] != key or len(held[1]) != len(used) or any(a is not b for a, b in zip(held[1], used)):
            held = self._light_inputs = key, used, mask.matte_inputs(mattes)
        return held[2]

    def _light_tint(self, mask, side=None):
        """The coverage of `mask` as the tint 顯示遮罩 lays over the photo; at most `side` px while it is held."""
        h, w = self.current.photo.image.shape[:2]
        if side is not None and max(h, w) > side:
            scale = side / max(h, w)
            h, w = max(1, round(h * scale)), max(1, round(w * scale))
        primary, operand = self._light_matte_inputs(mask)
        opacity = mask.coverage((h, w), matte=primary, operand=operand)
        rgba = np.empty((h, w, 4), np.uint8)
        rgba[..., :3] = self.mask_tint
        rgba[..., 3] = (np.clip(opacity, 0, 1) * 130).astype(np.uint8)
        return QPixmap.fromImage(QImage(rgba.data, w, h, rgba.strides[0], QImage.Format.Format_RGBA8888).copy())

    def _drawing_light_mask(self, positions):
        """The drag that draws a gradient, at every step."""
        start, end = positions
        if not self.canvas.draw_light or start is None or end is None or self.current is None:
            return
        if self.light_drag is None and np.hypot(start[0] - end[0], start[1] - end[1]) < .014:
            return                                  # (not a gradient yet)
        before = self.light_drag[1] if self.light_drag is not None else self.current.optics
        if self.light_part_mode is not None:        # a component of the selected mask
            row = self.light_picker.currentRow()
            if 0 <= row < len(before.masks):
                self._light_drag_step(row, start, end, self.canvas.draw_light, mode=self.light_part_mode)
            return
        index = self.redraw_light_index
        self._light_drag_step(len(before.masks) if index is None else index, start, end, self.canvas.draw_light)

    def _drawn_light_mask(self, positions):
        start, end = positions
        if not self.canvas.draw_light or start is None or end is None or self.current is None:
            return
        if np.hypot(start[0] - end[0], start[1] - end[1]) < .014:
            if self._light_drag_end(undo=True):
                self._refresh_grade_overlay()
            self._message('請拖曳更長的距離來設定調光範圍。')
            return
        before = self.light_drag[1] if self.light_drag is not None else self.current.optics
        mode, row = self.light_part_mode, self.light_picker.currentRow()
        if mode is not None:
            if not 0 <= row < len(before.masks):
                self._cancel_grade_tool()
                return
            index = row
            self._light_drag_step(index, start, end, self.canvas.draw_light, mode=mode)
        else:
            index = self.redraw_light_index
            index = len(before.masks) if index is None else index
            self._light_drag_step(index, start, end, self.canvas.draw_light)
        made = self.current.optics != before
        self._light_drag_end()
        self._cancel_grade_tool()
        if made:
            self._sync_light_masks(index)
            if mode is not None:
                self.light_parts.setCurrentIndex(len(self.current.optics.masks[index].parts))
            self._message('已設定局部調光。可以直接拖曳照片上的控制點調整。')
            self._queue_preview()
        else:
            self._refresh_grade_overlay()

    def _moving_light_mask(self, positions):
        """A handle, the line or the outline of the chosen gradient is held and moved."""
        shot = self.current
        if shot is None or shot.photo is None:
            return None
        index, part = self.light_picker.currentRow(), self._light_part_index()
        masks = self.light_drag[1].masks if self.light_drag is not None else shot.optics.masks
        if not 0 <= index < len(masks):
            return None
        shape = masks[index] if part is None else masks[index].parts[part] if part < len(masks[index].parts) else None
        if shape is None or shape.kind not in ('linear', 'radial'):
            return None
        start, end, *turned = positions
        self._light_drag_step(index, start, end, part=part, angle=turned[0] if turned else None)
        return index

    def _moved_light_mask(self, positions):
        index = self._moving_light_mask(positions)
        self._light_drag_end()
        if index is not None:
            self._refresh_light_thumbnails(index)
        self._refresh_grade_overlay()

    # --- 2.8: the components of a mask, and the mask brush ----------------------------------------------
    def _add_light_part(self, mode, kind):
        """加入 / 減去 / 相交: one more component after those the selected mask has."""
        mask, row = self._active_light_mask(), self.light_picker.currentRow()
        self._cancel_grade_tool()
        if mask is None or len(mask.parts) >= 16 or not self.current.photo:
            return
        if kind in DEPTH_KINDS and not depth_ready():
            self._message('請先在模型庫安裝 Depth Anything V2 Small。')
            return
        self.modes.button(2).setChecked(True)
        self._set_view(2)
        if kind in ('linear', 'radial'):            # drawn on the photo, seen while it is drawn
            self.light_part_mode = mode
            self.canvas.draw_light = kind
            self.canvas.setCursor(QCursor(Qt.CursorShape.CrossCursor))
            self._message('從中心拖到橢圓邊緣。' if kind == 'radial' else '從調整最強的位置拖向漸層終點。')
            return
        part = MaskPart(kind, mode, feather=0. if kind in AI_MASK_LABELS else .5)
        masks = list(self.current.optics.masks)
        masks[row] = replace(mask, parts=(*mask.parts, part))
        if self._change_photo('遮罩組成', optics=replace(self.current.optics, masks=tuple(masks))):
            self._sync_light_masks(row)
            self.light_parts.setCurrentIndex(len(masks[row].parts))
            self.show_light_range.setChecked(True)
            if kind == 'brush':
                self._arm_light_brush(True)
            self._queue_preview(1)

    def _remove_light_part(self):
        mask, part, row = self._active_light_mask(), self._light_part_index(), self.light_picker.currentRow()
        if mask is not None and part is None and self.mask_page.remove_own():
            return                                  # 3.3: its first selection, where the next one can take its place
        if mask is None or part is None:
            return
        self._cancel_grade_tool()
        masks = list(self.current.optics.masks)
        masks[row] = replace(mask, parts=mask.parts[:part] + mask.parts[part + 1:])
        if self._change_photo('移除遮罩組成', optics=replace(self.current.optics, masks=tuple(masks))):
            self._sync_light_masks(row)
            self._queue_preview()

    def _arm_light_brush(self, checked=True):
        """塗抹: strokes on the photo go to the chosen component, a brush."""
        shape = self._light_shape()
        self._cancel_grade_tool()
        if not checked or shape is None or shape.kind != 'brush' or not self.current.photo:
            return
        self.canvas.brush = 'light'
        self.canvas.radius = self.light_brush_size.value / 1000
        self.light_brush_button.setChecked(True)
        self.show_light_range.setChecked(True)      # what has been painted is seen, as in Lightroom
        self.modes.button(2).setChecked(True)
        self._set_view(2)
        self._message('在照片上塗抹。按住 Alt／Option 或勾選「擦除」可以擦掉。')

    def _light_brush_sized(self):
        if self.canvas.brush == 'light':
            self.canvas.radius = self.light_brush_size.value / 1000
            self.canvas.update()

    def _light_stroke(self, points, done):
        """A stroke of the mask brush, while it is painted and (`done`) when the button is let go."""
        shot = self.current
        row, part = self.light_picker.currentRow(), self._light_part_index()
        masks = self.light_drag[1].masks if self.light_drag is not None else shot.optics.masks
        valid = 0 <= row < len(masks) and (part is None or part < len(masks[row].parts))
        shape = (masks[row] if part is None else masks[row].parts[part]) if valid else None
        if shape is None or shape.kind != 'brush' or not points:
            self._light_drag_end(undo=True)
            return
        if len(shape.strokes) >= BRUSH_STROKES:
            if done:
                self._message(f'這個筆刷已有 {BRUSH_STROKES} 筆，請另外加入一個筆刷組成。')
            return
        radius = self.canvas.radius
        # Positions closer than a fifth of the radius add nothing to the stroke; the last one is where it ends.
        kept = [points[0]]
        for point in points[1:-1]:
            if np.hypot(point[0] - kept[-1][0], point[1] - kept[-1][1]) >= radius * .2:
                kept.append(point)
        kept += points[-1:] if len(points) > 1 else []
        erase = self.light_brush_erase.isChecked() != bool(self.canvas.stroke_alt)
        stroke = (round(radius, 5), erase, tuple((round(x, 5), round(y, 5)) for x, y in kept[:4000]))
        self._light_drag_step(row, None, None, part=part, strokes=(*shape.strokes, stroke))
        if done:
            self._light_drag_end()
            self._refresh_light_thumbnails(row)
            self._refresh_grade_overlay()

    def _light_adjusted(self, knob=None):
        mask = self._active_light_mask()
        if mask is None or self.syncing:
            return
        masks = list(self.current.optics.masks)
        operation = self.light_operation.currentData()
        operand = self.light_operand.currentData() if operation != 'none' else ''
        self.light_operand.setEnabled(operation != 'none')
        # 羽化 and 反轉遮罩 are of the chosen component (the mask's own shape, or one of its parts: 2.8).
        mask = self._with_shape(mask, self._light_part_index(), feather=self.light_feather.value / 100,
                                inverted=self.invert_light.isChecked())
        masks[self.light_picker.currentRow()] = replace(
            mask, operation=operation, operand=operand,
            **{key: control.value / 100 for key, control in self.light_knobs.items()})
        if self._change_photo('局部遮罩調整', knob=knob, gesture=getattr(self, 'wheel_gesture', None),     # (brush_wheel)
                              optics=replace(self.current.optics, masks=tuple(masks))):
            self._queue_preview()
            if self.drag_edit is None:
                self._refresh_grade_overlay()
            elif knob is self.light_feather and self.show_light_range.isChecked():
                # (the shown mask follows the slider; it kept its old edge until the slider was let go)
                self.canvas.grade_overlay = self._light_tint(self._active_light_mask(), self.LIGHT_OVERLAY_SIDE)
                self.canvas.update()

    def _sync_light_wheel(self):
        mask = self._active_light_mask()
        wheel = mask.wheels[self.light_wheel_range.index()] if mask is not None else GradeWheel()
        self.light_wheel.set_color(wheel.hue, wheel.saturation)
        for key, control in self.light_wheel_knobs.items():
            control.set_value(getattr(wheel, key) * (1 if key == 'hue' else 100))

    def _light_wheel_dragged(self, hue, saturation):
        self.light_wheel_knobs['hue'].set_value(hue)
        self.light_wheel_knobs['saturation'].set_value(saturation * 100)
        self._light_wheel_adjusted(gesture=self.light_wheel if self.light_wheel.dragging else None)

    def _light_wheel_adjusted(self, knob=None, *, gesture=None):
        mask = self._active_light_mask()
        if mask is None or self.syncing:
            return
        values = {key: control.value / (1 if key == 'hue' else 100) for key, control in self.light_wheel_knobs.items()}
        wheels = list(mask.wheels)
        wheel = wheels[self.light_wheel_range.index()] = GradeWheel(**values)
        self._change_light_wheels(wheels, knob=knob, gesture=gesture)
        self.light_wheel.set_color(wheel.hue, wheel.saturation)

    def _reset_light_wheels(self):
        self._let_go()
        if self._active_light_mask() is not None and self._change_light_wheels(mask_grade.WHEELS):
            self._sync_light_wheel()

    def _change_light_wheels(self, wheels, **how):
        masks, row = list(self.current.optics.masks), self.light_picker.currentRow()
        masks[row] = replace(masks[row], wheels=tuple(wheels))
        changed = self._change_photo('遮罩顏色分級', optics=replace(self.current.optics, masks=tuple(masks)), **how)
        if changed:
            self._queue_preview()
        return changed

    def _remove_light_mask(self):
        if self._active_light_mask() is not None:
            index = self.light_picker.currentRow()
            masks = self.current.optics.masks
            optics = replace(self.current.optics, masks=masks[:index] + masks[index + 1:])
            self._cancel_grade_tool()
            if self._change_photo('移除局部遮罩', optics=optics):
                self._sync_light_masks()
                self._queue_preview()

    def _refresh_grade_overlay(self):
        if self.light_drag is not None and self.light_drag[0] is self.current:
            return                          # a mask is held: the drag shows it (a _sync meanwhile took it away)
        self.canvas.light_outline = None
        self.canvas.grade_overlay = QPixmap()
        if self.pages.currentIndex() not in (1, MASK_PAGE) or self.current is None or self.current.photo is None:
            self.grade_tints = []
            self.canvas.update()
            return
        image = self.current.photo.image
        h, w = image.shape[:2]
        tab = self.fine_tabs.currentIndex()
        if tab == 4 and self.pages.currentIndex() != MASK_PAGE:
            tab = -1                # 3.3: off the mask page the photo is the photo: no lines, no handles, no tint (owner 2027-01-03)
        covers = None               # (what it depends on: values, and objects that must be the same ones; how it is made)
        if (tab == 2 and self.color_tools.currentIndex() == 3 and self.show_point_range.isChecked()
                and (point := self._active_point_color()) is not None):
            warp = self.display_warp

            def in_range():
                opacity = cv2.resize(point_color_mask(rgb_to_lab(as_float(resize_photo(image, 750))), point), (w, h))
                return opacity if warp is None else warp.apply(opacity)
            covers = ('point', point), (image, warp), in_range
        if tab == 4:
            self._refresh_light_thumbnails()
            self.mask_page.thumbnails()
        if tab == 4 and (mask := self._active_light_mask()) is not None:
            matte = self.display_ai_mattes.get(mask.kind)
            # The handles on the photo are of the chosen component, when that is a gradient (2.8).
            shape = self._light_shape()
            self.canvas.light_outline = shape if shape is not None and shape.kind in ('linear', 'radial') else None
            waiting = any(self.display_ai_mattes.get(kind) is None for kind in mask.ai_kinds)
            made_by = {{'background': 'subject', 'depth_far': 'depth_near'}.get(kind, kind) for kind in mask.ai_kinds}
            failed = [why for kind, why in self.display_ai_mattes.get('_failed', {}).items() if kind in made_by]
            coarse = made_by & self.display_ai_mattes.get('_coarse', frozenset())
            lost = set(mask.ai_kinds) & self.display_ai_mattes.get('_lost', frozenset())
            set_text(self.light_status, '需要下載 Depth Anything V2 Small'
                                      if any(kind in DEPTH_KINDS for kind in mask.ai_kinds) and not depth_ready() else
                                      '需要下載 EoMT Small'
                                      if any(kind in SCENE_KINDS[1:] for kind in mask.ai_kinds) and scene.model_file() is None else
                                      f'無法建立選取：{failed[0][:140]}' if failed else
                                      '偵測中…' if waiting else
                                      '⚠️ ' + FINE_LOST if lost else
                                      '精細模型無法執行（可能是記憶體不足），目前是較粗略的選取。' if coarse else
                                      '這張照片未辨識到此區域' if mask.is_ai and not np.any(matte > .50) else '')
            if self.show_light_range.isChecked() and (matte is not None or not mask.is_ai):
                def coverage():
                    primary, secondary = self._light_matte_inputs(mask)
                    return mask.coverage((h, w), matte=primary, operand=secondary)
                covers = (('light', mask_shape(mask)), tuple(self.display_ai_mattes.get(kind) for kind in mask.ai_kinds),
                          coverage)
        else:
            self.light_status.clear()
        if covers is None and (zone := self.scopes.marked()) is not None and (frame := self.preview_pixels) is not None:
            covers = ('zone', zone), (frame,), lambda: zone_scope.cover(frame, zone, (h, w))      # 3.3: 明暗分區
        if tab == 4 and (person := self.mask_page.person_cover((h, w))) is not None:
            covers, self.canvas.light_outline = person, None       # 3.3: the page of a person shows who would be selected
        warning = self.preview_pixels if self.clipping_toggle.isChecked() else None
        if covers is not None or warning is not None:
            self.canvas.grade_overlay = self._grade_tint((h, w), covers, warning)
        self.canvas.update()

    def _grade_tint(self, size, covers, warning):
        """The overlay of `_refresh_grade_overlay`. 3.2: one press of B asked for it seven times, for the same mask six
        times (.16 s of .2 s in which the window stood still): the last two are kept, by what they show."""
        what, of, opacity = covers or (None, (), None)
        key, of = (size, what, None if warning is None else self.last_preview, self.mask_tint), (*of, warning)
        held = next((held for held in self.grade_tints if held[0] == key and len(held[1]) == len(of)
                     and all(one is other for one, other in zip(held[1], of))), None)
        if held is None:
            h, w = size
            colour = np.array((0, 0, 0, 0) if opacity is None else (*self.mask_tint, 0), np.uint8).view(np.uint32)[0]
            rgba = np.full((h, w), colour, np.uint32).view(np.uint8).reshape(h, w, 4)
            if opacity is not None:
                rgba[..., 3] = (np.clip(opacity(), 0, 1) * 130).astype(np.uint8)
            if warning is not None:
                rgba[np.all(warning == 0, axis=2)] = (71, 113, 255, 195)
                rgba[np.any(warning == 65535, axis=2)] = (255, 64, 65, 190)
            surface = QImage(rgba.data, w, h, rgba.strides[0], QImage.Format.Format_RGBA8888)
            held = key, of, QPixmap.fromImage(surface.copy())
        self.grade_tints = [held, *(other for other in self.grade_tints if other is not held)][:2]
        return held[2]

    def _request_detection(self, *, body=False, force=False):
        shot = self.current
        if not shot or not shot.photo or shot in self.detecting:
            return
        existing = None if force else shot.analysis
        body = body or shot.portrait.needs_pose
        if existing is not None and (not body or existing.pose_checked):
            return
        source = shot.photo
        image = source.image
        self.detecting.add(shot)
        self._queue_preview()
        self._sync()
        single = bool(one_person.places(shot.portrait))
        def work(_status):
            result = existing if existing is not None else analyze(image)
            if single:
                one_person.of(result, image)        # (3.2: before the first preview needs them)
            return analyze_pose(image, result) if body else result
        def completed(output, error):
            self.detecting.discard(shot)
            if shot.photo is not source:
                if self.current is shot and shot.photo is not None:
                    self._request_detection(body=self._portrait_wants_pose())
                    self._queue_preview(1)
                return
            if error:
                if self.current is shot and not self.gallery_open:
                    self.preview_failed = True
                    self.last_preview = self.preview_revision
                    self._show_preview_progress(PreviewProgress('人物偵測失敗'), active=False)
                    self._alert('無法分析人像', error)
            else:
                shot.analysis = output
                if self.current is shot:
                    self._queue_preview()
                    self._refresh_mask()
                    if not body and self._portrait_wants_pose():
                        self._request_detection(body=True)
            self._sync()
        self._job(work, completed)

    def _mask_toggled(self):
        if self.mask_toggle.isChecked() and self.portrait_tabs.checkedId() != 4:
            self._request_detection(body=self._portrait_wants_pose())
        self._refresh_mask()

    def _refresh_mask(self):
        shot = self.current
        on = self.pages.currentIndex() == 2 and self.mask_toggle.isChecked()
        if on and shot is not None and shot.photo is not None and self.portrait_tabs.checkedId() == 4:
            self._refresh_mask_v2(shot)
            return
        self.canvas.show_mask = bool(on and shot and shot.analysis and shot.photo)
        self.canvas.pose_guides = ((), ())
        if self.canvas.show_mask:
            image = shot.photo.image
            h, w = image.shape[:2]
            kind = self.retouch_mask_picker.currentData()
            if kind == 'pose':
                self.canvas.show_mask = False
                self.canvas.pose_guides = pose_guides(shot.analysis.pose, (h, w))
                self.canvas.update()
                return
            if kind == 'flyaway':
                preview = self.display_hair
                if (preview is None or preview[0] is not shot.analysis
                        or preview[1] != shot.portrait.flyaway or preview[2] is None):
                    self.canvas.show_mask = False
                    self.canvas.update()
                    return
                mask = preview[2].preview_mask((h, w))
                color, opacity = [250, 174, 94], 195
            else:
                small_shape = resize_photo(image, 1250).shape[:2]
                if kind == 'body':
                    if shot.analysis.pose is None and not shot.analysis.pose_checked:
                        self._request_detection(body=True)
                    pose = shot.analysis.pose
                    mask = pose.mask if pose is not None else shot.analysis.person
                    if mask is None:
                        mask = np.zeros(small_shape, np.float32)
                    color, opacity = (168, 183, 246), 125
                elif kind == 'clothes':
                    mask = protected_clothing(small_shape, shot.analysis.segments,
                                              lower_leg_segments(shot.analysis.pose))
                    color, opacity = (241, 174, 101), 130
                else:
                    mask = self._person_mask(skin_selection(small_shape, shot.analysis, shot.portrait.method))
                    color, opacity = [74, 219, 196], 108
                mask = cv2.resize(mask.astype(np.float32), (w, h))
            pixels = np.zeros((h, w, 4), np.uint8)
            pixels[..., :3] = color
            pixels[..., 3] = (mask * opacity).astype(np.uint8)
            def pixmap(rgba):
                return QPixmap.fromImage(QImage(rgba.data, w, h, rgba.strides[0],
                                                QImage.Format.Format_RGBA8888).copy())
            self.canvas.mask = pixmap(pixels)
            self.canvas.effect_mask = (pixmap(self.display_warp.apply(pixels)) if self.display_warp is not None
                                       else self.canvas.mask)
        self.canvas.update()

    def _protection_changed(self, enabled):
        if self.current is None or self.syncing:
            return
        portrait = self.current.portrait
        shape = replace(portrait.shape, protect_clothes=enabled)
        if self._change_photo('衣物保護', portrait=replace(portrait, shape=shape)):
            self._sync()                        # (the note about covered legs comes or goes)
            self._queue_preview()

    def _retouch_changed(self, knob):
        if self.current and self.current.photo is not None and not self.syncing:
            effects = {key: control.value / 100 for key, control in self.retouch_knobs.items()}
            shape = Reshape(**{key: control.value / 100 for key, control in self.shape_knobs.items()},
                            protect_clothes=self.clothes_protection.isChecked())
            portrait = self._moved(knob, Retouch(**effects, **self._eye_choices(), shape=shape, v2=self.current.portrait.v2,
                                                 method=self.current.portrait.method))
            if not self._change_photo(knob.name, knob=knob, portrait=portrait):
                return
            if shape.protect_clothes and any(self.shape_knobs.get(name) is knob for name in self.clothes_held_now):
                self._message(CLOTHES_HELD_NOTE.format(names=tr(dict(BODY_CONTROLS)[next(
                    name for name in self.clothes_held_now if self.shape_knobs.get(name) is knob)])))
            if replace(portrait, v2=Retouch().v2).in_use:
                self._request_detection()
            if self.mask_toggle.isChecked() and self.drag_edit is None:
                self._refresh_mask()
            self._queue_preview()

    def _apply_skin_preset(self):
        if self.current is None or self.current.photo is None:
            return
        smooth, redness, cool = self.skin_preset_picker.currentData()
        portrait = self._kept(replace(self._seen(), smooth=smooth, redness=redness, cool_skin=cool))
        if self._change_photo(combo_label(self.skin_preset_picker), portrait=portrait):
            self._sync()
            self._request_detection()
            self._queue_preview()

    def _portrait_preset(self):
        if self.current:
            portrait = self._kept(replace(self._seen(), smooth=.32, redness=.45, acne=.63,
                                          shine=.21, eye_light=.25, eye_white=.22))     # (no red-eye step: few photos have any)
            if self._change_photo('自然人像', portrait=portrait):
                self._sync()
                self._request_detection()
                self._queue_preview()

    def _sync_method_note(self):
        """The note and the button for a photo whose picture still depends on the first retouching steps."""
        shot = self.current
        former = shot is not None and shot.portrait.method < RETOUCH_METHOD and needs_method(shot.portrait, shot.strokes)
        self.method_note.setVisible(former)
        self.method_renew.setVisible(former)

    def _sync_veins_note(self):
        """Under 眼白血絲 and 臉部立體 while they are in use: why they do nothing here, or that the preview is too small."""
        shot = self.current
        text = ''
        if shot is not None and shot.photo is not None and shot.portrait.eye_veins and shot.analysis is not None:
            text = eye_veins.note(shot.analysis, shot.photo.image.shape[1], shot.photo.size[0])
        set_text(self.veins_note, text)
        self.veins_note.setVisible(bool(text))
        text = face_form.note(shot.analysis) if shot is not None and shot.portrait.face_form and shot.analysis is not None else ''
        set_text(self.form_note, text)
        self.form_note.setVisible(bool(text))
        self._sync_eye_look()

    def _renew_retouch(self):
        """The corrected retouching steps for a photo that was retouched before they existed. Only on request: the
        picture changes."""
        if self.current and self._change_photo(METHOD_RENEW, portrait=replace(self.current.portrait,
                                                                              method=RETOUCH_METHOD)):
            self._sync()
            self._refresh_mask()
            self._queue_preview()

    def _reset_retouch(self):
        if self._change_photo('重設修飾', portrait=Retouch(), strokes=()):
            self._sync()
            self._queue_preview()

    def _reset_shape(self, fields):
        if self.current:
            seen = self._seen()
            portrait = self._kept(replace(seen, shape=replace(seen.shape, **{name: 0. for name, _ in fields})))
            title = '重設身形' if fields == BODY_CONTROLS else '重設五官比例'
            if self._change_photo(title, portrait=portrait):
                self._sync()
                self._queue_preview()

    def _apply_face_preset(self):
        if self.current and self.current.photo is not None:
            fields = dict.fromkeys((name for name, _ in FACE_CONTROLS), 0.)
            fields.update(self.face_preset.currentData())
            seen = self._seen()
            portrait = self._kept(replace(seen, shape=replace(seen.shape, **fields)))
            if self._change_photo(combo_label(self.face_preset), portrait=portrait):
                self._sync()
                self._request_detection()
                self._queue_preview()

    def _brush_selected(self):
        index = self.brush_picker.currentIndex()
        _, key, description = BRUSHES[index]
        set_text(self.brush_hint, description)
        self.canvas.brush = key if self.pages.currentIndex() == 2 and self.portrait_tabs.checkedId() == 3 else None
        self.canvas.radius = self.brush_radius.value / 1000
        if key == 'ai_remove':
            self._sync_spot_tool()
        else:
            self.retry_spot.hide()
            self.stop_spot.hide()
        if self.canvas.brush:
            self.modes.button(2).setChecked(True)
            self._set_view(2)
        self.canvas.update()

    def _clone_selected(self, point):
        self.clone_point = self._input_point(point)
        self._message('仿製來源已設定，現在可塗刷。')

    def _input_point(self, point):
        use_warp = self.canvas.mode == 'after' or (self.canvas.mode == 'split' and point[0] >= self.canvas.split)
        return self.display_warp.input_point(point) if self.display_warp is not None and use_warp else point

    def _add_stroke(self, points):
        if not self.current or not self.current.photo or not self.canvas.brush or not points:
            return
        brush = self.canvas.brush
        if brush == 'light':                        # 2.8: the mask brush (positions in the frame, as the gradients)
            self._light_stroke(tuple(points), True)
            return
        if brush == 'clone' and self.clone_point is None:
            self._message('先按住 Alt／Option 點選仿製來源。')
            return
        if brush == 'liquify' and len(points) < 2:
            return
        original = tuple(map(self._input_point, points))
        if brush == 'ai_remove':
            if self.spot_abort is None:
                self.pending_spot = (self.current, original, self.canvas.radius, self.brush_strength.value / 100)
                self._run_spot()
            return
        stroke = Stroke(brush, original, self.canvas.radius, self.brush_strength.value / 100,
                        self.clone_point if brush == 'clone' else None)
        if self._change_photo(combo_label(self.brush_picker), strokes=self.current.strokes + (stroke,)):
            self._queue_preview(1)

    def _sync_spot_tool(self):
        active = self.canvas.brush == 'ai_remove'
        pending = self.pending_spot is not None and self.pending_spot[0] is self.current
        self.stop_spot.setVisible(active and pending and self.spot_abort is not None)
        self.retry_spot.setVisible(active and pending and self.spot_abort is None)
        if active:
            set_text(self.brush_hint, self.spot_message if pending else BRUSHES[1][2])

    def _stop_spot(self):
        if self.spot_abort is not None:
            self.spot_abort.set()
            self.spot_abort = None
            self.spot_message = '已取消修復。選區與歷史保持原狀。'
            self._sync_spot_tool()

    def _run_spot(self):
        if self.spot_abort is not None or self.pending_spot is None:
            return
        shot, points, radius, strength = self.pending_spot
        if shot is not self.current or not shot.photo:
            return
        try:
            selection = spot_selection(shot.photo.image.shape[:2], points, radius)
        except ValueError as error:
            self.spot_message = f'修復未套用。{error}'
            self._sync_spot_tool()
            return
        if len(shot.strokes) >= 2000 or len(selection.alpha) + sum(
                len(s.selection.alpha) for s in shot.strokes if s.selection) > 5_000_000:
            self.spot_message = '區域資料過大。請先另存修圖結果。'
            self._sync_spot_tool()
            return
        stroke = Stroke('region', (points[0],), radius, strength, selection=selection)
        cancel = self.spot_abort = Event()
        self.spot_message = '正在準備修復…'
        self._sync_spot_tool()

        def completed(error):
            if self.spot_abort is not cancel:
                return
            self.spot_abort = None
            if error:
                self.spot_message = f'修復未套用。{error}'
            else:
                self.pending_spot = None
            self._sync_spot_tool()
            if not error and self.canvas.brush == 'ai_remove':
                set_text(self.brush_hint, 'LaMa · CPU · 補景為推估內容，可復原。')

        def progress(value):
            if self.spot_abort is cancel and value.total and value.stage.startswith('LaMa'):
                self.spot_message = f'LaMa · CPU · 修復區塊 {value.completed} / {value.total}'
                self._sync_spot_tool()

        self._prepare_repair('AI 污點移除', shot.strokes + (stroke,), cancel, completed, progress)

    def _prepare_repair(self, title, strokes, cancel, completed, progress):
        """Validate a proposed repair with the settled preview pipeline before saving it.

        3.0 (owner, 2026-12-26): the repair goes on when another photo is shown, and is applied to its photo when
        done, as one step that can be undone. What counts is that the photo's file and settings are the ones the
        repair was asked for (the count of previews said "changed" for a photo that was only left and shown again).
        It is applied also when another folder is open by then, or a filter hides the photo: the repair is the
        photo's (it had to be asked for again). Not to a photo that was deleted meanwhile."""
        self._finish_drag_edit()
        shot = self.current
        prior, signature, asked_for = shot.strokes, shot.signature, EditSettings.from_edit(shot).changes()

        def as_asked():
            now = EditSettings.from_edit(shot).changes()
            return (self.photo_index.get(shot.path) is shot and shot.path not in self._deleted_paths()
                    and shot.signature == signature and shot.strokes == prior
                    and all(now[name] is value or (name != 'match' and now[name] == value)
                            for name, value in asked_for.items()))
        source, color, optics, portrait, _, analysis, film = self._render_snapshot(shot)
        path, raw, negative = shot.path, shot.raw, shot.negative
        redevelop = shot.decoded_options != (raw, negative)

        def work(report):
            def stage(event):
                if cancel.is_set() or self.close_stop.is_set():
                    raise CancelledError('已取消修復。選區與歷史保持原狀。')
                report(event)

            pixels = (load_photo(path, PREVIEW, raw_options=raw, negative=negative,
                                 progress=lambda *event: stage(PreviewProgress(*event))).image
                      if redevelop else source)
            PreviewRenderer(scopes=False).render(pixels, color, optics, portrait, strokes, analysis, film, progress=stage)
            if cancel.is_set():
                raise CancelledError('已取消修復。選區與歷史保持原狀。')

        def done(_, error):
            if cancel.is_set():
                return None
            if not error and not as_asked():
                error = '照片或設定已變更。請重試修復。'
            if not error:
                shown = self.current is shot and shot.photo is not None
                if not (shown and self._change_photo(title, strokes=strokes)):
                    change = PhotoChange.apply(shot, strokes=strokes)       # its photo is not the one shown
                    if change is not None:
                        self._record_edit(title, (change,))
                if shown:
                    self._queue_preview(1)
            completed(error)
            return error

        self._job(work, self._repair_begun(shot, cancel, done), busy=False, pool=self.repair_pool, progress=progress)

    def _bind_edit_knob(self, knob, callback):
        knob.changed.connect(lambda: callback(knob))
        knob.slider.sliderReleased.connect(self._finish_drag_edit)

    def _change_photo(self, title, *, knob=None, gesture=None, **values):
        shot = self.current
        if not shot or not shot.photo or self.syncing:
            return False
        if knob is not None and knob.slider.isSliderDown():
            gesture = knob
        if self.drag_edit is not None and self.drag_edit[0] is not gesture:
            self._finish_drag_edit()
        if values.keys() & {'optics', 'film'}:      # (the version of glow follows the first and the last of it: glow2.settled)
            began = self.drag_edit[2].before if self.drag_edit is not None else {}
            values['optics'] = glow2.settled(values.get('optics', shot.optics), values.get('film', shot.film),
                                             began.get('optics', shot.optics), began.get('film', shot.film), shot.optics)
            values['optics'] = denoise_order.settled(values['optics'], began.get('optics', shot.optics))
            if values['optics'].masks is not shot.optics.masks:     # 3.3: a mask keeps the number it was made with
                values['optics'] = replace(values['optics'], masks=mask_numbers.settled(values['optics'].masks, shot.optics.masks))
        change = PhotoChange.apply(shot, **values)
        if change is None:
            return False
        if gesture is None:
            self._record_edit(title, (change,))
        else:
            if self.drag_edit is None:
                self.drag_edit = gesture, title, change
            else:
                first_change = self.drag_edit[2]
                for name, value in change.before.items():
                    first_change.before.setdefault(name, value)
                first_change.after.update(change.after)
            self._sync_history()
        if change.after.keys() & {'portrait', 'strokes'}:
            self._sync_method_note()            # (a slider pulled to 0 or up from it, a spot healed)
        if change.after.keys() & {'optics', 'film'}:
            self._sync_glow_note()
        if 'geometry' in values:
            self.eyes.sync()                    # (3.1: a turn is shown on the eye too)
            if shot.optics.sky.active or shot.optics.scene_effects.active:
                self._queue_preview()           # (a new sky stays upright)
        return True

    def _let_go(self):
        """End what the mouse holds (a slider, a curve point, a colour wheel, a stroke or a handle on the photo) as
        if its button had been let go, and record that drag. For whatever changes the photo, the page or the
        settings under a held button (a key pressed during a drag). The widget would go on otherwise: its next
        step was an edit of the photo that came next; and a widget that is hidden never hears of the release, so
        that a slider stayed "held" and took later values for a drag."""
        if self.letting_go:
            return
        self.letting_go = True
        try:
            # A number that is still being typed is entered, as when the field is left: the photo can change without
            # that (a rating that takes it out of the filtered list), and Enter then set the next photo's value.
            field = QApplication.focusWidget()
            if (isinstance(field, QAbstractSpinBox) and self.editor_panel.isAncestorOf(field)
                    and field.lineEdit().isModified()):
                field.interpretText()
            for slider in self.findChildren(QSlider):
                if slider.isSliderDown():
                    release_button(slider)
            self.curve_editor.let_go()
            for widget in (self.color_wheel, self.light_wheel, self.rays_panel.wheel):
                if widget.dragging:
                    release_button(widget)
            if self.lens_panel.band.drag:
                release_button(self.lens_panel.band)
            self.canvas.let_go()
        finally:
            self.letting_go = False
        self._finish_drag_edit()

    def event(self, event):
        # A dialog that comes up on its own during a drag (an export has finished) takes the mouse: the release goes
        # nowhere, the slider stayed held and its adjustment was neither in the history nor saved.
        if event.type() == QEvent.Type.WindowBlocked:
            self._let_go()
        return super().event(event)

    def _finish_drag_edit(self):
        if self.drag_edit is None:
            return
        _, title, change = self.drag_edit
        self.drag_edit = None
        if change.before != change.after:
            self._record_edit(title, (change,))
        else:
            self._sync_history()
        if self.current is not None and self.current.photo is not None:
            self._queue_preview(1)
        if change.after.keys() & {'tone', 'chroma', 'skin', 'match_guard'}:
            self._sync_match_note()         # a strength slider was let go: the sentence gives the new amount

    def _record_edit(self, title, changes):
        changes = tuple(changes)
        self.undo_history.append(HistoryEntry(title, changes))
        self.redo_history.clear()
        self._mark_saved(change.shot for change in changes)
        self._sync_history()
        self._follow_lens(changes)
        self._reload_changed_development(changes)

    def _reload_changed_development(self, changes):
        reload_current = False
        for change in changes:
            if not change.after.keys() & {'raw', 'negative'}:
                continue
            shot = change.shot
            shot.reference_epoch = -1
            self._invalidate_match(shot)
            before, after = change.before.get('raw'), change.after.get('raw')
            same_frame = (before is not None and after is not None
                          and 'negative' not in change.after and _same_frame(before, after))
            if (same_frame and shot is self.current and shot.photo is not None
                    and shot.decoded_options is not None and not self.gallery_open):
                # Same photo/geometry: retain the current canvas, pan, zoom,
                # scopes and analysis while a new RAW source is rendered.
                self.detail_source = self.detail_renderer = None
                self.detail_revision = -1
                self.detail_level = None
                self._queue_preview(1)
            else:
                shot.photo = None
                shot.compare_photo = None
                shot.decoded_options = None
                shot.analysis = None
                reload_current = reload_current or shot is self.current
        if reload_current:
            self._select(self.photos.index(self.current))

    def _develop_options(self):
        self.eyes.leave()                   # (what is chosen there is to be seen)
        shot = self.current
        if shot is None or shot.photo is None or self.batch_job is not None or self.export_job is not None:
            return
        selected = self._selected_photos()
        dialog = DevelopDialog(self, shot, len(selected))
        result = exec_localized(dialog)
        if result == QDialog.DialogCode.Accepted:
            raw, negative = dialog.changes()
            self._finish_drag_edit()
            changes = []
            for entry in selected if dialog.apply_to_selection.isChecked() else (shot,):
                self._read_external_settings(entry)
                # Only what the dialog sets: the photo keeps its white balance, detail settings, lens correction and
                # Distortion (which photos that are not RAW have too).
                options = (replace(entry.raw, **{name: getattr(raw, name) for name in
                                                 ('engine', 'method', 'recovery', 'shadows', 'noise')})
                           if entry.path.suffix.lower() in RAW_EXTS else entry.raw)
                change = PhotoChange.apply(entry, raw=options, negative=negative)
                if change is not None:
                    changes.append(change)
            if changes:
                self._record_edit('RAW 顯影與底片轉正', changes)
                self._sync()

    def _diffusion_changed(self, *_):
        if self.current is not None and self.current.photo is not None:
            optics, mode = self.current.optics, self.diffusion_mode.currentData()
            values = dict(diffusion_mode=mode, diffusion_scope=self.diffusion_scope.currentData())
            if mode not in colour_mist.MODES:
                values['diffusion_ring'] = 0.       # (it belongs to those: hidden it would only keep the photo marked as edited)
            elif mode != optics.diffusion_mode and not optics.diffusion_amount:
                values['diffusion_amount'] = .5     # one filter: with 0 nothing would be seen of the one just chosen
            if self._change_photo('光學擴散', optics=replace(optics, **values)):
                self._sync()
                self._queue_preview()

    def bright_spot(self, at):
        """For the two light panels: the middle of the nearest place in the picture that looks like a source of light, for a
        light at `at` (fractions of the frame, as the answer), or None and a line that says so."""
        shot, maps = self.current, self.display_ai_mattes
        depth, subject = maps.get('_rays_aux') or (None, None)      # what the preview found out anyway
        lamps = maps.get('_light_scene')
        if lamps is not None and depth is None and subject is None:
            depth, subject = lamps.depth, lamps.relief if lamps.subject is None else lamps.subject
        spot = bright_spots.nearest(self.sky_panel.seen(shot), at, depth=depth, subject=subject, geometry=shot.geometry, crop=shot.crop)
        if spot is None:
            self._message('照片裡找不到像光源的亮處，光源沒有移動。')
            return None
        return round(spot[0], 4), round(spot[1], 4)

    def _snap_lamp(self):
        panel = self.studio_controls
        if self.current is None or self.current.photo is None or not panel.lights:
            return
        self._let_go()
        light = panel.lights[panel.selected]
        spot = self.bright_spot((light.x, light.y))
        if spot is not None:
            panel.move_light('吸附到最近的亮處', *spot)

    def _show_lights_turned(self):
        """Position and direction in the two light panels are those that are seen: turning the photo changes them."""
        shot = self.current
        if shot is not None and shot.photo is not None:
            self.rays_panel.display(shot.optics.rays)
            if self.canvas.light_gizmo is not None:
                self.studio_controls.show_turned(shot.geometry)

    def _sync_optics(self, photo_ready):
        optics = self.current.optics if photo_ready and self.current else Optics()
        self.lens_panel.setEnabled(photo_ready)
        self.lens_panel.display(optics.lens)
        self.rays_panel.setEnabled(photo_ready)
        self.rays_panel.display(optics.rays)
        self.sky_panel.display(self.current)
        self.effects_panel.display(self.current)
        if self.canvas.light_gizmo is not None:
            self._sync_lamps(photo_ready, optics)
        with QSignalBlocker(self.diffusion_mode), QSignalBlocker(self.diffusion_scope):
            self.diffusion_mode.setCurrentIndex(self.diffusion_mode.findData(optics.diffusion_mode))
            self.diffusion_scope.setCurrentIndex(self.diffusion_scope.findData(optics.diffusion_scope))
        note = MIST_NOTES.get(optics.diffusion_mode, '')
        set_text(self.mist_note, note)
        self.mist_note.setVisible(bool(note))
        if not note and (self.ring_knob.slider.hasFocus() or self.ring_knob.box.hasFocus()):
            self.optical_knobs['diffusion_radius'].slider.setFocus()        # (Qt gives it to the next control: 重設光學效果)
        self.ring_knob.setVisible(bool(note))
        self._sync_glow_note()

    def _check_models(self, then=None):
        """Whether a model is installed is answered from the SHA-256 of its whole file, kept for the session: asked
        for the first time on the interface thread (the model library, a depth mask, Lens Blur) the window stood
        still while up to half a gigabyte was read. Asked once here, on a worker, shortly after the start."""
        models = self.models

        def done(_result, _error):
            self.models_checked = True
            if self.canvas.light_gizmo is not None:
                self._sync_optics(self.current is not None and self.current.photo is not None)
            if then is not None:
                then()
        if then is not None:
            self._message('正在核對模型檔案…')
        def read(report):
            for model in REGISTRY:
                report('')                  # (a closing window waited 4 s for the rest of the files)
                models.location(model)
        self._job(read, done, busy=False, pool=self.warm_pool)

    def _model_center(self):
        if not self.models_checked:
            if not self.models_awaited:     # (pressed again meanwhile: one library, not one on top of another)
                self.models_awaited = True
                self._check_models(self._model_center)
            return
        image = self.current.photo.image if self.current is not None and self.current.photo is not None else None
        families = {model.family for model in REGISTRY}
        before = {name: self.models.model_path(name) for name in families}
        exec_localized(ModelDialog(self, self.models, image))
        self._sync_optics(image is not None)
        if any(before[name] != self.models.model_path(name) for name in families):
            light_scene.forget()
            self.preview_renderer = PreviewRenderer(defer_v2=True, keep_going=True)
            self.live_renderer = PreviewRenderer(live=True)
            self.scope_renderer = PreviewRenderer(live=True)    # 2.8: the scopes of a zoomed-in drag frame
            self.detail_renderer = None
            self.display_ai_mattes = {}
            self._queue_preview(1)
        self._raw_denoise_model_arrived()

    def _undo_can_cancel_match(self):
        request = self.matching.get(self.current)
        latest = self.undo_history[-1] if self.undo_history else None
        return (request is not None and request.reference_epoch == self.reference_epoch
                and request.previous_edit is latest)

    def _sync_history(self):
        idle = self.batch_job is None
        if self.drag_edit is not None:
            undo_title = self.drag_edit[1]
        elif self._undo_can_cancel_match():
            undo_title = '進行中的追色'
        else:
            undo_title = self.undo_history[-1].title if self.undo_history else ''
        redo_title = self.redo_history[-1].title if self.redo_history else ''
        set_text(self.undo_action, f'復原「{undo_title}」' if undo_title else '復原')
        set_text(self.redo_action, f'重做「{redo_title}」' if redo_title else '重做')
        self.undo_action.setEnabled(idle and bool(undo_title))
        self.redo_action.setEnabled(idle and bool(redo_title) and self.drag_edit is None)
        self.undo_button.setEnabled(self.undo_action.isEnabled())
        set_tooltip(self.undo_button, self.undo_action.text().replace('&&', '&'))
        for button_, action in ((self.toolbar_undo, self.undo_action), (self.toolbar_redo, self.redo_action)):
            button_.setEnabled(action.isEnabled())
            shortcut = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            button_.setToolTip(f"{action.text().replace('&&', '&')}  ·  {shortcut}")
        self._steps_changed()

    def _undo(self):
        self._step_history(forward=False)

    def _redo(self):
        self._step_history(forward=True)

    def _step_history(self, *, forward):
        if self.batch_job is not None:
            return
        self._let_go()
        self._commit_crop()                     # Ctrl+Z with the crop tool open takes back the crop just made
        self._finish_drag_edit()
        if not forward and self._undo_can_cancel_match():
            self._invalidate_match(self.current)
            self._sync()
            self._message('已取消尚未套用的追色')
            return
        source = self.redo_history if forward else self.undo_history
        target = self.undo_history if forward else self.redo_history
        if not source:
            return
        entry = source.pop()
        target.append(entry)
        self._through_steps((entry,), forward)
        action = '重做' if forward else '復原'
        self._message(f'已{action}「{entry.title}」')

    def _queue_preview(self, delay=24):
        self._cancel_running_preview()
        self._stop_look()
        self.preview_revision += 1
        self.preview_failed = self.detail_failed = False
        self.detail_timer.stop()
        if self.gallery_open or self.current is None or self.current.photo is None:
            self.canvas.detail_after = None
            return
        if self.current in self.detecting:
            self.canvas.detail_after = None
            self.preview_timer.stop()
            self.live_timer.stop()
            self._show_preview_progress(PreviewProgress('AI 偵測人物…'))
            return
        plan = self._live_plan(self.current)
        exact = plan is not None and plan[0] == 'colour'
        dragging = self.drag_edit is not None
        # A device-pixel frame is about to replace what is on screen (within one frame time).
        tiled = (plan is not None and plan[2] is not None
                 and (dragging or self._live_after_release(plan)))
        if not tiled:
            # Nothing sharp is coming: drop the full-size frame now, as before. Otherwise it stays for the
            # few milliseconds until the new frame lands, so a drag does not start with a soft flash.
            self.canvas.detail_after = None
            self.canvas.live_after = None
        if not exact:
            self.live_exact = False
        if dragging:
            self._show_preview_progress(PreviewProgress(
                '即時預覽' if exact else '快速預覽 · 鬆開後處理'), active=False)
            self.preview_timer.stop()
            if not self.live_running and not self.live_timer.isActive():
                self.live_timer.start(0 if plan is not None else 12)
        else:
            if plan is not None and self._live_after_release(plan):
                # Not a drag (release, click, key, undo): the same frame first, the settled render (scopes,
                # masks, full-size detail) right behind it.
                if not self.live_running and not self.live_timer.isActive():
                    self.live_timer.start(0)
            else:
                self.live_timer.stop()
            self._show_preview_progress(PreviewProgress('等待預覽渲染…'))
            self.preview_timer.start(delay)

    def _render_snapshot(self, shot, *, seen=True):
        """`seen` False: for a file that is written, without what is only a way of looking at the photo."""
        color = (self._effective_match(shot), shot.tone/100, shot.chroma/100, shot.skin/100, shot.grade, shot.match_guard,
                 shot.match_regions)
        # (Healed spots need no analysis: they are drawn without it, with the photo's own method.)
        portrait = shot.portrait if shot.analysis is not None else Retouch(v2=shot.portrait.v2, method=shot.portrait.method)
        film = self._hover_film(shot) or self._trial_film(shot) or shot.film
        # (a look that is only tried is drawn as it will be when it is applied)
        optics = shot.optics if film is shot.film else glow2.settled(shot.optics, film, shot.optics, shot.film)
        page = getattr(self, 'mask_page', None)     # (a window that has no mask page yet, or a stand-in, hides nothing)
        if seen and page is not None:
            optics = page.viewed(optics)            # 3.3: 「隱藏全部效果」 of the mask page, in what is looked at only
        # (the frame of these settings: a settled preview develops the photo again first when its white balance was changed)
        optics = facing(optics, shot.geometry)
        if optics.masks:
            optics = colour_range.on_frame(optics, shot.raw, shot.negative, colour_range.as_shot_of(shot.photo), shot.file)
        return shot.photo.image, color, optics, portrait, tuple(shot.strokes), shot.analysis, film

    def _kelvin_change(self, shot):
        """(decoded Kelvin, wanted Kelvin) when only the RAW white balance differs from the decoded frame."""
        wb = shot.photo.as_shot_wb
        options = shot.raw, shot.negative
        decoded = shot.decoded_options
        if (wb is not None and wb.adjustable and decoded is not None
                and options[1] == decoded[1] and options[1].mode == 'off'
                and replace(decoded[0], wb_kelvin=options[0].wb_kelvin) == options[0]
                and options[0].wb_kelvin != decoded[0].wb_kelvin):
            return decoded[0].wb_kelvin or wb.kelvin, options[0].wb_kelvin or wb.kelvin
        return None

    def _live_plan(self, shot):
        """How the next interactive frame can be made (2.4.1):

        ('colour', base, tile, None)  only the colour cube follows the settled base frame: exact, native core, at the
                                preview's size or, when the photo is drawn larger and the full-size frame is in
                                memory, the visible part at device pixels (`tile` = (base, region, size));
        ('based', base, tile, side)   other stages too: the drag renderer on the settled base frame, size by Pace
                                (or on the whole photo at device pixels, `tile`, while frames stay fast);
        None                    the drag changes retouch, analysis or denoise: 2.4.0's 520 px renderer."""
        if shot is None or shot.photo is None or self.gallery_open or shot in self.detecting:
            return None
        base = self.preview_renderer.base
        if base is None:
            return None
        _, color, optics, portrait, strokes, analysis, film = self._render_snapshot(shot)
        effective = film.apply_optics(optics) if film is not None else optics
        key = portrait, tuple(strokes), analysis, denoise_key(effective)
        if not base.matches(shot.photo.image, *key):
            # 2.5: a Portrait V2 drag. The settled render kept its frame from before V2; V2 is applied to that at
            # the preview's own size. A V2 frame costs the same at 520 px as at 1560 (measured 152 against 182 ms
            # on 2 cores: the time is in the fields, not the pixels), so the 520 px renderer only made it blurred.
            before = self.preview_renderer.base_v2
            if (before is not None and portrait.v2.active and before.matches(
                    shot.photo.image, replace(portrait, v2=type(portrait.v2)()), tuple(strokes), analysis,
                    denoise_key(effective))):
                self.live_pace.side(max(before.image.shape[:2]), ('portrait-v2',))     # its own pacing record
                return 'based', before, None, None
            return None
        lens_view = self.lens_panel.view_mode()
        guarded = (color[5] is not None or bool(color[6])) and color[0] is not None
        exact = live_view.colour_only(optics, film, guarded, lens_view)
        tile = None
        if self.stage_stack.currentWidget() is self.canvas:
            native = None
            if self.canvas.needs_detail() and self.detail_renderer is not None and self.detail_source is not None:
                native = self.detail_renderer.base
                if native is not None and not native.matches(self.detail_source, *key):
                    native = None
            if native is not None:
                spec = self.canvas.live_tile(native.image.shape)
                # The cube works on any part of the frame. With other stages: the whole photo in view is
                # rendered as a frame at device pixels; a part of it (zoomed in) is rendered as that region of
                # the full-size frame, which the colour and effect tiles can do (not Lens Blur, Creative Rays,
                # the content guard or the provisional white balance, which need the whole frame).
                whole = live_view.whole_view(spec)
                regional = (spec is not None and not whole and not guarded and not effective.lens.active
                            and not effective.rays.active and self._kelvin_change(shot) is None
                            and self._sky_in_hand(effective.sky) and self._effects_in_hand(effective.scene_effects)
                            and self.live_pace.fits(spec.region[2] * spec.region[3],
                                                    self._pace_key(optics, film)))
                if spec is not None and (exact or ((whole or regional) and not lens_view)):
                    tile = native, spec
            elif exact:
                # Fit view of the preview: the frame is coloured whole and averaged to device pixels on the
                # worker, by the function the canvas uses for the settled preview, so the two are the same
                # pixels (averaging first would differ wherever neighbours straddle a clipping point).
                spec = self.canvas.live_tile(base.image.shape, margin=0)
                if spec is not None and spec.grid is not None and spec.rel == (0, 0, *spec.grid):
                    tile = base, spec
        side = None
        if not exact:
            side = self.live_pace.side(max(base.image.shape[:2]), self._pace_key(optics, film))
            if side is not None and (tile is None or live_view.whole_view(tile[1])):
                tile = None                  # frames are slow at full size: a smaller preview-based frame
        return ('colour' if exact else 'based'), base, tile, side

    def _sky_in_hand(self, edit):
        """Whether the full-size frame of the last settled render has this very sky on it: while one of the sky's own sliders is
        dragged it would be laid on the whole frame for every step."""
        if not edit.active:
            return True
        plan = self.detail_mattes[1].get('_sky') if self.detail_mattes is not None else None
        return plan is not None and plan.edit == edit

    def _effects_in_hand(self, edit):
        """The same for 場景特效."""
        plan = self.detail_mattes[1].get('_effects') if self.detail_mattes is not None else None
        return not edit.active or plan is not None and plan.edit == edit

    @staticmethod
    def _pace_key(optics, film):
        """Which stages a drag frame runs, without their amounts: Pace keeps its size while one slider moves."""
        effective = film.apply_optics(optics) if film is not None else optics
        soft = (effective.diffusion_mode, bool(effective.diffusion_ring)) if effective.diffusion_amount else None
        return tuple(bool(getattr(effective, name)) for name in (
            'glow', 'halation', 'vignette', 'texture', 'clarity', 'dehaze', 'grain', 'bloom',
            'relight')) + (soft, effective.lens.active, effective.rays.active, effective.sky.active, effective.scene_effects.kind, len(effective.masks),
                                    len(effective.studio_lights), effective.light_model, effective.glow_model,
                                    *(any(map(uses, effective.masks)) for uses in (
                                        lambda m: m.texture, lambda m: m.clarity, mask_grade.graded)))

    def _live_after_release(self, plan):
        """Whether one more interactive frame should follow a change that is not a drag (release, key, undo):
        always for the exact colour frame; for other stages only to bring a device-pixel frame that is already
        on screen up to the final value."""
        return plan[0] == 'colour' or (plan[2] is not None and self.canvas.live_after is not None)

    def _start_live_preview(self):
        shot, drag = self.current, self.drag_edit
        if self.live_running or shot is None or shot.photo is None:
            return
        plan = self._live_plan(shot)
        if drag is None and (plan is None or not self._live_after_release(plan)):
            return
        revision = self.preview_revision
        self.live_running = True
        snapshot = self._render_snapshot(shot)
        snapshot = *snapshot[:2], colour_range.as_stored(snapshot[2]), *snapshot[3:]     # (`cached_ai` has them by these names)
        frame_shape = shot.photo.size[::-1]
        cached_ai = self.display_ai_mattes
        lens_view = self.lens_panel.view_mode()
        # Freeze all settings before dispatching the worker. The cached image
        # remains immutable until an exact source/frame is ready.
        temperatures = self._kelvin_change(shot)
        renderer, scope_renderer = self.live_renderer, self.scope_renderer
        kind = plan[0] if plan is not None else None
        tile = None                         # (no plan, no tile: `complete` asks for it after a drag that has ended)
        watch = live_view.Stopwatch()

        if kind == 'colour':
            _, base, tile, _ = plan
            color, film = snapshot[1], snapshot[6]
            held, display = self.live_cube, self.live_display
            cube_key = (color[0], color[1:5], film)

            def work(_):
                if (held is not None and held[0][0] is cube_key[0] and held[0][1:] == cube_key[1:]):
                    cube = held[1]
                else:
                    cube = build_cube(*color[:5], film=film)
                pre = live_view.KelvinPreview.between(*temperatures) if temperatures else None
                whole = tile is None or tile[0] is base
                frame = base.image if whole else display.get(tile[0].image, tile[1])
                sample = np.ascontiguousarray(base.image[::4, ::4])
                if pre is not None:
                    frame, sample = pre.apply(frame), pre.apply(sample)
                image, pixels = live_view.colour_frame(frame, cube)
                if whole and tile is not None:
                    image = reduced_image(image, *tile[1].grid) or image
                samples = live_view.histogram_counts(sample, cube, stride=1)
                # The scopes over the sliders count the pixels the settled preview's do (ScopeData.sample).
                step = ScopeData.step(base.image.shape)
                if step == 4:
                    counted = samples
                else:
                    counted = np.ascontiguousarray(base.image[::step, ::step])
                    counted = live_view.histogram_counts(counted if pre is None else pre.apply(counted), cube, stride=1)
                return cube, image, samples, ScopeData.sample(counted)
        elif kind == 'based':
            _, base, tile, side = plan
            pre = live_view.KelvinPreview.between(*temperatures) if temperatures else None
            held, display = self.live_based, self.live_display
            regional = tile is not None and not live_view.whole_view(tile[1])
            native_ai = (self.detail_mattes[1] if self.detail_mattes is not None and tile is not None
                         and self.detail_mattes[0] is tile[0] else cached_ai)

            def work(_):
                frame = base
                if regional:
                    # A zoomed-in view: that region of the full-size frame, as the settled full-size render
                    # has it, reduced to device pixels when the view shows more than one frame pixel each.
                    x, y, w, h = tile[1].region
                    output = renderer.render(*snapshot, cached_ai=native_ai, frame_shape=frame_shape,
                                             base=tile[0], region=(x, y, x + w, y + h),
                                             workers=min(4, os.cpu_count() or 1))
                    pixels = output[0]
                    if tile[1].size != (w, h):
                        pixels = cv2.resize(pixels, tile[1].size, interpolation=cv2.INTER_AREA)
                    image, spent = live_view.frame_image(pixels), watch.seconds()
                    # The frame is a part of the picture; the scopes are of all of it: the preview frame at
                    # their size, by a renderer of its own (this one keeps the full-size frame's maps).
                    small = scope_renderer.render(*snapshot, cached_ai=cached_ai, frame_shape=frame_shape, base=base,
                                                  side=ScopeData.SIDE, workers=min(2, os.cpu_count() or 1))[0]
                    return output, image, None, spent, small
                if tile is not None:
                    if held is not None and held[0] is tile[0] and held[1] == tile[1]:
                        frame = held[2]
                    else:
                        frame = replace(tile[0], image=display.get(tile[0].image, tile[1]))
                output = renderer.render(*snapshot, cached_ai=cached_ai, frame_shape=frame_shape,
                                         lens_view=lens_view, base=frame, side=side, pre=pre,
                                         workers=min(4, os.cpu_count() or 1))
                return output, live_view.frame_image(output[0]), frame, watch.seconds(), output[0]
        else:
            def work(_):
                if temperatures is not None:
                    source = quick_kelvin_preview(snapshot[0], *temperatures)
                    return renderer.render(source, *snapshot[1:], cached_ai=cached_ai, frame_shape=frame_shape,
                                           lens_view=lens_view, origin=snapshot[0])
                return renderer.render(*snapshot, cached_ai=cached_ai, frame_shape=frame_shape, lens_view=lens_view)

        if kind != 'colour':
            # 2.8 (owner 2026-12-24: "the graph above the sliders should change while I drag, not after the
            # render; I have to guess whether a channel clips"): every drag frame brings the scopes of the whole
            # picture with it, counted on the worker. Until now only the settled preview did.
            frame_work = work

            def work(status):
                output = frame_work(status)
                whole = output[4] if kind == 'based' else output[0]
                return output, ScopeData.sample(whole), np.ascontiguousarray(whole[::Histogram.STRIDE, ::Histogram.STRIDE])

        def complete(output, error):
            self.live_running = False
            current = (self.current is shot and not error and revision > self.live_revision
                       and (self.drag_edit is drag or kind == 'colour' or tile is not None))
            scope_data = None
            if not error and kind == 'colour':
                *output, scope_data = output
            elif not error:
                output, scope_data, samples = output
            if current and kind == 'colour':
                cube, image, samples = output
                self.live_cube = cube_key, cube
                self.live_revision = revision
                if tile is None:
                    self.canvas.live_after = None
                    self.canvas.after = image
                else:
                    self.canvas.live_after = DetailImage.tile(image, tile[0].image.shape, tile[1])
                self.canvas.detail_after = None
                self.live_exact = temperatures is None and tile is not None
                self._show_histogram(shot, samples)
                self._show_scopes(scope_data)
                self.canvas.update()
            elif current and kind == 'based':
                (pixels, self.display_warp, _, _, _), image, frame, spent, _ = output
                self.live_pace.record(spent, pixels.shape[0] * pixels.shape[1])
                self._show_histogram(shot, samples)
                self._show_scopes(scope_data)
                self.live_revision = revision
                if tile is None:
                    self.canvas.live_after = None
                    self.canvas.after = image
                else:
                    if frame is not None:
                        self.live_based = tile[0], tile[1], frame
                    self.canvas.live_after = DetailImage.tile(image, tile[0].image.shape, tile[1])
                    self.canvas.detail_after = None
                self.canvas.update()
            elif current:
                pixels, self.display_warp, _, _, _ = output
                self.live_revision = revision
                self.canvas.live_after = None
                self.canvas.after = photo_image(pixels)
                self._show_histogram(shot, samples)
                self._show_scopes(scope_data)
                self.canvas.update()
            elif error and (kind == 'colour' or tile is not None):
                self.canvas.live_after = self.canvas.detail_after = None
                self.live_exact = False
                self.canvas.update()
            if self.preview_revision > revision and (self.drag_edit is not None or kind == 'colour'
                                                     or tile is not None):
                self.live_timer.start(0)

        self._job(work, complete, busy=False, pool=self.live_pool)

    def _show_scopes(self, data):
        """The scopes over the sliders, the clipped shares beside them and the histogram behind the curve."""
        self.scopes.set_data(data)
        set_text(self.clip_readout, f'黑 {data.blacks:.1%}   白 {data.whites:.1%}')
        self.curve_editor.histogram = data.histogram
        self.curve_editor.update()

    def _show_histogram(self, shot, samples):
        """Give the histogram a sample of the photo's whole developed frame (every 4th pixel of the settled
        preview, or of a drag's frame); it shows the part the canvas shows."""
        self.histogram_frame = shot, samples
        self.histogram_key = None
        self._follow_histogram()

    def _follow_histogram(self):
        """The histogram counts the picture as it is shown: the developed frame through the photo's geometry,
        inside its crop. While the crop tool is open the whole frame is on screen and the histogram is of the
        window being drawn: of what will be kept. A crop, a turn or a Geometry slider needs no new preview, so
        this is called whenever the canvas repaints and does nothing unless the canvas shows another geometry
        or crop than the histogram (two tuples compared)."""
        held = self.histogram_frame
        if held is None or held[0] is not self.current:
            return
        canvas = self.canvas
        key = canvas.geometry, tuple(canvas.crop_edit if canvas.crop_edit is not None else canvas.crop)
        if key != self.histogram_key:
            self.histogram_key = key
            turned = self.histogram_turned
            if turned is None or turned[0] is not held[1] or turned[1] != key[0]:
                # The sample through the geometry is kept: a crop handle dragged on a straightened picture
                # then only cuts a window out of it (0.3 ms instead of 3.4 ms a step, measured).
                turned = self.histogram_turned = (held[1], key[0],
                                                  look_thumbnail.shown(held[1], key[0], (0., 0., 1., 1.)))
            shown = crop_pixels(turned[2], key[1])
            self.histogram.set_samples(shown)
            analysis = held[0].analysis                     # 3.3: 明暗分區 counts the same picture (zone_scope)
            self.scopes.set_shown(held[1], *key, shown, None if analysis is None else analysis.faces)

    def _start_preview(self):
        shot = self.current
        if (self.gallery_open or self.preview_running or self.drag_edit is not None or not shot
                or not shot.photo or shot in self.detecting):
            return
        revision = self.preview_revision
        if self.last_preview == revision:
            return
        self.preview_running = True
        abort = self.preview_abort = Event()
        snapshot = self._render_snapshot(shot)
        frame_shape = shot.photo.size[::-1]
        options = shot.raw, shot.negative
        # 2.8: a frame developed while the AI noise reduction's model was missing is developed again once the
        # model is there (it kept the settings' name and stayed on screen without the step; the export had it).
        source_changed = shot.decoded_options != options or (shot.photo.ai_missing and raw_denoise.available())
        # The 原圖 side has its own settings. 2.8: it is developed again when they change (noise amounts beside a
        # Kelvin edit or the AI noise reduction), and it stands in for the photo only when it is those settings'
        # frame; before, a frame from before such a change was shown as the developed photo after the white
        # balance went back to As Shot, without the noise amounts the photo has.
        compare_options = _comparison_options(options)
        compare_ready = shot.compare_photo is not None and shot.compare_options == compare_options
        original = shot.compare_photo if compare_ready and compare_options == options else None
        kelvin = source_changed and self._kelvin_change(shot) is not None
        renderer = self.preview_renderer
        lens_view = self.lens_panel.view_mode()
        # The frame shows the photo's own settings (no preset being tried, no depth view): it can be its thumbnail.
        own_look = self._own_look(shot)
        current_photo = shot.photo

        def work(report):
            def stage(event):
                if abort.is_set():
                    raise CancelledError('已取消預覽')
                report(event)
            decoded_photo = compared = None

            def develop(pair):
                return load_photo(shot.path, PREVIEW, raw_options=pair[0], negative=pair[1], keep_wide=True,
                                  progress=lambda *event: stage(PreviewProgress(*event)))
            if source_changed:
                stage(PreviewProgress('RAW 色溫精確顯影…' if kelvin else 'RAW 重新顯影…'))
                decoded_photo = original if original is not None else develop(options)
            if not compare_ready:
                if compare_options == options:
                    compared = decoded_photo if decoded_photo is not None else current_photo
                else:
                    stage(PreviewProgress('RAW 重新顯影…'))
                    compared = develop(compare_options)
            if source_changed:
                stage(PreviewProgress('更新色溫預覽…' if kelvin else '更新預覽…'))
            source = decoded_photo.image if decoded_photo is not None else snapshot[0]
            shape = decoded_photo.size[::-1] if decoded_photo is not None else frame_shape
            result = renderer.render(source, *snapshot[1:], frame_shape=shape, progress=stage,
                                     lens_view=lens_view, lens_path=shot.file)
            if abort.is_set():
                raise CancelledError('已取消預覽')
            return decoded_photo, compared, result
        def completed(output, error):
            self.preview_running = False
            self.preview_abort = None
            self.last_preview = max(self.last_preview, revision)
            if (self.current is shot and revision == self.preview_revision and self.drag_edit is None
                    and options == (shot.raw, shot.negative)
                    and not self.gallery_open and shot not in self.detecting):
                if error:
                    self.preview_failed = True
                    note = '已取消預覽' if abort.is_set() else '預覽處理失敗'
                    self._show_preview_progress(PreviewProgress(note), active=False)
                    self._message('預覽失敗 · ' + error[:130])
                else:
                    decoded_photo, compared, rendered = output
                    pixels, self.display_warp, scope_data, hair_plan, self.display_ai_mattes = rendered
                    if decoded_photo is not None or not (self.live_exact or self.canvas.needs_detail()):
                        # The interactive tile was provisional (RAW white balance) or is not the settled
                        # result: show the settled preview. An exact tile stays, so nothing on screen changes;
                        # with a full-size frame on its way the tile stays until that is ready.
                        self.canvas.live_after = None
                    self.display_hair = (shot.analysis, shot.portrait.flyaway, hair_plan)
                    self.preview_pixels = pixels
                    if own_look and not self.display_ai_mattes.get('_skipped'):
                        # (a frame without an effect whose model is missing is not kept as the photo's thumbnail)
                        self._thumbnail_from_preview(shot, pixels)
                    self.lens_panel.show_maps(self.display_ai_mattes.get('_lens'))
                    self.rays_panel.show_small_subject()
                    self.sky_panel.show_result(self.display_ai_mattes)
                    self.effects_panel.show_result(self.display_ai_mattes)
                    if 'lens' in (self.display_ai_mattes.get('_skipped') or {}):
                        set_text(self.lens_panel.focus_note, '未套用 · ' + self._skipped_notes()[-1])
                    if compared is not None and compared is not shot.compare_photo:
                        # The comparison side for these settings (other noise amounts): developed with them.
                        shot.compare_photo = compared
                        self.canvas.before = photo_image(compared.image)
                        self.canvas.detail_before = None
                    if compared is not None:
                        shot.compare_options = compare_options
                        if decoded_photo is None:
                            # (Not reached by the editor's own paths: the two frames are published together.)
                            self.detail_source = self.detail_renderer = None
                            self.detail_revision = -1
                            self.detail_level = None
                    if decoded_photo is not None:
                        # Publish the exact RAW source and rendered frame together.
                        # Do not call _select/_show_photo: both clear preview state.
                        shaded = _shade_changed(shot.decoded_options, options)
                        shot.photo = decoded_photo
                        shot.decoded_options = options
                        if shaded and shot.analysis is not None:
                            # The persons are looked for on the frame with its vignetting, as for a photo that is opened with it and
                            # for the file of one nobody opened: kept from the frame of before, a batch gave another file.
                            self._request_detection(body=self._portrait_wants_pose(), force=True)
                        self._note_lens(shot)
                        self._cache_preview(shot)
                        self.detail_source = self.detail_renderer = None
                        self.detail_revision = -1
                        self.detail_level = None
                        # Keep As Shot and its full-resolution frame intact.
                        # set_images() would overwrite both comparison sides.
                        self.canvas.detail_after = None
                        self.canvas.after = photo_image(pixels)
                        self.canvas.update()
                        self._sync()
                    else:
                        self.canvas.after = photo_image(pixels)
                        self.canvas.update()
                    self._show_histogram(shot, np.ascontiguousarray(pixels[::Histogram.STRIDE, ::Histogram.STRIDE]))
                    self._show_scopes(scope_data)
                    if shot.match_regions:
                        self._sync_match_note()     # (which parts the photo shows is known now)
                    self._refresh_mask()
                    self._refresh_grade_overlay()
                    if not self._queue_detail():
                        self._show_preview_ready()
                        self._portrait_v2_repair(shot)       # (with a full-size frame on its way: after that)
                    self._queue_rays()
                    self._queue_parts()
                if shot.raw.ai_denoise > 0 and self.raw_denoise_row.isEnabled():
                    self.raw_denoise_row.refresh(shot.raw.ai_denoise)   # applied, or failed: said under the slider
            self._sync_engine_status()
            if self.last_preview != self.preview_revision and self.drag_edit is None:
                self.preview_timer.start(0)
        self._job(work, completed, busy=False, pool=self.preview_pool,
                  progress=lambda event: self._preview_event(shot, revision, event))

    def _fit_note(self, shot):
        """What the photo's fitted match does, measured on its own pixels (match_report.note). The 2.8.0 text was
        已套用參考色調 whatever the match did; a cross-scene match often moves a photo by less than can be seen."""
        match = shot.match
        if shot.match_regions:
            return self._part_note(shot)
        if (shot.match_p1 is not None and shot.match_p1['status'] not in ('cross-scene', 'identity')
                and (shot.tone or shot.chroma)):
            # 3.0: also when the reference is not loaded (after a restart): it said 已套用 LUT, which this is not
            return self._same_scene_note(shot.match_p1)
        if match.lut is not None:
            return '已套用 LUT。可拖曳分割線比較。' if shot.tone or shot.chroma else match_report.OFF
        pixels = shot.photo.image if shot.photo is not None else None
        if pixels is None:
            return '已套用參考色調。可拖曳分割線比較。'
        group = isinstance(self.reference, ReferenceGroup) and shot.reference_epoch == self.reference_epoch
        key = shot.tone, shot.chroma, shot.skin, shot.fitted_mode, group, shot.match_guard
        cached = self.fit_note_cache
        if cached is not None and cached[0] is match and cached[1] is pixels and cached[2] == key:
            return cached[3]
        try:
            other = self.fit_alternatives.get(id(match))
            text = match_report.note(match, pixels, shot.tone / 100, shot.chroma / 100, shot.skin / 100,
                                     mode=shot.fitted_mode or shot.match_mode, group=group, guard=shot.match_guard,
                                     other=other[1] if other is not None and other[0] is match else None)
        except ValueError:              # the cube of this match cannot be built: the preview says so itself
            text = '已套用參考色調。可拖曳分割線比較。'
        self.fit_note_cache = match, pixels, key, text
        return text

    def _part_note(self, shot):
        portrait, strokes = self._render_snapshot(shot)[3:5] if shot.photo is not None else (shot.portrait, ())
        found = match_region.known(shot.photo.image, portrait, strokes, shot.analysis) if shot.photo is not None else None
        found = found.of(match_region.who(shot.match_regions), known=True) if found is not None else None
        key = shot.tone, shot.chroma, shot.skin, shot.match_guard, shot.match_regions
        cached = self.fit_note_cache
        if cached is not None and cached[0] is shot.match and cached[1] is found and cached[2] == key:
            return cached[3]
        text = match_report.part_note(shot.match, shot.match_regions, found, shot.tone / 100, shot.chroma / 100,
                                      shot.skin / 100, guard=shot.match_guard)
        self.fit_note_cache = shot.match, found, key, text
        return text

    def _snapshot(self, shot, portrait=None, *, checked=True):
        """`checked` False: the batch's worker looks whether the match still fits (_with_checked_match)."""
        refused = checked and self._same_scene_problem(shot)
        if portrait is not None:
            portrait = copy_settings.portrait_for(portrait, shot)
        return BatchPhoto(shot.file, shot.photo.image if (shot.photo is not None
                          and shot.decoded_options == (shot.raw, shot.negative)) else None,
                          shot.grade, shot.optics, shot.portrait if portrait is None else portrait,
                          tuple(shot.strokes), shot.analysis, None if refused else shot.match,
                          shot.tone/100, shot.chroma/100, shot.skin/100, shot.match_mode, shot.fitted_mode, shot.film,
                          shot.raw, shot.negative,
                          None if refused else shot.match_p1, shot.match_guard,
                          shot.crop, shot.geometry, shot.lens_kept, shot.match_regions)

    def _batch_reference(self, shot):
        if self.reference is None or self.reference_loading:
            return None
        anchor = self._snapshot(shot)
        # (3.2: a match for many photos is for everybody on them, save where a person was chosen on the photo: match_region.for_photo)
        anchor = replace(anchor, match_regions=match_region.at(anchor.match_regions, None))
        if self._template() is not None:
            return self._template_batch(shot, anchor)
        if isinstance(self.reference, CubeLook):
            strength = (anchor.tone, anchor.chroma, anchor.protect)
            if shot.match is None or shot.match.lut is not self.reference:
                strength = (1., 1., 0.)
            return BatchReference(self.reference, shot.match_mode, anchor, *strength)
        precise = None
        if self.same_scene_toggle.isChecked():
            if isinstance(self.reference, ReferenceGroup):
                precise = SameSceneBatch(paths=self.reference.paths, weights=self.reference.weights)
            else:
                precise = SameSceneBatch(paths=(self.reference_file,) if self.reference_file else (),
                                         images=(self.reference.image,))
        if isinstance(self.reference, ReferenceGroup):
            return BatchReference(self.reference.sample, 'scene', anchor, anchor.tone, anchor.chroma, anchor.protect,
                                  precise, self._parts_of_reference())
        return BatchReference(self.reference.image, shot.match_mode, anchor,
                              anchor.tone, anchor.chroma, anchor.protect, precise, self._parts_of_reference())

    def _match_batch(self):
        if not self.photos or self.batch_job is not None or self.export_job is not None or self.matching:
            return
        shot = self.current or self.photos[0]
        reference = self._batch_reference(shot)
        if reference is None:
            return
        selected = self._selected_photos()
        targets = self.groups.asked(selected if len(selected) > 1 else self.photos, '批次追色')
        if targets is not None:
            self._run_batch(targets, reference)

    def _ask_export(self, *args, **kwargs):
        """The export dialog the user chose (simple or classic; each offers the other), or None when cancelled.
        With `self.export_quietly` set (Lightroom's "export with previous settings") the dialog is accepted as it
        opens, with the settings it kept from the last export, and shown only if it cannot be."""
        kind = export_interface(self.settings)
        quiet, self.export_quietly = getattr(self, 'export_quietly', False), False
        while True:
            dialog = (SimpleExportDialog if kind == 'simple' else ExportDialog)(self, *args, **kwargs)
            if quiet:
                quiet = False
                dialog.check()              # what its export button does: validate, set the formats, accept
                if dialog.result() == QDialog.DialogCode.Accepted and dialog.switch_to is None:
                    return dialog
            accepted = exec_localized(dialog) == QDialog.DialogCode.Accepted
            if accepted:
                self.settings.setValue('export/done', True)
            if dialog.switch_to is None:
                return dialog if accepted else None
            kind = dialog.switch_to
            if not getattr(dialog, 'switch_once', False):
                self.settings.setValue('export/interface', kind)
            dialog.deleteLater()

    def _export_batch(self, *, only_selected=False):
        if not self.photos or self.batch_job is not None or self.export_job is not None or self.matching:
            return
        self._commit_crop()
        selected = self._selected_photos()
        targets = self.groups.asked(selected if only_selected or len(selected) > 1 else self.photos, '批次匯出')
        if not targets:
            return
        shot = self.current or self.photos[0]
        reference = self._batch_reference(shot)
        folder = usable_folder(self.settings.value('output_folder') or str(shot.file.parent), Path.home())
        dialog = self._ask_export(
            shot, folder, self.settings.value('adobe_converter'), batch=tuple(targets),
            reference_ready=reference is not None,
            paired=shot.match_mode == 'aligned' and not isinstance(self.reference, (CubeLook, Template)),
            stylize_portraits=shot.portrait.in_use,
        )
        if dialog is None:
            return
        destination = Path(dialog.folder.text()).expanduser()
        self.settings.setValue('output_folder', str(destination))
        self.settings.setValue('export_workers', dialog.workers)
        if dialog.converter:
            self.settings.setValue('adobe_converter', dialog.converter)
        versions = getattr(dialog, 'versions', ())
        self._run_batch(
            targets, reference if dialog.take_reference.isChecked() else None,
            destination, dialog.filename.text(), dialog.formats, dialog.converter,
            portrait=shot.portrait if dialog.take_portrait.isChecked() else None,
            workers=dialog.workers, versions=versions, role=dialog.role.text() if versions else '',
        )

    def _run_batch(self, shots, reference, destination=None, suffix='_Huewright', formats=None,
                   adobe_path=None, portrait=None, workers=1, versions=(), role=''):
        self._finish_drag_edit()
        shots = tuple(shots)
        for shot in shots:
            self._read_external_settings(shot)
        entries = tuple(self._snapshot(shot, portrait, checked=False) for shot in shots)
        revisions = {shot.path: shot.match_revision for shot in shots}
        epoch = self.reference_epoch
        cancel = Event()
        title = '批次匯出' if destination is not None else '批次追色'
        progress = BatchActivity(self, title, len(entries), cancel)
        self.batch_cancel = cancel
        self.batch_progress = progress

        def work(report):
            began = monotonic()
            results = process_batch(
                tuple(self._with_checked_match(photo) for photo in entries), reference, destination=destination, suffix=suffix, formats=formats,
                adobe_path=adobe_path, preview_side=PREVIEW, progress=report,
                cancelled=cancel.is_set, workers=workers, keep_matched=destination is not None,
                names=VersionNames(versions, role) if versions else None,
            )
            if destination is not None and results:
                spent = monotonic() - began
                _perf(f'batch export: {len(results)} photo(s) in {spent:.1f} s, {spent / len(results):.2f} s a photo, '
                      f'{workers} at a time, X-Trans passes {xtrans_passes()}')
            return results

        def completed(results, error):
            self.batch_job = None
            self.batch_cancel = None
            self.batch_progress = None
            progress.hide()
            progress.deleteLater()
            if error:
                self._sync()
                self._alert(title + '失敗', error)
                return

            changes = []
            # (In their order, as `process_batch` gives them: a photo and its virtual copies have one source.)
            for shot, result in zip(shots, results):
                assert result.photo.source == shot.file
                values = {}
                current = epoch == self.reference_epoch and shot.match_revision == revisions[shot.path]
                if current and result.match_p1 is not None and result.match_p1['status'] != 'cross-scene':
                    values.update(match=result.fit, match_p1=result.match_p1, reference_epoch=epoch,
                                  match_mode=reference.mode, fitted_mode=reference.mode)
                    values['match_regions'] = match_region.for_photo(reference.anchor.match_regions, result.photo.match_regions)
                    if result.strength is not None:
                        values.update(zip(('tone', 'chroma', 'skin'), (round(v * 100) for v in result.strength)))
                elif result.fit is not None and current:
                    values.update(match=result.fit, reference_epoch=epoch, match_mode=reference.mode,
                                  fitted_mode=reference.mode, tone=round(reference.tone * 100),
                                  chroma=round(reference.chroma * 100), skin=round(reference.protect * 100),
                                  match_p1=result.match_p1,
                                  match_guard=reference.anchor.match_guard,
                                  match_regions=self._batch_regions(reference, result.photo, result.fit))
                if portrait is not None and result.outputs:
                    values['portrait'] = copy_settings.portrait_for(portrait, shot)
                change = PhotoChange.apply(shot, **values)
                if change is not None:
                    changes.append(change)
            if changes:
                self._record_edit('批次套用調整' if destination is not None else title, changes)
            if self.current is not None:
                self._sync()
                if self.current.portrait.in_use and self.current.analysis is None:
                    self._request_detection()
                self._queue_preview()

            successes = sum(bool(result.outputs) if destination is not None
                            else result.fit is not None or result.match_p1 is not None
                            for result in results)
            failures = [f'{r.photo.source.name}\n' + '\n'.join(map(tr, r.problems))
                        for r in results if r.problems]
            unprocessed = len(entries) - len(results)
            text = f'{successes} / {len(entries)} 張已完成'
            if destination is not None:
                text += f'，共匯出 {sum(len(x.outputs) for x in results)} 個檔案'
            text = tr(text)
            if failures:
                text += '\n' + tr(f'{len(failures)} 張有格式或處理錯誤，詳情可展開查看。')
            if unprocessed:
                text += '\n' + tr(f'另有 {unprocessed} 張尚未處理。')
            looks = self._template_batch_notes(reference)
            text = '\n\n'.join((text, *looks))
            self._message(title + '完成 · ' + str(successes) + ' 張')
            if self.close_waits is not None and not failures and not unprocessed:
                return                          # (the window is closed when all is done: nobody is there to read it)
            notice = QMessageBox(QMessageBox.Icon.Information, title + ('已停止' if unprocessed else '完成'),
                                 text, parent=self)
            if failures:
                notice.setDetailedText('\n\n'.join(failures))
            reveal = notice.addButton('開啟資料夾', QMessageBox.ButtonRole.ActionRole) if destination else None
            done = notice.addButton('完成', QMessageBox.ButtonRole.AcceptRole)
            notice.setDefaultButton(done)
            notice.setEscapeButton(done)        # (Esc, the window's close button and Quit did nothing with two buttons)
            exec_localized(notice)
            if reveal is not None and notice.clickedButton() is reveal:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(destination)))

        self.batch_job = self._job(work, completed)
        self._sync()
        progress.show()

    def _cancel_lens_export(self):
        if self.lens_export_abort is not None:
            self.lens_export_abort.set()
            self.lens_export_stop.hide()
            set_text(self.status, '等待目前運算停止…')

    def _export(self):
        # 2.8 (owner 2026-12-24: "I have selected all, and still have to press Batch export"): as in Lightroom,
        # Export is for the selected photos. With several selected it is the batch export of those; 批次匯出…
        # stays for every photo in the list when one photo (or none) is selected.
        if len(self._selected_photos()) > 1:
            self._export_batch(only_selected=True)
            return
        shot = self.current
        if self.export_job is not None or self.batch_job is not None or not shot or not shot.photo:
            if shot is not None and shot.path in self.unsupported and self.export_job is None and self.batch_job is None:
                self._alert('匯出失敗', self.unsupported[shot.path])
            return
        self._let_go()
        self._commit_crop()
        output_folder = usable_folder(self.settings.value('output_folder') or str(shot.file.parent), Path.home())
        dialog = self._ask_export(shot, output_folder, self.settings.value('adobe_converter'))
        if dialog is None:
            return
        folder = Path(dialog.folder.text()).expanduser()
        self.settings.setValue('output_folder', str(folder))
        self.settings.setValue('export_workers', dialog.workers)
        if dialog.converter:
            self.settings.setValue('adobe_converter', dialog.converter)
        stem = dialog.filename.text()
        formats, converter, render_workers = dialog.formats, dialog.converter, dialog.workers
        versions = getattr(dialog, 'versions', ())          # 3.2: the ticked ones of the list
        role = dialog.role.text() if versions else ''
        args = shot.tone / 100, shot.chroma / 100, shot.skin / 100, shot.grade
        photo = self._snapshot(shot)
        state = EditSettings.from_edit(shot)
        self._message('正在準備輸出…')
        abort = Event() if versions or photo.optics.lens.active and formats.rendered else None
        stopped = '已停止匯出' if versions else '已取消鏡頭模糊匯出'
        set_text(self.lens_export_stop, '停止匯出' if versions else '取消鏡頭模糊匯出')
        self.lens_export_abort = abort
        self.lens_export_stop.setVisible(abort is not None)
        # The frame the zoomed view uses (developed already, or being developed by the warm-up) is the one the
        # export needs: the photo is not developed a second time.
        options = shot.raw, shot.negative
        frame = self._full_frame(shot, options) if self.warm_full else self.full_frames.get((shot.path, options))
        ready = frame is not None and frame.pixels is not None
        stages = [('start', monotonic())]
        def work(report):
            def checked_report(message):
                if abort is not None and abort.is_set():
                    raise CancelledError(stopped)
                stages.append((str(message), monotonic()))
                report(message)
            result = BatchResult(photo)
            match = self._with_checked_match(photo).match
            export_groups(photo, result, folder, stem, formats, build_cube(match, *args, film=photo.film), converter,
                          checked_report, state, render_workers=render_workers,
                          developed=frame.get if frame is not None else None,
                          targets=VersionNames(versions, role).targets(photo.source, 0) if versions else ())
            stages.append(('end', monotonic()))
            _perf('export of one photo: %.2f s (full-size frame %s); ' % (
                stages[-1][1] - stages[0][1], 'ready' if ready else 'developed or awaited now') + ', '.join(
                    f'{name.split(chr(10))[-1][:24]} {later - began:.2f}'
                    for (name, began), (_, later) in zip(stages[1:], stages[2:]) if later - began >= .05))
            return result.outputs, result.problems
        def completed(result, error):
            self.export_job = self.lens_export_abort = None
            self.lens_export_stop.hide()
            self._sync()
            if abort is not None and abort.is_set() and result and not result[0] and not error:
                self._message(stopped)
                return
            if not error and result is not None and not result[0]:
                error = '\n'.join(map(tr, result[1]))
            if error:
                self._alert('匯出失敗', error)
                return
            paths, problems = result
            self._message(f'已匯出 {len(paths)} 個檔案')
            if self.close_waits is not None and not problems:
                return
            dialog = QMessageBox(QMessageBox.Icon.Information, '匯出完成',
                                 '\n'.join(path.name for path in paths), parent=self)
            if formats.raw_dng:
                dialog.setInformativeText('保留 RAW 的 DNG 帶有內嵌 Adobe 設定和相片描述檔。')
            if problems:
                if versions:
                    dialog.setInformativeText(f'{len(problems)} 個版本沒有完成，詳情可展開查看。')
                dialog.setDetailedText('\n'.join(map(tr, problems)))
            reveal = dialog.addButton('開啟資料夾', QMessageBox.ButtonRole.ActionRole)
            done = dialog.addButton('完成', QMessageBox.ButtonRole.AcceptRole)
            dialog.setDefaultButton(done)
            dialog.setEscapeButton(done)
            exec_localized(dialog)
            if dialog.clickedButton() is reveal:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        self.export_job = self._job(work, completed)
        self._sync()

    def _stop_export_to_close(self):
        """The window is to close while an export runs: ask. True: the export was told to stop (or has ended)."""
        batch = self.batch_job is not None
        set_text(self.status, '批次處理仍在進行。' if batch else '匯出仍在進行。')
        if self.close_asking or QApplication.instance().isSavingSession() or not self.isVisible():
            return False
        box = QMessageBox(QMessageBox.Icon.Question, '匯出仍在進行',
                          '現在關閉會停止匯出。已完成的檔案會保留，正在處理的照片不會輸出。', parent=self)
        go_on = box.addButton('繼續匯出', QMessageBox.ButtonRole.RejectRole)
        stop = box.addButton('停止並關閉', QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(go_on)
        box.setEscapeButton(go_on)
        self.close_asking = True
        try:
            exec_localized(box)
        finally:
            self.close_asking = False
        if box.clickedButton() is not stop:
            return False
        self._stop_exports()
        return True

    def _stop_exports(self):
        for cancel in (self.batch_cancel, self.lens_export_abort):
            if cancel is not None:
                cancel.set()
        if self.batch_progress is not None:
            self.batch_progress.hide()

    def _close_without_saving(self):
        """The catalog could not be written several times in a row while closing: ask before the edits are lost."""
        box = QMessageBox(QMessageBox.Icon.Warning, '無法儲存本機照片設定',
                          f'{len({*self.pending_saves, *self.pending_marks})} 張照片的編輯還沒有儲存。'
                          '請確認磁碟還有空間，並關閉其他正在使用 Huewright 的視窗，再試一次。'
                          f'\n{self.catalog_error}', parent=self)
        again = box.addButton('再試一次', QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton('不儲存並關閉', QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(again)
        box.setEscapeButton(again)
        self.close_asking = True
        try:
            exec_localized(box)
        finally:
            self.close_asking = False
        return box.clickedButton() is leave

    def _jobs_may_be_left(self):
        """Whether a closing window has waited long enough for the jobs that still run."""
        waited = monotonic() - self.close_began
        files = self.save_jobs or self.file_jobs
        return self.closing and not self.close_asking and waited >= (CLOSE_WAIT_FILES if files else CLOSE_WAIT)

    def closeEvent(self, event):
        if self.closed:
            super().closeEvent(event)
            return
        if self.close_asking or (not self.closing and not self._may_close()):
            event.ignore()
            return
        self._stop_spot()
        self._cancel_running_preview()
        if self.portrait_v2_panel.downloading is not None:
            self.portrait_v2_panel.downloading.set()        # (a thread of its own, not one of the jobs)
        self.removal.stop_all()
        self._let_go()
        self.preview_timer.stop()
        self.live_timer.stop()
        self.detail_timer.stop()
        self.warm_timer.stop()
        self._no_longer_waiting()
        self.thumbnail_timer.stop()
        self.edit_filter_timer.stop()
        self.look_timer.stop()
        self._stop_look()
        self.eyes.stop()
        self.compare.stop()
        self.groups.stop()
        self.card_import.stop()
        self.save_timer.stop()
        if self.closing and self.save_failures >= CLOSE_SAVES and (self.pending_saves or self.pending_marks):
            if self._close_without_saving():
                self.pending_saves.clear()
                self.pending_marks.clear()
            else:
                self.close_began = monotonic()
            self.save_failures = 0
        self._save_catalog()
        if self.jobs and not self._jobs_may_be_left():
            if not self.closing:
                self.closing = True
                self.save_failures = 0
                self.close_stop.set()
                self.close_began = monotonic()
                self.close_timer.start()
                self.setEnabled(False)
                set_text(self.status, '正在結束背景工作，完成後關閉…')
            raw_denoise.stop()
            event.ignore()
            return
        self.closing = self.closed = True
        self.close_timer.stop()
        self.look_job = None                # (its job has ended; a closing window is not told so)
        self.updates.stop()
        self.ui_watch.stop()                # no stack dump for a window that has gone
        self.settings.setValue('workspace/splitter', self.workspace_splitter.saveState())
        self.settings.sync()
        super().closeEvent(event)

_crash_file = None


def _perf_develop(what, pixels, seconds):
    """A timing line for a RAW develop that just ran on this thread, stage by stage (`raw_develop.stage_times`)."""
    stages = stage_times()
    threads = stages.pop('threads', None)
    inside = sum(stages.values())
    _perf(f'{what} {pixels.shape[1]}x{pixels.shape[0]}: {seconds:.2f} s; '
          + ', '.join(f'{name} {value:.2f}' for name, value in stages.items())
          + (f', outside the develop {seconds - inside:.2f}; {threads} threads, X-Trans passes {xtrans_passes()}'
             if stages else 'no Legacy camera-RAW develop'))


def _perf(text):
    """One timing line in the session's log file (the one the stall watch writes to).

    For work whose speed can only be seen on the owner's machine: the sharp view after zooming, the warm-up."""
    stream = _crash_file
    if stream is not None:
        try:
            stream.write(f'{strftime("%H:%M:%S")} perf {text}\n')
        except (OSError, ValueError):
            pass


_WINDOWS = os.name == 'nt'
_unhandled = None                   # the Windows callback below (kept: Windows holds only its address)


def _watch_unhandled(fd):
    """Windows: before the system ends the process for an exception that nothing handled, write every
    thread's Python stack to the session's log. The callback is Python's own, so it holds the interpreter lock
    while it reads the frames; it writes to the file descriptor, never through a stream that has a lock of its
    own. What Windows does next is unchanged.

    The filter is taken out again when the interpreter ends: the callback's code lives in Python's memory, and a
    fault while Qt and the drivers are torn down after that would have jumped into it."""
    global _unhandled
    import ctypes
    from ctypes import wintypes

    def crashed(_information):
        try:
            os.write(fd, b'\nUnhandled Windows exception. Every thread, read with the interpreter lock held:\n')
            faulthandler.dump_traceback(file=fd, all_threads=True)
        except BaseException:           # (nothing may leave a callback of the system's)
            pass
        return 0                        # EXCEPTION_CONTINUE_SEARCH

    kinds = ctypes.WINFUNCTYPE(wintypes.LONG, ctypes.c_void_p)
    kernel = ctypes.WinDLL('kernel32')
    kernel.SetUnhandledExceptionFilter.argtypes = [kinds]
    kernel.SetUnhandledExceptionFilter.restype = ctypes.c_void_p
    _unhandled = kinds(crashed)
    former = kernel.SetUnhandledExceptionFilter(_unhandled)
    atexit.register(kernel.SetUnhandledExceptionFilter, kinds(former or 0))


class _SessionLog(logging.Handler):
    """Warnings of the program (a save that failed, a GPU that was given up, a repair that did not work) go to the
    session's log too. The packages have no terminal: every one of them was lost."""
    LIMIT = 300

    def __init__(self):
        super().__init__(logging.WARNING)
        self.left = self.LIMIT

    def emit(self, record):
        if logging.lastResort is not None and logging.getLogger().handlers == [self]:
            logging.lastResort.handle(record)       # (as without any handler)
        if self.left > 0 and record.name != 'tone_relay.ui_watch':      # (that one writes to the log itself)
            self.left -= 1
            try:
                _perf(f'{record.levelname.lower()} {record.name}: {record.getMessage()[:1000]}')
            except Exception:           # noqa: BLE001 - a diagnostic must never take the editor down
                pass


def _log_python_errors(limit=100):
    """An exception that ends a slot, a timer or a thread goes to the session's log as well. The packages have no
    terminal (pythonw has no stderr at all): such a fault left no trace, and the window went on half updated."""
    left = [limit]

    def write(kind, error, trace, where=''):
        if left[0] <= 0 or _crash_file is None:
            return
        left[0] -= 1
        text = ''.join(traceback.format_exception(kind, error, trace))
        _perf(f'unhandled Python exception{where}\n{text[-6000:]}')

    def hook(kind, error, trace):
        write(kind, error, trace)
        former(kind, error, trace)

    def thread_hook(arguments):
        name = arguments.thread.name if arguments.thread is not None else '?'
        write(arguments.exc_type, arguments.exc_value, arguments.exc_traceback, f' in thread {name}')
        former_thread(arguments)

    former, sys.excepthook = sys.excepthook, hook
    former_thread, threading.excepthook = threading.excepthook, thread_hook


def _enable_crash_log():
    """Keep native-fault Python stacks locally, even without a terminal."""
    global _crash_file
    if _crash_file is not None:
        return
    try:
        folder, _ = former_name.log_folders(_WINDOWS)
        folder.mkdir(parents=True, exist_ok=True)
        # Separate sessions, do not truncate a previous crash report.
        path = folder / f'crash-{time_ns()}-{os.getpid()}.log'
        stream = path.open('w', encoding='utf-8', buffering=1)
        try:
            stream.write(f'Huewright {__version__} / Python {sys.version} / {sys.platform}\n')
            stream.flush()
            # Windows (2.8, the owner's log of 2026-12-25): faulthandler answers every structured exception
            # with the error bit, also those Windows raises and catches itself. The native file dialog did so
            # 910 times from its own threads (code 0x8001010e), each time with a walk through every Python
            # thread's frames from a thread that does not hold the interpreter lock, while those threads ran;
            # the session ended there without another line. So on Windows it writes the stack of the thread
            # the exception is in alone (nothing for a thread that is not Python's), and the stacks of all
            # threads are written, with the lock held, only for an exception nothing handled: a real crash.
            faulthandler.enable(file=stream, all_threads=not _WINDOWS)
        except Exception:
            faulthandler.disable()          # (it keeps the file's number, which the next file opened would get)
            stream.close()
            return
        _crash_file = stream
        _log_python_errors()
        if not any(isinstance(handler, _SessionLog) for handler in logging.getLogger().handlers):
            logging.getLogger().addHandler(_SessionLog())
        if _WINDOWS and os.environ.get('TONERELAY_CRASH_FILTER', '1') != '0':
            try:
                _watch_unhandled(stream.fileno())
            except Exception as error:      # noqa: BLE001 - the log does without it
                _perf(f'no filter for unhandled exceptions: {error!r}')
    except (OSError, RuntimeError, ValueError):
        # Diagnostics must never prevent the editor from starting.
        return


def _leave(window, result):
    """End the program while jobs of the closed window still run (see CLOSE_WAIT). The regular way out waits for
    every thread, without a limit and without a window. Nothing is lost: files are written beside their place and
    moved there, the catalog's save has its time first, and its transactions survive the end of the process."""
    from . import exports, lama
    window.save_pool.waitForDone(10_000)
    names = ', '.join(sorted({getattr(task.work, '__qualname__', '?') for task, *_ in window.jobs.values()}))
    _perf(f'closed with work still running: {names}')
    exports.discard_unfinished()
    lama.end_helpers()
    window.settings.sync()
    _perf('session ended')
    _end_process(result)


def _end_process(result):
    """The process is gone when this is called, whatever its threads are doing. On Windows os._exit is ExitProcess:
    it ends the other threads where they stand and then runs the detach code of every library, which waits for ever
    when one of those threads held a lock it needs. Microsoft's documentation asks for TerminateProcess when the
    state of the threads is not known, and this is called because some are in the middle of native work."""
    if _WINDOWS:
        import ctypes
        kernel = ctypes.WinDLL('kernel32')
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), result)
    os._exit(result)


class Application(QApplication):
    """Cmd+Q, the Dock's Quit and the like while a batch runs. Qt first closes the modal window that is open, and
    closing the batch's own window means "stop after this photo": the export ended early without a question, and
    the program went on. The main window is asked instead: it knows the question (_stop_export_to_close).
    3.2: when macOS logs out or shuts down, no question may hold it. The window looks for that in the event that is
    handled now (`quit_reason`), also where Qt has not sent `commitDataRequest` before."""

    def event(self, event):
        if event.type() == QEvent.Type.Quit:
            windows = [window for window in self.topLevelWidgets() if isinstance(window, MainWindow)]
            if quit_reason.reason():
                for window in windows:
                    window._session_ends()
            window = next((window for window in windows
                           if (window.batch_progress is not None or window.close_waits is not None)
                           and not window.closing), None)
            if window is not None:
                event.ignore()
                window.close()
                return True
        return super().event(event)


def app_icon():
    """The window and taskbar icon; 16 to 32 px have their own drawing (release/icons)."""
    icon = QIcon()
    for size in (16, 24, 32, 512):
        icon.addFile(str(ASSETS / f'huewright-{size}.png'))
    return icon


def main():
    _enable_crash_log()
    cv2.setNumThreads(max(1, min(4, os.cpu_count() or 1)))
    app = Application(sys.argv)
    app.setApplicationName(former_name.PRODUCT)         # (folders and settings: former_name.py)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(former_name.PRODUCT)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE + WORKSPACE_STYLE + WORKSPACE_MODE_STYLE)
    app.setWindowIcon(app_icon())
    check_dir = os.environ.get('TONERELAY_STARTUP_CHECK')
    one = None
    if not check_dir:
        # 3.0: a second start brings the window of the first to the front and ends (one_window.py).
        try:
            one = one_window.OneWindow(one_window.folder(), app)
            if not one.first() and one.tell([os.path.abspath(argument) for argument in sys.argv[1:]
                                             if not argument.startswith('-')]):
                sys.exit(0)
        except OSError as error:            # (a data folder that cannot be made: the window says so itself)
            logging.warning('No guard against a second window: %r', error)
            one = None
    if check_dir:
        probe = Path(check_dir)
        settings = QSettings(str(probe / 'launch.ini'), QSettings.Format.IniFormat)
        window = MainWindow(settings=settings, data_dir=probe)
    else:
        window = MainWindow()
    window.show()
    app.commitDataRequest.connect(window._session_ends, Qt.ConnectionType.DirectConnection)
    if one is not None:
        one.receive(lambda paths: one_window.come_forward(window, paths), lambda: window.closing or window.closed)
    if check_dir:
        QTimer.singleShot(100, window.close)
    elif '--demo' in sys.argv:
        QTimer.singleShot(0, window.open_demo)
    else:
        QTimer.singleShot(0, lambda: window._open_last_album(window.open_last_folder))
        QTimer.singleShot(5000, lambda: None if window.closing or window.closed or window.models_checked
                          else window._check_models())
        QTimer.singleShot(8000, window._backup_catalog)
    result = app.exec()
    if one is not None and not window.jobs:         # (with work left, _leave still saves: the place is kept to the end)
        one.release()
    if check_dir and result == 0 and window.catalog is not None and not window.isVisible() and not window.jobs:
        receipt = probe / 'startup-ok.pending'
        receipt.write_text(f'{__version__} {__build__}\n', encoding='ascii')
        receipt.replace(probe / 'startup-ok.txt')
    if window.jobs:
        _leave(window, result)
    _perf('session ended')      # (a log without this line: the process was ended, or crashed without a trace)
    sys.exit(result)
