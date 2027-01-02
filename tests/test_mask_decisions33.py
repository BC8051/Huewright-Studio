"""3.3: the owner's decisions of 2027-01-02 12:58 about the mask page, each confirmed as it is built.

  * 顯示遮罩 is red by default (it was teal), as in Lightroom;
  * the rail button 遮罩 pressed again goes back to the edit page (the other rail buttons fold the panel);
  * 「隱藏全部效果」 stays on when another photo is chosen and is off at the next start;
  * 除霧, 曲線, 銳利度 and 雜訊 of a mask are not for 3.3: the fold 細節 is not on the page and nothing of them shows."""
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget

from test_mask_page33 import Page
from tone_relay import edit_state, mask_page
from tone_relay.color import build_cube
from tone_relay.imaging import LightMask, Optics, render_color
from tone_relay.panel_widgets import Fold

GRADIENT = LightMask('linear', (.1, .5), (.9, .5), exposure=1.5)


class Decisions(Page):
    def test_the_overlay_is_red_by_default(self):
        w, page = self.w, self.page
        self.assertEqual(w.settings.value('mask_page/tint', ''), '')         # nothing chosen yet
        self.assertEqual(mask_page.TINTS[0], ('紅', (216, 50, 42)))
        self.assertEqual(w.mask_tint, (216, 50, 42))
        self.open()
        self.gradient((.2, .5), (.8, .5))
        w.show_light_range.setChecked(True)
        self.pump()
        tint = self.canvas.grade_overlay.toImage()
        colour = tint.pixelColor(tint.width() // 8, tint.height() // 2)     # where the gradient is strongest
        for value, red in zip((colour.red(), colour.green(), colour.blue()), (216, 50, 42)):
            self.assertLessEqual(abs(value - red), 2)               # (a tint, stored with its opacity: a step of rounding)
        self.assertGreater(colour.alpha(), 100)
        swatch = page.swatch.grab().toImage().pixelColor(9, 9)
        self.assertEqual((swatch.red(), swatch.green(), swatch.blue()), (216, 50, 42))

    def test_the_rail_button_again_goes_back_to_the_edit_page(self):
        w = self.w
        rail = w.tool_rail.buttons
        self.open()
        self.click(self.place(rail['mask']))                        # again
        self.assertEqual(w.pages.currentIndex(), 1)
        self.assertTrue(w.editor_panel.isVisible())                 # the panel is not folded away
        self.assertTrue(rail['edit'].isChecked() and not rail['mask'].isChecked())
        self.assertTrue(w.scopes.isVisibleTo(w))                    # (the graph is the edit page's again)
        self.click(self.place(rail['mask']))
        self.assertIs(w.pages.currentWidget(), self.page)
        self.click(self.place(rail['edit']))                        # another tool leaves it too
        self.assertEqual(w.pages.currentIndex(), 1)
        self.click(self.place(rail['edit']))                        # any other button pressed again folds the panel, as before
        self.assertFalse(w.editor_panel.isVisible())

    def test_hide_all_effects_stays_across_photos_and_is_off_at_the_next_start(self):
        w, page = self.w, self.page
        for row in (0, 1):
            self.show(row)
            self.put(GRADIENT)
        self.show(0)
        self.open()
        button = page.list_panel.all_button
        with_masks = w.preview_pixels.copy()
        self.click(self.place(button))
        self.settled()
        self.assertTrue(page.all_off and button.isChecked())
        plain = render_color(w.current.photo.image, build_cube(), Optics(), use_gpu=False)
        self.assertLessEqual(abs(w.preview_pixels.astype(int) - plain.astype(int)).max(), 1)
        self.show(1)                                                # another photo: still on
        self.pump()
        self.assertTrue(page.all_off and button.isChecked())
        self.assertEqual(button.text(), '顯示全部效果')
        plain = render_color(w.current.photo.image, build_cube(), Optics(), use_gpu=False)
        self.assertLessEqual(abs(w.preview_pixels.astype(int) - plain.astype(int)).max(), 1)
        self.assertEqual(w.current.optics.masks, (GRADIENT,))       # nothing of the photo is changed by it
        self.assertFalse(any('all_off' in key or 'hide' in key.lower() for key in w.settings.allKeys()))   # not remembered
        # The next start of the program, with the same settings and catalogue: off, and the masks do their work.
        self.close_window()
        import tone_relay.desktop as desktop
        again = desktop.MainWindow(settings=QSettings(w.settings.fileName(), QSettings.Format.IniFormat), data_dir=str(self.folder))
        self.w = again
        again.show()
        again.add_files([str(path) for path in self.paths])         # (the catalogue brings their edits back)
        self.wait(lambda: len(again.photos) == len(self.paths), 'the photos are listed')
        self.show(0)
        self.assertFalse(again.mask_page.all_off or again.mask_page.list_panel.all_button.isChecked())
        self.assertEqual(again.mask_page.list_panel.all_button.text(), '隱藏全部效果')
        self.assertEqual(again.current.optics.masks, (GRADIENT,))
        self.settled()
        plain = render_color(again.current.photo.image, build_cube(), Optics(), use_gpu=False)
        self.assertGreater(abs(again.preview_pixels.astype(int) - plain.astype(int)).max(), 3000)
        self.assertLessEqual(abs(again.preview_pixels.astype(int) - with_masks.astype(int)).max(), 1)

    def test_nothing_of_dehaze_curve_sharpness_and_noise_shows_on_the_page(self):
        w, page = self.w, self.page
        self.open()
        self.gradient()
        self.assertTrue(page.adjust_view.isVisibleTo(w))
        for fold in page.folds.values():
            fold.set_expanded(True)
        self.pump()
        shown = [key for key, fold in page.folds.items() if fold.isVisibleTo(w)]
        self.assertEqual(shown, ['light', 'color', 'effects'])      # 細節 is not on the page
        self.assertFalse(page.folds['detail'].isVisibleTo(w))
        self.assertEqual(set(w.light_knobs), {'exposure', 'contrast', 'highlights', 'shadows', 'whites', 'blacks', 'saturation',
                                              'temperature', 'tint', 'hue', 'texture', 'clarity', 'amount'})
        texts = set()
        for item in page.findChildren(QWidget):
            if item.isVisibleTo(w) and isinstance(item, (QAbstractButton, QLabel)):
                texts.add(item.text())
        for word in ('除霧', '曲線', '銳利', '雜訊', '細節'):
            self.assertEqual([text for text in texts if word in text], [], word)
        self.assertTrue({'紋理', '清晰度'} <= {text for text in texts})        # (what 效果 has)
        # And no mask has such a setting to store.
        fields = set(LightMask.__dataclass_fields__)
        self.assertFalse(fields & {'dehaze', 'curve', 'sharpness', 'sharpen', 'noise', 'denoise'})
        # The tool search does not lead to them either.
        from tone_relay.tool_search import matching_tools
        for word in ('遮罩除霧', '遮罩銳利度', '遮罩雜訊', '遮罩曲線'):
            self.assertEqual([tool for tool in matching_tools(word) if '遮罩' in str(tool)], [], word)


if __name__ == '__main__':
    import unittest
    unittest.main()
