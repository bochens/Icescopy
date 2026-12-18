# Icescopy 2.7.0

## Freeze finding

Open **Analysis → Freeze Finding** to compare recorded and proposed freeze frames on one plot. Select a cell to preview changes. Previewing leaves recorded events intact.

- **Mean grayscale convolution** remains the default. Keep **Automatic** onset refinement, choose **% of max change** to set the smallest qualifying brightness step near each peak, or choose **Off (peak)** to use the filtered peak directly.
- **Frame differencing (spatial SD)** detects changes within a circle, even when its mean brightness changes little. It measures the standard deviation of pixel changes relative to preceding frames. Blue shows darker areas and red shows brighter areas. Check the images for motion, lighting changes or melting before accepting a mark.
- Drag the yellow frame marker or click a thumbnail to inspect a frame. The yellow label follows the current frame. Drag the horizontal threshold line to adjust frame differencing.
- **Run on selected** replaces results for the selected cells and preserves other cells’ marks. **Run all** updates every cell. Sessions retain the method and settings used for each run, including different settings across cells.

A rerun replaces manual marks for the affected cells and clears temperature counts. Review the events and reimport temperatures before calculating concentrations.

## Download

[Download Icescopy 2.7.0 for Apple Silicon Macs](https://github.com/bochens/Icescopy/releases/download/v2.7.0/Icescopy-macos-arm64.zip). Save your work, quit Icescopy, unzip the download and replace **Icescopy.app** in Applications. This build is ad-hoc signed and has no Apple notarization. See [installation help](https://github.com/bochens/Icescopy/blob/main/wiki/Installation-and-Setup.md).

[Download Icescopy 2.7.0 for Windows x64](https://github.com/bochens/Icescopy/releases/download/v2.7.0/Icescopy-windows-installer.exe). Save your work, close Icescopy and run the installer. For INP concentration analysis, install [INP-toolkit 0.4.6](https://github.com/bochens/inptk/releases/tag/v0.4.6) separately.
