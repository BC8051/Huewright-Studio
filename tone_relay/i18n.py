"""Built-in UI languages. Edits, paths and model identifiers keep their original values."""
from functools import lru_cache
import json
import os
from pathlib import Path
import re
from string import Formatter
import sys

from PySide6.QtCore import QObject, QSignalBlocker
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QFontComboBox, QComboBox, QGroupBox, QLabel,
                               QLineEdit, QMenu, QMessageBox, QProgressBar, QTabBar, QWidget)

LANGUAGES = (('zh-Hant', '繁體中文'), ('zh-Hans', '简体中文'), ('en', 'English'))
DEFAULT_LANGUAGE = LANGUAGES[0][0]
_language = DEFAULT_LANGUAGE


@lru_cache(maxsize=1)
def _catalog():
    path = Path(__file__).with_name('ui_strings.json')
    return json.loads(path.read_text(encoding='utf-8'))


@lru_cache(maxsize=2)
def _messages(language):
    messages = _catalog()[language]
    static, formatted = {}, []
    for source, target in messages.items():
        static[source] = target             # (also a text with {fields} that is asked for before they are filled in)
        if '{' not in source:
            continue
        pattern = []
        for literal, field, _, _ in Formatter().parse(source):
            pattern.append(re.escape(literal))
            if field is not None:
                wildcard = r'\d+' if field in {'done', 'total', 'remaining'} and source.startswith('{stage}') else '.+?'
                pattern.append(f'(?P<{field}>{wildcard})')
        formatted.append((re.compile(''.join(pattern), re.DOTALL), target))
    return static, formatted


def current_language():
    return _language


def set_language(language):
    global _language
    _language = language if any(code == language for code, _ in LANGUAGES) else DEFAULT_LANGUAGE
    return _language


def tr(value):
    if not value or _language == DEFAULT_LANGUAGE or not isinstance(value, str):
        return value
    # File paths and names are passed through. Only app messages in the catalog are localized.
    if not any('\u3400' <= char <= '\u9fff' for char in value):
        return value
    static, formatted = _messages(_language)
    if value in static:
        return static[value]
    for pattern, target in formatted:
        matched = pattern.fullmatch(value)
        if matched is not None:
            return target.format_map({key: tr(text) for key, text in matched.groupdict().items()})
    return value


def listed(items):
    """Names in a row: with the Chinese comma, and with ", " in English (it was "Height、Thigh Width" there)."""
    return (', ' if _language == 'en' else '、').join(items)


def _apply(obj, property_name, value, setter):
    translated = tr(value)
    if '&' in translated and (isinstance(obj, (QAbstractButton, QAction)) and property_name == 'text'
                              or isinstance(obj, QMenu) and property_name == 'title'
                              or isinstance(obj, QTabBar) and property_name.startswith('item_')):
        # Qt takes a single & there for an access key: 'AI Removal & Repair' was shown as 'AI Removal _Repair'.
        # (No text of the interface has access keys.)
        translated = translated.replace('&', '&&')
    if isinstance(obj, QObject):
        obj.setProperty(f'_tonerelay_source_{property_name}', [value, translated])
    setter(translated)


def set_text(control, value):
    _apply(control, 'text', value, control.setText)


def set_tooltip(control, value):
    _apply(control, 'tooltip', value, control.setToolTip)


def _source(obj, property_name, current):
    old = obj.property(f'_tonerelay_source_{property_name}')
    return old[0] if old and old[1] == current else current


def combo_label(control):
    index = control.currentIndex()
    return _source(control, f'item_{index}', control.currentText())


def _refresh(obj, attribute, getter, setter):
    current = getter()
    if current:
        _apply(obj, attribute, _source(obj, attribute, current), setter)


def _refresh_items(obj, getter, setter):
    # Setting labels must not change selected data or fire edit handlers.
    with QSignalBlocker(obj):
        for index in range(obj.count()):
            _refresh(obj, f'item_{index}', lambda: getter(index), lambda text: setter(index, text))


