"""Regression checks for the Windows Fusion layout at smaller logical sizes."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication

import icescopy_stylesheet as style
from Icescopy import IceScopy


class WindowSizingTests(unittest.TestCase):
    def test_initial_size_uses_logical_work_area(self):
        screen = Mock()
        screen.availableGeometry.return_value = QRect(-1280, 0, 1280, 680)
        self.assertEqual(style.window_size(screen, 1440, 920), (1203, 612))
        self.assertEqual(style.window_size(screen, 860, 560), (860, 560))

    def test_windows_style_leaves_other_platforms_alone(self):
        app = Mock()
        with patch.object(style, "IS_WINDOWS", False):
            style.apply_windows_style(app)
        app.setStyleSheet.assert_not_called()


@unittest.skipUnless(style.IS_WINDOWS, "Windows Fusion layout")
class WindowsLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.addClassCleanup(cls.app.setStyleSheet, cls.app.styleSheet())
        style.apply_windows_style(cls.app)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = patch.dict(os.environ, {"ICESCOPY_CONFIG_DIR": directory.name})
        config.start()
        self.addCleanup(config.stop)
        self.window = IceScopy()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.window.resize(960, 540)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.hide()
        self.window.stop_video_preview_decoder()
        self.window.deleteLater()
        self.app.processEvents()

    def test_status_preserves_long_values_without_widening_window(self):
        window = self.window
        width = window.width()
        labels = (window.session_metadata_status_label, window.image_name_label)
        value = "sample-" * 60 + "001.png"
        for label in labels:
            label.setText(value)
            label.show()
        self.app.processEvents()
        self.assertEqual(window.width(), width)
        for label in labels:
            self.assertEqual(label.text(), value)
            self.assertLess(label.width(), label.fontMetrics().horizontalAdvance(value))

    def test_short_window_keeps_finder_preview_and_actions_in_view(self):
        window = self.window
        window.show_freeze_finding()
        panel = window.finder_panel
        panel.freeze_method_field.setCurrentIndex(1)
        self.app.processEvents()
        self.assertGreater(panel.finder_preview.x(), panel.settings.x())
        self.assertTrue(panel.run_button.isVisible())
        self.assertEqual(window.finder_area.verticalScrollBar().maximum(), 0)
        self.assertGreater(window.view.viewport().height(), 0)

    def test_inp_actions_and_plot_fit_a_short_window(self):
        client = self.window.inptk_panel
        client.setAttribute(Qt.WA_DontShowOnScreen)
        client.resize(910, 510)
        client.show()
        self.addCleanup(client.hide)
        self.app.processEvents()
        for control in (client.calculate, client.export, client.plot):
            self.assertTrue(control.isVisible())
            bounds = control.rect().translated(control.mapTo(client, control.rect().topLeft()))
            self.assertTrue(client.rect().contains(bounds))
        self.assertLessEqual(client.width(), 910)
        self.assertLessEqual(client.height(), 510)
