"""The list of photos by how they were taken: filter and order (3.2, orders 4-4; docs/studio/FILTER-SORT-3.2.md).

`Wanted` and `ordered` are plain functions of what `photo_facts` knows; `PhotoFilter` is the window's part: two buttons over the
photos, 排序 and 更多篩選, and the reading behind them.

The list never moves about while photos are still being read. What was asked for (a filter, an order) waits until everything
it needs is known, says so, and is then done once.
"""
from collections import Counter
from dataclasses import dataclass, fields, replace
import sys
from threading import Event
from time import monotonic

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QPoint, QSignalBlocker, QSize, Qt, QThreadPool, QTimer
from PySide6.QtGui import QAction, QActionGroup, QPainter
from PySide6.QtWidgets import QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QVBoxLayout

from .capture_info import focal_text, iso_text
from .i18n import localize, set_text, set_tooltip, tr
from .narrow_rows import SignButton, funnel, order
from .photo_facts import FIXED, FactStore, file_of, number_of, read
from .widgets import label

# ---- the order ------------------------------------------------------------------------------------------------------

SORTS = (('name', '檔名'), ('taken', '拍攝時間'), ('rating', '評分'), ('iso', 'ISO'), ('focal', '焦段'), ('camera', '相機'),
         ('lens', '鏡頭'))
AS_ADDED = ''                           # photos that were added one by one, as they came; in a folder that is by name
FROM_FILE = frozenset({'taken', 'iso', 'focal', 'camera', 'lens'})      # what the file has to be read for
DOWN_FIRST = frozenset({'rating'})      # the best first, unless the other way is asked for


def by_name(path):
    """The order of a folder, as it always was (`MainWindow.browse_folder`)."""
    return path.name.casefold(), str(file_of(path)), number_of(path)


def ordered(paths, value, down=False):
    """`paths` by `value(path)`, those without one (None) at the end either way, equal ones by name.

    The versions of one file always follow each other, by their number, at the place of the photo itself (of the first one that is
    there when it is not): a copy with other stars does not leave its photo."""
    together = {}
    for path in paths:
        together.setdefault(file_of(path), []).append(path)
    rows = []
    for file, versions in together.items():
        if len(versions) > 1:
            versions.sort(key=number_of)
        found = value(versions[0])
        rows.append((found.casefold() if isinstance(found, str) else found, by_name(file), versions))
    rows.sort(key=lambda row: row[1])
    known = [row for row in rows if row[0] is not None]
    known.sort(key=lambda row: row[0], reverse=down)            # (stable: equal ones stay by name)
    return tuple(path for _, _, versions in (*known, *(row for row in rows if row[0] is None)) for path in versions)


# ---- the filter -----------------------------------------------------------------------------------------------------

UNKNOWN = ''                            # for any of them: the photos whose file does not say


@dataclass(frozen=True)
class Wanted:
    """What a photo has to be to stay in the list; None: anything. `iso`, `focal`, `day`: (from, to), either end may be None."""
    camera: str | None = None
    lens: str | None = None
    iso: tuple | str | None = None
    focal: tuple | str | None = None
    day: tuple | str | None = None

    @property
    def count(self):
        return sum(getattr(self, item.name) is not None for item in fields(self))

    def passes(self, facts):
        for name in ('camera', 'lens'):
            wanted = getattr(self, name)
            if wanted is not None and (getattr(facts, name) or UNKNOWN) != wanted:
                return False
        for name in ('iso', 'focal', 'day'):
            wanted = getattr(self, name)
            if wanted is None:
                continue
            value = _shown(name, getattr(facts, name))
            if wanted == UNKNOWN or value is None:
                if (wanted == UNKNOWN) != (value is None):
                    return False
            elif not ((wanted[0] is None or wanted[0] <= value) and (wanted[1] is None or value <= wanted[1])):
                return False
        return True


def _shown(name, value):
    """A value as the lists of the panel have it: a focal length to a tenth."""
    return round(value, 1) if name == 'focal' and value else value or None


def interval(low, high):
    """From two choices, whichever was made first: (from, to) in order, or None for neither."""
    if low is None and high is None:
        return None
    return (high, low) if low is not None and high is not None and low > high else (low, high)


