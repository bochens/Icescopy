import sys
import unittest
from pathlib import Path

import numpy as np


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from icescopy_freezfinder import (  # noqa: E402
    compute_convolution_timeseries,
    compute_freeze_event_indexes,
    compute_freeze_result_rows,
)


class FreezeFinderPaddingTests(unittest.TestCase):
    def test_onset_choices_for_a_gradual_step_in_either_direction(self):
        raw = np.r_[np.full(18, 200.), 196, 190, 184, 175, 160, 144, 126, 110, np.full(24, 100.)]
        for brightening in (False, True):
            signal = 255 - raw if brightening else raw
            def marks(**options):
                return compute_freeze_event_indexes(signal, detect_brightening=brightening, **options).tolist()

            self.assertEqual(marks(), [23])
            self.assertEqual(marks(onset_mode="auto", onset_percent=1), [22])
            self.assertEqual(marks(onset_mode="off"), [23])
            # The largest change is 18. A change of exactly 9 qualifies at 50%.
            for percent, frame in ((1, 18), (50, 21), (51, 22), (100, 24)):
                self.assertEqual(marks(onset_mode="relative", onset_percent=percent), [frame])
            for percent, frame in ((25, 21), (50, 23), (75, 25)):
                self.assertEqual(marks(onset_mode="total", onset_percent=percent,
                                       image_datetime_array=np.arange(len(raw))*2), [frame])

    def test_total_brightness_marks_first_confirmed_crossing_in_both_directions(self):
        stamps = np.arange(61, dtype=float)*2
        stamps[29:32] = [57, 60, 61]
        raw = np.r_[np.full(28, 180.), 169, 180, 170, 166, np.full(29, 140.)]
        for bright in (False, True):
            details = {}
            frames = list(range(300, 361))
            names = [f"Image_{i}.png" for i in frames]
            rows, _ = compute_freeze_result_rows(
                names, stamps, 320-raw if bright else raw, detect_brightening=bright,
                onset_mode="total", frame_indexes=frames, brightness_events=details,
            )
            self.assertEqual(rows, [["cell_0", "330", "Image_330.png"]])
            event, = details["0"]
            self.assertEqual(event["threshold"], 150 if bright else 170)
            self.assertEqual(event["previous"], 329)
            self.assertEqual(event["frame"], 330)

    def test_baseline_uses_inclusive_frame_offsets_at_any_cadence(self):
        raw = np.repeat([180., 140.], 30)
        raw[22:26] = [184, 183, 182, 181]
        raw[35:39] = [139, 138, 137, 136]
        for times in (None, np.full(60, np.nan), np.arange(60)*60, np.arange(60)**2):
            details = []
            marks = compute_freeze_event_indexes(
                raw, onset_mode="total", image_datetime_array=times, brightness_events=details,
                baseline_start_frames=5, baseline_end_frames=8,
            )
            self.assertEqual(marks.tolist(), [30])
            event, = details
            self.assertEqual((event["liquid"], event["frozen"], event["threshold"]), (182.5, 137.5, 171.25))
            self.assertEqual(event["review"], [])

    def test_bad_times_warn_without_moving_a_frame_based_mark(self):
        raw = np.repeat([180., 140.], 30)
        times = np.arange(len(raw))*2.
        for invalid in (np.where(times == 58, np.nan, times), np.where(times == 60, 58, times)):
            details = []
            marks = compute_freeze_event_indexes(raw, onset_mode="total", image_datetime_array=invalid,
                                                 brightness_events=details)
            self.assertEqual(marks.tolist(), [30])
            self.assertIn("Missing or non-increasing acquisition times", details[0]["review"])

    def test_total_brightness_does_not_bridge_cycles_or_missing_measurements(self):
        raw = np.repeat([180., 140.], 30)
        frames = np.arange(len(raw))
        for args in (dict(cycle_ids=frames >= 30), dict(frame_indexes=frames + (frames >= 30)),
                     dict(cycle_ids=[0]*20 + [None]*20 + [1]*20)):
            self.assertEqual(compute_freeze_event_indexes(
                raw, onset_mode="total", **args).tolist(), [])
        for gap in (21, 39):
            broken = raw.copy()
            broken[gap] = np.nan
            details = []
            self.assertEqual(compute_freeze_event_indexes(
                broken, onset_mode="total", brightness_events=details).tolist(), [])
            self.assertEqual(details[0]["peak"], 30)
            self.assertIn("Need frames", details[0]["review"][0])

    def test_total_brightness_respects_finite_runs_and_original_ids(self):
        raw = np.r_[np.full(15, 100.), np.nan, np.repeat([180., 140.], 30)]
        times = np.arange(len(raw))*2.
        times[:16] = np.nan
        events = []
        result = compute_freeze_event_indexes(raw, onset_mode="total", image_datetime_array=times,
                                              frame_indexes=np.arange(len(raw))+100, brightness_events=events)
        self.assertEqual(result.tolist(), [46])
        self.assertEqual(events[0]["previous"], 145)
        self.assertEqual(events[0]["frame"], 146)

    def test_minute_cadence_flags_exposure_faults_without_a_crossing(self):
        raw = np.full(100, 174.)
        raw[35:37] = [194, 229]
        raw[70] = 0
        events = []
        result = compute_freeze_event_indexes(
            raw, width=5, prominence=45, convolution_ramp_points=6,
            image_datetime_array=np.arange(len(raw))*60, onset_mode="total", brightness_events=events,
        )
        self.assertEqual(result.tolist(), [])
        self.assertGreaterEqual(len(events), 2)
        self.assertTrue(all("Possible exposure jump" in e["review"] for e in events))
        self.assertTrue(any("Clipped brightness" in e["review"] for e in events))

    def test_two_clusters_of_crossings_report_the_first_and_flag_review(self):
        raw = np.repeat([180., 140.], 60)
        raw[51:53] = 168
        events = []
        calls = compute_freeze_event_indexes(raw, image_datetime_array=np.arange(len(raw)),
                                             onset_mode="total", brightness_events=events)
        self.assertEqual(calls.tolist(), [51])
        self.assertIn("Multiple crossings", events[0]["review"])

    def test_peak_rounding_and_relative_onsets_keep_frame_numbers_across_gaps(self):
        raw = np.r_[np.full(18, 200.), 196, 190, 184, 175, 160, 144, 126, 110, np.full(24, 100.)]
        signal = np.r_[raw, np.nan, np.full(20, 50.), np.full(20, 20.)]
        indexes = list(range(300, 300 + len(signal)))
        names = [f"image_{i}" for i in indexes]
        for mode, first in (("off", 323), ("relative", 321)):
            rows, _ = compute_freeze_result_rows(
                names, None, signal, onset_mode=mode, onset_percent=50, frame_indexes=indexes,
            )
            self.assertEqual(rows, [["cell_0", str(i), f"image_{i}"] for i in (first, 371)])

    def test_invalid_refinement_settings_are_reported(self):
        for near, far in ((-1, 5), (10, 5), (0, 0), (1.5, 4), (1, 10000)):
            with self.assertRaises(ValueError):
                compute_freeze_event_indexes([1, 2], onset_mode="total", baseline_start_frames=near,
                                             baseline_end_frames=far)
        with self.assertRaises(ValueError):
            compute_freeze_event_indexes([1, 2], onset_mode="unknown")
        for percent in (0, 101, np.nan):
            with self.assertRaises(ValueError):
                compute_freeze_event_indexes([1, 2], onset_mode="relative", onset_percent=percent)

    def test_long_windows_locate_the_actual_step_for_both_polarities(self):
        # Zero uses a pattern twice as long as the padded signal. Also cover
        # explicit windows on either side of the pattern/signal length boundary.
        for brightening in (False, True):
            for head, tail in ((0, 0), (20, 20), (20, 5)):
                for half_window, onset in ((0, 40), (1000, 40), (100, 60), (10, 40)):
                    with self.subTest(brightening=brightening, padding=(head, tail), half_window=half_window):
                        before, after = (50., 120.) if brightening else (120., 50.)
                        raw = np.r_[np.full(onset, before), np.full(120-onset, after)]
                        events = compute_freeze_event_indexes(
                            raw, width=5, prominence=60,
                            head_extend_points=head, tail_extend_points=tail,
                            convolution_half_window_points=half_window,
                            convolution_ramp_points=2,
                            detect_brightening=brightening,
                        )
                        self.assertEqual(events.tolist(), [onset])

    def test_full_window_keeps_source_frame_numbers_after_a_missing_gap(self):
        raw = np.r_[np.full(8, np.nan), np.full(40, 120.), np.full(80, 50.)]
        source_frames = list(range(300, 300 + len(raw)))
        names = [f'frame_{frame}' for frame in source_frames]
        rows, _ = compute_freeze_result_rows(
            names, None, raw[:, None], width=5, prominence=60,
            head_extend_points=20, tail_extend_points=5,
            convolution_half_window_points=0, convolution_ramp_points=2,
            frame_indexes=source_frames,
        )
        self.assertEqual(rows, [['cell_0', '348', 'frame_348']])

    def test_full_window_does_not_add_events_to_constant_or_single_frame_data(self):
        for length in (1, 120):
            for brightening in (False, True):
                with self.subTest(length=length, brightening=brightening):
                    events = compute_freeze_event_indexes(
                        np.full(length, 70.), convolution_half_window_points=0,
                        detect_brightening=brightening,
                    )
                    self.assertEqual(events.tolist(), [])

    def test_front_padding_repeats_first_value_before_convolution(self):
        raw = np.asarray([10.0, 20.0, 30.0])
        centered, _convolved = compute_convolution_timeseries(
            raw,
            head_extend_points=2,
            tail_extend_points=3,
        )

        expected_padded = np.asarray([10.0, 10.0, 10.0, 20.0, 30.0, 30.0, 30.0, 30.0])
        self.assertTrue(np.allclose(centered + expected_padded.mean(), expected_padded))

    def test_front_padding_detects_early_freeze_without_padded_index_output(self):
        raw = np.asarray([100.0, 0.0, 0.0, 0.0, 0.0, 0.0]).reshape(-1, 1)
        frame_names = [f"frame_{index}" for index in range(raw.shape[0])]

        no_padding_rows, _ = compute_freeze_result_rows(
            frame_names,
            np.array([""] * len(frame_names), dtype=object),
            raw,
            width=0.1,
            prominence=1.0,
            head_extend_points=0,
            tail_extend_points=0,
            convolution_half_window_points=2, convolution_ramp_points=0,
        )
        front_padding_rows, front_padding_peaks = compute_freeze_result_rows(
            frame_names,
            np.array([""] * len(frame_names), dtype=object),
            raw,
            width=0.1,
            prominence=1.0,
            head_extend_points=2,
            tail_extend_points=0,
            convolution_half_window_points=2, convolution_ramp_points=0,
        )

        self.assertEqual(no_padding_rows, [])
        self.assertEqual(front_padding_rows, [["cell_0", "1", "frame_1"]])
        self.assertTrue(np.all(front_padding_peaks[0] >= 0))

    def test_freeze_rows_map_limited_window_rows_to_source_frame_indexes(self):
        raw = np.asarray([100.0, 0.0, 0.0, 0.0, 0.0, 0.0]).reshape(-1, 1)
        frame_names = [f"frame_{index}" for index in range(raw.shape[0])]

        rows, _ = compute_freeze_result_rows(
            frame_names,
            np.array([""] * len(frame_names), dtype=object),
            raw,
            width=0.1,
            prominence=1.0,
            head_extend_points=2,
            tail_extend_points=0,
            convolution_half_window_points=2, convolution_ramp_points=0,
            frame_indexes=[20, 21, 22, 23, 24, 25],
        )

        self.assertEqual(rows, [["cell_0", "21", "frame_1"]])

    def test_missing_cell_value_does_not_poison_later_freeze_detection(self):
        raw = np.asarray([np.nan, 100.0, 0.0, 0.0, 0.0, 0.0, 0.0]).reshape(-1, 1)
        frame_names = [f"frame_{index}" for index in range(raw.shape[0])]

        rows, peaks = compute_freeze_result_rows(
            frame_names,
            np.array([""] * len(frame_names), dtype=object),
            raw,
            width=0.1,
            prominence=1.0,
            head_extend_points=2,
            tail_extend_points=0,
            convolution_half_window_points=2, convolution_ramp_points=0,
            frame_indexes=[30, 31, 32, 33, 34, 35, 36],
        )

        self.assertEqual(rows, [["cell_0", "32", "frame_2"]])
        self.assertEqual(peaks[0].tolist(), [2])

    def test_missing_gap_does_not_create_a_synthetic_freeze(self):
        raw = np.asarray([100.0, 100.0, np.nan, 0.0, 0.0]).reshape(-1, 1)
        frame_names = [f"frame_{index}" for index in range(raw.shape[0])]

        rows, peaks = compute_freeze_result_rows(
            frame_names,
            np.array([""] * len(frame_names), dtype=object),
            raw,
            width=0.1,
            prominence=1.0,
            head_extend_points=2,
            tail_extend_points=2,
            convolution_half_window_points=2, convolution_ramp_points=0,
        )

        self.assertEqual(rows, [])
        self.assertEqual(peaks[0].tolist(), [])


if __name__ == "__main__":
    unittest.main()
