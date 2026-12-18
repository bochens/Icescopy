"""Capture the two detection methods using NC State CIF Experiment 1."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[3]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--frames", type=Path, required=True, help="Experiment 1 JPEG directory")
parser.add_argument("--destination", type=Path, required=True, help="New output directory")
args = parser.parse_args()
source = args.frames
output = args.destination
output.mkdir(parents=True, exist_ok=False)
temporary = tempfile.TemporaryDirectory(prefix="icescopy-figures-")
scratch = Path(temporary.name)
os.environ["ICESCOPY_CONFIG_DIR"] = str(scratch / "config")
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from Icescopy import IceScopy
from icescopy_cell_items import CellSnapshot

app = QApplication(["Icescopy"])
app.setApplicationName("Icescopy Documentation")
app.setOrganizationName("Icescopy")
for method in ("critical", "warning", "information", "question"):
    patch.object(QMessageBox, method, side_effect=AssertionError("Unexpected dialog " + method)).start()


def settle():
    app.processEvents()
    QTest.qWait(150)
    app.processEvents()


def capture(widget, name):
    settle()
    p = widget.grab()
    if not p.save(str(output / name)):
        raise OSError(name)


def run():
    # Number the excerpt from zero, as in the Icescopy viewer.
    paths = []
    for index, number in enumerate(range(446, 546)):
        (original,) = source.glob(f"pic_{number:04d}_*.jpg")
        path = scratch / f"Frame_{index:03d}.jpg"
        path.symlink_to(original.resolve())
        paths.append(str(path))

    window = IceScopy()
    window.setAttribute(Qt.WA_DontShowOnScreen)
    window.resize(1100, 816)
    window.session_active = True
    window.load_aux(paths)
    for dock in (window.image_list_dock, window.tool_options_dock, window.sample_catalog_dock,
                 window.cells_dock, window.results_tables_dock, window.console_dock):
        dock.hide()
    window.pen_width = 2
    window.circle_label_font_size = 15
    window.timeseries_line_width = 3.5
    window.timeseries_convolution_line_width = 2.8
    window.show()
    settle()

    with zipfile.ZipFile(ROOT / "auto_cell_ml/examples/real/train/05-CIF/labels.icescopy") as archive:
        labels = json.loads(archive.read("session.json"))["cell_items"]
    cells = []
    cell = 36
    for label in labels:
        x, y = label["circle_pixel_positions"]
        key = label["cell_id"]
        window.ensure_cell_record(key)
        cells.append(CellSnapshot(window.image_pixel_to_scene_coordinates(x, y),
                                  label["circle_sizes"], (x, y), key))
    window.keyframe_list = [0]
    window.keyframe_cell_items_dict = {0: cells}
    window.next_cell_id = 1 + max(c.cell_id for c in cells)
    window.interpolate_and_displayMarkedRegions(0)
    window.apply_cursor_tool_ui()
    window.show_freeze_finding()
    panel = window.finder_panel
    preview = panel.finder_preview
    dock = window.grayscale_plot_dock
    settle()
    panel.freeze_method_field.set_method("grayscale")
    panel.run_button.click()
    window.worker.wait()
    settle()
    window.set_viewer_image_count(3)
    window.reselect_cell_ids([cell])
    window.cancel_cell_list_navigation()
    window.tool_options_dock.hide()
    window.results_tables_dock.hide()
    window.resize(1100, 816)
    window.resizeDocks([dock], [383], Qt.Vertical)
    settle()
    window.zoom_textbox.setText("250")
    window.updateZoomLevel()
    window.center_on_cell_selection()
    settle()
    # Record Automatic first. Changing controls below only updates the proposal.
    assert preview.recorded_frames == {28} and preview.events == [28]
    panel.set_onset_mode("relative")
    panel.onset_percent_field.setValue(25)
    preview.zoom.setChecked(True)
    preview.request_frame(27)
    settle()
    assert preview.current_frame == 27 and preview.recorded_frames == {28} and preview.events == [27]
    capture(dock, "mean-grayscale.png")
    panel.freeze_method_field.set_method("optical")
    settle()
    deadline = time.monotonic() + 180
    while panel.preview_job is not None or panel.preview_timer.isActive():
        if time.monotonic() > deadline:
            panel.cancel_previews()
            if panel.preview_job is not None:
                panel.preview_job.wait()
            raise TimeoutError("Preparing the cell preview")
        time.sleep(0.08)
        app.processEvents()
    settle()
    preview.request_frame(27)
    window.center_on_cell_selection()
    settle()
    assert preview.current_frame == 27 and preview.recorded_frames == {28} and preview.events == [27]
    assert preview.images is not None and preview.tile_count > 0
    print("Cell 36, spatial SD at frames 26–29", preview.scores[26:30])
    capture(dock, "frame-differences.png")
    capture(window, "linked-frames.png")
    window.hide()
    app.exit(0)


def failure(exc_type, value, tb):
    sys.__excepthook__(exc_type, value, tb)
    app.exit(1)


sys.excepthook = failure
QTimer.singleShot(100, run)
sys.exit(app.exec())