def choices(facts):
    """What there is to choose from: {field: ([(value, count)] in order, how many say nothing)}."""
    facts, found = list(facts), {}
    for item in fields(Wanted):
        counts = Counter(_shown(item.name, getattr(one, item.name)) for one in facts)
        nothing = counts.pop(None, 0)
        order = (lambda pair: pair[0].casefold()) if item.name in ('camera', 'lens') else (lambda pair: pair[0])
        found[item.name] = sorted(counts.items(), key=order), nothing
    return found


# ---- the panel ------------------------------------------------------------------------------------------------------

ROWS = (('camera', '相機', '所有相機'), ('lens', '鏡頭', '所有鏡頭'), ('iso', 'ISO', None), ('focal', '焦段', None),
        ('day', '日期', None))
NO_DATA = '沒有資料'
TEXT = {'iso': iso_text, 'focal': focal_text}


def value_text(name, value):
    if value == FIXED:
        return tr('相機內建鏡頭')
    return TEXT[name](value) if name in TEXT else str(value)


class FactsPanel(QFrame):
    """The choices, in a small window that goes when something else is clicked."""

    def __init__(self, window):
        super().__init__(window, Qt.WindowType.Popup)
        self.window_ = window
        self.setObjectName('FactsPanel')
        self.setStyleSheet('QFrame#FactsPanel { background: #1e2022; border: 1px solid #3a3d40; border-radius: 8px; }')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        layout.addWidget(label('依拍攝資料篩選', 'Section'))
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(7)
        self.boxes = {}
        for row, (name, title, every) in enumerate(ROWS):
            grid.addWidget(QLabel(title), row, 0)
            for column in range(1 if every else 2):
                box = self.boxes[name, column] = QComboBox()
                box.setMinimumContentsLength(22 if every else 9)
                box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                box.setAccessibleName(title)
                box.activated.connect(lambda _, name=name, column=column: self._chosen(name, column))
                if every:
                    grid.addWidget(box, row, 1, 1, 3)
                else:
                    grid.addWidget(box, row, 1 if not column else 3)
            if not every:
                grid.addWidget(QLabel('到'), row, 2)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        layout.addLayout(grid)
        self.note = label('', 'Meta', True)
        row = QHBoxLayout()
        row.addWidget(self.note, 1)
        self.clear = QPushButton('清除')
        self.clear.clicked.connect(lambda: window._facts_want(Wanted()))
        row.addWidget(self.clear)
        layout.addLayout(row)

    def busy(self):
        """One of its lists is open: nothing is changed under the pointer."""
        return any(box.view().isVisible() for box in self.boxes.values())

    def fill(self, facts):
        """What there is to choose from is counted on these photos (`show_wanted` puts it into the lists)."""
        self.found = choices(facts)

    def show_wanted(self, wanted):
        """The lists, with `wanted` chosen in them (also what no photo has any more)."""
        for name, _, every in ROWS:
            values, nothing = self.found[name]
            now = getattr(wanted, name)
            for column in range(1 if every else 2):
                box = self.boxes[name, column]
                chosen = now if every or now in (None, UNKNOWN) else now[column]
                with QSignalBlocker(box):
                    box.clear()
                    box.addItem(tr(every or '不限'), None)
                    held = dict(values)
                    if chosen not in (None, UNKNOWN) and chosen not in held:
                        held[chosen] = 0
                    for value, count in (sorted(held.items()) if len(held) != len(values) else values):
                        box.addItem(f'{value_text(name, value)}  ({count})', value)
                    if nothing or chosen == UNKNOWN:
                        box.addItem(f'{tr(NO_DATA)}  ({nothing})', UNKNOWN)
                    box.setCurrentIndex(next((i for i in range(box.count()) if box.itemData(i) == chosen
                                              and (chosen is None) == (box.itemData(i) is None)), 0))
                # (nothing to choose among: the choice would do nothing)
                box.setEnabled(box.count() > 2 or box.currentIndex() > 0)
                if column:
                    box.setEnabled(box.isEnabled() and now != UNKNOWN)

    def _chosen(self, name, column):
        window = self.window_
        now = window.facts_wish or window.facts_wanted
        box = self.boxes[name, column]
        value = box.currentData()
        if (name, 1) in self.boxes:
            other = self.boxes[name, 1 - column].currentData()
            if value != UNKNOWN:
                other = None if other == UNKNOWN else other
                value = interval(*((value, other) if not column else (other, value)))
        window._facts_want(replace(now, **{name: value}))

    def note_text(self, text):
        set_text(self.note, text)