def localize(root):
    """Retranslate existing controls in place, preserving photo, focus and edits."""
    for obj in (root, *root.findChildren(QObject)):
        if isinstance(obj, (QWidget, QAction)):     # (before the text: an action without a tip gives its text as one)
            _refresh(obj, 'tooltip', obj.toolTip, obj.setToolTip)
        if isinstance(obj, QAction):
            _refresh(obj, 'icon_text', obj.iconText, obj.setIconText)
        if isinstance(obj, (QLabel, QAbstractButton, QAction)):
            _refresh(obj, 'text', obj.text, obj.setText)
        if isinstance(obj, (QGroupBox, QMenu)):
            _refresh(obj, 'title', obj.title, obj.setTitle)
        if isinstance(obj, QWidget):
            if obj.isWindow():
                _refresh(obj, 'window_title', obj.windowTitle, obj.setWindowTitle)
            parts = getattr(obj, 'name_parts', None)
            if parts:                               # (what a choice is of, and the choice: no text of its own)
                obj.setAccessibleName(' '.join(map(tr, parts)))
            else:
                _refresh(obj, 'accessible_name', obj.accessibleName, obj.setAccessibleName)
        if isinstance(obj, QLineEdit):
            _refresh(obj, 'hint', obj.placeholderText, obj.setPlaceholderText)
        if isinstance(obj, QProgressBar):
            _refresh(obj, 'format', obj.format, obj.setFormat)
        if isinstance(obj, QAbstractSpinBox):
            _refresh(obj, 'special', obj.specialValueText, obj.setSpecialValueText)
        if isinstance(obj, QComboBox) and not isinstance(obj, QFontComboBox):
            _refresh_items(obj, obj.itemText, obj.setItemText)
        if isinstance(obj, QTabBar):
            _refresh_items(obj, obj.tabText, obj.setTabText)
    root.update()


def _limit_unanswered(dialog):
    """For runs nobody attends (HUEWRIGHT_MODAL_LIMIT: seconds): a window that waits for an answer longer than that
    is closed as if it had been cancelled, and a line on stderr says which one it was. An unattended test run met a
    question nobody had foreseen twice on 2026-12-26; each time the run waited for its time limit (25 minutes) and
    nothing said which window it was."""
    limit = os.environ.get('HUEWRIGHT_MODAL_LIMIT')
    if not limit or not hasattr(dialog, 'reject'):
        return
    from PySide6.QtCore import QTimer
    timer = QTimer(dialog)
    timer.setSingleShot(True)

    def give_up():
        said = ' | '.join(filter(None, (dialog.windowTitle(), getattr(dialog, 'text', lambda: '')(),
                                        ', '.join(button.text() for button in dialog.findChildren(QAbstractButton)))))
        print(f'UNANSWERED MODAL WINDOW after {limit} s: {type(dialog).__name__} | {said}'.replace('\n', ' '),
              file=sys.stderr, flush=True)
        dialog.reject()
    timer.timeout.connect(give_up)
    try:
        timer.start(int(float(limit) * 1000))
    except ValueError:
        pass


# What Qt writes on the button of a message box with details, by itself and in English.
DETAILS = {'Show Details...': '顯示詳細內容', 'Hide Details...': '隱藏詳細內容'}


def _name_details(box):
    """The button for the details of a message box, in the program's words: now and after each press, since Qt writes its own on
    it every time (3.2: it stayed English beside Chinese text in every such box)."""
    for button in box.buttons():
        if button.text() in DETAILS:
            def name(*_, button=button):
                if button.text() in DETAILS:
                    set_text(button, DETAILS[button.text()])
            name()
            button.clicked.connect(name)        # (connected after Qt's own, which changes the words first)


def exec_localized(dialog, *args):
    """Show a dialog or a menu and wait for its answer. It is deleted when control is back in the event loop that
    called it: the caller reads what it needs right away. Without that every dialog stayed, hidden, with its window
    for the whole session, and with it the photo it showed."""
    localize(dialog)
    if isinstance(dialog, QMessageBox):
        _name_details(dialog)
    _limit_unanswered(dialog)
    try:
        return dialog.exec(*args)
    finally:
        if isinstance(dialog, QWidget):
            dialog.deleteLater()
