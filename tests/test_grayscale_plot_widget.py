import os
import sys
import unittest
from pathlib import Path


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
import numpy as np  # noqa: E402
from icescopy_freezfinder import compute_convolution_center_offset  # noqa: E402
from icescopy_plot import GrayscalePlotWidget  # noqa: E402


class GrayscalePlotWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_widget(self):
        widget = GrayscalePlotWidget()
        self.addCleanup(widget.close)
        return widget

    def sample_plot_data(self):
        headers = [
            "file_name",
            "cell_1_grayscale",
            "cell_2_grayscale",
        ]
        rows = [
            [f"image_{index}.png", str(100 + index), str(200 + index * 2)]
            for index in range(10)
        ]
        return headers, rows

    def test_plot_waits_for_explicit_selection(self):
        widget = self.make_widget()
        headers, rows = self.sample_plot_data()
        widget.update_plot_data(headers, rows, [], [1], 3)
        widget.update_plot_data(headers, rows, [], [], 3)
        self.assertIs(widget.stack.currentWidget(), widget.message_label)
        self.assertIn("Select", widget.message_label.text())
        self.assertEqual(widget.frame_readout.text(), "")
        self.assertFalse(widget.plot_item.listDataItems())

    def test_optical_scores_follow_cell_frame_and_saved_threshold(self):
        widget = self.make_widget()
        headers = ["file_name", "cell_4_grayscale", "cell_4_spatial_sd"]
        rows = [[str(i), "123", value] for i, value in enumerate(["nan", "0.5", "2.2", "1.7"])]
        run = {"method": "optical", "parameters": {
            "history": 1, "sigma": 1.6, "threshold": 0.9, "persistence": 2, "reset": 0,
        }}
        widget.update_plot_data(headers, rows, [["cell_4", "2", "2"]], [4], 2, analysis_finder=run)
        self.assertIn("0.9", widget.method_label.text())
        self.assertIn("2.20", widget.frame_readout.text())
        self.assertIn("Freeze mark", widget.frame_readout.text())
        self.assertTrue(widget.current_frame_line._at_mark)
        widget.update_freeze_rows([])
        self.assertFalse(widget.current_frame_line._at_mark)
        self.assertNotIn("Freeze mark", widget.frame_readout.text())
        widget.set_current_image_index(3)
        self.assertIn("1.70", widget.frame_readout.text())
        self.assertEqual(widget.plot_item.getAxis("right").labelText, "Spatial SD")
        widget.update_plot_data(headers, rows, [], [4], 2)
        self.assertEqual(widget.frame_readout.text(), "")
        self.assertEqual(widget.plot_item.getAxis("right").labelText, "Step filter")

    def test_current_frame_marker_uses_matching_file_name_row(self):
        headers, rows = self.sample_plot_data()
        reordered_rows = [rows[5], rows[6], rows[7]]
        widget = self.make_widget()

        widget.update_plot_data(
            headers,
            reordered_rows,
            [],
            [1],
            current_image_index=5,
            current_image_name="image_5.png",
        )

        self.assertIsNotNone(widget.current_frame_line)
        self.assertAlmostEqual(float(widget.current_frame_line.value()), 0.0)

    def test_fast_path_updates_current_frame_marker_position(self):
        headers, rows = self.sample_plot_data()
        widget = self.make_widget()

        widget.update_plot_data(headers, rows, [], [1], current_image_index=2)
        self.assertIsNotNone(widget.current_frame_line)
        self.assertAlmostEqual(float(widget.current_frame_line.value()), 2.0)

        widget.update_plot_data(headers, rows, [], [1], current_image_index=7)

        self.assertIsNotNone(widget.current_frame_line)
        self.assertAlmostEqual(float(widget.current_frame_line.value()), 7.0)

    def test_index_only_current_frame_marker_does_not_build_file_name_map(self):
        headers, rows = self.sample_plot_data()
        widget = self.make_widget()

        widget.update_plot_data(headers, rows, [], [1], current_image_index=2)
        widget.set_current_image_index(7, current_image_name=None)

        self.assertIsNone(widget._row_indexes_by_file_name_cache)
        self.assertIsNotNone(widget.current_frame_line)
        self.assertAlmostEqual(float(widget.current_frame_line.value()), 7.0)

    def test_subpixel_current_frame_marker_update_is_skipped_until_forced(self):
        headers, rows = self.sample_plot_data()
        widget = self.make_widget()
        widget.update_plot_data(headers, rows, [], [1], current_image_index=2)
        self.assertIsNotNone(widget.current_frame_line)

        widget._last_current_frame_widget_x = 100.0
        widget._current_frame_widget_x = lambda frame_x: 100.4
        widget.set_current_image_index(7, current_image_name=None)

        self.assertAlmostEqual(float(widget.current_frame_line.value()), 2.0)

        widget.set_current_image_index(7, current_image_name=None, force=True)
        self.assertAlmostEqual(float(widget.current_frame_line.value()), 7.0)

    def test_current_frame_overlay_tracks_freeze_marker_when_x_range_changes(self):
        widget = self.make_widget()
        widget.resize(1000, 300)
        widget.show()
        rows = [
            [f"image_{index}.png", str(145 - 60 * (index >= 149) + index * 0.03)]
            for index in range(190)
        ]
        widget.update_plot_data(
            ["file_name", "cell_1_grayscale"],
            rows,
            [["cell_1", 149]],
            [1],
            current_image_index=149,
        )
        for _ in range(3):
            self.app.processEvents()
        widget.set_current_image_index(149, force=True)
        freeze_item = widget.freeze_segments_item
        plot_items = widget.plot_item.listDataItems()
        range_changes = [
            ("zoom", lambda: widget.plot_item.setXRange(100, 180, padding=0)),
            ("pan", lambda: widget.plot_item.setXRange(90, 170, padding=0)),
            ("auto range", lambda: widget.plot_item.enableAutoRange(axis="x")),
        ]

        for label, change_range in range_changes:
            with self.subTest(range_change=label):
                change_range()
                for _ in range(3):
                    self.app.processEvents()
                freeze_x, freeze_y = freeze_item.getData()
                freeze_scene_point = freeze_item.mapToScene(
                    QPointF(float(freeze_x[0]), float(freeze_y[0]))
                )
                freeze_pixel_x = widget.plot_widget.mapFromScene(freeze_scene_point).x()

                self.assertEqual(widget.current_frame_line.value(), 149.0)
                self.assertEqual(freeze_x[0], 149.0)
                self.assertAlmostEqual(
                    widget.current_frame_line._pixel_x, freeze_pixel_x, delta=1.0
                )
                self.assertIs(widget.freeze_segments_item, freeze_item)
                self.assertEqual(widget.plot_item.listDataItems(), plot_items)
            widget.set_current_image_index(149, force=True)

    def test_peak_downsample_preserves_bucket_extrema(self):
        widget = self.make_widget()
        x_values = list(range(100))
        y_values = [0.0] * 100
        y_values[10] = -5.0
        y_values[11] = 7.0
        y_values[60] = -3.0
        y_values[61] = 9.0

        _sampled_x, sampled_y = widget._peak_downsample_arrays(
            x_values,
            y_values,
            max_points=10,
        )

        self.assertIn(-5.0, sampled_y)
        self.assertIn(7.0, sampled_y)
        self.assertIn(-3.0, sampled_y)
        self.assertIn(9.0, sampled_y)

    def test_series_preserves_nan_gaps_for_unanalyzed_frames(self):
        widget = self.make_widget()
        widget.grayscale_headers = ["file_name", "cell_1_grayscale"]
        widget.grayscale_rows = [
            ["frame_0", "10"],
            ["frame_1", "nan"],
            ["frame_2", "nan"],
            ["frame_3", "20"],
        ]

        x_values, y_values = widget._series_for_cell(1)

        self.assertEqual(x_values.tolist(), [0.0, 1.0, 2.0, 3.0])
        self.assertTrue(np.isnan(y_values[1]))
        self.assertTrue(np.isnan(y_values[2]))

    def test_convolution_preserves_source_frame_x_after_nan_gap(self):
        widget = self.make_widget()
        widget.convolution_half_window_points = 1
        y_values = np.asarray([10.0, 11.0, np.nan, np.nan, 20.0, 21.0])
        x_values = np.arange(len(y_values), dtype=float)

        conv_x_values, conv_y_values = widget._convolution_for_cell(1, y_values, x_values)

        finite_x_values = conv_x_values[np.isfinite(conv_y_values)]
        self.assertIn(0.5, finite_x_values.tolist())
        self.assertIn(4.5, finite_x_values.tolist())
        self.assertTrue(np.any(np.isnan(conv_x_values)))

    def test_cell_switch_autoscales_visible_plot_ranges(self):
        headers, rows = self.sample_plot_data()
        widget = self.make_widget()

        widget.update_plot_data(headers, rows, [], [1], current_image_index=4)
        widget.plot_item.setRange(xRange=(2.0, 5.0), yRange=(95.0, 112.0), padding=0)

        widget.update_plot_data(headers, rows, [], [2], current_image_index=4)

        _x_range, y_range = widget.plot_item.vb.viewRange()
        self.assertGreater(y_range[0], 150.0)
        self.assertGreater(y_range[1], 210.0)

    def test_front_padding_shifts_convolution_display_back_to_real_frame_index(self):
        widget = self.make_widget()
        y_values = [100.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        widget.head_extend_points = 2
        widget.tail_extend_points = 3
        widget.convolution_half_window_points = 2
        widget.convolution_ramp_points = 0

        x_values, convolved_values = widget._convolution_for_cell(1, y_values)

        expected_offset = compute_convolution_center_offset(
            len(y_values) + widget.head_extend_points + widget.tail_extend_points,
            convolution_half_window_points=widget.convolution_half_window_points,
            convolution_ramp_points=widget.convolution_ramp_points,
        ) - widget.head_extend_points
        self.assertEqual(len(x_values), len(convolved_values))
        self.assertAlmostEqual(float(x_values[0]), expected_offset)

    def test_full_window_convolution_peak_stays_at_the_visible_transition(self):
        widget = self.make_widget()
        widget.head_extend_points = 20
        widget.tail_extend_points = 5
        widget.convolution_half_window_points = 0
        widget.convolution_ramp_points = 2
        values = np.r_[np.full(40, 50.), np.full(80, 120.)]

        x, response = widget._convolution_for_cell(1, values, np.arange(300, 420))

        # The comparison is centered between frames 339 and 340; the freeze
        # finder then selects the first changed image, frame 340.
        self.assertAlmostEqual(x[np.argmax(response)], 339.5)
        self.assertAlmostEqual(x[0], 279.5)


if __name__ == "__main__":
    unittest.main()
