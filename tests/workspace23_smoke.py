"""Exercise the discoverability and working area of the real native editor."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest

from tone_relay.tool_search import ToolSearch, matching_tools


def exercise_workspace(app, window):
    shot = window.current
    before = window.preview_pixels
    history = tuple(window.undo_history)
    selected = []

    def search_for(query, expected):
        def enter_query():
            search = app.activeModalWidget()
            if not isinstance(search, ToolSearch):
                return
            search.query.setText(query)
            QTest.keyClick(search.query, Qt.Key.Key_Return)
            selected.append(search.selection)
            if search.selection is None:
                search.reject()

        QTimer.singleShot(30, enter_query)
        window.search_button.click()
        assert selected[-1] == expected, (query, selected)

    for language, term, expected_page in (
            ('zh-Hant', '去背', 5), ('zh-Hans', '光学效果', 4), ('en', 'curves', 1)):
        original_size = window.size()
        window.resize(window.minimumSize())
        window._select_language(language)
        app.processEvents()
        assert window.width() == window.minimumWidth()
        assert window.focus_button.geometry().right() < window.focus_button.parentWidget().width()
        search_for(term, {5: 'background', 4: 'optical', 1: 'curve'}[expected_page])
        assert window.pages.currentIndex() == expected_page
        assert window.nav.checkedId() == expected_page
        window.resize(original_size)
    window._select_language('zh-Hant')
    app.processEvents()
    normal_width = window.canvas.width()
    window.focus_button.click()
    app.processEvents()
    assert window.canvas.width() > normal_width
    assert not window.editor_panel.isVisible() and not window.folder_panel.isVisible()
    assert window.current is shot and window.preview_pixels is before
    window.focus_button.click()
    app.processEvents()
    assert window.editor_panel.isVisible() and window.folder_panel.isVisible()
    assert tuple(window.undo_history) == history

    window.folder_action.trigger()
    assert not window.folder_panel.isVisible()
    assert not window.settings.value('workspace/folders', type=bool)
    window.folder_action.trigger()
    assert window.settings.value('workspace/folders', type=bool)
    assert not matching_tools('no-such-tool-30229')
    print('Tool search, keyboard activation, three languages and resizable workspace controls verified', flush=True)
