import os
from datetime import datetime
import numpy as np
from scipy import signal
from icescopy_preferences import DEFAULT_PREFERENCE_VALUES, ONSET_MODES

DEFAULT_FREEZE_RESULT_HEADERS = [
    'cell',
    'image_index',
    'image_name',
]

DEFAULT_FREEZE_FINDER_WIDTH = DEFAULT_PREFERENCE_VALUES["FreezeFinderWidth"]
DEFAULT_FREEZE_FINDER_PROMINENCE = DEFAULT_PREFERENCE_VALUES["FreezeFinderProminence"]
DEFAULT_FREEZE_FINDER_HEAD_EXTEND_POINTS = DEFAULT_PREFERENCE_VALUES["FreezeFinderHeadExtendPoints"]
DEFAULT_FREEZE_FINDER_TAIL_EXTEND_POINTS = DEFAULT_PREFERENCE_VALUES["FreezeFinderTailExtendPoints"]
DEFAULT_CONVOLUTION_HALF_WINDOW_POINTS = DEFAULT_PREFERENCE_VALUES["ConvolutionHalfWindowPoints"]
DEFAULT_CONVOLUTION_RAMP_POINTS = DEFAULT_PREFERENCE_VALUES["ConvolutionRampPoints"]
DEFAULT_ONSET_MODE = DEFAULT_PREFERENCE_VALUES["FreezeFinderOnsetMode"]
DEFAULT_ONSET_PERCENT = DEFAULT_PREFERENCE_VALUES["FreezeFinderOnsetPercent"]
DEFAULT_BASELINE_START_FRAMES = DEFAULT_PREFERENCE_VALUES["FreezeFinderBaselineStartFrames"]
DEFAULT_BASELINE_END_FRAMES = DEFAULT_PREFERENCE_VALUES["FreezeFinderBaselineEndFrames"]
DEFAULT_FREEZE_FINDER_DETECT_BRIGHTENING = DEFAULT_PREFERENCE_VALUES["FreezeFinderDetectBrightening"]


def compute_freeze_result_rows(
    filename_array,
    image_datetime_array,
    image_grayscale_data,
    width=DEFAULT_FREEZE_FINDER_WIDTH,
    prominence=DEFAULT_FREEZE_FINDER_PROMINENCE,
    head_extend_points=DEFAULT_FREEZE_FINDER_HEAD_EXTEND_POINTS,
    tail_extend_points=DEFAULT_FREEZE_FINDER_TAIL_EXTEND_POINTS,
    convolution_half_window_points=DEFAULT_CONVOLUTION_HALF_WINDOW_POINTS,
    convolution_ramp_points=DEFAULT_CONVOLUTION_RAMP_POINTS,
    detect_brightening=DEFAULT_FREEZE_FINDER_DETECT_BRIGHTENING,
    cell_ids=None,
    interpolated_image_temps=None,
    correction_func=None,
    frame_indexes=None,
    onset_mode=DEFAULT_ONSET_MODE,
    onset_percent=DEFAULT_ONSET_PERCENT,
    cycle_ids=None,
    brightness_events=None,
    baseline_start_frames=DEFAULT_BASELINE_START_FRAMES,
    baseline_end_frames=DEFAULT_BASELINE_END_FRAMES,
):
    freeze_result_rows = []
    peak_indexes_by_cell = []

    image_grayscale_data = np.asarray(image_grayscale_data, dtype=float)
    if image_grayscale_data.ndim == 1 and image_grayscale_data.size:
        image_grayscale_data = image_grayscale_data.reshape(-1, 1)

    if image_grayscale_data.size == 0:
        return freeze_result_rows, peak_indexes_by_cell
    if onset_mode == "total" and image_datetime_array is not None:
        image_datetime_array = acquisition_seconds(image_datetime_array)

    resolved_cell_ids = None
    if cell_ids is not None:
        resolved_cell_ids = [int(value) for value in cell_ids]
    if frame_indexes is None:
        resolved_frame_indexes = list(range(len(filename_array)))
    else:
        resolved_frame_indexes = [int(value) for value in frame_indexes]

    for cell_index in np.arange(image_grayscale_data.shape[1]):
        raw_grayscale = np.asarray(image_grayscale_data[:, cell_index], dtype=float)
        cell_id = (
            int(resolved_cell_ids[cell_index])
            if resolved_cell_ids is not None and cell_index < len(resolved_cell_ids)
            else int(cell_index)
        )
        details = brightness_events.setdefault(str(cell_id), []) if brightness_events is not None else None
        event_indexes = compute_freeze_event_indexes(
            raw_grayscale, width=width, prominence=prominence,
            head_extend_points=head_extend_points, tail_extend_points=tail_extend_points,
            convolution_half_window_points=convolution_half_window_points,
            convolution_ramp_points=convolution_ramp_points, detect_brightening=detect_brightening,
            onset_mode=onset_mode, onset_percent=onset_percent,
            baseline_start_frames=baseline_start_frames, baseline_end_frames=baseline_end_frames,
            image_datetime_array=image_datetime_array, cycle_ids=cycle_ids,
            frame_indexes=resolved_frame_indexes, brightness_events=details,
        )
        peak_indexes_by_cell.append(event_indexes)

        for peak_index in event_indexes:
            refined_index = int(peak_index)
            output_frame_index = (
                int(resolved_frame_indexes[refined_index])
                if 0 <= refined_index < len(resolved_frame_indexes)
                else refined_index
            )
            row = [
                f'cell_{cell_id}',
                str(output_frame_index),
                str(filename_array[refined_index]),
            ]
            freeze_result_rows.append(row)

    return freeze_result_rows, peak_indexes_by_cell


