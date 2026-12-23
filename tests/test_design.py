"""Icons and styles of the application design."""

import ctypes
import os
import sys
import unittest

if sys.platform == "win32":
    try:  # a conda environment can shadow the Windows ICU library that PyQt6 needs
        ctypes.WinDLL(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "icuuc.dll"))
    except OSError:
        pass
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QRect, QSize
from PyQt6.QtWidgets import QApplication

from src import icons, styles


class DesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_temperature_slider_goes_from_blue_to_red(self):
        self.assertEqual(styles.heat_color(240, 240, 255), "#3b82f6")
        self.assertEqual(styles.heat_color(255, 0, 0), "#ef4444")
        self.assertIn("#ef4444", styles.temperature_slider_style(255, 0, 0))

    def test_every_icon_can_be_drawn(self):
        kinds = ("standby", "preheat", "top_bottom", "top_bottom_fan", "hot_air", "hot_air_top", "hot_air_bottom",
                 "grill", "grill_fan", "defrost", "pyro")
        every_icon = [icons.refresh_icon(), icons.update_icon(), icons.theme_icon(True), icons.theme_icon(False),
                      icons.power_icon(True), icons.power_icon(False), icons.switch_icon(True), icons.switch_icon(False),
                      *(icons.save_icon(state) for state in ("off", "on", "alt")),
                      *(icons.oven_icon(kind) for kind in kinds)]
        for icon in every_icon:
            self.assertFalse(icon.pixmap(QSize(32, 32)).isNull())


    def test_cards_do_not_overlap_and_stay_in_the_form(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from src import layout_editor, session
        from src.layout_mode import FULL_WINDOW_HEIGHT, FULL_WINDOW_WIDTH
        from src.paths import PROJECT_ROOT
        from src.ui import MainWindow

        original_directory = Path.cwd()
        os.chdir(PROJECT_ROOT)
        try:
            with tempfile.TemporaryDirectory() as directory, \
                    patch.object(session, "SESSION_FILE", Path(directory) / "last_session.json"), \
                    patch.object(layout_editor, "LAYOUT_FILE", Path(directory) / "box_layout.json"), \
                    patch.object(MainWindow, "start_scan"):
                window = MainWindow()
                window.card_manager.refresh()
                rects = [rect for rect in window.card_manager.rects() if rect is not None]
                self.assertGreaterEqual(len(rects), 10)
                for index, rect in enumerate(rects):
                    self.assertTrue(QRect(0, 0, FULL_WINDOW_WIDTH, FULL_WINDOW_HEIGHT).contains(rect), rect)
                    for other in rects[index + 1:]:
                        self.assertFalse(rect.intersects(other), (rect, other))
                window._resize_timer.stop()
                window.indexUpdate = 1
                window.close()
        finally:
            os.chdir(original_directory)


if __name__ == "__main__":
    unittest.main()
