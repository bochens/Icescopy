import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from scipy.ndimage import gaussian_filter

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from icescopy_optical_onset import OpticalSettings, OpticalTracker, optical_event_indexes
from icescopy_aux import Image_analysis_thread
from icescopy_frame_source import ImageSequenceFrameSource


SETTINGS = OpticalSettings(history=2, sigma=1.6, threshold=0.8, persistence=3, reset=0)


class OpticalOnsetTests(unittest.TestCase):
    def test_worker_maps_equal_mean_changes_and_resets_at_each_window(self):
        class Frames(ImageSequenceFrameSource):
            def get_gray_array(self, index, grayscale_mode=None):
                image = np.full((40, 40), 100, dtype=np.uint8)
                if index in (5, 6, 11, 12):
                    image[:, :10] = 70
                    image[:, 11:19] = 130
                return image

        cells = [
            SimpleNamespace(cell_id=k, circle_pixel_positions=(x, 10), circle_sizes=5)
            for k, x in [(12, 10), (2, 30)]
        ]
        worker = Image_analysis_thread(
            None, [], [], [cells] * 14, frame_source=Frames([f"{t}.png" for t in range(14)]),
            analysis_frame_ranges=[(2, 7), (8, 12)],
            optical_settings=replace(SETTINGS, persistence=2),
        )
        worker._run_analysis()
        self.assertEqual(worker.freeze_result_rows, [
            ["cell_12", "5", "5.png"], ["cell_12", "11", "11.png"],
        ])
        columns = worker.grayscale_result_headers
        values = np.array([row[1:] for row in worker.grayscale_result_rows], dtype=float)
        np.testing.assert_allclose(values[2:13, columns.index("cell_12_grayscale") - 1], 100)
        scores = values[:, columns.index("cell_12_spatial_sd") - 1]
        self.assertTrue(np.isnan(scores[[0, 1, 2, 3, 8, 9, 13]]).all())
        self.assertGreater(scores[5], SETTINGS.threshold)
        self.assertEqual(values[5, columns.index("cell_2_spatial_sd") - 1], 0)

    def test_backdates_and_does_not_bridge_gaps_or_count_one_freeze_twice(self):
        scores = [1, 1, np.nan, 1, .8, 1, 1, 1, 1, 0, 0, 1, 1, 1]
        self.assertEqual(optical_event_indexes(scores, SETTINGS), [5])
        self.assertEqual(optical_event_indexes(scores, replace(SETTINGS, reset=2)), [5, 11])
        self.assertEqual(optical_event_indexes(scores, replace(SETTINGS, reset=3)), [5])

    def test_local_filter_matches_full_frame_even_at_clipped_edges(self):
        rng = np.random.default_rng(8)
        images = rng.integers(0, 255, (3, 60, 70), dtype=np.uint8)
        full = gaussian_filter(images.astype(float), (0, SETTINGS.sigma, SETTINGS.sigma))
        change = full[2] - full[:2].mean(axis=0)
        for y, x in [(20, 36), (0, 0), (47, 57)]:
            tracker = OpticalTracker(SETTINGS)
            mask = rng.integers(0, 2, (13, 13), dtype=np.uint8)
            desc = (y, y + 13, x, x + 13, mask)
            scores = [tracker.measure(t, im, x + 6, y + 6, 6, desc) for t, im in enumerate(images)]
            self.assertTrue(np.isnan(scores[:2]).all())
            expected = change[y:y+13, x:x+13][mask.astype(bool)].std()
            self.assertAlmostEqual(scores[2], expected, places=4)
            self.assertTrue(np.isnan(tracker.measure(4, images[0], x + 6, y + 6, 6, desc)))

    def test_tracks_subpixel_motion_and_ignores_uniform_brightness_changes(self):
        tracker = OpticalTracker(replace(SETTINGS, sigma=0))
        image = np.tile(np.arange(40, dtype=np.uint8) * 4, (40, 1))
        for t, x in enumerate([11.5, 13, 16.25]):
            left = int(x) - 5
            desc = (5, 17, left, left + 12, np.ones((12, 12), np.uint8))
            score = tracker.measure(t, image + t, x, 10, 5, desc)
        self.assertAlmostEqual(score, 0)