def contiguous_finite_runs(values):
    """Return half-open index ranges that contain only finite measurements.

    Missing cell measurements are represented by NaN. Treating a NaN as part
    of the convolution poisons the full series, while interpolating across it
    can invent a freezing transition. Splitting the signal preserves every
    measured transition without bridging an unmeasured gap.
    """
    finite_indexes = np.flatnonzero(np.isfinite(np.asarray(values, dtype=float)))
    if finite_indexes.size == 0:
        return []

    split_points = np.flatnonzero(np.diff(finite_indexes) > 1) + 1
    index_groups = np.split(finite_indexes, split_points)
    return [
        (int(index_group[0]), int(index_group[-1]) + 1)
        for index_group in index_groups
        if index_group.size
    ]


def acquisition_seconds(values):
    """Accept elapsed seconds or ISO acquisition times, retaining missing positions."""
    if isinstance(values, np.ndarray) and values.dtype.kind in "fiu":
        return values.astype(float, copy=False)
    seconds = np.full(len(values), np.nan)
    origin = None
    for i, value in enumerate(values):
        if value is None or value == "":
            continue
        if isinstance(value, (str, datetime, np.datetime64)):
            try:
                stamp = datetime.fromisoformat(str(value))
            except ValueError:
                continue
            if origin is None:
                origin = stamp
            if (stamp.tzinfo is None) != (origin.tzinfo is None):
                continue
            seconds[i] = (stamp - origin).total_seconds()
        else:
            seconds[i] = float(value)
    return seconds


def _brightness_crossing(raw, peak, peaks, percent, brightening, frames, half_window, near, far):
    """Keep the peak for review even when the images cannot establish a crossing."""
    result = dict(peak=int(frames[peak]), frame=None, previous=None, review=[])
    issues = result["review"]
    # Offsets are inclusive on both sides. Use only measured frames in this run.
    left, right = max(0, peak-far), min(len(raw)-1, peak+far)
    window = raw[left:right+1]
    before = raw[left:max(0, peak-near+1)]
    after = raw[peak+near:right+1]
    # A short excursion can move the filtered peak several frames away from
    # the bad image. Inspect the filter support even at slow capture rates.
    span = half_window or len(raw)
    local = raw[min(left, max(0, peak-span)):max(right+1, peak+span+1)]
    if np.any((local <= 0) | (local >= 255)):
        issues.append("Clipped brightness")
    if np.count_nonzero((peaks >= left) & (peaks <= right)) > 1:
        issues.append("Competing peaks")
    # One-frame reversal of at least 16 gray levels in both directions. Warn only.
    steps = np.diff(local)
    if np.any((np.abs(steps[1:]) >= 16) & (np.abs(steps[:-1]) >= 16) & (steps[1:]*steps[:-1] < 0)):
        issues.append("Possible exposure jump")
    if not len(before) or not len(after):
        issues.append(f"Need frames {near}–{far} before and after peak")
        return result
    if min(len(before), len(after)) < far-near+1:
        issues.append("Partial baseline")
    liquid, frozen = float(np.median(before)), float(np.median(after))
    threshold = liquid + (frozen-liquid) * percent / 100
    result.update(liquid=liquid, frozen=frozen, threshold=threshold)
    if frozen == liquid or (frozen > liquid) != brightening:
        issues.append("Baseline change in wrong direction")
        return result
    crossed = window >= threshold if brightening else window <= threshold
    hits = np.flatnonzero(~crossed[:-2] & crossed[1:-1] & crossed[2:])
    if not hits.size:
        issues.append("No confirmed crossing")
        return result
    if hits.size > 1:
        issues.append("Multiple crossings")
    previous = left + int(hits[0])
    result.update(previous=int(frames[previous]), frame=int(frames[previous+1]))
    return result


