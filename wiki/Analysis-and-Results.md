# Analysis and Results

**Analysis → Run Analysis** measures brightness inside each cell circle and finds candidate freeze events. It runs on all cells. Use **Analysis → Freeze Finding → Run on selected** to restrict a rerun to the current selection. Check detections against the images before using them to calculate freeze counts.

This page covers [analysis limits](#limit-analysis-with-start-and-end-markers), [the brightness plot](#understand-the-brightness-plot), [detector settings](#freeze-finding-controls), and [a tuning workflow](#review-and-tune-freeze-detection). For exported columns, see [Output Reference](Output-Reference.md).

## Prepare and run an analysis

1. Check that the recording is in acquisition order. Frame numbering starts at **0**.
2. Place each cell circle inside the droplet or well. Check its position at the beginning, middle, and end. Use [keyframes](Annotation-Workflow.md#follow-movement-with-keyframes) if cells move.
3. Finish any [image adjustments](Image-Editing.md). Exposure, contrast, Uniform Exposure, and crop affect the measured values; zoom and comparison layout do not.
4. Set start/end markers if only part of the recording should be analyzed.
5. Use **File → Save Session As...** if this run should remain separate from an earlier result.
6. Choose **Analysis → Run Analysis**. When it finishes, open the results tables and select cells to review their plots and freeze frames.

Analysis produces brightness measurements and freeze-event rows. Temperature matching is a later step: [import temperatures](Temperature-Import.md) after finishing detection review and manual corrections.

## Limit analysis with start and end markers

An **analysis interval** is a range of frames to measure and search for freezing. Both endpoints are included. Markers retain the recording and annotations; they do not delete excluded frames.

### Set an interval

1. Go to the first frame to include. Click the timeline button with the tooltip **Toggle analysis start marker at the current frame**.
2. Go to the last frame to include. Click **Toggle analysis end marker at the current frame**.
3. Repeat for other intervals if needed.
4. Choose **Analysis → Run Analysis** and check the ranges reported in the console.

Click a marker triangle to visit its frame. To remove a marker, click its start or end button again at that frame. To move a marker, remove it and add it at the new frame; marker triangles cannot be dragged.

**Changing markers does not recalculate existing results.** Run analysis again to apply the new ranges. The freeze flag is a different control: it changes freeze-event annotations rather than analysis limits.

### How markers pair

Prefer alternating starts and ends. The rules below apply after markers are put in frame order. Here, a 300-frame recording has frames 0–299.

| Markers | Frames analyzed |
| --- | --- |
| None | 0–299: the whole recording. |
| Start 20; end 100 | 20–100, including both frames. |
| Starts 20 and 150; ends 100 and 220 | 20–100 and 150–220: 152 frames in total. |
| End 100 only | 0–100: a missing first start uses frame 0. |
| Start 150 only | 150–299: a missing final end uses the last frame. |
| Starts 20 and 40; end 100 | 40–100: the nearest start before the end is used. |
| Start 20; ends 100 and 120 | 20–100: the extra end after the closed interval is ignored. |
| Start and end both at 50 | Frame 50 only. One brightness value cannot show a transition between frames. |

The start marker is processed before an end marker at the same frame. Out-of-range markers are ignored. If no valid markers remain, analysis uses the whole recording.

### What happens at boundaries and gaps

Automatic freeze detection runs separately in each interval. It does not compare the last measured frame before a skipped gap with the first frame after it. Within an interval, missing cell measurements also split detection into separate stretches; the app does not invent values across those gaps.

Choose boundaries that retain the before-and-after images of an event you want to detect. Front and tail extension repeat endpoint values for the calculation; they cannot reconstruct a transition that was not recorded or was excluded by a marker.

The measurement table retains one row per original frame. Excluded frames contain `nan` in their cell measurement columns. Temperature/count output can still contain those frames, because temperature import uses the full recording and the current event list. A manually added freeze event can also lie outside the automatic-analysis intervals.

At a boundary between adjacent intervals, such as 20–100 and 101–150, automatic detection still treats them separately. The plot can draw a continuous processed line because there is no missing frame between them. Inspect the images and event markers at such boundaries; do not interpret that line as a detection across the boundary.

## Understand the brightness plot

After analysis, press **A**, select a cell, and open **Analysis → Freeze Finding** if needed. Use **Show Two Images** for the previous/current pair or **Show Three Images** for previous/current/next.

| Plot element | Meaning |
| --- | --- |
| Solid curve, left axis | Average brightness inside the cell circle at each measured frame. |
| Dashed curve, right axis | **Step filter** shows filtered mean brightness. **Spatial SD** shows the standard deviation of pixel changes across the circle. |
| **Recorded** vertical lines | Events in the session, including manual corrections. |
| **Proposed** dots | Candidate frames for the selected cells under the current settings. Hover over **Proposed** for the rule used. |
| Yellow vertical marker | The current frame. Drag it to change the viewer and thumbnail selection. |
| Orange horizontal line | The threshold for spatial SD. Drag it to change the proposed detection. |

With no cell selected, you can set the method and run all cells. Select one circle to see its signal and individual frame numbers. If selected cells have different recorded settings, inspect them one at a time.

### Brightness measurements

Brightness is measured on an 8-bit scale, from 0 to 255. It is an image value, not a temperature or a calibrated light measurement. The app uses the cell's position and radius at that frame, including changes between keyframes, and applies the image-edit settings before measuring.

For video, **Preferences → Analysis → Video Grayscale Source** offers **Converted grayscale** and **Video luma plane**. Converted grayscale derives brightness from color. Luma uses the video's stored brightness channel when available, with a fallback to converted grayscale. These choices can give different brightness values. Keep the choice consistent when comparing runs, and rerun analysis after changing it.

### The processed detection signal

**Convolution** here means comparing nearby brightness values with a pattern that has a positive side and a negative side. A steady level produces little response; a change produces a peak or dip. The comparison window and its ramp shape affect the response's height and width.

Darkening normally produces a dip and brightening a peak. **Brightness change** chooses which direction to detect. The dashed line uses its own scale.

## Freeze-finding controls

Open **Analysis → Freeze Finding** to tune the current run. Set defaults in **Preferences → Analysis**. **Run Analysis** uses the panel settings while it is visible and the defaults when it is hidden.

Choose **Mean grayscale convolution** when the droplet changes brightness as a whole. Try **Frame differencing (spatial SD)** when a local change is visible before the average moves much. Both methods identify changes in the recorded images. Check the original frames for motion, illumination changes and melting before interpreting a mark as freezing.

### Mean grayscale convolution

The filter first finds a peak or dip that passes the width and prominence checks. **Timing** determines which image to mark.

| Timing | How Icescopy chooses the frame |
| --- | --- |
| **Peak** | Marks the filtered peak or dip. A peak between frames is assigned to the later image. |
| **% of total brightness change** | Marks the first image that crosses the chosen level and stays across it in the next image. |

Both choices use the convolution peak. For the percentage option, **Baseline (frames)** sets how far from the peak to measure the cell’s raw mean brightness. With the default range of 15–25 and a peak at frame 100, Icescopy takes the median of frames 75–85 for the liquid level and 115–125 for the frozen level. Choose ranges where the brightness is steady on both sides of the transition.

At 25%, a drop from 180 to 140 crosses at 170. A rise from 140 to 180 crosses at 150. Icescopy searches from the earliest to the latest baseline frame. The previous image must be on the liquid side of the threshold. The crossing image and the next image must both reach or pass it. The mark goes on the first confirmed crossing. Timestamps are optional for detection and are used to match temperatures when available.

Select one cell to compare the two levels, threshold, peak and proposed mark with **Recorded**. Changing the percentage or baseline range updates the preview. Only **Run** replaces marks. Older sessions keep their original settings and manual marks. For the older **Automatic** and **% of max change** rules, the panel stages **Peak** for a new run.

At a gap, cycle boundary or end of the series, Icescopy uses the available frames inside each range and flags a partial baseline. If either side has no frames or the crossing is unconfirmed, only the peak remains visible for review. Check images flagged for clipping, sudden brightness reversals or competing changes. **Show advanced** reveals **Ramp**, **Extend start** and **Extend end**.

| Control | Bundled default | Allowed input | Meaning |
| --- | --- | --- | --- |
| **Brightness change** | Darker | Darker or Brighter | Choose the direction of the brightness change. |
| **Total change** | 25% | 1–100% | Visible only with **% of total brightness change**. |
| **Baseline (frames)** | 15–25 | 1–9,999 frames | Nearest and farthest frame offsets on each side of the peak, inclusive. Visible only with **% of total brightness change**. |
| **Peak prominence** | 60.0 | 0.1–1,000,000.0 | Minimum height of an accepted peak or dip relative to its surroundings in the processed signal. |
| **Peak width** | 5.0 | 0.1–100,000.0 frames | Minimum width of the processed peak or dip, measured at half its prominence. Fractional widths are allowed. |
| **Half window** | 10 | 0–100,000 frames | Number of frames on each side of the change. **Whole series** (0) uses the full processed stretch, including endpoint extension. |
| **Ramp** | 2 | 0–1,000 points | Number of transition points that soften the center of the comparison pattern. 0 gives a sharp step. |
| **Extend start** | 20 | 0–1,000 points | Repeats the first measured brightness value before processing. |
| **Extend end** | 20 | 0–1,000 points | Repeats the last measured brightness value after processing. |

One point corresponds to one frame measurement. These controls use frames, not seconds: at a different frame rate, the same values describe a different duration. The peak width is the width of the processed response, not how long the cell remains frozen.

The half-window is limited internally to the length of the processed stretch. If that effective half-window is `N`, the pattern has `2N` points, and the ramp is limited to at most `2N − 2` points. A large entered ramp therefore may have no further effect on a short window. Changing the window or ramp can change both prominence and width; review those thresholds again afterward.

### Frame differencing (spatial SD)

Icescopy smooths the area around each circle and compares each pixel with its average over the preceding frames. The comparison follows the circle center between keyframes and uses pixels present in all the compared circles. The **spatial standard deviation (SD)** measures how much these pixel changes vary across the circle. A nearly uniform brightness shift can change the mean while leaving this score low.

![Frame differencing with the current frame 27 in yellow, a solid proposed outline at 27 and a dashed recorded outline at 28](../resources/readme/2026-12-18-freeze-finding/frame-differences.png)

*The same [Cell 36](../resources/readme/2026-12-18-freeze-finding/README.md), now using frame differencing. The score rises from 0.54 at frame 26 to 32.64 at frame 27. Frames 27, 28 and 29 all exceed 0.80, so the proposal is 27. Frame 29 confirms the run of three.*

Blue means darker than the reference average and red means brighter. The yellow number identifies the current frame. A solid teal outline marks a proposal and a dashed outline marks a recorded event. If both marks coincide, the proposal outline takes priority. Hover over a thumbnail for its score. The colors saturate at a change of six gray levels in either direction, so use **Spatial SD** for numerical comparisons.

| Control | Default | Allowed input | Effect |
| --- | --- | --- | --- |
| **Threshold (SD)** | 0.80 | 0.01–255.00 | The score must exceed this value in gray levels. Drag the horizontal line to adjust it. |
| **Persistence** | 3 frames | 1–1,000 frames | Mark the first frame in a run of this many consecutive scores above the threshold. |
| **Repeat detection** | Once per window | 0–10,000 quiet frames | Zero allows one event per interval. Set a positive number of quiet frames at or below the threshold to allow another mark. |
| **Compare with** | Last 6 frames | 1–1,000 frames | Number of preceding frames in the reference average. The first six frames of each interval have no score at this setting. Gaps restart the reference. |
| **Smoothing (σ)** | 1.60 pixels | 0–20 pixels | Width of Gaussian smoothing before comparison. Zero turns it off. |

## Review and tune freeze detection

1. Open **Analysis → Freeze Finding…**. Select one cell and choose **Show Three Images**. Check circle placement and the direction of the visible change.
2. Choose a **Method** and change one setting. Compare **Proposed** with **Recorded**. A preview leaves the event table unchanged.
3. Click **Go to proposed** to visit the first proposed frame. Drag the yellow marker to compare adjacent frames. **View → Zoom to proposed frame** shows up to 15 frames on either side of that proposal.
4. Check the same settings on a clear event, a weak event and a cell with no visible freeze. For frame differencing, click the thumbnails to compare the changes with the original images.
5. Select the cells to update and verify the count on **Run on selected**. This replaces their measurements and events while preserving the others. **Run all** applies the settings to every cell. Both actions clear temperature counts.
6. Review the new **Recorded** marks. Use **Edit → Undo** to reverse a completed rerun if needed. Make final manual corrections before importing temperatures again.

### Troubleshoot frame differencing

| What you see | What to check |
| --- | --- |
| No thumbnails | Select one cell, enable **View → Frame differences** and make the panel taller. Wait for the difference images to finish loading. |
| A dash in a thumbnail | Check the interval start and **Compare with**. An interval needs at least the reference length plus **Persistence** frames to confirm an event. |
| Many cells trigger at once | Look for camera movement or a lighting change in the surrounding image. Check the circles and analysis limits before changing thresholds. |
| Isolated noise triggers a mark | Increase **Persistence** for brief changes or raise **Threshold (SD)** for low scores. Recheck weak events. |
| A later cycle has no mark | **Once per window** allows one event per analysis interval. Use separate intervals or set **Repeat detection** to the number of quiet frames needed before another event. |

### Tuning by symptom

For mean grayscale convolution, use the following checks.

| Symptom | Action to try after checking the images | What to check in the next run |
| --- | --- | --- |
| Clear freezes are missed in most cells | Check brightening/darkening first; then check whether prominence or width excludes the visible response. | Clear events appear at the visible transitions, without many detections in stable cells. |
| A weak but visible transition is missed | Lower **Peak prominence** in a small step. | The weak event appears and stable/noisy cells remain acceptable. |
| A real, rapid transition is missed | Lower **Peak width**. | The narrow event appears; isolated image noise is not accepted. |
| Many small false events appear | Raise prominence; raise width if the unwanted responses are brief. | False events fall away while known true transitions remain. |
| A slow transition gives a poor response | Try a longer positive half-window or more ramp points, one at a time. | The response matches the visible change; recheck width and prominence. |
| Events cluster near a setup, movement, or warming segment | Fix cell placement or use analysis markers to exclude the unwanted segment. | Retained intervals still include the full transitions of interest. |
| A recorded event near an interval boundary is missed | Retain more neighboring frames if available; inspect front or tail extension. | A real before-and-after change is present; padding alone has not been mistaken for evidence. |
| Event frame differs from the dashed peak center | Compare **Peak** with **% of total brightness change** and inspect the solid line. | Check the previous, crossing and confirming images. |

## Make final manual corrections

Finish tuning first. A rerun replaces manual freeze events for the cells it analyzes.

- For the current frame, select one or more cells with **Cursor**, then click the timeline **flag**. It adds an event, or removes it if all selected cells already have an event at that frame.
- For one cell's complete list, edit **Freeze Frame** in Tool Options and click **Set**. Use zero-based frame numbers separated by commas, or `None` to clear the list.

These changes update the event table without recalculating brightness. They clear the temperature/count result, so reimport temperatures afterward. See [annotation controls](Annotation-Workflow.md#correct-freeze-frames) for the full procedure.

## Rerun, save, and export

| Change | Work needed before using updated counts |
| --- | --- |
| Cell position, radius, keyframes, image adjustments, or source order | Run analysis, review events, make final corrections, then reimport temperatures. |
| Analysis markers or freeze-finding settings | Run analysis, review events, make final corrections, then reimport temperatures. |
| Manual freeze events or cell-to-sample assignments | Reimport temperatures. New brightness measurements are not required. |
| Descriptive sample fields | Check the updated export information; no new image analysis is needed. |
| Zoom, number of displayed images, or plot colors | No new measurements are needed. |

**A rerun replaces manual corrections for the affected cells and clears temperature/count results.** Save a separate session to keep an earlier reviewed result.

Save the session to retain annotations, result tables and the settings used for completed runs. When cells have different settings, select one cell to see its recorded method and signal. Older sessions may lack this information.

Use **File → Output Results** to export the tables you need. See [Output Reference](Output-Reference.md) for exact columns, missing values, and the difference between frame rows, freeze events, and temperature cycles.
