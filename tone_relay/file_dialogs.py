"""The windows that ask for a file or a folder: the system's, or Qt's own.

3.0 (owner, 2026-12-26): a setting, shown on Windows, for computers on which the system's file window ends the
program. That window runs inside the program with every extension that other software has put into the file
explorer (virus scanners, cloud folders, vendors' tools); the program of a tester ended while it was open, with 910
handled exceptions of that window in the log and no cause found. With the setting on nothing of the kind is loaded:
the window is Qt's, its icons are drawn here (asking the system for a file's icon loads the same extensions), and
so are the icons of the folder list in the main window (MainWindow._set_own_dialogs).

The four functions have the names, arguments and answers of QFileDialog's static ones."""
from PySide6.QtCore import QFileInfo, QLibraryInfo, QRectF, Qt, QTranslator
from PySide6.QtGui import QAbstractFileIconProvider, QColor, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication, QFileDialog

from . import i18n

_own = False
_icons = {}
_CONTEXTS = frozenset(('QFileDialog', 'QFileSystemModel', 'QSidebar', 'QPlatformTheme', 'QDialogButtonBox'))
_QT_WORDS = {'zh-Hant': 'qtbase_zh_TW', 'zh-Hans': 'qtbase_zh_CN'}


def own():
    return _own


def set_own(on):
    """Also for the colour window, which has no file in it but is the system's too."""
    global _own
    _own = bool(on)
    app = QApplication.instance()
    if app is not None:
        app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, _own)


def _drawn(kind):
    """A folder, a sheet or a drive, drawn once: no question to the system."""
    if kind not in _icons:
        icon = QIcon()
        for size in (16, 32):
            picture = QPixmap(size, size)
            picture.fill(Qt.GlobalColor.transparent)
            painter = QPainter(picture)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            unit = size / 16
            if kind == 'folder':
                painter.setBrush(QColor('#c9a55a'))
                painter.drawRoundedRect(QRectF(1 * unit, 3 * unit, 6 * unit, 3 * unit), unit, unit)
                painter.setBrush(QColor('#e0bd6e'))
                painter.drawRoundedRect(QRectF(1 * unit, 5 * unit, 14 * unit, 9 * unit), 1.5 * unit, 1.5 * unit)
            elif kind == 'drive':
                painter.setBrush(QColor('#9aa3ad'))
                painter.drawRoundedRect(QRectF(1 * unit, 5 * unit, 14 * unit, 7 * unit), 1.5 * unit, 1.5 * unit)
                painter.setBrush(QColor('#3d4650'))
                painter.drawEllipse(QRectF(11 * unit, 7.5 * unit, 2 * unit, 2 * unit))
            else:
                sheet = QPainterPath()
                sheet.moveTo(3 * unit, 1 * unit)
                sheet.lineTo(10 * unit, 1 * unit)
                sheet.lineTo(13 * unit, 4 * unit)
                sheet.lineTo(13 * unit, 15 * unit)
                sheet.lineTo(3 * unit, 15 * unit)
                sheet.closeSubpath()
                painter.setBrush(QColor('#c4c9cf'))
                painter.drawPath(sheet)
            painter.end()
            icon.addPixmap(picture)
        _icons[kind] = icon
    return _icons[kind]


class DrawnIcons(QAbstractFileIconProvider):
    """Icons for a list of files and folders that are not asked of the system."""

    def icon(self, what):
        if isinstance(what, QFileInfo):
            return _drawn('drive' if what.isRoot() else 'folder' if what.isDir() else 'file')
        kinds = QAbstractFileIconProvider.IconType
        return _drawn('folder' if what == kinds.Folder else 'file' if what == kinds.File else 'drive')


class _Words(QTranslator):
    """Qt's own words for its file window, and for nothing else of the program."""

    def translate(self, context, source, disambiguation=None, n=-1):
        return super().translate(context, source, disambiguation, n) if context in _CONTEXTS else None


def _ask(parent, title, start, filters, mode, accept=QFileDialog.AcceptMode.AcceptOpen, folders=False):
    app = QApplication.instance()
    words = None
    name = _QT_WORDS.get(i18n.current_language())
    if name:
        words = _Words()
        if words.load(name, QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            app.installTranslator(words)        # (before the window is made: it takes its words then)
        else:
            words = None
    try:
        dialog = QFileDialog(parent, title, start or '', filters or '')
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        if folders:
            dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
        icons = DrawnIcons()
        dialog.setIconProvider(icons)
        dialog.setFileMode(mode)
        dialog.setAcceptMode(accept)
        if accept == QFileDialog.AcceptMode.AcceptSave and start:
            dialog.selectFile(start)
        try:
            accepted = dialog.exec() == QFileDialog.DialogCode.Accepted
            return (dialog.selectedFiles() if accepted else []), (dialog.selectedNameFilter() if accepted else '')
        finally:
            dialog.deleteLater()
    finally:
        if words is not None:
            app.removeTranslator(words)


def getOpenFileNames(parent, title, start='', filters=''):
    if not _own:
        return QFileDialog.getOpenFileNames(parent, title, start, filters)
    return _ask(parent, title, start, filters, QFileDialog.FileMode.ExistingFiles)


def getOpenFileName(parent, title, start='', filters=''):
    if not _own:
        return QFileDialog.getOpenFileName(parent, title, start, filters)
    names, chosen = _ask(parent, title, start, filters, QFileDialog.FileMode.ExistingFile)
    return (names[0] if names else ''), chosen


def getSaveFileName(parent, title, start='', filters=''):
    if not _own:
        return QFileDialog.getSaveFileName(parent, title, start, filters)
    names, chosen = _ask(parent, title, start, filters, QFileDialog.FileMode.AnyFile, QFileDialog.AcceptMode.AcceptSave)
    return (names[0] if names else ''), chosen


def getExistingDirectory(parent, title, start=''):
    if not _own:
        return QFileDialog.getExistingDirectory(parent, title, start)
    names, _ = _ask(parent, title, start, '', QFileDialog.FileMode.Directory, folders=True)
    return names[0] if names else ''