def compute_freeze_event_indexes(
    raw_grayscale,
    width=DEFAULT_FREEZE_FINDER_WIDTH,
    prominence=DEFAULT_FREEZE_FINDER_PROMINENCE,
    head_extend_points=DEFAULT_FREEZE_FINDER_HEAD_EXTEND_POINTS,
    tail_extend_points=DEFAULT_FREEZE_FINDER_TAIL_EXTEND_POINTS,
    convolution_half_window_points=DEFAULT_CONVOLUTION_HALF_WINDOW_POINTS,
    convolution_ramp_points=DEFAULT_CONVOLUTION_RAMP_POINTS,
    detect_brightening=DEFAULT_FREEZE_FINDER_DETECT_BRIGHTENING,
    onset_mode=DEFAULT_ONSET_MODE,
    onset_percent=DEFAULT_ONSET_PERCENT,
    image_datetime_array=None,
    cycle_ids=None,
    frame_indexes=None,
    brightness_events=None,
    baseline_start_frames=DEFAULT_BASELINE_START_FRAMES,
    baseline_end_frames=DEFAULT_BASELINE_END_FRAMES,
):
    """Return positions in the input series. Review details use original frame IDs."""
    if onset_mode not in (*ONSET_MODES, "auto", "relative"):
        raise ValueError(f"Unknown onset refinement mode: {onset_mode!r}")
    if onset_mode in ("relative", "total") and not 1 <= onset_percent <= 100:
        raise ValueError("Onset change must be between 1 and 100 percent.")
    raw = np.asarray(raw_grayscale, dtype=float)
    runs = contiguous_finite_runs(raw)
    if onset_mode == "total":
        near, far = baseline_start_frames, baseline_end_frames
        if not (isinstance(near, (int, np.integer)) and isinstance(far, (int, np.integer))
                and 1 <= near <= far <= 9999):
            raise ValueError("Baseline offsets must be ordered whole frames from 1 to 9999.")
        frames = np.arange(len(raw)) if frame_indexes is None else np.asarray(frame_indexes)
        seconds = None if image_datetime_array is None else acquisition_seconds(image_datetime_array)
        if len(frames) != len(raw) or (seconds is not None and len(seconds) != len(raw)):
            raise ValueError("Grayscale, frame IDs and acquisition times must align.")
        has_clock = seconds is not None and np.isfinite(seconds).any()
        split = np.diff(frames) != 1
        if cycle_ids is not None:
            cycles = np.asarray(cycle_ids)
            if len(cycles) != len(raw):
                raise ValueError("Cooling cycles must align with the images.")
            split |= cycles[1:] != cycles[:-1]
        cuts = np.flatnonzero(split) + 1
        if cuts.size:
            parts = []
            for start, end in runs:
                edges = [start, *cuts[(cuts > start) & (cuts < end)], end]
                parts.extend(zip(edges, edges[1:]))
            runs = parts
    events = []
    for start, end in runs:
        peaks = _convolution_marks(
            raw[start:end], width, prominence, head_extend_points, tail_extend_points,
            convolution_half_window_points, convolution_ramp_points, detect_brightening,
            onset_mode, onset_percent,
        )
        if onset_mode != "total":
            events.extend(start + peaks)
            continue
        for peak in peaks:
            detail = _brightness_crossing(raw[start:end], peak, peaks, onset_percent,
                                          detect_brightening, frames[start:end],
                                          convolution_half_window_points, near, far)
            if cycle_ids is not None and cycles[start] in (None, ""):
                detail.update(frame=None, previous=None)
                detail["review"].append("Unknown cooling cycle")
            if has_clock:
                times = seconds[max(start, start+peak-far):min(end, start+peak+far+1)]
                if not np.isfinite(times).all() or np.any(np.diff(times) <= 0):
                    detail["review"].append("Missing or non-increasing acquisition times")
            if brightness_events is not None:
                brightness_events.append(detail)
            if detail["frame"] is not None:
                events.append(start + detail["frame"] - frames[start])
    # Overlapping search windows can identify the same physical crossing.
    events = np.asarray(events, dtype=int)
    return np.unique(events) if onset_mode == "total" else events


