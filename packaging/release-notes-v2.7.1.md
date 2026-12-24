# Icescopy 2.7.1

## Choose when to mark a freeze

Open **Analysis → Freeze Finding** and select **Mean grayscale convolution**. Both timing choices use the same convolution peak.

- **Peak** marks the filtered peak directly. This is the default for new analyses.
- **% of total brightness change** marks the first frame that crosses the chosen level and stays across it in the next frame. The percentage starts at **25%**. For example, a drop from 180 to 140 crosses 25% at 170.

**Baseline (frames)** sets the range used to measure the median brightness before and after the peak. The default is **15–25 frames** on each side. Choose ranges where the brightness is steady. Detection works without timestamps.

Select one cell to preview changes. The dotted horizontal lines show the liquid and frozen levels. The dashed line shows the threshold. Read all three values below the plot.

Opening an older session preserves its settings and reviewed marks. **Automatic** and **% of max change** are retired from the menu. Check the preview before choosing **Run on selected** or **Run all**, since rerunning can replace manual marks for those cells.

## Downloads

- [Apple Silicon Mac](https://github.com/bochens/Icescopy/releases/download/v2.7.1/Icescopy-macos-arm64.zip) — Includes the Qt 6.11.2 toolbar cursor fix. Quit Icescopy, unzip the download and replace the app in Applications. The app is ad-hoc signed and has no Apple notarization.
- [Windows x64](https://github.com/bochens/Icescopy/releases/download/v2.7.1/Icescopy-windows-installer.exe) — Close Icescopy and run the installer.

See [installation help](https://github.com/bochens/Icescopy/blob/v2.7.1/wiki/Installation-and-Setup.md). For INP concentration analysis, install [INP-toolkit 0.4.6](https://github.com/bochens/inptk/releases/tag/v0.4.6) separately.
