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
| Solid brightness line; left axis | Average brightness inside the cell circle at each measured frame. |
| Dashed line, right axis | Filtered mean brightness or spatial standard deviation (SD) of pixel changes. |
| Freeze-event lines | Frames currently marked as freeze events, including manual corrections. |
| Proposed dots | Candidate frames for the selection under the current settings. |
| Yellow frame marker | Drag to change the frame in the viewer. |

### Brightness measurements

Brightness is measured on an 8-bit scale, from 0 to 255. It is an image value, not a temperature or a calibrated light measurement. The app uses the cell's position and radius at that frame, including changes between keyframes, and applies the image-edit settings before measuring.

For video, **Preferences → Analysis → Video Grayscale Source** offers **Converted grayscale** and **Video luma plane**. Converted grayscale derives brightness from color. Luma uses the video's stored brightness channel when available, with a fallback to converted grayscale. These choices can give different brightness values. Keep the choice consistent when comparing runs, and rerun analysis after changing it.

### The processed detection signal

**Convolution** here means comparing nearby brightness values with a pattern that has a positive side and a negative side. A steady level produces little response; a change produces a peak or dip. The comparison window and its ramp shape affect the response's height and width.

Darkening normally produces a dip and brightening a peak. **Brightness change** chooses which direction to detect. The dashed line uses its own scale.

**Onset refinement** sets how the detector picks a frame near each accepted peak or dip. It checks changes in the chosen direction in the original brightness measurements.

- **Automatic** (default) separates small and large changes and marks the first large change.
- **% of max change** marks the first change reaching the specified percentage of the largest one-frame change near that peak. For a largest drop of 4 gray levels, 25% accepts the first drop of at least 1. Lower percentages can pick up noise.
- **Off (peak)** uses the filtered peak or dip directly. A peak between frames is assigned to the later frame.

## Freeze-finding controls

Open **Analysis → Freeze Finding** to tune the current run. Set defaults in **Preferences → Analysis**. **Run Analysis** uses the panel settings while it is visible and the defaults when it is hidden.

### Mean grayscale convolution

| Control | Bundled default | Allowed input | Meaning |
| --- | --- | --- | --- |
| **Brightness change** | Darker | Darker or Brighter | Choose the direction of the brightness change. |
| **Minimum change** | 50% | 1–100% | Used only with **% of max change**. |
| **Peak prominence** | 60.0 | 0.1–1,000,000.0 | Minimum height of an accepted peak or dip relative to its surroundings in the processed signal. |
| **Peak width** | 5.0 | 0.1–100,000.0 frames | Minimum width of the processed peak or dip, measured at half its prominence. Fractional widths are allowed. |
| **Half window** | 10 | 0–100,000 points | Sets half the comparison-pattern length. Positive values use a finite window; 0 uses the full processed stretch, including endpoint extension. |
| **Ramp** | 2 | 0–1,000 points | Number of transition points that soften the center of the comparison pattern. 0 gives a sharp step. |
| **Extend start** | 20 | 0–1,000 points | Repeats the first measured brightness value before processing. |
| **Extend end** | 20 | 0–1,000 points | Repeats the last measured brightness value after processing. |

One point corresponds to one frame measurement. These controls use frames, not seconds: at a different frame rate, the same values describe a different duration. The peak width is the width of the processed response, not how long the cell remains frozen.

The half-window is limited internally to the length of the processed stretch. If that effective half-window is `N`, the pattern has `2N` points, and the ramp is limited to at most `2N − 2` points. A large entered ramp therefore may have no further effect on a short window. Changing the window or ramp can change both prominence and width; review those thresholds again afterward.

### Frame differencing (spatial SD)

For each circle, Icescopy compares the current image with the average of preceding images. It measures the standard deviation of these pixel changes inside the circle. The score rises when some areas change more than others. Blue shows darker areas and red shows brighter areas. Motion, lighting changes and melting can also produce a response.

| Control | Default | Effect |
| --- | --- | --- |
| **Threshold (SD)** | 0.80 | The score must exceed this value. Drag the horizontal line to adjust it. |
| **Persistence** | 3 frames | Mark the first frame in a run of this many consecutive scores above the threshold. |
| **Repeat detection** | Once per window | Set a positive number of quiet frames at or below the threshold to allow another mark. |
| **Compare with** | Last 6 frames | Number of preceding frames in the reference average. Each interval needs its own reference frames. |
| **Smoothing (σ)** | 1.60 pixels | Width of Gaussian smoothing before comparison. Zero turns it off. |

## Review and tune freeze detection

1. Check circle placement and compare a clear event, a weak event and a cell with no visible freeze. Check for motion and lighting changes.
2. Select a cell and adjust one setting at a time. Compare **Proposed** with **Recorded** and hover over the proposal to see the rule used.
3. Drag the yellow marker or click the plot to inspect a frame. With frame differencing, click a thumbnail to see that image. **View** controls zoom, frame differences and the settings panel.
4. Choose **Run on selected** to replace marks only for the selected cells or **Run all** for the whole session. Review the resulting marks before importing temperature data.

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
| Event frame differs from the dashed peak center | Compare neighboring images and the solid line; the app refines the event using brightness changes. | The reported frame is consistent with the visible onset; correct it manually if necessary. |

## Make final manual corrections

Finish automatic tuning first: another analysis run replaces manual freeze events.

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