def _convolution_marks(raw_grayscale, width, prominence, head_extend_points, tail_extend_points,
                       convolution_half_window_points, convolution_ramp_points, detect_brightening,
                       onset_mode, onset_percent):

    head_extend_count = int(max(0, head_extend_points))
    tail_extend_count = int(max(0, tail_extend_points))
    _, g_array_step = compute_convolution_timeseries(
        raw_grayscale,
        head_extend_points=head_extend_points,
        tail_extend_points=tail_extend_points,
        convolution_half_window_points=convolution_half_window_points,
        convolution_ramp_points=convolution_ramp_points,
    )
    center_offset = compute_convolution_center_offset(
        len(raw_grayscale) + head_extend_count + tail_extend_count,
        convolution_half_window_points=convolution_half_window_points,
        convolution_ramp_points=convolution_ramp_points,
    ) - head_extend_count

    peaks, peak_properties = signal.find_peaks(
        g_array_step if detect_brightening else -g_array_step,
        width=width,
        prominence=prominence,
    )
    max_frame_index = len(raw_grayscale) - 1
    if onset_mode in ("off", "total"):
        # The even step filter centers a transition between frames. Use the
        # first image on the new side of that transition, including at ties.
        return np.clip(np.ceil(peaks + center_offset).astype(int), 0, max_frame_index)

    left_ips = peak_properties.get("left_ips", peaks.astype(float))
    right_ips = peak_properties.get("right_ips", peaks.astype(float))
    event_indexes = [
        refine_event_index_from_raw_timeseries(
            raw_grayscale,
            peak_index,
            left_ip,
            right_ip,
            center_offset,
            max_frame_index,
            onset_diff_fraction=onset_percent / 100 if onset_mode == "relative" else None,
            detect_brightening=detect_brightening,
        )
        for peak_index, left_ip, right_ip in zip(peaks, left_ips, right_ips)
    ]
    return np.asarray(event_indexes, dtype=int)


def refine_event_index_from_raw_timeseries(
    raw_grayscale,
    peak_index,
    left_ip,
    right_ip,
    center_offset,
    max_frame_index,
    onset_diff_fraction=None,
    detect_brightening=DEFAULT_FREEZE_FINDER_DETECT_BRIGHTENING,
):
    search_start = max(0, int(np.floor(float(left_ip) + center_offset)) - 1)
    search_end = min(max_frame_index, int(np.ceil(float(right_ip) + center_offset)) + 1)

    if search_end <= search_start:
        event_position = float(peak_index) + center_offset
        return int(np.clip(np.floor(event_position), 0, max_frame_index))

    raw_window = np.asarray(raw_grayscale[search_start : search_end + 1], dtype=float)
    if raw_window.size < 2:
        event_position = float(peak_index) + center_offset
        return int(np.clip(np.floor(event_position), 0, max_frame_index))

    raw_diffs = np.diff(raw_window)
    candidate_indexes = np.where(raw_diffs > 0)[0] if detect_brightening else np.where(raw_diffs < 0)[0]
    if candidate_indexes.size == 0:
        event_position = float(peak_index) + center_offset
        return int(np.clip(np.floor(event_position), 0, max_frame_index))

    candidate_magnitudes = raw_diffs[candidate_indexes] if detect_brightening else -raw_diffs[candidate_indexes]
    if onset_diff_fraction is not None:
        # Use the largest same-direction raw step in this peak's search window.
        cutoff = onset_diff_fraction * candidate_magnitudes.max()
        onset_local_index = int(candidate_indexes[np.flatnonzero(candidate_magnitudes >= cutoff)[0]])
    elif candidate_magnitudes.size == 1:
        onset_local_index = int(candidate_indexes[0])
    else:
        # Split the candidate derivative magnitudes into two groups
        # (small changes vs large freezing steps) using a simple 1D 2-means
        # fit, then choose the first derivative in time that belongs to the
        # larger-change cluster.
        centers = np.array(
            [float(np.min(candidate_magnitudes)), float(np.max(candidate_magnitudes))],
            dtype=float,
        )
        if np.isclose(centers[0], centers[1]):
            onset_local_index = int(candidate_indexes[0])
        else:
            labels = np.zeros_like(candidate_magnitudes, dtype=int)
            for _ in range(16):
                distances = np.abs(candidate_magnitudes[:, None] - centers[None, :])
                new_labels = np.argmin(distances, axis=1)
                if np.array_equal(new_labels, labels):
                    break
                labels = new_labels
                for cluster_index in (0, 1):
                    cluster_values = candidate_magnitudes[labels == cluster_index]
                    if cluster_values.size:
                        centers[cluster_index] = float(np.mean(cluster_values))

            large_drop_cluster = int(np.argmax(centers))
            onset_candidates = candidate_indexes[labels == large_drop_cluster]
            if onset_candidates.size == 0:
                onset_local_index = int(candidate_indexes[np.argmax(candidate_magnitudes)])
            else:
                onset_local_index = int(onset_candidates[0])

    # diff[i] is the change from frame i to frame i+1; the first picture after
    # onset is therefore the frame on the right side of that diff.
    return min(max_frame_index, search_start + onset_local_index + 1)


