# Freeze Finding in Icescopy 2.7.0

These figures are direct macOS captures of the Icescopy window and its Freeze Finding panel. All three show Cell 36 at frame 27. The session contains 105 circles, with one selected.

| Figure | What to compare |
| --- | --- |
| [Linked frames](linked-frames.png) | The bright region near the bottom of the droplet changes between frames 26 and 27. By frame 28 the droplet is darker across most of the circle. |
| [Mean grayscale convolution](mean-grayscale.png) | Automatic refinement recorded 28. Setting **Minimum change** to 25% proposes 27. |
| [Frame differencing](frame-differences.png) | The spatial standard deviation rises from 0.54 at frame 26 to 32.64 at frame 27. Frames 27–29 exceed 0.80, so the first qualifying frame is 27. |

The two previews leave the recorded event unchanged. These frame numbers describe visible changes in the images. The exact time of ice nucleation remains uncertain.

## Source and reproduction

The images come from NC State's cold-stage example, Experiment 1 in [Petters and Yadav (2023), DropFreezingDetection.jl v0.2.0](https://doi.org/10.5281/zenodo.7765097). The source images retain their [GNU GPL v3 license](../../../auto_cell_ml/examples/licenses/NC-State-GPL-3.0.txt). The circle positions come from [Bo Chen's annotations](../../../auto_cell_ml/examples/README.md#nc-statecif-source-and-citation).

Use the [Experiment 1 directory](https://github.com/CIF-Cold-Stage/DropFreezingDetection.jl/tree/v0.2.0/exampledata/level%201/Experiment%201) from that release. The script reads files numbered 0446 through 0545. Icescopy numbers this excerpt from 0 through 99, so frame 27 corresponds to file 0473.

From the repository root in the Icescopy development environment on macOS, choose a new destination directory and run

```sh
python resources/readme/2026-12-18-freeze-finding/capture.py \
  --frames "/path/to/Experiment 1" \
  --destination /path/to/new-figures
```

The script uses temporary preferences and frame links. It runs the default analysis, checks the recorded and proposed frames, and captures the widgets at 250% viewer zoom with **Zoom to proposed frame** enabled.
