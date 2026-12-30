"""What a Fujifilm camera was set to, folded away under the two lines of the capture data (3.2), and the colours of the camera's JPEG.

`FujiPanel` listens to the `CaptureLine` above it. For a photo of a Fujifilm camera that line gets a triangle; a click opens the panel,
which stays open from photo to photo and from one start of the program to the next. For any other photo there is neither. While the
settings of the next photo are still being read, the names of the rows stay where they are and the values are empty, so that nothing
jumps and no value of another photo is on screen. As with the line, the interface thread reads no file.

`CameraColours` is the window's part: 參考相機 JPEG 的顏色, for any RAW with a JPEG that is large enough (`camera_look`).
"""
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from . import camera_look, capture_info, fuji_settings, same_scene
from .capture_line import SEPARATOR, CaptureReader
from .i18n import set_text, set_tooltip, tr
from .widgets import label

TITLE, OPEN = '富士機內設定', 'capture/fuji_open'          # the panel; the setting that remembers it
COLOURS = '參考相機 JPEG 的顏色'
COLOURS_TIP = ('用這張 RAW 裡的相機 JPEG 當參考，調整整張照片的色調和顏色。會接近相機的 JPEG，但不會完全相同：顆粒、清晰度、銳利度和降噪不會跟著套用。'
               '原本的追色會被取代，可以復原。')
APPLIED = '已參考相機 JPEG 的顏色。可拖曳分割線比較，也可以復原。'
WAIT = '照片正在重新顯影，完成後再按一次「參考相機 JPEG 的顏色」。'
REFUSED = '沒有套用相機 JPEG 的顏色'
AGAIN = '這張照片已經參考過相機 JPEG 的顏色。'


def _of_fujifilm(info):
    return info is not None and (info.make or '').upper().startswith('FUJI')


def _look(path):
    """For the reader's thread. Other cameras' files are not opened a second time."""
    return fuji_settings.cached(path) if _of_fujifilm(capture_info.cached(path)) else None


class FujiPanel(QWidget):
    wanted = Signal()                       # the colours of the camera's JPEG

    def __init__(self, line, settings):
        super().__init__()
        self.line, self.settings = line, settings
        self.open = settings.value(OPEN, False, type=bool)
        self.rows = []                      # [(the row's name, its value in parts, the camera's own name)], `fuji_settings.rows`
        self.drawn = []                     # [(name, value)]: the labels, which stay for the next photo
        self.setObjectName('FujiPanel')
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(14, 2, 0, 6)
        whole.setSpacing(6)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(2)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        whole.addLayout(self.grid)
        self.colours = QPushButton()
        self.colours.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)        # (as wide as the panel, whatever the letters)
        set_text(self.colours, COLOURS)
        set_tooltip(self.colours, COLOURS_TIP)
        self.colours.clicked.connect(self.wanted)
        whole.addWidget(self.colours)
        self.reader = CaptureReader(self, _look)
        self.reader.arrived.connect(self._arrived)
        line.changed.connect(self._photo)
        line.pressed.connect(self._pressed)
        self._photo()

    # ---- which photo ----
    def _photo(self):
        """Another photo, or its capture data have come."""
        path, info = self.line.path, self.line.info
        if path is None or info is not None and not _of_fujifilm(info):
            self.reader.forget()
            self._fill([])
            return
        known, found = fuji_settings.remembered(path)
        if info is not None:
            self.reader.ask(path, self.line.beside)     # (also when it is known: the file may have been replaced)
        if known:
            self._fill(fuji_settings.rows(found))
        else:
            self._fill([(name, (), english) for name, _parts, english in self.rows])

    def _arrived(self, path, found):
        if path == self.line.path:
            self._fill(fuji_settings.rows(found))

    # ---- what is shown ----
    def _pressed(self, on):
        self.open = on
        self.settings.setValue(OPEN, on)
        self.place()

    def place(self):
        """Show or hide the panel: also after the line above it was shown or hidden."""
        there = bool(self.rows)
        self.line.offer(TITLE if there else None, self.open)
        self.colours.setVisible(there and self.line.path is not None and camera_look.has_one(self.line.path))
        self.setVisible(there and self.open and not self.line.isHidden())

    def _fill(self, rows):
        self.rows = rows
        for row in range(len(self.drawn), len(rows)):
            name, value = label('', 'Meta', True), label('', 'Meta', True)
            for control, side in ((name, Qt.AlignmentFlag.AlignLeft), (value, Qt.AlignmentFlag.AlignRight)):
                control.setAlignment(side | Qt.AlignmentFlag.AlignVCenter)
                control.setTextFormat(Qt.TextFormat.PlainText)
                control.setMinimumWidth(1)      # (a word wider than the column does not widen the panel)
            value.setStyleSheet('color: #d9d6d1;')
            self.grid.addWidget(name, row, 0)
            self.grid.addWidget(value, row, 1)
            self.drawn.append((name, value))
        for (name, value), (title, parts, english) in zip(self.drawn, rows):
            set_text(name, title)
            name.setToolTip(english)
            value.setText(SEPARATOR.join(tr(part) if isinstance(part, str) else f'{tr(part[0])} {part[1]}' for part in parts))
        for row, controls in enumerate(self.drawn):
            for control in controls:
                control.setVisible(row < len(rows))
        self.place()

    def retranslate(self):
        """After the language was changed."""
        self._fill(self.rows)


