"""Exercise the discoverability and working area of the real native editor."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtTest import QTest

from tone_relay.tool_search import ToolSearch, matching_tools


def exercise_workspace(app, window):
    """Both workspaces of 2.5 offer the same controls: classic (the 2.4 layout) and simple (the default)."""
    chosen = window.workspace_mode
    assert chosen == 'simple', chosen                    # a first start opens the simple workspace
    for mode in ('classic', 'simple'):
        window._set_workspace_mode(mode)
        app.processEvents()
        assert window.workspace_tabs.isVisible() == (mode == 'classic')
        assert window.tool_rail.isVisible() == window.left_rail.isVisible() == (mode == 'simple')
        _exercise(app, window, mode)
    assert window.settings.value('workspace/mode') == 'simple'
    print('Tool search, keyboard activation, three languages and resizable workspace controls verified '
          'in the classic and simple workspaces', flush=True)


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
        # lives in the menus first); the classic tab row keeps its last button inside, as in 2.3.
        for item in window.header.children():
            if item.isWidgetType() and item.isVisible():
                name = (mode, language, item.objectName())
                assert 0 <= item.x() and item.geometry().right() < window.header.width(), name
                assert item.width() >= item.minimumSizeHint().width(), name
        if mode == 'classic':
            assert window.focus_button.geometry().right() < window.focus_button.parentWidget().width()
        if mode == 'simple':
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
    assert folders == (mode == 'classic')                # simple keeps the folders behind its left rail
    focus = window.focus_button.click if mode == 'classic' else window.focus_action.trigger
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