def build_convolution_kernel(
    signal_length,
    convolution_half_window_points=DEFAULT_CONVOLUTION_HALF_WINDOW_POINTS,
    convolution_ramp_points=DEFAULT_CONVOLUTION_RAMP_POINTS,
):
    signal_length = int(max(1, signal_length))
    half_window_points = int(convolution_half_window_points)
    if half_window_points <= 0:
        half_window_points = signal_length
    half_window_points = min(half_window_points, signal_length)

    total_length = half_window_points * 2
    ramp_points = int(max(0, min(convolution_ramp_points, total_length - 2)))

    if ramp_points <= 0:
        return np.concatenate((
            np.ones(half_window_points, dtype=float),
            -1.0 * np.ones(half_window_points, dtype=float),
        ))

    left_length = max(1, (total_length - ramp_points) // 2)
    right_length = max(1, total_length - ramp_points - left_length)

    kernel_parts = [np.ones(left_length, dtype=float)]
    transition = np.linspace(1.0, -1.0, ramp_points + 2, dtype=float)[1:-1]
    kernel_parts.append(transition)
    kernel_parts.append(-1.0 * np.ones(right_length, dtype=float))
    kernel = np.concatenate(kernel_parts)

    abs_sum = np.sum(np.abs(kernel))
    if abs_sum > 0:
        kernel *= float(total_length) / float(abs_sum)
    return kernel


def compute_convolution_center_offset(
    signal_length,
    convolution_half_window_points=DEFAULT_CONVOLUTION_HALF_WINDOW_POINTS,
    convolution_ramp_points=DEFAULT_CONVOLUTION_RAMP_POINTS,
):
    """Map the first valid-convolution sample to the pattern's signal center."""
    kernel = build_convolution_kernel(
        signal_length,
        convolution_half_window_points=convolution_half_window_points,
        convolution_ramp_points=convolution_ramp_points,
    )
    # In a full convolution, output index j is centered at j - (M-1)/2
    # for a pattern of length M. NumPy's 'valid' slice starts at min(N,M)-1,
    # including when the pattern is longer than the N-point signal (window 0).
    # Using (M-1)/2 alone is correct only when N >= M.
    valid_start = min(int(signal_length), len(kernel)) - 1
    return valid_start - 0.5 * (len(kernel) - 1)


def compute_convolution_timeseries(
    grayscale_values,
    head_extend_points=DEFAULT_FREEZE_FINDER_HEAD_EXTEND_POINTS,
    tail_extend_points=DEFAULT_FREEZE_FINDER_TAIL_EXTEND_POINTS,
    convolution_half_window_points=DEFAULT_CONVOLUTION_HALF_WINDOW_POINTS,
    convolution_ramp_points=DEFAULT_CONVOLUTION_RAMP_POINTS,
):
    g_array = np.asarray(grayscale_values, dtype=float)
    if g_array.size == 0:
        return np.array([], dtype=float), np.array([], dtype=float)

    head_extend_count = int(max(0, head_extend_points))
    if head_extend_count > 0:
        head_value = float(g_array[0])
        g_array = np.concatenate((np.full(head_extend_count, head_value, dtype=float), g_array))

    tail_extend_count = int(max(0, tail_extend_points))
    if tail_extend_count > 0:
        tail_value = float(g_array[-1])
        g_array = np.concatenate((g_array, np.full(tail_extend_count, tail_value, dtype=float)))

    centered = g_array - np.average(g_array)
    kernel = build_convolution_kernel(
        len(centered),
        convolution_half_window_points=convolution_half_window_points,
        convolution_ramp_points=convolution_ramp_points,
    )
    convolved = np.convolve(centered, kernel, mode='valid')
    return centered, convolved


def write_freeze_results_csv(output_csv_path, headers, rows):
    with open(output_csv_path, 'w') as the_file:
        the_file.write(','.join(headers))
        the_file.write("\n")
        for row in rows:
            the_file.write(",".join(row))
            the_file.write("\n")


def build_freeze_output_path(grayscale_csv_path):
    base_path, _ = os.path.splitext(grayscale_csv_path)
    return base_path + "_freeze.csv"