class Elided(QLabel):
    """A line of text that gives way: with '…' where there is no room, and never a reason for the window to be wider. In the
    middle: the end is worth as much as the beginning (the folder's name, then how many photos it has)."""

    def __init__(self, text):
        super().__init__(text)
        self.setObjectName('Meta')
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event):
        painter = QPainter(self)
        room = self.contentsRect()
        self.style().drawItemText(painter, room, int(self.alignment()), self.palette(), self.isEnabled(),
                                  self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideMiddle, room.width()),
                                  self.foregroundRole())


# ---- the window -----------------------------------------------------------------------------------------------------

SORT_KEY, SORT_DOWN = 'library/sort', 'library/sort_down'
AHEAD = .15                     # seconds a folder may take longer to open for data that are not kept yet
PIECE = 16                      # photos read between two looks whether they are still wanted
QUIET = 1500                    # ms after which the rest of a folder is read although nobody asked


class PhotoFilter:
    """Part of the main window."""
    facts_wanted, facts_wish = Wanted(), None       # the filter in force; the one that waits for its data
    sort_waits = ''                                 # 'asked': the order waits for data; 'offered': they came later, see _facts_there
    facts_job = None                                # (key, Event that stops it, the list it is for)
    facts_source = None
    facts_panel = None

    def _build_photo_filter(self, row, folder):
        """The two buttons, at the end of `row`."""
        self.facts = {}                             # file -> (its signature, `Facts`)
        self.fact_store = FactStore(folder)
        self.facts_pool = QThreadPool(self)
        self.facts_pool.setMaxThreadCount(1)
        if sys.platform == 'darwin':
            self.facts_pool.setStackSize(8 * 1024 * 1024)       # (as the window's other pools)
        self.facts_timer = QTimer(self)
        self.facts_timer.setSingleShot(True)
        self.facts_timer.timeout.connect(self._facts_go)
        self.facts_done = self.facts_total = 0
        stored = self.settings.value(SORT_KEY, AS_ADDED, type=str)
        self.sort_by = stored if stored in dict(SORTS) else AS_ADDED
        self.sort_down = self.settings.value(SORT_DOWN, False, type=bool)
        self.sort_seen = None                       # (row, place) of the list when it was opened and its order had to wait
        self.facts_button = SignButton('更多篩選', funnel)
        self.facts_button.setObjectName('Quiet')
        self.facts_button.clicked.connect(self._facts_open)
        self.facts_clear = QPushButton('✕')
        self.facts_clear.setObjectName('Quiet')
        self.facts_clear.setAccessibleName('清除拍攝資料的篩選')
        set_tooltip(self.facts_clear, '清除拍攝資料的篩選')
        self.facts_clear.clicked.connect(lambda: self._facts_want(Wanted()))
        self.facts_clear.setFixedWidth(26)
        self.sort_menu = QMenu('排序方式', self)
        group = QActionGroup(self)
        self.sort_actions = {}
        for key, title in ((AS_ADDED, '加入順序'), *SORTS):
            self.sort_actions[key] = action = QAction(title, group)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, key=key: self._sort_chosen(key))
            self.sort_menu.addAction(action)
        self.sort_menu.addSeparator()
        group = QActionGroup(self)
        self.sort_ways = {}
        for down, title in ((False, '遞增'), (True, '遞減')):
            self.sort_ways[down] = action = QAction(title, group)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, down=down: self._sort_chosen(self.sort_by, down))
            self.sort_menu.addAction(action)
        self.sort_menu.aboutToShow.connect(self._sync_sort_menu)
        self.sort_button = SignButton('', order)
        self.sort_button.setObjectName('Quiet')
        self.sort_button.clicked.connect(self._sort_pressed)
        for widget in (self.sort_button, self.facts_button, self.facts_clear):
            row.addWidget(widget)
        self._sync_facts()

    # ---- what is known ----
    def _facts_of(self, path):
        """`Facts` of a photo of the list, or None while its file was not read."""
        held = self.facts.get(file_of(path))
        shot = self.photo_index.get(path)
        return held[1] if held is not None and shot is not None and held[0] == shot.signature else None

    def _facts_unread(self, path):
        return path in self.photo_index and self._facts_of(path) is None

    def _facts_missing(self):
        """The files of the list that were not read, those in view first."""
        paths = self.display_paths
        missing = {file_of(path): None for path in paths if self._facts_unread(path)}
        if not missing:
            return []
        view = self.gallery if self.gallery_open else self.list
        area = view.viewport().rect()
        rows = [view.indexAt(area.topLeft() + QPoint(12, 12)).row(), view.indexAt(area.bottomRight() - QPoint(12, 12)).row()]
        seen = [file_of(shot.path) for shot in self.photos[max(0, rows[0]):(rows[1] if rows[1] >= 0 else rows[0] + 30) + 1]]
        first = [file for file in seen if file in missing]
        return [*dict.fromkeys(first), *(file for file in missing if file not in set(first))]

    def _facts_ahead(self, signatures):
        """On the worker that opens a folder or takes in photos: what is kept of them, so that the list comes up in its order;
        and what is not is read there when the order or the filter asks for it, as long as that takes no time to speak of."""
        wanted = {}
        for path, signature in signatures.items():
            by_name(path)                           # (a path keeps its name once it was asked for: 5 ms less in the window)
            file = file_of(path)
            held = self.facts.get(file)
            if held is None or held[0] != signature:
                wanted[file] = signature
        for path, found in self.fact_store.recall(wanted).items():
            self.facts[path] = wanted.pop(path), found
        if self.sort_by not in FROM_FILE and not self.facts_wanted.count:
            return
        until, came = monotonic() + AHEAD, {}
        for path in wanted:
            if monotonic() > until:
                break
            came[path] = read(path)
            self.facts[path] = wanted[path], came[path]
        self.fact_store.keep(came, wanted)

    # ---- reading ----
    def _facts_follow(self):
        """The list was put together: what is not known of its photos is read once the window has come to rest."""
        if self.facts_job is not None and self.facts_job[2] != self.facts_source:
            self.facts_job[1].set()                 # (the folder was left)
        if self.facts_wish is not None or self.sort_waits == 'asked':
            self._facts_go()
        elif not self.closing:
            self.facts_timer.start(QUIET)
        self._sync_facts()

    def _facts_go(self):
        if self.facts_job is not None or self.closing or self.closed:
            return
        files = self._facts_missing()
        if not files:
            self._facts_there()
            return
        signatures = {file_of(path): self.photo_index[path].signature for path in self.display_paths if path in self.photo_index}
        stop, known, store = Event(), self.facts, self.fact_store
        self.facts_done, self.facts_total = 0, len(files)

        def work(report):
            for start in range(0, len(files), PIECE):
                came = {}
                for path in files[start:start + PIECE]:
                    if stop.is_set():
                        break
                    came[path] = read(path)
                store.keep(came, signatures)
                for path, found in came.items():
                    known[path] = signatures[path], found
                report(start + len(came))
                if stop.is_set():
                    return

        def read_some(done):
            self.facts_done = done
            if monotonic() > self.facts_told + .2:
                self.facts_told = monotonic()
                self._sync_facts()

        def ended(_result, error):
            self.facts_job = None
            if not error and (stop.is_set() or self._facts_missing()):
                self._facts_follow()                # (another folder, or photos that were added meanwhile)
            else:
                self._facts_there(refresh=True)
        self.facts_told = 0.
        # (It goes on by itself, and is light: a thumbnail that is being drawn in the background does not give way to it.)
        self.facts_job = self._quiet_job(work, ended, busy=False, pool=self.facts_pool, progress=read_some), stop, self.facts_source
        self._sync_facts()

    def _facts_there(self, refresh=False):
        """Everything the list needs is known: what waited for it is done, once."""
        wish, self.facts_wish = self.facts_wish, None
        waited, self.sort_waits = self.sort_waits, ''
        if wish is not None:
            self.facts_wanted = wish
        if waited == 'asked' and self.sort_seen is not None and self.sort_seen != self._place_in_list():
            # The folder came up in another order than the remembered one, and somebody has begun to work in it: the
            # list does not turn over under his hands. The button offers it.
            self.sort_waits, waited = 'offered', ''
        if waited == 'asked':
            self.sort_seen = None
            self._rearrange()
        if wish is not None:
            self._relist_kept()                     # (nothing happens when the list is right already)
        self._sync_facts()
        panel = self.facts_panel
        if refresh and panel is not None and panel.isVisible() and not panel.busy():
            self._facts_fill()

    def _place_in_list(self):
        view = self.gallery if self.gallery_open else self.list
        return (self.gallery_open, self.list.currentRow(), len(self.list.selectedItems()), view.verticalScrollBar().value(),
                view.horizontalScrollBar().value())

    # ---- the order ----
    def _ordered(self, paths):
        """The photos of a folder that was opened, or those that were added, in the order that was chosen."""
        paths = tuple(paths)
        if self._list_source() != self.facts_source:
            self._facts_other_list()
        self.sort_waits, self.sort_seen = '', None
        if self.sort_by == AS_ADDED:
            return paths
        if self.sort_by in FROM_FILE and any(self._facts_unread(path) for path in paths):
            self.sort_waits = 'asked'               # (until then the order it has by itself)
            QTimer.singleShot(0, self, self._note_place)
            return paths
        return ordered(paths, self._sort_value(), self.sort_down)

    def _list_source(self):
        """What the list is of: a folder, an album (its number), None for photos that were added."""
        return self.folder if self.album is None else self.album.id

    def _note_place(self):
        self.sort_seen = self._place_in_list()

    def _facts_other_list(self):
        """Another folder: the cameras and days of the last one mean nothing here, and a filter by them would show an empty
        list. It is taken back, and said."""
        self.facts_source = self._list_source()
        self.facts_wish = None
        if self.facts_wanted.count:
            self.facts_wanted = Wanted()
            QTimer.singleShot(0, self, lambda: self._message(f'共 {len(self.photos)} 張照片 · 已取消上一個資料夾的拍攝資料篩選'))
        if self.facts_panel is not None:
            self.facts_panel.hide()

    def _sort_value(self):
        key, index = self.sort_by, self.photo_index
        if key == 'name':
            return lambda path: by_name(file_of(path))
        if key == 'rating':
            return lambda path: index[path].catalog_mark.rating if path in index else 0

        def value(path):
            facts = self._facts_of(path)
            return getattr(facts, key) if facts is not None else None
        return value

    def _sort_chosen(self, key, down=None):
        if down is None:
            down = self.sort_down if key == self.sort_by else key in DOWN_FIRST
        self.sort_by, self.sort_down, self.sort_seen = key, down, None
        self.settings.setValue(SORT_KEY, key)
        self.settings.setValue(SORT_DOWN, down)
        self.sort_waits = ''
        if key in FROM_FILE and self._facts_missing():
            self.sort_waits = 'asked'
            self._facts_go()
        else:
            self._rearrange()
        self._sync_facts()

    def _sort_pressed(self):
        if self.sort_waits == 'offered':
            self.sort_waits = ''
            self._rearrange()
            self._sync_facts()
            return
        self.sort_menu.popup(self.sort_button.mapToGlobal(QPoint(0, -self.sort_menu.sizeHint().height())))

    def _rearrange(self):
        """The whole list in the order that is chosen now; the photo on screen and the selection stay."""
        if self.sort_by == AS_ADDED:
            there = set(self.display_paths)
            paths = (tuple(self._in_album()) if self.album is not None else
                     tuple(self._with_copies(path for path in self.imported_paths if path in there)) if self.folder is None
                     else tuple(sorted(self.display_paths, key=by_name)))
        else:
            paths = ordered(self.display_paths, self._sort_value(), self.sort_down)
        if paths != self.display_paths:
            self.display_paths = paths
            self._relist_kept()

    def _relist_kept(self):
        """`_relist` for any number of selected photos: a great many are selected again in one step."""
        relist = self._relist if self.edit_filter.currentData() is None else self._relist_worked_on
        selected = set(self._selected_photos())
        if len(selected) < 50 or self.list.currentItem() is None:
            relist()
            return
        model = self.list.selectionModel()
        self.list.setCurrentItem(self.list.currentItem(), QItemSelectionModel.SelectionFlag.ClearAndSelect)
        relist()
        rows, shown = [row for row, shot in enumerate(self.photos) if shot in selected], self.list.model()
        if not rows:
            return
        again, start = QItemSelection(), rows[0]
        for row, after in zip(rows, (*rows[1:], None)):
            if after != row + 1:
                again.select(shown.index(start, 0), shown.index(row, 0))
                start = after
        model.select(again, QItemSelectionModel.SelectionFlag.Select)

    # ---- the filter ----
    def _facts_pass(self, shot):
        """Whether the filter by how photos were taken leaves this one in the list."""
        wanted = self.facts_wanted
        if not wanted.count:
            return True
        facts = self._facts_of(shot.path)
        return facts is not None and wanted.passes(facts)

    def _facts_want(self, wanted):
        """The filter is to be this one: now, or as soon as the data it needs are there."""
        if wanted.count and self._facts_missing():
            self.facts_wish = wanted
            self._facts_go()
        else:
            self.facts_wish = None
            if wanted != self.facts_wanted:
                self.facts_wanted = wanted
                self._relist_kept()
        self._sync_workspace()
        self._sync_facts()
        if self.facts_panel is not None and self.facts_panel.isVisible():
            self.facts_panel.show_wanted(wanted)

    def _facts_open(self):
        if self.facts_panel is None:
            self.facts_panel = FactsPanel(self)
            localize(self.facts_panel)
        self._facts_go()
        self._facts_fill()
        panel = self.facts_panel
        self._sync_facts()
        panel.adjustSize()
        place = self.facts_button.mapToGlobal(QPoint(self.facts_button.width() - panel.width(), -panel.height() - 4))
        corner = self.mapToGlobal(QPoint(4, 4))
        panel.move(max(corner.x(), place.x()), max(corner.y(), place.y()))
        panel.show()

    def _facts_fill(self):
        known = (self._facts_of(path) for path in self.display_paths)
        self.facts_panel.fill(facts for facts in known if facts is not None)
        self.facts_panel.show_wanted(self.facts_wish or self.facts_wanted)

    # ---- what is seen ----
    def _sync_sort_menu(self):
        added = self.folder is None
        self.sort_actions[AS_ADDED].setVisible(added)
        now = 'name' if self.sort_by == AS_ADDED and not added else self.sort_by
        self.sort_actions[now].setChecked(True)
        self.sort_ways[self.sort_down].setChecked(True)
        for action in self.sort_ways.values():
            action.setEnabled(now != AS_ADDED)
        localize(self.sort_menu)

    def _facts_retranslate(self):
        if self.facts_panel is not None:            # (made anew in the other language when it is opened)
            self.facts_panel.deleteLater()
            self.facts_panel = None
        self._sync_facts()

    def _sync_facts(self):
        """The words on the two buttons: what is in force, and what is waited for."""
        reading = self.facts_job is not None and self.facts_total
        share = f'{100 * self.facts_done // self.facts_total}%' if reading else '…'
        key = 'name' if self.sort_by == AS_ADDED and self.folder is not None else self.sort_by
        title = tr(dict(SORTS).get(key, '加入順序')) + (('' if key == AS_ADDED else ' ↓' if self.sort_down else ' ↑'))
        if self.sort_waits == 'asked':
            title = tr(f'讀取 {share}')
        elif self.sort_waits == 'offered':
            title = tr(f'套用：{title}')
        self.sort_button.setText(title)
        set_tooltip(self.sort_button, {'asked': '正在讀取照片的拍攝資料，讀完後排序。',
                                       'offered': '照片的拍攝資料已讀完。按一下就依這個順序排列。'}.get(self.sort_waits, '照片的排序方式'))
        wanted = self.facts_wish or self.facts_wanted
        self.facts_button.setText(tr(f'讀取 {share}') if self.facts_wish is not None else
                                  tr('更多篩選') + (f' · {wanted.count}' if wanted.count else ''))
        set_tooltip(self.facts_button, '正在讀取照片的拍攝資料，讀完後篩選。' if self.facts_wish is not None
                    else '依相機、鏡頭、ISO、焦段和日期篩選')
        on = bool(wanted.count)
        self.facts_clear.setVisible(on)
        for control, lit in ((self.facts_button, on), (self.sort_button, self.sort_waits == 'offered')):
            control.setStyleSheet('color: #f0a43c;' if lit else '')
        if self.facts_panel is not None:
            left = self.facts_total - self.facts_done if reading else 0
            self.facts_panel.clear.setEnabled(on)
            self.facts_panel.note_text(
                f'正在讀取照片的拍攝資料：{self.facts_done} / {self.facts_total}' if left > 0
                else f'符合 {len(self.photos)} 張，共 {len(self.display_paths)} 張' if on else '')
