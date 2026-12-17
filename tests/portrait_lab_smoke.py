"""Drive the real Portrait Lab window: open, analyse, select, drag with the mouse, nudge, lock, undo, save, export.

  python tests/portrait_lab_smoke.py PHOTO [SCREENSHOT.png]
Works with QT_QPA_PLATFORM=offscreen (no desktop needed) and on a real display.
"""
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import numpy as np
from PySide6.QtGui import QImage
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from portrait_lab.app import BODY_TOOLS, Window           # noqa: E402
from tone_relay.portrait_v2 import body_reshape, face_topology as T    # noqa: E402


def wait_for(app, predicate, message, seconds=180):
    end = monotonic() + seconds
    while monotonic() < end:
        app.processEvents()
        if predicate():
            return
        sleep(.02)
    raise AssertionError(message)


def main():
    source = Path(sys.argv[1])
    app = QApplication([])
    with TemporaryDirectory() as folder:
        photo = Path(folder) / source.name
        shutil.copy(source, photo)
        window = Window()
        window.resize(1400, 900)
        window.show()
        window.open(str(photo))
        wait_for(app, lambda: window.session.photo is not None and window.worker is None, 'analysis did not finish')
        s, canvas = window.session, window.canvas
        assert s.photo.people, 'no person found'
        assert s.legacy is not None
        person = s.person
        assert person.face is not None, 'no face mesh'
        # Tool-specific handles: the eye tool shows eye points only.
        window.tool.setCurrentIndex(window.tool.findData('eyes'))
        names = {meta['name'] for _, _, meta in s.handles()}
        assert names == set(T.GROUPS['eyes']), names
        window.tool.setCurrentIndex(window.tool.findData('all'))
        # Drag the chin 30 px right / 20 px down on screen with real mouse events.
        key = f'face/{T.POINTS["chin"]}'
        start = person.face.mesh[T.POINTS['chin'], :2].copy()
        origin = canvas.to_view(start).toPoint()
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, origin)
        QTest.mouseMove(canvas, origin + QPoint(15, 10))
        QTest.mouseMove(canvas, origin + QPoint(30, 20))
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, origin + QPoint(30, 20))
        app.processEvents()
        moved = person.face.mesh[T.POINTS['chin'], :2] - start
        expected = np.array((30, 20)) / (canvas.zoom * canvas.scale)      # screen px -> analysis px
        assert np.allclose(moved, expected, atol=1.5 / (canvas.zoom * canvas.scale)), (moved, expected)
        assert key in person.corrections and canvas.selected_key == key
        # Fine nudge with the keyboard: Shift+Right = 0.1 px.
        before = person.face.mesh[T.POINTS['chin'], 0]
        QTest.keyClick(canvas, Qt.Key_Right, Qt.ShiftModifier)
        assert abs(person.face.mesh[T.POINTS['chin'], 0] - before - .1) < 1e-3
        # Body joint drag changes the measured region, not only the marker.
        if person.keypoints is not None and person.keypoint_scores[5] > .3:
            # Without visible hips the torso axis stays vertical, so the shoulder centre is the part that must follow.
            axis = np.r_[person.orientation['axis'], person.orientation['shoulder']]
            joint = canvas.to_view(person.keypoints[5]).toPoint()
        if (person.keypoints is not None and person.keypoint_scores[5] > .3
                and canvas.rect().adjusted(45, 5, -45, -5).contains(joint)
                and s.pick(*person.keypoints[5], radius=6 / (canvas.zoom * canvas.scale)) == 'body/5'):
            QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, joint)
            QTest.mouseMove(canvas, joint + QPoint(40, 0))
            QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, joint + QPoint(40, 0))
            app.processEvents()
            assert not np.allclose(np.r_[person.orientation['axis'], person.orientation['shoulder']], axis), 'torso did not follow the corrected shoulder'
        # Reshape sliders: the eye tool lists eye controls, moving one changes the displayed pixels, and it can be undone.
        window.tool.setCurrentIndex(window.tool.findData('eyes'))
        app.processEvents()
        assert ('eye_size', 'left') in window.sliders and ('eye_distance', None) in window.sliders, sorted(window.sliders)
        window.linked.setChecked(True)
        app.processEvents()
        assert ('eye_size', None) in window.sliders
        window.sliders[('eye_size', None)].setValue(80)
        app.processEvents()
        assert person.reshape['eye_size'] == [.8, .8] and canvas.patches, person.reshape
        # What is PAINTED must change, with the default layers on (the outline layer used to cover every edit).
        assert 'silhouette' in canvas.layers and canvas.raster is not None, 'the default outline layer should be on for this check'
        painted = lambda: np.frombuffer(canvas.grab().toImage().convertToFormat(QImage.Format_RGB888).constBits(), np.uint8).copy()
        with_edit = painted()
        canvas.show_edit = False
        canvas.repaint()
        without = painted()
        canvas.show_edit = True
        canvas.repaint()
        assert with_edit.shape == without.shape and int((with_edit != without).sum()) > 200, 'the edit is not visible on screen'
        x0, y0, patch = canvas.patches[0]
        original = window.session.rgb[y0:y0 + patch.height(), x0:x0 + patch.width()]
        shown = np.frombuffer(patch.toImage().convertToFormat(patch.toImage().Format.Format_RGB888).constBits(), np.uint8)
        assert shown.size >= original.size and not np.array_equal(window.session.patches()[0][2], original)
        window.checks['warp_grid'].setChecked(True)
        window.grab()
        assert s.undo() and 'eye_size' not in person.reshape
        assert s.redo() and person.reshape['eye_size'] == [.8, .8]
        s.reset_reshape()
        # Body sliders: every control of the tool is listed; unmeasured or unimplemented ones are disabled, not hidden;
        # a measured one changes the picture and reports what it did.
        window.tool.setCurrentIndex(window.tool.findData('legs'))
        app.processEvents()
        state = body_reshape.availability(person)
        assert window.sliders[('leg_length', None)].isEnabled() == state['leg_length']['editable'], state['leg_length']
        if state['leg_length']['editable']:
            window.sliders[('leg_length', None)].setValue(60)
            app.processEvents()
            entry = s.body_report[person.id]['leg_length']
            assert person.body.get('leg_length') == .6 and entry['whole_rows'] and entry['applied'] == bool(canvas.patches), entry
            assert s.undo() and 'leg_length' not in person.body
            canvas.refresh_edit()
        for tool, names in BODY_TOOLS.items():
            window.tool.setCurrentIndex(window.tool.findData(tool))
            app.processEvents()
            for name in names:
                slider = window.sliders[(name, None)]
                assert slider.isEnabled() == bool(state[name]['editable']), (name, state[name])
        usable = next((n for n in ('torso', 'waist', 'hips', 'thighs', 'calves', 'upper_arms') if state[n]['editable']), None)
        if usable:
            tool = next(t for t, names in BODY_TOOLS.items() if usable in names)
            window.tool.setCurrentIndex(window.tool.findData(tool))
            app.processEvents()
            window.sliders[(usable, None)].setValue(-70)
            app.processEvents()
            assert usable in person.body, person.body
            entry = s.body_report[person.id][usable]
            assert entry['applied'] == bool(canvas.patches), entry
            assert s.undo() and usable not in person.body
            assert s.redo() and usable in person.body
            s.reset_reshape()
            canvas.refresh_edit()
            assert not canvas.patches
        # Skin sliders: smoothing, evenness, tone uniformity and stray hair are all listed; a skin slider changes pixels
        # (inside the person's window only), is stored on the person, and can be undone.
        window.tool.setCurrentIndex(window.tool.findData('skin'))
        app.processEvents()
        assert all((n, None) in window.sliders for n in ('smooth', 'even', 'unify', 'flyaway')), sorted(window.sliders)
        if person.parsing is not None:
            window.sliders[('unify', None)].setValue(100)
            app.processEvents()
            assert person.retouch.get('unify') == 1., person.retouch
            window._gesture = None
            window.sliders[('smooth', None)].setValue(60)
            app.processEvents()
            assert person.retouch.get('smooth') == .6 and canvas.patches, person.retouch
            assert s.undo() and 'smooth' not in person.retouch and person.retouch.get('unify') == 1.
            assert s.undo() and not person.retouch
            canvas.refresh_edit()
            assert not canvas.patches
        window.linked.setChecked(False)
        window.tool.setCurrentIndex(window.tool.findData('all'))
        count = len(person.corrections)
        s.lock(key)
        assert not s.begin_drag(key)
        window.save()
        assert (Path(str(photo) + '.tonerelay-portrait.json')).is_file()
        assert s.undo() and s.undo() and s.redo()
        # Layers, advanced mode, legacy comparison and 100% zoom all repaint without error.
        window.advanced.setChecked(True)
        for box in window.checks.values():
            box.setChecked(True)
        app.processEvents()
        canvas.actual()
        assert abs(canvas.zoom - 1.) < 1e-9
        canvas.fit()
        if len(sys.argv) > 2:
            window.grab().save(sys.argv[2])
        window.engine.setCurrentIndex(1)
        app.processEvents()
        window.grab()
        window.engine.setCurrentIndex(0)
        written = s.export(Path(folder) / 'export')
        assert 'analysis.json' in written
        # Reopen: corrections come back from the sidecar.
        window.open(str(photo))
        wait_for(app, lambda: window.session.photo is not None and window.worker is None, 're-analysis did not finish')
        assert window.session.restored == count, (window.session.restored, count)
        print(f'PASS people={len(s.photo.people)} corrections_restored={window.session.restored} '
              f'analysis_s={window.session.photo.timings["total"]:.2f} backend={window.session.photo.backend}')
        window.close()


if __name__ == '__main__':
    main()
