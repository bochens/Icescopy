import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

import Icescopy as icescopy_module
from Icescopy import IceScopy
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from icescopy_cell_items import CellSnapshot
from icescopy_cell import finder_for_cells, merge_selected_results
from icescopy_session_io import session_content_fingerprint


class SessionChangesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        config = patch.dict(os.environ, {"ICESCOPY_CONFIG_DIR": str(self.root / "config")})
        config.start()
        self.addCleanup(config.stop)
        self.window = IceScopy()
        self.addCleanup(self.dispose_window)

    def dispose_window(self):
        self.window.hide()
        self.window.stop_video_preview_decoder()
        self.window.deleteLater()
        self.app.processEvents()

    def load_images(self, widths=(80, 100, 120)):
        paths = []
        for index, width in enumerate(widths):
            path = self.root / f"frame_{index:03d}.png"
            image = QImage(width, 60, QImage.Format_RGB32)
            image.fill(QColor(40 + index * 20, 40, 40))
            self.assertTrue(image.save(str(path)))
            paths.append(str(path))
        self.window.session_active = True
        self.window.load_aux(paths)

    def save(self, filename="saved.icescopy"):
        destination = self.root / filename
        self.assertTrue(self.window.persist_session_to_path(str(destination), show_errors=False))
        return destination

    def add_cell(self, x=20.0):
        cell = CellSnapshot((x, 20.0), 5.0, (x, 20.0), 0)
        self.window.cell_items = [cell]
        self.window.ensure_cell_record(0)
        return cell

    def prompt(self, choice, *, save_succeeds=True):
        dialog = Mock()
        buttons = {name: object() for name in ("save", "discard", "cancel")}
        dialog.addButton.side_effect = list(buttons.values())
        dialog.clickedButton.return_value = buttons[choice]
        with (
            patch.object(icescopy_module, "QMessageBox", return_value=dialog),
            patch.object(self.window, "saveSession", return_value=save_succeeds) as save,
        ):
            result = self.window.prompt_save_before_replacing_session()
        return result, save

    def test_new_empty_session_and_initial_metadata_are_clean(self):
        self.assertFalse(self.window.has_unsaved_session_changes())
        with patch.object(self.window, "prompt_new_session_metadata", return_value={"project_name": "New project"}):
            self.window.newSession()

        self.assertTrue(self.window.session_active)
        self.assertFalse(self.window.has_unsaved_session_changes())
        with patch.object(icescopy_module, "QMessageBox") as message_box:
            self.assertEqual(self.window.prompt_save_before_replacing_session(), "discard")
        message_box.assert_not_called()

        self.window.apply_session_metadata({"project_name": "Edited project"})
        self.assertTrue(self.window.has_unsaved_session_changes())

    def test_unsaved_images_prompt_and_saved_images_do_not(self):
        self.load_images()
        self.assertTrue(self.window.has_unsaved_session_changes())
        self.assertEqual(self.prompt("discard")[0], "discard")
        self.save()

        self.assertFalse(self.window.has_unsaved_session_changes())
        with patch.object(icescopy_module, "QMessageBox") as message_box:
            self.assertEqual(self.window.prompt_save_before_replacing_session(), "discard")
        message_box.assert_not_called()

    def test_navigation_and_selection_ignore_interpolated_geometry_and_image_width(self):
        self.load_images()
        first = self.add_cell(20.0)
        last = CellSnapshot((60.0, 20.0), 9.0, (60.0, 20.0), 0)
        self.window.keyframe_list = [0, 2]
        self.window.keyframe_cell_items_dict = {0: [copy.deepcopy(first)], 2: [last]}
        self.save()

        for frame in (1, 2, 0):
            self.window.updateImage(frame)
            self.window.cell_items[0].edit_chosen = True
            self.window.cell_items[0].circle_positions = (900.0, 900.0)
            self.window.circle_radius = 17.0
            self.window.log("Viewed another frame")
            self.assertFalse(self.window.has_unsaved_session_changes(), f"frame {frame}")

    def test_non_keyframe_edit_is_detected(self):
        self.load_images()
        first = self.add_cell()
        self.window.keyframe_list = [0, 2]
        self.window.keyframe_cell_items_dict = {0: [copy.deepcopy(first)], 2: [copy.deepcopy(first)]}
        self.window.updateImage(1)
        self.save()
        self.window.cell_items[0].circle_pixel_positions = (22.0, 20.0)

        self.assertTrue(self.window.has_unsaved_session_changes())

    def test_document_fields_and_result_values_are_tracked(self):
        self.load_images()
        self.add_cell()
        self.save()
        mutations = {
            "session_project_name": "Changed project",
            "sample_catalog": {0: {"sample_name": "Changed sample"}},
            "flagframe_list": [1],
            "analysis_start_frame_list": [1],
            "image_edit_exposure": 1.0,
            "last_temperature_reset_temperature": 0.0,
            "freeze_results_headers": ["cell_id", "freeze_frame"],
            "freeze_results_rows": [[0, 2]],
            "freeze_count_timeseries_rows": [[0, -5.0, 1]],
        }
        for field, value in mutations.items():
            with self.subTest(field=field):
                original = getattr(self.window, field)
                setattr(self.window, field, value)
                self.assertNotEqual(session_content_fingerprint(self.window), self.window.saved_session_fingerprint)
                self.assertTrue(self.window.has_unsaved_session_changes())
                setattr(self.window, field, original)
                self.assertFalse(self.window.has_unsaved_session_changes())

        self.window.cell_records_by_id[0].sample_id = "0"
        self.assertTrue(self.window.has_unsaved_session_changes())
        self.window.cell_records_by_id[0].sample_id = ""
        self.window.cell_items[0].circle_sizes = 8.0
        self.assertTrue(self.window.has_unsaved_session_changes())

    def test_undo_to_saved_state_is_clean_and_redo_is_dirty(self):
        self.load_images()
        self.add_cell()
        self.save()
        before = self.window.capture_cell_state()
        self.window.cell_items[0].circle_pixel_positions = (25.0, 20.0)
        self.window.push_cell_history("Move Cell", before)
        self.assertTrue(self.window.has_unsaved_session_changes())

        self.window.undo_stack.undo()
        self.assertFalse(self.window.has_unsaved_session_changes())
        self.window.undo_stack.redo()
        self.assertTrue(self.window.has_unsaved_session_changes())

    def test_clearing_all_content_still_counts_as_unsaved_change(self):
        self.load_images()
        self.save()
        self.window.clear_loaded_images(confirm=False)

        self.assertFalse(self.window.has_session_save_payload())
        self.assertTrue(self.window.has_unsaved_session_changes())

    def test_clear_session_undo_preserves_saved_and_unsaved_baselines(self):
        self.load_images()
        self.save()
        self.window.clear_session(confirm=False)
        self.window.undo_stack.undo()
        self.assertFalse(self.window.has_unsaved_session_changes())

        self.window.apply_session_metadata({"project_name": "Unsaved metadata"})
        self.window.clear_session(confirm=False)
        self.window.undo_stack.undo()
        self.assertTrue(self.window.has_unsaved_session_changes())

    def test_failed_save_and_cancelled_save_as_keep_dirty_state_and_path(self):
        self.load_images()
        destination = self.save()
        baseline = self.window.saved_session_fingerprint
        self.window.apply_session_metadata({"project_name": "Changed project"})
        with patch.object(icescopy_module, "save_session_bundle", side_effect=OSError("write failed")):
            self.assertFalse(self.window.persist_session_to_path(str(self.root / "failed.icescopy"), show_errors=False))
        self.assertEqual(self.window.saved_session_fingerprint, baseline)
        self.assertEqual(self.window.current_session_file_path, str(destination))

        with patch.object(icescopy_module.QFileDialog, "getSaveFileName", return_value=("", "")):
            self.assertFalse(self.window.saveSessionAs())
        self.assertTrue(self.window.has_unsaved_session_changes())
        self.assertEqual(self.window.current_session_file_path, str(destination))

        alternate = self.save("alternate.icescopy")
        self.assertEqual(self.window.current_session_file_path, str(alternate))
        self.assertFalse(self.window.has_unsaved_session_changes())

    def test_save_failure_or_cancel_blocks_replacement(self):
        self.load_images()
        result, save = self.prompt("save", save_succeeds=False)
        self.assertEqual(result, "cancel")
        save.assert_called_once_with()
        result, save = self.prompt("cancel")
        self.assertEqual(result, "cancel")
        save.assert_not_called()

    def test_successful_open_is_clean_and_failed_open_retains_prior_baseline(self):
        self.load_images()
        destination = self.save()
        self.window.apply_session_metadata({"project_name": "Unsaved metadata"})
        with patch.object(self.window, "prompt_save_before_replacing_session", return_value="discard"):
            self.assertTrue(self.window.open_session_file_path(destination))
        self.assertFalse(self.window.has_unsaved_session_changes())

        baseline = self.window.saved_session_fingerprint
        self.window.apply_session_metadata({"project_name": "New unsaved metadata"})
        original_restore = self.window.restore_session_state
        restore_calls = 0

        def fail_once(state):
            nonlocal restore_calls
            restore_calls += 1
            original_restore(state)
            if restore_calls == 1:
                raise RuntimeError("restore failed after modifying state")

        with (
            patch.object(self.window, "prompt_save_before_replacing_session", return_value="discard"),
            patch.object(self.window, "restore_session_state", side_effect=fail_once),
            patch.object(icescopy_module.QMessageBox, "critical"),
        ):
            self.assertFalse(self.window.open_session_file_path(destination))
        self.assertEqual(self.window.saved_session_fingerprint, baseline)
        self.assertEqual(self.window.session_project_name, "New unsaved metadata")
        self.assertTrue(self.window.has_unsaved_session_changes())

    def test_failed_change_check_keeps_save_prompt(self):
        self.load_images()
        self.save()
        with patch.object(icescopy_module, "session_content_fingerprint", side_effect=ValueError("invalid data")):
            self.assertTrue(self.window.has_unsaved_session_changes())

    def test_tuning_in_dock_runs_all_circles_without_a_selection_and_keeps_defaults(self):
        w = self.window
        w.show()
        w.show_freeze_finding()
        panel = w.finder_panel
        self.assertFalse(panel.run_button.isEnabled())
        plot = w.grayscale_plot_widget.plot_widget
        self.assertIs(panel.finder_preview.chart, plot)
        self.assertTrue(w.grayscale_plot_dock.isAncestorOf(panel.settings))
        self.assertFalse(w.tool_options_dock.isAncestorOf(panel.settings))
        w.grayscale_plot_dock.hide()
        self.load_images()
        w.cell_controller.add_single_cell((20., 20.), (20., 20.), 5.)
        w.show_freeze_finding()
        panel.finder_preview.reveal_settings.trigger()
        self.assertFalse(panel.settings.isVisible())
        panel.finder_preview.reveal_settings.trigger()
        self.assertTrue(panel.settings.isVisible())
        self.assertFalse(panel.finder_preview.selection)
        self.assertTrue(panel.run_button.isEnabled())
        panel.freeze_method_field.setCurrentIndex(1)
        panel.optical_fields["OpticalThreshold"].setValue(1.25)
        self.assertIn("Frame differencing (spatial SD)", w.run_analysis_action.toolTip())
        with patch.object(w, "show_analysis_failure_dialog") as failed:
            panel.run_button.click()
            self.assertIsNotNone(w.worker)
            self.assertTrue(w.worker.wait(5000))
            self.app.processEvents()
            failed.assert_not_called()
        self.assertEqual(w.analysis_finder["parameters"]["threshold"], 1.25)
        self.assertEqual(w.freeze_finder_method, "grayscale")
        self.assertEqual(w.optical_settings.threshold, 0.80)
        self.assertIs(panel.finder_preview.chart, plot)
        self.assertTrue(panel.isVisible())
        self.assertIn("Frame differencing", w.run_analysis_action.toolTip())
        w.show_freeze_finding()
        # This series changes width from 80 to 120 pixels. The current crop
        # changed with it, so cached pixel measurements are no longer valid.
        self.assertIsNone(panel.finder_preview.batch)
        self.assertFalse(panel.preview_timer.isActive())
        self.assertEqual(panel.optical_fields["OpticalThreshold"].value(), 1.25)
        panel.reset_finder_button.click()
        self.assertEqual(panel.optical_fields["OpticalThreshold"].value(), 0.80)
        self.assertEqual(w.analysis_finder["parameters"]["threshold"], 1.25)

    def test_older_grayscale_run_matches_automatic_refinement_without_changing_saved_metadata(self):
        old = {"method": "grayscale", "parameters": {"width": 5}}
        new = {"method": "grayscale", "parameters": {"width": 5, "onset_mode": "auto"}}
        combined = {"method": "mixed", "by_cell": {"2": old, "3": new}}
        self.assertEqual(finder_for_cells(old, [2]), new)
        self.assertEqual(finder_for_cells(combined, [2, 3]), new)
        self.assertNotIn("onset_mode", old["parameters"])
        new["parameters"]["onset_mode"] = "off"
        self.assertEqual(finder_for_cells(combined, [2, 3]), {"method": "mixed"})

    def test_grayscale_refinement_preview_selected_run_and_reopen_agree(self):
        w = self.window
        paths = []
        levels = [200] * 18 + [196, 190, 184, 175, 160, 144, 126, 110] + [100] * 24
        for i, level in enumerate(levels):
            path = self.root / f"Image_{i:03d}.png"
            image = QImage(80, 60, QImage.Format_RGB32)
            image.fill(QColor(level, level, level))
            self.assertTrue(image.save(str(path)))
            paths.append(str(path))
        w.session_active = True
        w.load_aux(paths)
        w.show()
        first, second = [w.cell_controller.add_single_cell((x, 20.), (x, 20.), 5.) for x in (20., 50.)]
        w.show_freeze_finding()
        panel = w.finder_panel
        preview = panel.finder_preview

        def run(button):
            button.click()
            self.assertTrue(w.worker.wait(5000))
            self.app.processEvents()
            return {row[0]: int(row[1]) for row in w.freeze_results_rows}

        initial = {f"cell_{first}": 23, f"cell_{second}": 23}
        self.assertEqual(run(panel.run_button), initial)
        w.reselect_cell_ids([first])
        self.assertEqual(preview.events, [23])
        self.assertIn("Filtered peak", preview.proposed_key.toolTip())
        panel.set_onset_mode("total")
        self.assertEqual(preview.events, [21])
        panel.baseline_start_field.setValue(5)
        panel.baseline_end_field.setValue(8)
        self.assertEqual(preview.events, [21])
        self.assertEqual(len(preview.plot.brightness_guides), 4)
        panel.onset_percent_field.setValue(75)
        self.assertEqual(preview.events, [25])
        panel.onset_percent_field.setValue(25)
        self.assertEqual(preview.events, [21])
        self.assertIn("25%", preview.proposed_key.toolTip())
        self.assertEqual({row[0]: int(row[1]) for row in w.freeze_results_rows}, initial)
        self.assertFalse(panel.preview_timer.isActive())
        self.assertEqual(run(panel.selected_button), {**initial, f"cell_{first}": 21})
        event, = w.analysis_finder["brightness"][str(first)]
        self.assertEqual((event["peak"], event["frame"], event["previous"]), (23, 21, 20))
        self.assertEqual(event["frame_photo"]["image_name"], paths[21].split(os.sep)[-1])
        self.assertIsNone(event["frame_photo"]["time_s"])
        destination = self.save()
        self.assertTrue(w.open_session_file_path(destination))
        self.assertEqual(w.analysis_finder["brightness"][str(first)], [event])
        w.show_freeze_finding()
        w.reselect_cell_ids([second])
        self.assertEqual(panel.onset_mode_field.currentData(), "off")
        w.reselect_cell_ids([first])
        self.assertEqual(panel.onset_mode_field.currentData(), "total")
        self.assertEqual(panel.onset_percent_field.value(), 25)
        self.assertEqual((panel.baseline_start_field.value(), panel.baseline_end_field.value()), (5, 8))
        self.assertEqual(preview.events, [21])

    def test_opening_legacy_timing_keeps_settings_and_reviewed_marks(self):
        w = self.window
        self.load_images()
        cell = w.cell_controller.add_single_cell((20., 20.), (20., 20.), 5.)
        w.grayscale_results_headers = ["file_name", f"cell_{cell}_grayscale"]
        w.grayscale_results_rows = [[n, "180"] for n in w.imageNames]
        w.freeze_results_headers = ["cell", "image_index", "image_name"]
        w.freeze_results_rows = [[f"cell_{cell}", "1", w.imageNames[1]]]
        w.update_results_tables()
        for mode in ("auto", "relative", "off", "total", None):
            params = {"onset_mode": mode} if mode else {}
            if mode == "relative":
                params["onset_percent"] = 80
            if mode == "total":
                params["onset_percent"] = 25
            saved = {"method": "grayscale", "parameters": params}
            w.analysis_finder = copy.deepcopy(saved)
            path = self.save(f"{mode}.icescopy")
            self.assertTrue(w.open_session_file_path(path))
            w.show_freeze_finding()
            w.reselect_cell_ids([cell])
            w.finder_panel.set_onset_mode("total")
            self.assertEqual(w.finder_panel.onset_percent_field.value(), 25)
            self.assertEqual(w.analysis_finder, saved)
            self.assertEqual(w.freeze_results_rows, [[f"cell_{cell}", "1", w.imageNames[1]]])

    def test_brightness_uses_photo_identity_and_corrected_sample_temperature(self):
        self.load_images()
        w = self.window
        self.add_cell()
        w.cell_records_by_id[0].sample_id = "4"
        w.freeze_count_timeseries_headers = ["timestamp", "picture", "cycle", "temperature_C",
                                             "A corrected temperature_C"]
        w.freeze_count_timeseries_summary = {"sample_column_metadata": [{"sample_id": "4", "sample_name": "A"}]}
        w.freeze_count_timeseries_rows = [
            ["2026-12-21T12:00:01", w.imageNames[0], "0", "-4", "-4.2"],
            ["2026-12-21T12:00:02", "", "0", "-5", "-5.2"],
            ["2026-12-21T12:00:04", w.imageNames[1], "0", "-6", "-6.2"],
            ["2026-12-21T12:00:05", w.imageNames[2], "1", "-7", "-7.2"],
        ]
        seconds, cycles, _ = w.brightness_timing()
        self.assertEqual(seconds.tolist(), [0., 3., 4.])
        self.assertEqual(cycles, ["0", "0", "1"])
        event = dict(previous=0, frame=1, review=[])
        w.record_brightness_observations({"0": [event]})
        self.assertEqual(event["frame_photo"]["temperature_C"], "-6.2")
        self.assertEqual(event["frame_photo"]["timestamp"], "2026-12-21T12:00:04")

    def test_minute_cadence_and_unresolved_baseline_keep_reviewed_marks_until_run(self):
        w = self.window
        paths = []
        for j in range(40):
            image = QImage(80, 60, QImage.Format_RGB32)
            level = 180 if j < 20 else 140
            image.fill(QColor(level, level, level))
            path = self.root / f"2026-12-03_12-{j:02d}-00.png"
            self.assertTrue(image.save(str(path)))
            paths.append(str(path))
        w.session_active = True
        w.load_aux(paths)
        w.show()
        cell = w.cell_controller.add_single_cell((20., 20.), (20., 20.), 5.)
        w.show_freeze_finding()
        panel = w.finder_panel
        panel.run_button.click()
        self.assertTrue(w.worker.wait(5000))
        self.app.processEvents()
        w.reselect_cell_ids([cell])
        w.apply_manual_freeze_event_indices_batch({cell: [19]})
        previous = copy.deepcopy(w.freeze_results_rows)
        self.assertEqual(previous[0][1], "19")
        panel.set_onset_mode("total")
        self.assertEqual(panel.finder_preview.events, [20])
        self.assertIn("Partial baseline", panel.finder_preview.brightness_readout.text())
        panel.baseline_start_field.setValue(21)
        self.assertEqual(panel.finder_preview.events, [])
        self.assertIn("Peak 20", panel.finder_preview.brightness_readout.text())
        self.assertIn("21–25", panel.finder_preview.brightness_readout.text())
        panel.selected_button.click()
        self.assertTrue(w.worker.wait(5000))
        self.app.processEvents()
        self.assertEqual(w.freeze_results_rows, previous)
        self.assertEqual(w.analysis_finder["parameters"]["onset_mode"], "off")
        panel.baseline_start_field.setValue(5)
        panel.baseline_end_field.setValue(8)
        self.assertEqual(panel.finder_preview.events, [20])
        self.assertEqual(w.freeze_results_rows, previous)
        panel.selected_button.click()
        self.assertTrue(w.worker.wait(5000))
        self.app.processEvents()
        self.assertEqual(w.freeze_results_rows[0][1], "20")
        self.assertEqual(w.analysis_finder["brightness"][str(cell)][0]["frame_photo"]["time_s"], 1200.)

    def test_full_run_supplies_previews_until_circle_geometry_changes(self):
        w = self.window
        self.load_images(widths=(80,) * 10)
        w.show()
        ids = [w.cell_controller.add_single_cell((x, 20.), (x, 20.), 5.) for x in (20., 40.)]
        w.show_freeze_finding()
        panel = w.finder_panel
        panel.freeze_method_field.set_method("optical")
        panel.run_button.click()
        self.assertTrue(w.worker.wait(5000))
        self.app.processEvents()
        w.show_freeze_finding()
        preview = panel.finder_preview
        for cell in ids:
            w.reselect_cell_ids([cell])
            self.assertIs(preview.images, w.preview_batch.images[f"cell_{cell}"])
            self.assertFalse(panel.preview_timer.isActive())
        w.cell_items[0].circle_sizes += 1
        panel.refresh_context()
        self.assertIsNone(preview.batch)
        self.assertTrue(panel.preview_timer.isActive())

    def test_selected_rerun_replaces_old_scores_and_rejects_mismatched_frames(self):
        previous = dict(
            grayscale_results_headers=["file_name", "cell_1_grayscale", "cell_11_grayscale",
                                       "cell_1_spatial_sd", "cell_11_spatial_sd"],
            grayscale_results_rows=[["a", "80", "100", "2.5", "1.5"]],
            freeze_results_headers=["cell", "image_index", "image_name"],
            freeze_results_rows=[["cell_1", "0", "a"], ["cell_11", "0", "a"]],
            analysis_finder={"method": "optical"},
        )
        worker = Mock(
            grayscale_result_headers=["file_name", "cell_1_grayscale"],
            grayscale_result_rows=[["b", "75"]],
            freeze_result_headers=previous["freeze_results_headers"],
            freeze_result_rows=[["cell_1", "0", "a"]],
            analysis_finder={"method": "grayscale"},
        )
        with self.assertRaisesRegex(ValueError, "frame order"):
            merge_selected_results(worker, previous)
        worker.grayscale_result_rows[0][0] = "a"
        merge_selected_results(worker, previous)
        self.assertEqual(worker.grayscale_result_headers, ["file_name", "cell_1_grayscale",
                                                           "cell_11_grayscale", "cell_11_spatial_sd"])
        self.assertEqual(worker.grayscale_result_rows, [["a", "75", "100", "1.5"]])
        self.assertEqual(worker.freeze_result_rows, previous["freeze_results_rows"])
        self.assertEqual(finder_for_cells(worker.analysis_finder, [11])["method"], "optical")
        self.assertEqual(finder_for_cells(worker.analysis_finder, [1])["method"], "grayscale")
        self.assertEqual(previous["grayscale_results_rows"][0][1], "80")

    def test_drag_current_frame_uses_the_timeline_and_commits_one_navigation(self):
        w = self.window
        self.load_images(widths=[80] * 12)
        w.resize(1400, 940)
        w.show()
        cell = w.cell_controller.add_single_cell((20., 20.), (20., 20.), 5.)
        w.grayscale_results_headers = ["file_name", f"cell_{cell}_grayscale"]
        w.grayscale_results_rows = [[name, str(150 + i)] for i, name in enumerate(w.imageNames)]
        w.freeze_results_rows = [[f"cell_{cell}", "2", w.imageNames[2]]]
        w.show_freeze_finding()
        w.reselect_cell_ids([cell])
        w.navigate_to_image(2)
        self.app.processEvents()
        preview = w.finder_panel.finder_preview
        chart = preview.chart
        marker = preview.plot.current_frame_line
        self.assertTrue(marker._at_mark)
        self.assertLess(marker.geometry().bottom(), chart.height())
        history = w.undo_stack.index()
        marks = copy.deepcopy(w.freeze_results_rows)

        def point(frame):
            location = chart.getViewBox().mapViewToScene(QPointF(frame, 155))
            return chart.mapFromScene(location)

        viewport = chart.viewport()
        # The plot still spans the recording when the main slider is zoomed in.
        w.image_slider.setRange(0, 4)
        QTest.mousePress(viewport, Qt.LeftButton, pos=point(2))
        self.assertTrue(w.image_slider.isSliderDown())
        QTest.mouseMove(viewport, point(4))
        self.assertEqual(preview.current_frame, 4)
        self.assertEqual(w.image_slider.sliderPosition(), 4)
        QTest.mouseMove(viewport, point(8))
        QTest.mouseRelease(viewport, Qt.LeftButton, pos=point(8))
        self.app.processEvents()
        self.assertFalse(w.image_slider.isSliderDown())
        self.assertEqual(w.image_index, 8)
        self.assertEqual(preview.current_frame, 8)
        self.assertEqual(w.image_slider.maximum() - w.image_slider.minimum(), 4)
        self.assertEqual(w.undo_stack.index(), history + 1)
        self.assertEqual(w.freeze_results_rows, marks)
        w.undo_stack.undo()
        self.assertEqual(w.image_index, 2)
        w.image_slider.setRange(0, 4)
        self.app.processEvents()
        QTest.mouseClick(viewport, Qt.LeftButton, pos=point(5))
        self.app.processEvents()
        self.assertEqual(w.image_textbox.text(), "5")
        w.image_textbox.setText("10")
        QTest.keyClick(w.image_textbox, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(w.image_index, 10)
        self.assertEqual(preview.current_frame, 10)
        self.assertEqual(preview.plot.current_frame_line.value(), 10)
        self.assertEqual(w.freeze_results_rows, marks)

    def test_rerun_selection_keeps_other_measurements_marks_and_history(self):
        w = self.window
        self.load_images()
        w.show()
        ids = [w.cell_controller.add_single_cell((x, 20.), (x, 20.), 5.) for x in (20., 40., 60.)]
        labels = [f"cell_{i}" for i in ids]
        w.grayscale_results_headers = ["file_name"] + [f"{label}_grayscale" for label in labels]
        w.grayscale_results_rows = [[name, "10", "11", "12"] for name in w.imageNames]
        w.freeze_results_headers = ["cell", "image_index", "image_name"]
        w.freeze_results_rows = [[label, "1", w.imageNames[1]] for label in labels]
        w.update_results_tables()
        before = w.capture_data_state()
        w.navigate_to_image(1)
        w.show_freeze_finding()
        panel = w.finder_panel
        self.assertFalse(panel.selected_button.isEnabled())
        w.outputData(selected_only=True)
        self.assertFalse(w.output_state)
        w.reselect_cell_ids(ids[:2])
        self.assertEqual(panel.finder_preview.selection, tuple(ids[:2]))
        panel.freeze_method_field.setCurrentIndex(1)
        panel.optical_fields["OpticalHistoryFrames"].setValue(1)
        self.assertTrue(panel.selected_button.isEnabled())
        history = w.undo_stack.index()
        panel.selected_button.click()
        w.selection_progress.cancel()
        self.assertTrue(w.worker.wait(5000))
        self.app.processEvents()
        self.assertIsNone(w.selection_progress)
        self.assertEqual(w.undo_stack.index(), history)
        self.assertEqual(w.freeze_results_rows, before["freeze_results_rows"])
        self.assertEqual(w.grayscale_results_rows, before["grayscale_results_rows"])
        with patch.object(w, "show_analysis_failure_dialog") as failed:
            panel.selected_button.click()
            self.assertEqual({item.cell_id for group in w.worker.list_of_cell_items for item in group}, set(ids[:2]))
            self.assertTrue(w.worker.wait(5000))
            self.app.processEvents()
            failed.assert_not_called()
        self.assertEqual(w.undo_stack.index(), history + 1)
        self.assertEqual(w.image_index, 1)
        self.assertEqual(w.grayscale_plot_widget.cell_ids, ids[:2])
        self.assertEqual(w.freeze_results_rows, before["freeze_results_rows"][2:])
        self.assertEqual([r[3] for r in w.grayscale_results_rows], ["12"] * 3)
        self.assertEqual(w.cell_records_by_id[ids[2]].freeze_event_indices, [1])
        self.assertEqual(finder_for_cells(w.analysis_finder, ids[:2])["method"], "optical")
        self.assertEqual(finder_for_cells(w.analysis_finder, ids[2:]), {})
        self.assertTrue(w.grayscale_plot_widget.optical)
        w.reselect_cell_ids(ids)
        self.assertTrue(w.grayscale_plot_widget.mixed)
        self.assertFalse(w.grayscale_plot_widget.plot_item.getAxis("right").isVisible())
        w.reselect_cell_ids(ids[2:])
        self.assertFalse(w.grayscale_plot_widget.optical)
        w.undo_stack.undo()
        self.assertIsNone(w.analysis_finder)
        self.assertEqual(w.grayscale_results_rows, before["grayscale_results_rows"])
        self.assertEqual(w.freeze_results_rows, before["freeze_results_rows"])
        w.undo_stack.redo()
        after = w.capture_data_state()
        path = self.save()
        self.assertTrue(w.open_session_file_path(path))
        self.assertEqual(w.analysis_finder, after["analysis_finder"])
        self.assertEqual(w.grayscale_results_rows, after["grayscale_results_rows"])
        self.assertEqual(w.freeze_results_rows, after["freeze_results_rows"])

    def test_optical_run_survives_session_and_data_history(self):
        self.load_images()
        before = self.window.capture_data_state()
        run = {"method": "optical", "ranges": [[0, 2]], "parameters": {
            "threshold": 1.25, "history": 1, "persistence": 1, "reset": 0, "sigma": 0,
        }}
        self.window.analysis_finder = run
        self.window.grayscale_results_headers = ["file_name", "cell_0_grayscale", "cell_0_spatial_sd"]
        rows = [["frame_000.png", "100", "nan"], ["frame_001.png", "100", "1.8"],
                ["frame_002.png", "100", "1.4"]]
        self.window.grayscale_results_rows = rows
        self.window.push_data_history("Run Analysis", before)
        self.window.undo_stack.undo()
        self.assertIsNone(self.window.analysis_finder)
        self.window.undo_stack.redo()
        self.assertEqual(self.window.analysis_finder, run)
        destination = self.save()
        self.assertTrue(self.window.open_session_file_path(destination))
        self.assertEqual(self.window.analysis_finder, run)
        self.assertEqual(self.window.grayscale_results_rows, rows)

    def test_unset_crop_roundtrip_keeps_full_size_on_differently_sized_frames(self):
        self.load_images()
        destination = self.save()
        self.assertTrue(self.window.open_session_file_path(destination))
        self.assertIsNone(self.window.image_edit_crop_width)

        self.window.updateImage(2)
        self.assertEqual(self.window.current_image_edit_crop_state()["width"], 120.0)
        self.assertFalse(self.window.has_unsaved_session_changes())
        self.window.clear_session(confirm=False)
        self.window.undo_stack.undo()
        self.assertIsNone(self.window.image_edit_crop_width)
        self.assertFalse(self.window.has_unsaved_session_changes())

    def test_crop_definition_change_invalidates_caches_even_if_current_bounds_match(self):
        self.load_images()
        explicit_crop = self.window.current_image_edit_crop_state()
        state = self.window.serialize_image_edit_state()
        state["crop"] = explicit_crop
        self.window.apply_image_edit_state(state, refresh_display=False, sync_controls=False)
        self.assertEqual(self.window.image_edit_crop_width, 80.0)

        state["crop"] = {"center_x": None, "center_y": None, "width": None, "height": None, "angle": 0.0}
        with patch.object(self.window, "clear_image_caches") as clear_caches:
            self.window.apply_image_edit_state(state, refresh_display=False, sync_controls=False)
        clear_caches.assert_called_once_with()
        self.window.updateImage(2)
        self.assertEqual(self.window.current_image_edit_crop_state()["width"], 120.0)


if __name__ == "__main__":
    unittest.main()
