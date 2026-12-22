# Icescopy

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="resources/app_icons/IcescopyApp-dark.png">
  <img src="resources/app_icons/IcescopyApp.png" alt="Icescopy" width="150" align="right">
</picture>

Icescopy is a desktop app for analyzing images and videos of freezing experiments. Mark droplets or wells, find when they freeze, compare neighboring frames, and match events to temperature records.

To calculate ice-nucleating particle (INP) concentrations with **Icescopy 2.7.0**, install the matching [**INP-toolkit 0.4.6**](https://github.com/bochens/inptk/releases/tag/v0.4.6) and select its executable in **Preferences → INP toolkit client**.

[Quick start](wiki/Quick-Start.md) | [Freeze Finding](wiki/Analysis-and-Results.md#review-and-tune-freeze-detection) | [GitHub Wiki](https://github.com/bochens/Icescopy/wiki) | [Releases](https://github.com/bochens/Icescopy/releases)

## Install

Download the version listed for your computer below. These downloads include Python and the required libraries; release notes are on [GitHub Releases](https://github.com/bochens/Icescopy/releases).

| Platform | Download | Installation |
| --- | --- | --- |
| Windows 10 (1809 or later) / 11, x64 | [Icescopy-windows-installer.exe](https://github.com/bochens/Icescopy/releases/download/v2.7.0/Icescopy-windows-installer.exe) — v2.7.0 | Run the installer. |
| macOS, Apple Silicon (M-series) | [Icescopy-macos-arm64.zip](https://github.com/bochens/Icescopy/releases/download/v2.7.0/Icescopy-macos-arm64.zip) — v2.7.0 | Unzip, then move **Icescopy.app** to **Applications**. |

The app files are listed under **Assets**. See [installation help](wiki/Installation-and-Setup.md) for platform requirements and macOS opening instructions.

## From recording to results

Load an image sequence or one or more video clips. Crop the view or adjust exposure and contrast if needed. The [quick start](wiki/Quick-Start.md) walks through the controls for the workflow below.

### 1. Mark droplets or wells

A **cell** is the circle whose brightness Icescopy measures. Draw cells with **Add Cell**, or use **Grid Tool** to place a regular array.

![Grid Tool placing cells across PCR wells](resources/readme/2026-10-01-workflow/grid-annotation.png)

*Colorado State University (CSU), Ice Spectrometer setup. Red circles are placed cells; the blue grid previews the next group.*

**Optional droplet detection.** An experimental neural network can place cells for you. The separate analysis in step 3 determines freeze frames.

Mark and select a few representative droplets, click the **star tool** beside **Edit Cell**, then choose **Detect Droplets (Current Frame)**. Icescopy adds a cell for each similar droplet in the current frame and skips droplets that already have one. Review the new circles, fix any mistakes, or undo the whole batch.

![Two selected examples guide droplet detection; the app adds fourteen cells with normal red outlines and reports the model version and counts](resources/readme/2026-10-01-workflow/droplet-selection.png)

*Texas A&M University (TAMU), droplet stage. The two blue circles guided detection of the fourteen red circles. (Manually drawn and automatically detected cells use the same colors. Blue indicates selection.)*

The bundled model, **General droplets 1.0.0**, is built on MobileNetV3-Small (pretrained on ImageNet) and runs on the CPU, with no GPU or extra software. To use another model, choose **Preferences → ML → Browse…** and load a `.icescopy-model` file.

<img src="resources/readme/2026-10-01/ml-model.png" alt="ML preferences with a single model chooser, Browse button, and model name and version" width="680">

To fit the model to your instrument and lighting, keep training it or train your own with the [training notebook](auto_cell_ml/train_and_evaluate.ipynb) and the [machine learning module](auto_cell_ml/README.md).

If droplets or the image shift during a recording, cell circles may no longer line up with the droplets in later frames. Add **keyframes** at those frames and correct the cell positions; Icescopy adjusts the cells between keyframes. See [drawing and editing cells](wiki/Annotation-Workflow.md) and [droplet detection](wiki/Droplet-Detection.md).

### 2. Assign samples

Assign selected cells to a **Sample ID** in **Tool Options**, then enter details such as dilution and well volume in **Sample Catalog Manager**. Add your own sample fields, choose which appear in exports, or share a value across all samples.

![Cells with sample-colored labels and editable sample information](resources/readme/2026-10-01-workflow/sample-assignment.png)

*Colorado State University (CSU), Ice Spectrometer setup. Label colors distinguish sample groups; the sample details shown are illustrative.*

### 3. Automatically detect freeze frames

Choose **Analysis → Run Analysis** to measure all cells. To exclude setup or warming, first [set the analysis start and end markers](wiki/Analysis-and-Results.md#limit-analysis-with-start-and-end-markers) on the timeline.

Open **Analysis → Freeze Finding…** to choose a method and preview its settings on a selected cell.

| Method | What it measures | When to try it |
| --- | --- | --- |
| [Mean grayscale convolution](wiki/Analysis-and-Results.md#mean-grayscale-convolution) (default) | A step in the cell’s average brightness. Mark the filtered peak or the first confirmed crossing of a percentage of the total brightness change. | The droplet gets noticeably darker or brighter. |
| [Frame differencing (spatial SD)](wiki/Analysis-and-Results.md#frame-differencing-spatial-sd) | The spatial standard deviation (SD) of pixel changes relative to preceding frames. | Some parts of the droplet brighten while others darken, leaving only a small change in the average. |

### 4. Review and refine freezing

Select a cell and choose **Show Three Images**. Drag the yellow marker on the plot or click a thumbnail to compare the previous, current and next frames. Check for movement and lighting changes before accepting a detection.

![Cell 36 in frames 26, 27 and 28 above the Freeze Finding plot. The yellow thumbnail label marks frame 27.](resources/readme/2026-12-18-freeze-finding/linked-frames.png)

*NC State cold stage, [Petters and Yadav (2023)](https://doi.org/10.5281/zenodo.7765097). Automatic grayscale refinement recorded frame 28. Frame differencing proposes 27, when the bright region near the bottom of the droplet changes. In the thumbnails, blue means darker and red means brighter than the preceding average. [Example data and settings](resources/readme/2026-12-18-freeze-finding/README.md)*

**Proposed** shows what the current settings would detect for the selection. **Recorded** stays unchanged until you run the analysis. Choose **Run on selected** to update only those cells or **Run all** to update every cell. Set defaults in **Preferences → Analysis**. See [how to tune and compare detections](wiki/Analysis-and-Results.md#review-and-tune-freeze-detection).

You can also **modify individual freeze events**. Select a cell and edit **Freeze Frame** in **Tool Options**, or use the timeline flag to add or remove an event at the current frame. Make manual corrections **after tuning** because a rerun replaces them for the affected cells.

### 5. Add temperature and export

Use **Analysis → Import Temperature Data** to match freeze events with CSV or supported instrument records. Repeated cooling cycles are supported. Counts remain separate for each sample and blank; apply blank correction in INP analysis. See [supported temperature imports](wiki/Temperature-Import.md).

Save a `.icescopy` session to resume later. **File → Output Results** exports brightness measurements, freeze events, or temperature-based counts with sample information. Keep the original images or videos: the session refers to them.

See [saving and exporting](wiki/Sessions-Export-and-Preferences.md) for session files and CSV outputs.

### 6. Calculate INP concentrations

Choose the INP-toolkit executable in **Preferences → INP toolkit client**, test the connection, and save. Open **Analysis → INP Analysis…** to use the current Freeze Count Timeseries.

Group samples and dilutions, mark water controls as **water blank** in the Sample Catalog, and enable blank correction. Choose **maximum likelihood estimation (MLE)** ([technical note with derivations](https://github.com/bochens/inptk/blob/main/docs/mle_technical_note.md)) or **Average** to combine dilutions. Calculate concentrations in suspension, sampled air, or dry soil using the sample metadata.

Compare freezing counts, frozen fractions, and concentrations in the interactive plot. The combined concentration is black; individual blank-corrected dilutions use their sample colors. Shading shows uncertainty. Adjust each dilution's temperature limits using the plot or table, then choose **Calculate**. **Auto range** can suggest limits for Average.

![MLE air concentrations for untreated M1, with five individual dilutions and the combined curve](resources/readme/2026-12-18-inp/m1-mle-air-concentration.png)

*Icescopy 2.7.0 with INP-toolkit 0.4.6. The black curve combines five dilutions of untreated M1 with water-blank correction. The green labels below the plot mark the selected sample’s temperature limits.*

Save the `.icescopy` session to retain the analysis. Export combined and individual concentrations as CSVs with uncertainty bounds, export frozen fractions, or save a native `.inptk` session. The export menu also offers the toolkit’s full concentration CSV. See the [INP analysis guide](wiki/INP-Analysis.md) for grouping, blank correction, temperature limits, and exports, and [INP-toolkit](https://github.com/bochens/inptk) for calculation methods.

## Developer setup

With conda installed, clone this repository and run these commands from its folder:

```bash
conda env create -f environment.yml
conda activate icescopy-dev
icescopy
```

See [running from source](wiki/Installation-and-Setup.md#run-from-source) for other environments, checks, and packaging.

## Citation

If you use Icescopy in your research, please cite:

Chen, B. (2026). *Icescopy* (Version 2.0.0) [Computer software]. Zenodo. [doi:10.5281/zenodo.19673845](https://doi.org/10.5281/zenodo.19673845)

For help, bug reports, or requests for another temperature-file format, [open a GitHub issue](https://github.com/bochens/Icescopy/issues).