class CameraColours:
    """For `MainWindow`: the camera's JPEG as the reference of its own RAW. See `camera_look`."""

    def _build_camera_colours(self, menu):
        self.camera_colours_action = menu.addAction(COLOURS, self._take_camera_colours)
        self.camera_colours_action.setToolTip(COLOURS_TIP)

    def _sync_camera_colours(self, idle):
        shot = self.current
        ready = bool(idle and shot is not None and shot.photo is not None and shot not in self.matching and camera_look.has_one(shot.file))
        self.camera_colours_action.setEnabled(ready)
        self.fuji_panel.colours.setEnabled(ready)

    def _take_camera_colours(self):
        from .desktop import PREVIEW, MatchRequest
        shot = self.current
        if shot is None or shot.photo is None or shot in self.matching or self.batch_job is not None or not camera_look.has_one(shot.file):
            return
        if shot.decoded_options != (shot.raw, shot.negative):
            self._message(WAIT)
            return
        self._finish_drag_edit()
        path, source, revision = shot.file, shot.photo.image, shot.match_revision
        decode = same_scene.decode_digest(shot.raw, shot.negative)
        request = self.matching[shot] = MatchRequest(self.reference_epoch, self.undo_history[-1] if self.undo_history else None)
        self._message('正在比對相機的 JPEG…')
        self._sync()

        def work(_status):
            """(the match, its record), or (None, None) where the photo has the colours already"""
            camera = camera_look.picture(path, PREVIEW)
            route = same_scene.analyse(source, (camera,))
            if route.status == 'identity':
                return None, None
            if route.status != 'same-scene-paired':
                raise ValueError(camera_look.APART)
            return same_scene.make_match(route), same_scene.record(route, source, decode, self._file_digest(path) or same_scene.file_sha256(path))

        def completed(result, error):
            if self.matching.get(shot) is not request:
                return                          # (undone while it was at work, or the photo has another match now)
            del self.matching[shot]
            if error:
                if self.current is shot:
                    self._alert(REFUSED, error)
            elif revision == shot.match_revision:
                self._have_camera_colours(shot, *result)
            self._sync()
        self._job(work, completed)

    def _have_camera_colours(self, shot, match, record):
        from .desktop import PhotoChange
        whole = dict(tone=100, chroma=100, skin=0)
        now = shot.match_p1
        if match is not None and now is not None and now.get('cube') == record['cube'] and all(getattr(shot, name) == value for name, value in whole.items()):
            note, change = AGAIN, None
        else:
            self._finish_drag_edit()
            change = PhotoChange.apply(shot, match=match, match_p1=record, reference_epoch=-1, fitted_mode=shot.match_mode if match is not None else None,
                                     **(whole if match is not None else {}))
            note = APPLIED if match is not None else camera_look.SAME
        if change is not None:
            self._record_edit(COLOURS, (change,))
        if self.current is shot:
            if change is not None:
                self._queue_preview(1)
            self._message(note)
