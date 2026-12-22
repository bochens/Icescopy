import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from xml.etree.ElementTree import parse

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from PySide6.QtCore import Qt
import numpy as np
import pyqtgraph as pg
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QDialogButtonBox, QLineEdit, QSlider, QSpinBox
from Icescopy import IceScopy
from icescopy_aux import PreferencesDialog
from icescopy_finder_panel import FreezeFindingPanel
from icescopy_plot import GrayscalePlotWidget
from icescopy_frame_source import ImageSequenceFrameSource
from icescopy_paths import user_preferences_path
from icescopy_sample_metadata import default_sample_metadata_schema, sample_metadata_schema_from_xml


class PreferencesDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        config = patch.dict(os.environ, {"ICESCOPY_CONFIG_DIR": temporary.name})
        config.start()
        self.addCleanup(config.stop)
        self.window = SimpleNamespace(
            load_preferences_from_xml=lambda: IceScopy.load_preferences_from_xml(None),
            set_preferences=Mock(),
            active_sample_metadata_schema=default_sample_metadata_schema,
            session_active=False,
        )

    def dialog(self, category=None):
        dialog = PreferencesDialog(self.window)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        if category is not None:
            dialog.category_list.setCurrentRow(category)
            dialog.show()
            dialog.activateWindow()
            self.app.processEvents()
        return dialog

    def edit_new_sample_label(self, dialog, text):
        dialog.add_sample_metadata_field()
        table = dialog.sample_metadata_schema_table
        row = table.rowCount() - 1
        table.setCurrentCell(row, PreferencesDialog.SAMPLE_FIELD_COLUMN_LABEL)
        table.scrollToItem(table.currentItem())
        table.setFocus()
        # Test pending editor contents, not the platform's edit shortcut.
        table.editItem(table.currentItem())
        self.app.processEvents()
        editor = self.app.focusWidget()
        self.assertIsInstance(editor, QLineEdit)
        editor.selectAll()
        QTest.keyClicks(editor, text)
        self.assertEqual(table.currentItem().text(), "Custom field")
        return editor

    def test_typed_number_saves_from_focused_editor_with_mouse_or_enter(self):
        for action, value in (("mouse", "17.3"), ("enter", "19.7")):
            with self.subTest(action=action):
                dialog = self.dialog(category=2)
                field = dialog.maximum_zoom_field
                field.setFocus()
                field.selectAll()
                QTest.keyClicks(field, value)
                self.assertIs(self.app.focusWidget(), field)
                if action == "mouse":
                    save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save)
                    QTest.mouseClick(save, Qt.LeftButton)
                else:
                    QTest.keyClick(field, Qt.Key_Return)
                self.app.processEvents()
                self.assertEqual(dialog.result(), QDialog.Accepted)
                self.assertFalse(dialog.isVisible())
                self.assertEqual(parse(user_preferences_path()).findtext("MaximumZoom"), value)
                self.assertEqual(self.dialog().maximum_zoom_field.value(), float(value))

    def test_mouse_save_commits_active_sample_table_editor(self):
        dialog = self.dialog(category=1)
        self.edit_new_sample_label(dialog, "Experiment batch")
        save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save)
        QTest.mouseClick(save, Qt.LeftButton)
        self.app.processEvents()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        saved_schema = sample_metadata_schema_from_xml(parse(user_preferences_path()).getroot())
        self.assertEqual(saved_schema[-1]["label"], "Experiment batch")

    def test_escape_table_edit_then_cancel_preserves_saved_file(self):
        self.dialog().save_preferences()
        before = user_preferences_path().read_bytes()
        self.window.set_preferences.reset_mock()
        dialog = self.dialog(category=1)
        editor = self.edit_new_sample_label(dialog, "Unsaved label")
        QTest.keyClick(editor, Qt.Key_Escape)
        self.app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.sample_metadata_schema_table.currentItem().text(), "Custom field")
        self.assertEqual(user_preferences_path().read_bytes(), before)
        cancel = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel)
        QTest.mouseClick(cancel, Qt.LeftButton)
        self.app.processEvents()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(user_preferences_path().read_bytes(), before)
        self.window.set_preferences.assert_not_called()

    def test_save_closes_and_reopening_retains_values(self):
        for zoom, prominence in ((17, 12), (19, 14)):
            with self.subTest(zoom=zoom):
                dialog = self.dialog()
                dialog.maximum_zoom_field.setValue(zoom)
                dialog.freeze_finder_prominence_field.setValue(prominence)
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save).click()
                self.assertEqual(dialog.result(), QDialog.Accepted)
                reopened = self.dialog()
                self.assertEqual(reopened.maximum_zoom_field.value(), zoom)
                self.assertEqual(reopened.freeze_finder_prominence_field.value(), prominence)
        self.window.set_preferences.assert_called_with(preserve_session_tool_state=True)

    def test_finder_controls_work_without_images_or_a_selection(self):
        dialog = self.dialog(4)
        self.assertFalse(hasattr(dialog, "finder_preview"))
        self.assertEqual(dialog.freeze_method_field.currentData(), "grayscale")
        self.assertEqual(dialog.brightness_change.currentText(), "Darker")
        dialog.brightness_change.setCurrentIndex(1)
        dialog.freeze_finder_width_field.setValue(7.5)
        dialog.freeze_method_field.setCurrentIndex(1)
        self.assertTrue(dialog.optical_group.isVisible())
        self.assertFalse(dialog.grayscale_group.isVisible())
        dialog.optical_fields["OpticalThreshold"].setValue(2.5)
        dialog.reset_finder_button.click()
        self.assertEqual(dialog.optical_fields["OpticalThreshold"].value(), 0.8)
        dialog.optical_fields["OpticalThreshold"].setValue(1.25)
        dialog.optical_fields["OpticalHistoryFrames"].setValue(7)
        dialog.optical_fields["OpticalResetFrames"].setValue(20)
        dialog.save_preferences()
        reopened = self.dialog(4)
        self.assertEqual(reopened.freeze_method_field.currentData(), "optical")
        self.assertEqual(reopened.optical_fields["OpticalThreshold"].value(), 1.25)
        self.assertEqual(reopened.optical_fields["OpticalHistoryFrames"].value(), 7)
        self.assertEqual(reopened.optical_fields["OpticalResetFrames"].value(), 20)
        reopened.freeze_method_field.setCurrentIndex(0)
        self.assertTrue(reopened.grayscale_group.isVisible())
        self.assertFalse(reopened.optical_group.isVisible())
        self.assertEqual(reopened.freeze_finder_width_field.value(), 7.5)
        self.assertEqual(reopened.brightness_change.currentText(), "Brighter")
        self.assertTrue(reopened.brightness_change.currentData())

    def test_grayscale_refinement_defaults_round_trip_and_reset(self):
        dialog = self.dialog(4)
        self.assertEqual(dialog.onset_mode_field.currentText(), "Peak")
        self.assertEqual(dialog.onset_mode_field.count(), 2)
        self.assertFalse(dialog.onset_percent_field.isVisible())
        self.assertFalse(dialog.baseline_start_field.isVisible())
        dialog.set_onset_mode("total")
        self.assertTrue(dialog.onset_percent_field.isVisible())
        self.assertTrue(dialog.baseline_end_field.isVisible())
        self.assertEqual(dialog.onset_percent_field.value(), 25)
        dialog.onset_percent_field.setValue(35)
        dialog.baseline_end_field.setValue(8)
        self.assertEqual(dialog.baseline_start_field.value(), 8)
        dialog.baseline_start_field.setValue(5)
        dialog.save_preferences()
        reopened = self.dialog(4)
        self.assertEqual(reopened.onset_mode_field.currentData(), "total")
        self.assertEqual(reopened.onset_percent_field.value(), 35)
        self.assertEqual((reopened.baseline_start_field.value(), reopened.baseline_end_field.value()), (5, 8))
        reopened.set_onset_mode("off")
        self.assertFalse(reopened.onset_percent_field.isVisible())
        self.assertFalse(reopened.baseline_end_field.isVisible())
        reopened.save_preferences()
        off = self.dialog(4)
        self.assertEqual(off.onset_mode_field.currentData(), "off")
        off.reset_finder_button.click()
        self.assertEqual(off.onset_mode_field.currentData(), "off")
        self.assertEqual(off.onset_percent_field.value(), 25)
        self.assertEqual((off.baseline_start_field.value(), off.baseline_end_field.value()), (15, 25))

    def test_one_background_pass_previews_all_cells_and_keeps_manual_marks(self):
        reads = []

        class Frames(ImageSequenceFrameSource):
            def get_gray_array(self, index, grayscale_mode=None):
                reads.append(index)
                image = np.full((32, 32), 100, dtype=np.uint8)
                if index >= 7:
                    image[:, :16] -= 6
                    image[:, 17:] += 6
                return image

        w = self.window
        w.cell_items = [SimpleNamespace(cell_id=i, circle_pixel_positions=(x, 16), circle_positions=(x, 16),
                                        circle_sizes=r) for i, x, r in [(9, 16, 10), (13, 4, 3)]]
        selected = []
        w.cell_controller = SimpleNamespace(selected_scene_cell_ids=lambda: selected)
        w.grayscale_plot_widget = GrayscalePlotWidget()
        w.image_slider = QSlider(Qt.Horizontal)
        w.image_slider.setRange(0, 12)
        w.image_slider.setTracking(False)
        w.image_slider.setValue(7)
        w.freeze_plot_style = lambda: {}
        w.get_plot_current_image_index = lambda: 7
        w.keyframe_interpolation = lambda t: w.cell_items
        w.analysis_frame_ranges = lambda: [(0, 12)]
        w.frame_count = lambda: 13
        w.output_state = False
        w.freeze_results_rows = [["cell_9", "11", "11.png"]]
        w.imagePaths = w.imageNames = [f"{i}.png" for i in range(13)]
        w.active_frame_source = lambda: Frames(w.imagePaths)
        w.image_edit_contrast = w.image_edit_exposure = 0
        w.current_image_edit_crop_state = lambda: {}
        w.freeze_finder_width, w.freeze_finder_prominence = 5, 60
        w.freeze_finder_head_extend_points = w.freeze_finder_tail_extend_points = 20
        w.convolution_half_window_points, w.convolution_ramp_points = 10, 2
        w.freeze_finder_detect_brightening = False
        w.create_analysis_worker = lambda *args: IceScopy.create_analysis_worker(w, *args)
        w.video_grayscale_mode = "luma"
        w.outputData = Mock()
        w.navigate_to_image = Mock()
        w.finder_defaults = w.load_preferences_from_xml()
        w.grayscale_results_rows, w.grayscale_results_headers = [], []
        w.analysis_finder = None
        dialog = FreezeFindingPanel(w)
        dialog.resize(1400, 375)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        self.assertFalse(dialog.convolution_ramp_points_field.isVisible())
        dialog.advanced_button.click()
        self.assertTrue(dialog.convolution_ramp_points_field.isVisible())
        dialog.freeze_method_field.setCurrentIndex(1)
        self.assertIsInstance(dialog.freeze_method_field, QComboBox)
        self.assertEqual(dialog.freeze_method_field.currentText(), "Frame differencing (spatial SD)")
        self.assertIn("standard deviation", dialog.method_hint.text())
        dialog.resize(620, 710)
        self.assertFalse(dialog.method_hint.isVisible())
        dialog.resize(1400, 375)
        self.assertTrue(dialog.method_hint.isVisible())
        self.assertFalse(dialog.selected_button.isEnabled())
        self.assertFalse(any(b.isDefault() or b.autoDefault() for b in (dialog.run_button, dialog.selected_button)))
        dialog.freeze_method_field.setCurrentIndex(0)
        self.assertEqual(dialog.freeze_method_field.currentData(), "grayscale")
        self.assertEqual(dialog.freeze_method_field.currentText(), "Mean grayscale convolution")
        dialog.freeze_method_field.setCurrentIndex(1)
        self.assertEqual(dialog.freeze_method_field.currentData(), "optical")
        preview = dialog.finder_preview
        self.assertFalse(preview.calculate.isVisible())
        self.assertFalse(preview.selection)
        selected[:] = [13]
        dialog.refresh_context()
        self.assertTrue(dialog.selected_button.isEnabled())
        self.assertTrue(dialog.preview_timer.isActive())
        dialog.prepare_previews()
        job = dialog.preview_job
        selected[:] = [9]
        dialog.refresh_context()
        self.assertIs(dialog.preview_job, job)
        self.assertFalse(dialog.preview_cancelled)
        self.assertTrue(job.wait(5000))
        self.app.processEvents()
        self.assertEqual(preview.selection, (9,))
        self.assertEqual(preview.events, [7])
        self.assertEqual(dialog.findChildren(pg.PlotWidget), [w.grayscale_plot_widget.plot_widget])
        self.assertEqual(preview.plot.marked_frames, {11})
        self.assertEqual(preview.plot.proposals, {9: [7]})
        self.assertEqual(preview.current_frame, 7)
        self.assertFalse(preview.findChildren(QSpinBox))
        self.assertIn("Frames 7–9 above 0.80", preview.proposed_key.toolTip())
        self.assertEqual(preview.summary.text(), "Cell 9")
        self.assertEqual(preview.recorded_key.text(), "Recorded 11")
        self.assertEqual(preview.proposed_key.text(), "Proposed 7")
        self.assertEqual(preview.shift.text(), "4 frames earlier")

        def visible_frames():
            return {int(caption.text()): image for image, caption in preview.tiles if image.isVisible()}

        def check_current(frame):
            highlighted = [caption for image, caption in preview.tiles
                           if image.isVisible() and image.accessibleDescription() == "Current frame"]
            self.assertEqual([c.text() for c in highlighted], [str(frame)])
            self.assertEqual(highlighted[0].grab().toImage().pixelColor(4, 4).name(), "#ffcc00")

        self.app.processEvents()
        wide = visible_frames()
        self.assertGreater(len(wide), 7)
        self.assertIn("Proposed onset", wide[7].accessibleName())
        check_current(7)
        self.assertIn(preview.preview_color, wide[7].styleSheet())
        preview.set_current_frame(11)
        check_current(11)
        self.assertIn("dashed", wide[11].styleSheet())
        preview.set_current_frame(7)
        dialog.resize(620, 710)
        self.app.processEvents()
        narrow = visible_frames()
        self.assertLess(len(narrow), len(wide))
        self.assertEqual(list(narrow)[len(narrow) // 2], 7)
        self.assertEqual(list(narrow), list(range(min(narrow), max(narrow) + 1)))
        self.assertTrue(all(preview.strip.rect().contains(image.geometry()) for image in narrow.values()))
        # Only the incoming frame needs a new difference image on a one-frame step.
        with patch.object(preview.images, "pixmap", wraps=preview.images.pixmap) as pixmap:
            preview.set_current_frame(8)
            pixmap.assert_called_once_with(max(narrow) + 1)
        check_current(8)
        preview.set_current_frame(0)
        check_current(0)
        self.assertEqual(list(visible_frames()), list(range(len(narrow))))
        preview.set_current_frame(12)
        self.assertEqual(list(visible_frames()), list(range(13 - len(narrow), 13)))
        preview.set_current_frame(7)
        dialog.resize(1400, 375)
        self.app.processEvents()
        self.assertEqual(list(visible_frames()), list(wide))
        w.navigate_to_image.assert_not_called()
        colors = preview.images.pixmap(7).toImage()
        left, right = colors.pixelColor(18, 35), colors.pixelColor(52, 35)
        self.assertGreater(left.blue(), left.red())
        self.assertGreater(right.red(), right.blue())
        selected[:] = [13]
        dialog.refresh_context()
        self.assertEqual(preview.events, [])
        self.assertIn("0.00", preview.scale.text())
        self.assertIn("Spatial SD 0.000", visible_frames()[7].toolTip())
        self.assertTrue(preview.strip.isVisible())
        dialog.freeze_method_field.set_method("grayscale")
        self.assertTrue(preview.panel.isVisible())
        self.assertFalse(preview.strip.isVisible())
        dialog.freeze_method_field.set_method("optical")
        selected[:] = [9]
        dialog.refresh_context()
        self.assertEqual(preview.events, [7])
        self.assertEqual(reads, list(range(13)))
        self.assertFalse(dialog.preview_timer.isActive())
        self.assertIsNone(dialog.preview_job)
        preview.differences.trigger()
        self.assertFalse(preview.strip.isVisible())
        preview.differences.trigger()
        self.assertTrue(preview.strip.isVisible())
        visible_frames()[9].click()
        self.assertEqual(preview.plot.current_frame_line.value(), 9)
        w.navigate_to_image.assert_called_once_with(9)
        preview.go_to_onset.click()
        self.assertEqual(preview.current_frame, 7)
        line = preview.plot.threshold_line
        line.setValue(10)
        line.sigPositionChangeFinished.emit(line)
        self.assertEqual(preview.events, [])
        self.assertNotIn("Proposed onset", visible_frames()[7].accessibleName())
        dialog.reset_finder_button.click()
        self.assertEqual(preview.events, [7])
        dialog.optical_fields["OpticalSigmaPixels"].setValue(2)
        self.assertTrue(preview.panel.isVisible())
        self.assertFalse(preview.strip.isVisible())
        self.assertIn("Mean grayscale", preview.chart.accessibleName())
        self.assertTrue(dialog.preview_timer.isActive())
        dialog.optical_fields["OpticalSigmaPixels"].setValue(1.6)
        self.assertFalse(dialog.preview_timer.isActive())
        self.assertEqual(preview.events, [7])
        self.assertEqual(w.freeze_results_rows, [["cell_9", "11", "11.png"]])
        self.assertEqual(w.finder_defaults["OpticalSigmaPixels"], 1.6)
        w.outputData.assert_not_called()
        selected[:] = [9, 13]
        dialog.refresh_context()
        self.assertEqual(preview.plot.proposals, {9: [7], 13: []})
        self.assertEqual(preview.plot.cell_ids, [9, 13])
        selected[:] = [9]
        dialog.refresh_context()
        self.assertEqual(preview.selection, (9,))
        self.assertTrue(dialog.selected_button.isEnabled())
        self.assertEqual(dialog.selected_button.text(), "Run on selected (1)")
        self.assertIn("Cell 9", dialog.selected_button.toolTip())
        selected.clear()
        dialog.refresh_context()
        self.assertFalse(preview.selection)
        self.assertTrue(dialog.run_button.isEnabled())
        self.assertEqual(preview.plot.proposals, {})
        self.assertIsNone(preview.plot.proposal_item)
        self.assertTrue(preview.empty.isVisible())
        self.assertFalse(preview.panel.isVisible())
        self.assertTrue(preview.proposed_key.isHidden())
        self.assertTrue(preview.recorded_key.isHidden())
        self.assertFalse(dialog.preview_timer.isActive())
        self.assertFalse(dialog.selected_button.isEnabled())
        self.assertEqual(reads, list(range(13)))
        w.imagePaths = [f"other-{i}.png" for i in range(13)]
        dialog.refresh_context()
        self.assertEqual(dialog.freeze_method_field.currentData(), "grayscale")
        self.assertEqual(dialog.optical_fields["OpticalSigmaPixels"].value(), 1.6)
        self.assertIsNone(preview.batch)
        w.cell_items.clear()
        dialog.refresh_context()
        self.assertFalse(dialog.run_button.isEnabled())
        self.assertFalse(preview.plot.proposals)

    def test_cancel_does_not_write_changed_values(self):
        self.dialog().save_preferences()
        before = user_preferences_path().read_bytes()
        dialog = self.dialog()
        dialog.maximum_zoom_field.setValue(17)
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel).click()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertEqual(user_preferences_path().read_bytes(), before)

    def test_ml_browse_validates_model_and_save_reopens_name_and_version(self):
        bundled = SimpleNamespace(name="General droplets", version="1.0.0")
        external = SimpleNamespace(name="Laboratory model", version="2.3.0")
        path = user_preferences_path().parent / "laboratory.icescopy-model"
        with patch("icescopy_neural_detection.load_model", side_effect=lambda selected: external if selected else bundled), patch("icescopy_neural_detection.validate_model") as validate:
            dialog = self.dialog(category=7)
            self.assertEqual(dialog.category_list.currentItem().text(), "ML")
            self.assertIn("General droplets", dialog.droplet_model_info_label.text())
            with patch("icescopy_aux.QFileDialog.getOpenFileName", return_value=(str(path), "")):
                dialog.browse_droplet_model()
            validate.assert_called_once_with(external)
            self.assertEqual(dialog.droplet_model_field.currentData(), str(path))
            self.assertIn("Version 2.3.0", dialog.droplet_model_info_label.text())
            dialog.save_preferences()
            self.assertEqual(dialog.result(), QDialog.Accepted)
            self.assertEqual(parse(user_preferences_path()).findtext("DropletModelPath"), str(path))
            reopened = self.dialog(category=7)
            self.assertEqual(reopened.selected_droplet_model_path(), str(path))
            self.assertIn("Laboratory model", reopened.droplet_model_info_label.text())
            self.assertIn("Version 2.3.0", reopened.droplet_model_info_label.text())

    def test_ml_cancel_keeps_previous_selection_and_saved_file(self):
        self.dialog().save_preferences()
        before = user_preferences_path().read_bytes()
        self.window.set_preferences.reset_mock()
        config = SimpleNamespace(name="Alternate", version="1.2.0")
        with patch("icescopy_neural_detection.load_model", return_value=config), patch("icescopy_neural_detection.validate_model"), patch("icescopy_aux.QFileDialog.getOpenFileName", return_value=(str(user_preferences_path().parent / "alternate.icescopy-model"), "")):
            dialog = self.dialog(category=7)
            dialog.browse_droplet_model()
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Cancel).click()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertEqual(user_preferences_path().read_bytes(), before)
        self.window.set_preferences.assert_not_called()

    def test_invalid_ml_browse_keeps_choice_and_reports_graph_error(self):
        config = SimpleNamespace(name="General droplets", version="1.0.0")
        with patch("icescopy_neural_detection.load_model", return_value=config), patch("icescopy_neural_detection.validate_model", side_effect=ValueError("Incompatible model graphs")), patch("icescopy_aux.QFileDialog.getOpenFileName", return_value=(str(user_preferences_path().parent / "bad.icescopy-model"), "")), patch("icescopy_aux.QMessageBox.warning") as warning:
            dialog = self.dialog(category=7)
            dialog.browse_droplet_model()
        self.assertEqual(dialog.droplet_model_field.currentData(), "")
        self.assertEqual(dialog.selected_droplet_model_path(), "")
        warning.assert_called_once()
        self.assertIn("Incompatible model graphs", warning.call_args.args[2])

    def test_missing_ml_file_has_no_fallback_and_can_be_reset_to_bundled(self):
        path = user_preferences_path().parent / "missing.icescopy-model"
        user_preferences_path().write_text(f"<Preferences><DropletModelPath>{path}</DropletModelPath></Preferences>")
        before = user_preferences_path().read_bytes()
        config = SimpleNamespace(name="General droplets", version="1.0.0")

        def load(selected):
            if selected:
                raise FileNotFoundError(f"Model file not found: {selected}")
            return config

        with patch("icescopy_neural_detection.load_model", side_effect=load):
            dialog = self.dialog(category=7)
            self.assertEqual(dialog.droplet_model_field.currentData(), str(path))
            self.assertEqual(dialog.selected_droplet_model_path(), str(path))
            self.assertIn("not found", dialog.droplet_model_info_label.text())
            with patch("icescopy_aux.QMessageBox.warning") as warning:
                dialog.save_preferences()
            warning.assert_called_once()
            self.assertEqual(user_preferences_path().read_bytes(), before)
            dialog.droplet_model_field.setCurrentIndex(0)
            dialog.save_preferences()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(parse(user_preferences_path()).findtext("DropletModelPath"), "")

    def test_failed_replace_preserves_previous_file_and_allows_retry(self):
        self.dialog().save_preferences()
        before = user_preferences_path().read_bytes()
        dialog = self.dialog()
        dialog.maximum_zoom_field.setValue(17)
        self.window.set_preferences.reset_mock()
        with patch("icescopy_paths.os.replace", side_effect=PermissionError("File is locked")), patch(
            "icescopy_aux.prompt_save_access", return_value="cancel"
        ) as error:
            dialog.save_preferences()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertEqual(user_preferences_path().read_bytes(), before)
        self.assertEqual(list(user_preferences_path().parent.glob("*.tmp")), [])
        self.window.set_preferences.assert_not_called()
        self.assertEqual(error.call_args.args[1], user_preferences_path())
        dialog.save_preferences()
        self.assertEqual(dialog.result(), QDialog.Accepted)

    def test_invalid_xml_text_keeps_previous_file_and_reports_error(self):
        self.dialog().save_preferences()
        before = user_preferences_path().read_bytes()
        self.window.set_preferences.reset_mock()
        dialog = self.dialog()
        dialog.sample_name_pattern_field.setText("Sample_\x0b#")
        dialog.maximum_zoom_field.setValue(17)
        with patch("icescopy_aux.QMessageBox.warning") as warning:
            dialog.save_preferences()
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertEqual(user_preferences_path().read_bytes(), before)
        self.window.set_preferences.assert_not_called()
        self.assertEqual(warning.call_args.args[1], "Invalid Preference Text")
        dialog.sample_name_pattern_field.setText("Sample_#")
        dialog.save_preferences()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(parse(user_preferences_path()).findtext("MaximumZoom"), "17.0")

    def test_malformed_xml_is_visible_without_overwriting_file(self):
        user_preferences_path().write_text("<Preferences><broken", encoding="utf-8")
        before = user_preferences_path().read_bytes()
        dialog = self.dialog()
        self.assertIn("could not be read", dialog.preferences_load_warning_label.text())
        self.assertFalse(dialog.preferences_load_warning_label.isHidden())
        self.assertEqual(user_preferences_path().read_bytes(), before)

    def test_invalid_numeric_field_warns_without_resetting_other_fields(self):
        user_preferences_path().write_text(
            "<Preferences><MaximumZoom>17</MaximumZoom><PenWidth>invalid</PenWidth></Preferences>",
            encoding="utf-8",
        )
        before = user_preferences_path().read_bytes()
        dialog = self.dialog()
        self.assertEqual(dialog.maximum_zoom_field.value(), 17)
        self.assertIn("PenWidth", dialog.preferences_load_warning_label.text())
        self.assertFalse(dialog.preferences_load_warning_label.isHidden())
        self.assertEqual(user_preferences_path().read_bytes(), before)

    def test_application_error_reports_saved_file_and_allows_retry(self):
        for stage in ("set_preferences", "apply_sample_metadata_schema"):
            with self.subTest(stage=stage):
                self.window.session_active = True
                self.window.set_preferences = Mock()
                self.window.apply_sample_metadata_schema = Mock()
                failing = getattr(self.window, stage)
                failing.side_effect = RuntimeError("Test application failure")
                dialog = self.dialog()
                dialog.maximum_zoom_field.setValue(17)
                with patch("icescopy_aux.QMessageBox.critical") as error, patch(
                    "icescopy_aux.traceback.print_exc"
                ) as diagnostic:
                    dialog.save_preferences()
                self.assertEqual(dialog.result(), QDialog.Rejected)
                self.assertEqual(parse(user_preferences_path()).findtext("MaximumZoom"), "17.0")
                self.assertEqual(error.call_args.args[1], "Apply Preferences Failed")
                self.assertIn("saved", error.call_args.args[2])
                self.assertIn("Test application failure", error.call_args.args[2])
                diagnostic.assert_called_once()
                failing.side_effect = None
                dialog.save_preferences()
                self.assertEqual(dialog.result(), QDialog.Accepted)


if __name__ == "__main__":
    unittest.main()
