"""Exercise the discoverability and working area of the real native editor."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest

from tone_relay.tool_search import ToolSearch, matching_tools


def exercise_workspace(app, window):
    """The one arrangement of the window (the classic one of 2.4 went in 2.8): rails at both edges, no tab row."""
    assert not window.workspace_tabs.isVisible()
    assert window.tool_rail.isVisible() and window.left_rail.isVisible()
    _exercise(app, window, 'simple')
    print('Tool search, keyboard activation, three languages and resizable workspace controls verified', flush=True)


def _exercise(app, window, mode):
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
        for _ in range(4):
            app.processEvents()
        assert window.width() == window.minimumWidth()
        # Nothing in the header is pushed off the window or squeezed at the minimum width (it drops what also
        # lives in the menus first).
        for item in window.header.children():
            if item.isWidgetType() and item.isVisible():
                name = (mode, language, item.objectName())
                assert 0 <= item.x() and item.geometry().right() < window.header.width(), name
                assert item.width() >= item.minimumSizeHint().width(), name
        if True:
            rail = window.tool_rail
            assert all(item.geometry().bottom() < rail.height() for item in rail.buttons.values()), (mode, language)
        search_for(term, {5: 'background', 4: 'optical', 1: 'curve'}[expected_page])
        assert window.pages.currentIndex() == expected_page
        assert window.nav.checkedId() == expected_page
        window.resize(original_size)
    window._select_language('zh-Hant')
    app.processEvents()
    normal_width = window.canvas.width()
    folders = window.folder_panel.isVisible()
    assert not folders                                   # the folders are behind the left rail
    focus = window.focus_action.trigger
    focus()
    app.processEvents()
    assert window.canvas.width() > normal_width
    assert not window.editor_panel.isVisible() and not window.folder_panel.isVisible()
    assert window.current is shot and window.preview_pixels is before
    focus()
    app.processEvents()
    assert window.editor_panel.isVisible() and window.folder_panel.isVisible() == folders
    assert tuple(window.undo_history) == history

    window.folder_action.trigger()
    assert window.folder_panel.isVisible() != folders
    assert window.settings.value('workspace/folders', type=bool) != folders
    window.folder_action.trigger()
    assert window.folder_panel.isVisible() == folders
    assert window.settings.value('workspace/folders', type=bool) == folders
    assert not matching_tools('no-such-tool-30229')
