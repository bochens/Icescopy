from PySide6.QtWidgets import (
    QApplication,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QListWidget,
    QListWidgetItem,
    QStackedWidget,
    QWidget,
    QLabel,
    QSizePolicy,
    QGraphicsView,
    QDialog,
    QLineEdit,
    QPushButton,
    QComboBox,
    QDialogButtonBox,
    QCheckBox,
    QFrame,
    QColorDialog,
    QFileDialog,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QMessageBox,
    QAbstractItemView,
)
from PySide6.QtGui import QPainter, Qt, QTransform, QFont, QImage, QPixmap, QColor
from PySide6.QtCore import QThread, Signal, QTimer
from xml.etree.ElementTree import Element, SubElement, ElementTree, ParseError
import numpy as np
import cv2
import multiprocessing
import os
from pathlib import Path
import traceback
from time import perf_counter
from dataclasses import asdict


from icescopy_cell_items import CellCircle
from icescopy_frame_source import (
    DEFAULT_VIDEO_GRAYSCALE_MODE,
    ImageSequenceFrameSource,
    VIDEO_GRAYSCALE_MODE_LABELS,
    normalize_video_grayscale_mode,
)
from icescopy_freezfinder import (
    DEFAULT_BASELINE_START_FRAMES,
    DEFAULT_BASELINE_END_FRAMES,
    DEFAULT_CONVOLUTION_HALF_WINDOW_POINTS,
    DEFAULT_CONVOLUTION_RAMP_POINTS,
    DEFAULT_FREEZE_FINDER_PROMINENCE,
    DEFAULT_FREEZE_FINDER_HEAD_EXTEND_POINTS,
    DEFAULT_FREEZE_FINDER_TAIL_EXTEND_POINTS,
    DEFAULT_FREEZE_FINDER_WIDTH,
    DEFAULT_FREEZE_FINDER_DETECT_BRIGHTENING,
    DEFAULT_ONSET_MODE,
    DEFAULT_ONSET_PERCENT,
    DEFAULT_FREEZE_RESULT_HEADERS,
    build_freeze_output_path,
    compute_freeze_result_rows,
    write_freeze_results_csv,
)
from icescopy_image_edit import (
    apply_affine_to_point,
    apply_image_adjustments_to_uint8,
    build_rotated_crop_affine,
    crop_state_is_identity,
)
from icescopy_session_io import SORT_MODE_LABELS
from icescopy_cell import merge_selected_results
from icescopy_finder_panel import FinderFields
from icescopy_optical_onset import OpticalTracker, optical_event_indexes
from icescopy_paths import user_preferences_path, write_preferences_tree_atomic
from icescopy_save_access import is_save_access_error, prompt_save_access
from icescopy_version import __version__
from icescopy_stylesheet import IS_WINDOWS, window_size
from icescopy_viewer import LinkedGraphicsView
from icescopy_sample_metadata import (
    CUSTOM_SAMPLE_METADATA_FIELD_TYPES,
    FIXED_SAMPLE_METADATA_KEYS,
    SampleMetadataSchemaError,
    append_sample_metadata_schema_xml,
    default_sample_metadata_schema,
    dropped_sample_metadata_keys,
    normalize_sample_metadata_schema,
    sample_metadata_schema_from_payload,
)

from icescopy_preferences import DEFAULT_PREFERENCE_VALUES, DEFAULT_VISUAL_COLORS


PLOT_PALETTE_LABELS = {
    "bright": "Bright",
    "okabe_ito": "Colorblind Safe",
    "muted": "Muted",
    "warm_cool": "Warm / Cool",
}

GRID_CELL_ID_DIRECTION_LABELS = {
    "left_to_right": "Left to Right",
    "top_to_bottom": "Top to Bottom",
}


module_dir = os.path.dirname(__file__)
resources_dir = os.path.join(module_dir, 'resources')
if not os.path.isdir(resources_dir):
    resources_dir = os.path.join(os.path.dirname(module_dir), 'resources')


def app_icon_path():
    """Return the app icon that matches the system appearance (dark or light)."""
    try:
        import darkdetect
        is_dark = bool(darkdetect.isDark())
    except Exception:
        is_dark = False
    dark_icon = os.path.join(resources_dir, "app_icons", "IcescopyApp-dark.png")
    if is_dark and os.path.isfile(dark_icon):
        return dark_icon
    return os.path.join(resources_dir, "app_icons", "IcescopyApp.png")


class ColorPreferenceButton(QPushButton):
    def __init__(self, color_value, parent=None):
        super().__init__(parent)
        self._color = self._parse_color(color_value)
        self.clicked.connect(self.choose_color)
        self.setMinimumWidth(220)
        self.setFixedHeight(24)
        self.refresh()

    def _parse_color(self, color_value):
        if isinstance(color_value, QColor):
            return QColor(color_value)
        try:
            red, green, blue, alpha = [int(part.strip()) for part in str(color_value).split(",")]
            return QColor(red, green, blue, alpha)
        except Exception:
            return QColor(255, 0, 0, 255)

    def refresh(self):
        color = self._color
        label = f"{color.red()}, {color.green()}, {color.blue()}, {color.alpha()}"
        self.setText(label)
        text_color = "#111111" if color.lightness() > 140 else "#ffffff"
        self.setStyleSheet(
            "QPushButton {"
            f"background-color: rgba({color.red()}, {color.green()}, {color.blue()}, {color.alpha()});"
            f"color: {text_color};"
            "border: 1px solid rgba(0, 0, 0, 0.18);"
            "border-radius: 6px;"
            "padding: 2px 10px;"
            "min-height: 24px;"
            "max-height: 24px;"
            "text-align: left;"
            "}"
        )

    def choose_color(self):
        chosen = QColorDialog.getColor(self._color, self.parentWidget(), "Choose Color", QColorDialog.ShowAlphaChannel)
        if chosen.isValid():
            self._color = chosen
            self.refresh()

    def set_color_value(self, color_value):
        self._color = self._parse_color(color_value)
        self.refresh()

    def color_value(self):
        color = self._color
        return f"{color.red()},{color.green()},{color.blue()},{color.alpha()}"

class CustomGraphicsView(LinkedGraphicsView):
    def __init__(self, scene, main_window):
        super().__init__(scene)
        self.main_window = main_window
        self.selected_items = []
        self.preview_double_click_armed = False
        self.preview_double_click_timer = QTimer(self)
        self.preview_double_click_timer.setSingleShot(True)
        self.preview_double_click_timer.timeout.connect(self._clear_preview_double_click_arm)

        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)

    def _clear_preview_double_click_arm(self):
        self.preview_double_click_armed = False

    def wheelEvent(self, event):
        wheel_delta = event.angleDelta().y()
        if wheel_delta == 0:
            wheel_delta = event.pixelDelta().y()

        if self.main_window.is_pan_interaction_active():
            zoom_factor = 1.15
            if wheel_delta > 0 and self.transform().m11() < self.main_window.maximum_zoom:  # scroll up and not at max zoom
                self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
                self.scale(zoom_factor, zoom_factor)
            elif wheel_delta < 0 and self.transform().m11() >0.03:  # scroll down
                self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
                self.scale(1/zoom_factor, 1/zoom_factor)
            self.main_window.updateZoomTextbox()

            event.accept()

        elif self.main_window.tool_mode == 'select':
            # Handle circle size change here for select mode
            radius_step = float(getattr(self.main_window, "radius_wheel_step", 1.0))
            if wheel_delta > 0:  # scroll up
                self.main_window.circle_radius = min(self.main_window.circle_radius + radius_step, self.main_window.image_width)
            else:  # scroll down
                self.main_window.circle_radius = max(self.main_window.circle_radius - radius_step, 1)
            self.main_window.updateRadiusTextbox()
            if self.main_window.cell_controller.uses_grid_preview():
                self.main_window.update_grid_preview()
            self.main_window.sync_tool_options_panel()

            event.accept()
        elif self.main_window.cell_controller.uses_grid_preview():
            # Grid add and group edit share the same wheel vocabulary so users
            # do not have to learn two parameter-adjustment systems.
            if self.main_window.cell_controller.handle_wheel_adjustment(event, wheel_delta):
                return
        
        elif self.main_window.tool_mode in ['deselect','edit-choose']:
            pass # so no scrolling
        else:
            super().wheelEvent(event)
    
    def mousePressEvent(self, event):
        self.main_window.set_active_image_panel("viewer")
        self.setFocus()
        if self.main_window.is_pan_interaction_active():
            self.preview_double_click_armed = False
            self.selected_items = self.main_window.scene.selectedItems()
            super().mousePressEvent(event)
            return
        if (
            self.main_window.cell_controller.uses_grid_preview()
            and event.button() == Qt.RightButton
        ):
            if self.main_window.cell_controller.is_single_preview_mode():
                self.main_window.handle_circle_cancel_action()
            else:
                self.main_window.handle_grid_cancel_action()
            event.accept()
            return

        elif (
            self.main_window.cell_controller.uses_grid_preview()
            and self.main_window.grid_preview_floating
            and event.button() == Qt.LeftButton
        ):
            self.preview_double_click_armed = True
            self.preview_double_click_timer.start(QApplication.doubleClickInterval())
            self.main_window.update_grid_preview_from_scene_pos(self.mapToScene(event.pos()), pin=True)

        super().mousePressEvent(event)

    def focusInEvent(self, event):
        self.main_window.set_active_image_panel("viewer")
        super().focusInEvent(event)

    def mouseMoveEvent(self, event):
        if (
            self.main_window.cell_controller.uses_grid_preview()
            and not self.main_window.is_pan_interaction_active()
        ):
            self.main_window.update_grid_preview_from_scene_pos(self.mapToScene(event.pos()))
        super().mouseMoveEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.main_window.set_active_image_panel("viewer")
        self.setFocus()
        if self.main_window.is_pan_interaction_active():
            self.preview_double_click_armed = False
            super().mouseDoubleClickEvent(event)
            return
        if (
            self.main_window.cell_controller.uses_grid_preview()
            and self.preview_double_click_armed
            and event.button() == Qt.LeftButton
        ):
            self.preview_double_click_timer.stop()
            self.main_window.update_grid_preview_from_scene_pos(self.mapToScene(event.pos()), pin=True)
            if self.main_window.cell_controller.is_single_preview_mode():
                self.main_window.handle_circle_apply_action()
            else:
                self.main_window.handle_grid_apply_action()
            self.preview_double_click_armed = False
            event.accept()
            return
        self.preview_double_click_armed = False
        super().mouseDoubleClickEvent(event)
        
    def mouseReleaseEvent(self, event):
        # Delete a circle upon clicking
        if self.main_window.tool_mode == 'deselect' and event.button() == Qt.LeftButton:
            before_state = self.main_window.capture_cell_state(include_analysis=True)
            # Find the item at the clicked position
            # Get the scene position
            scene_pos = self.mapToScene(event.pos())
    
            clicked_item = self.scene().itemAt(scene_pos, QTransform())
            if clicked_item and isinstance(clicked_item, CellCircle):
                removed_item = self.main_window.cell_controller.delete_cell_by_id(clicked_item.cell_id)
                clicked_item.pressed = False
                if removed_item is not None:
                    self.main_window.log(f"Delete cell {clicked_item.cell_id} at {clicked_item.circle_pixel_positions}")
                    self.main_window.push_cell_history("Delete Cells", before_state, include_analysis=True)

        elif self.main_window.tool_mode == 'edit-choose' and event.button() == Qt.LeftButton:
            selected_items = self.main_window.cell_controller.selected_scene_items()
            if selected_items:
                # Edit rubber-band selection should immediately behave like
                # "Cursor select, then click Edit".
                self.main_window.cell_controller.enter_edit_mode("edit-choose")

        super().mouseReleaseEvent(event)

        # Has to be below super event call
        # this is so pan does not affect item selection at all but also keep all the selected item selected
        if self.main_window.is_pan_interaction_active():

            for item in self.main_window.scene.selectedItems():
                item.setSelected(False)

            if self.selected_items: # is not an empty list
                for item in self.main_window.scene.items():
                    if item in self.selected_items:
                        item.setSelected(True)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if self.main_window.tool_mode == "cursor":
                self.main_window.delete_selected_cells()
            event.accept()
            return
        if (
            self.main_window.tool_mode == "image-edit"
            and self.main_window.is_image_edit_crop_active()
            and event.key() in (Qt.Key_Return, Qt.Key_Enter)
        ):
            self.main_window.trigger_image_edit_crop_apply_button()
            event.accept()
            return
        if self.main_window.cell_controller.uses_grid_preview() and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.main_window.confirm_active_preview()
            event.accept()
            return
        if self.main_window.cell_controller.uses_grid_preview() and event.key() == Qt.Key_Escape:
            self.main_window.handle_grid_cancel_action()
            event.accept()
            return
        if event.key() == Qt.Key_Left:
            if self.main_window.leftButton.isEnabled():
                self.main_window.decreaseSliderValue()
                self.main_window.key_press_button_highlight(self.main_window.leftButton)
            event.accept()
            return
        if event.key() == Qt.Key_Right:
            if self.main_window.rightButton.isEnabled():
                self.main_window.increaseSliderValue()
                self.main_window.key_press_button_highlight(self.main_window.rightButton)
            event.accept()
            return

        super().keyPressEvent(event)
    

class Image_analysis_thread(QThread):
    # Class Variables
    analysis_done = Signal(int, dict)  # Signal emitted when analysis is done
    analysis_failed = Signal(str, str)

    def __init__(
        self,
        filePath,
        imagePaths,
        imageNames,
        list_of_cell_items,
        image_edit_exposure=0.0,
        image_edit_contrast=0.0,
        image_edit_uniform_exposure_offsets=None,
        image_edit_crop_state=None,
        freeze_finder_width=DEFAULT_FREEZE_FINDER_WIDTH,
        freeze_finder_prominence=DEFAULT_FREEZE_FINDER_PROMINENCE,
        freeze_finder_head_extend_points=DEFAULT_FREEZE_FINDER_HEAD_EXTEND_POINTS,
        freeze_finder_tail_extend_points=DEFAULT_FREEZE_FINDER_TAIL_EXTEND_POINTS,
        convolution_half_window_points=DEFAULT_CONVOLUTION_HALF_WINDOW_POINTS,
        convolution_ramp_points=DEFAULT_CONVOLUTION_RAMP_POINTS,
        freeze_finder_detect_brightening=DEFAULT_FREEZE_FINDER_DETECT_BRIGHTENING,
        video_grayscale_mode=DEFAULT_VIDEO_GRAYSCALE_MODE,
        frame_source=None,
        analysis_frame_ranges=None,
        optical_settings=None,
        onset_mode=DEFAULT_ONSET_MODE,
        onset_percent=DEFAULT_ONSET_PERCENT,
        acquisition_times=None,
        cycle_ids=None,
        baseline_start_frames=DEFAULT_BASELINE_START_FRAMES,
        baseline_end_frames=DEFAULT_BASELINE_END_FRAMES,
    ):
        super().__init__()
        self.filePath   = filePath
        self.imagePaths = imagePaths
        self.imageNames = imageNames
        self.frame_source = frame_source or ImageSequenceFrameSource(self.imagePaths)
        # self.circle_pixel_positions = circle_pixel_positions
        # self.circle_sizes = circle_sizes

        self.list_of_cell_items = list_of_cell_items
        self.image_edit_exposure = float(image_edit_exposure)
        self.image_edit_contrast = float(image_edit_contrast)
        self.image_edit_uniform_exposure_offsets = dict(image_edit_uniform_exposure_offsets or {})
        self.image_edit_crop_state = dict(image_edit_crop_state or {})

        self.imageFolderPath = self.frame_source.source_path()
        self.freeze_finder_width = freeze_finder_width
        self.freeze_finder_prominence = freeze_finder_prominence
        self.freeze_finder_head_extend_points = freeze_finder_head_extend_points
        self.freeze_finder_tail_extend_points = freeze_finder_tail_extend_points
        self.convolution_half_window_points = convolution_half_window_points
        self.convolution_ramp_points = convolution_ramp_points
        self.freeze_finder_detect_brightening = bool(freeze_finder_detect_brightening)
        self.onset_mode = onset_mode
        self.onset_percent = onset_percent
        self.baseline_start_frames = baseline_start_frames
        self.baseline_end_frames = baseline_end_frames
        self.acquisition_times = acquisition_times
        self.cycle_ids = cycle_ids
        self.brightness_events = {}
        self.video_grayscale_mode = normalize_video_grayscale_mode(video_grayscale_mode)
        self.analysis_frame_ranges = list(analysis_frame_ranges or [])
        self.optical_settings = optical_settings
        self.previous_results = None
        self.preview_batch = None
        self.preview_only = False
        self.grayscale_result_headers = []
        self.grayscale_result_rows = []
        self.freeze_result_headers = list(DEFAULT_FREEZE_RESULT_HEADERS)
        self.freeze_result_rows = []
        self.freeze_output_path = build_freeze_output_path(self.filePath) if self.filePath else None
        self._circular_mask_cache = {}
        self._circular_grid_cache = {}
        self._roi_descriptor_cache = {}
        self.analysis_timing = {}
        self.analysis_error = None
        self.analysis_traceback = ""

    def run(self):
        self.analysis_error = None
        self.analysis_traceback = ""
        try:
            self._run_analysis()
            if self.previous_results is not None and not self.isInterruptionRequested():
                merge_selected_results(self, self.previous_results)
        except Exception as err:
            self.analysis_error = err
            self.analysis_traceback = traceback.format_exc()
            self.analysis_failed.emit(str(err), self.analysis_traceback)

    def _run_analysis(self):
        total_start = perf_counter()
        frame_count = int(self.frame_source.frame_count())
        analysis_frame_ranges = (
            list(self.analysis_frame_ranges)
            if self.analysis_frame_ranges
            else ([(0, frame_count - 1)] if frame_count > 0 else [])
        )
        timing = {
            "frame_count": frame_count,
            "source_kind": self.frame_source.source_kind(),
            "video_grayscale_mode": self.video_grayscale_mode,
            "analysis_frame_ranges": [list(frame_range) for frame_range in analysis_frame_ranges],
        }
        file_name_list = []
        frame_index_list = []
        gss_table = []
        circle_pixel_positions_table = []
        circle_radius_table = []
        ordered_cell_ids = []
        seen_cell_ids = set()

        setup_start = perf_counter()
        for frame_items in self.list_of_cell_items:
            for circle in frame_items:
                try:
                    cell_id = int(circle.cell_id)
                except (TypeError, ValueError):
                    continue
                if cell_id in seen_cell_ids:
                    continue
                seen_cell_ids.add(cell_id)
                ordered_cell_ids.append(cell_id)
        timing["setup_seconds"] = perf_counter() - setup_start
        optical = self.optical_settings
        self.analysis_finder = {
            "method": "optical" if optical is not None else "grayscale",
            "video_mode": self.video_grayscale_mode,
            "ranges": timing["analysis_frame_ranges"],
            "parameters": asdict(optical) if optical is not None else {
                "width": self.freeze_finder_width,
                "prominence": self.freeze_finder_prominence,
                "head_extend_points": self.freeze_finder_head_extend_points,
                "tail_extend_points": self.freeze_finder_tail_extend_points,
                "convolution_half_window_points": self.convolution_half_window_points,
                "convolution_ramp_points": self.convolution_ramp_points,
                "detect_brightening": self.freeze_finder_detect_brightening,
                "onset_mode": self.onset_mode,
            },
        }
        if optical is None and self.onset_mode in ("relative", "total"):
            self.analysis_finder["parameters"]["onset_percent"] = self.onset_percent
        if optical is None and self.onset_mode == "total":
            self.analysis_finder["parameters"].update(
                baseline_start_frames=self.baseline_start_frames, baseline_end_frames=self.baseline_end_frames,
            )
            self.analysis_finder["brightness"] = self.brightness_events
        scores = []
        starts = {start for start, _ in analysis_frame_ranges}
        trackers = None
        timing["cell_count"] = int(len(ordered_cell_ids))
        batch = self.preview_batch
        if batch is not None:
            batch.prepare(frame_count, ordered_cell_ids)

        decoded_frame_iterator = iter(
            self.frame_source.iter_gray_arrays(
                grayscale_mode=self.video_grayscale_mode,
                frame_ranges=analysis_frame_ranges,
            )
        )
        decode_seconds = 0.0
        frame_prepare_seconds = 0.0
        grayscale_mean_seconds = 0.0
        table_append_seconds = 0.0
        progress_emit_seconds = 0.0
        frames_analyzed = 0
        while True:
            if self.isInterruptionRequested():
                return
            decode_start = perf_counter()
            try:
                i, image_gray = next(decoded_frame_iterator)
            except StopIteration:
                decode_seconds += perf_counter() - decode_start
                break
            decode_seconds += perf_counter() - decode_start
            if i >= frame_count:
                break

            frame_prepare_start = perf_counter()
            file_name = self.frame_source.frame_name(i)
            frame_items = self.list_of_cell_items[i] if i < len(self.list_of_cell_items) else []
            frame_item_by_id = {}
            for circle in frame_items:
                try:
                    cell_id = int(circle.cell_id)
                except (TypeError, ValueError):
                    continue
                frame_item_by_id[cell_id] = circle
            ordered_frame_items = [frame_item_by_id.get(cell_id) for cell_id in ordered_cell_ids]
            circle_pixel_positions = [
                item.circle_pixel_positions if item is not None else (float("nan"), float("nan"))
                for item in ordered_frame_items
            ]
            circle_sizes = [
                float(item.circle_sizes) if item is not None else float("nan")
                for item in ordered_frame_items
            ]
            frame_prepare_seconds += perf_counter() - frame_prepare_start

            grayscale_mean_start = perf_counter()
            score_row = None
            if optical is not None:
                if trackers is None or i in starts:
                    trackers = [
                        OpticalTracker(optical, batch.images[f"cell_{cell_id}"].add if batch else None)
                        for cell_id in ordered_cell_ids
                    ]
                score_row = np.full(len(ordered_cell_ids), np.nan)
                if not self.preview_only:
                    scores.append(score_row)
            gss_list = self.gray_scale_mean_from_array(
                i, image_gray, circle_pixel_positions, circle_sizes, trackers, score_row
            )
            grayscale_mean_seconds += perf_counter() - grayscale_mean_start
            if batch is not None:
                batch.means[i] = gss_list
                if optical is not None:
                    batch.scores[i] = score_row
            if self.preview_only:
                continue

            table_append_start = perf_counter()
            file_name_list.append(file_name)
            frame_index_list.append(int(i))
            gss_table.append(gss_list)
            circle_pixel_positions_table.append(circle_pixel_positions)
            circle_radius_table.append(circle_sizes)
            table_append_seconds += perf_counter() - table_append_start
            frames_analyzed += 1

            # Emit a signal to update the UI, if needed
            progress_emit_start = perf_counter()
            self.analysis_done.emit(i, {'file_name': file_name, 'gss_list': gss_list})
            progress_emit_seconds += perf_counter() - progress_emit_start

        if self.preview_only:
            return
        timing.update(
            {
                "frames_analyzed": int(frames_analyzed),
                "decode_gray_seconds": float(decode_seconds),
                "frame_prepare_seconds": float(frame_prepare_seconds),
                "grayscale_mean_seconds": float(grayscale_mean_seconds),
                "table_append_seconds": float(table_append_seconds),
                "progress_emit_seconds": float(progress_emit_seconds),
            }
        )

        result_build_start = perf_counter()
        self.grayscale_result_headers = ['file_name']
        for cell_id in ordered_cell_ids:
            self.grayscale_result_headers.extend([
                f'cell_{cell_id}_grayscale',
                f'cell_{cell_id}_circle_x',
                f'cell_{cell_id}_circle_y',
                f'cell_{cell_id}_circle_radius',
            ])
        if optical is not None:
            self.grayscale_result_headers.extend(f'cell_{cell_id}_spatial_sd' for cell_id in ordered_cell_ids)

        analyzed_position_by_frame = {
            int(frame_index): position
            for position, frame_index in enumerate(frame_index_list)
        }
        self.grayscale_result_rows = []
        for frame_index in range(frame_count):
            analyzed_position = analyzed_position_by_frame.get(int(frame_index))
            row = [
                str(self.frame_source.frame_name(frame_index)),
            ]
            if analyzed_position is None:
                for _cell_id in ordered_cell_ids:
                    row.extend(["nan", "nan", "nan", "nan"])
            else:
                for j in range(len(gss_table[analyzed_position])):
                    row.extend([
                        str(gss_table[analyzed_position][j]),
                        str(circle_pixel_positions_table[analyzed_position][j][0]),
                        str(circle_pixel_positions_table[analyzed_position][j][1]),
                        str(circle_radius_table[analyzed_position][j]),
                    ])
            if optical is not None:
                if analyzed_position is None:
                    row.extend(["nan"] * len(ordered_cell_ids))
                else:
                    row.extend(str(float(value)) for value in scores[analyzed_position])
            self.grayscale_result_rows.append(row)
        timing["result_build_seconds"] = perf_counter() - result_build_start

        # Auto analysis keeps its outputs in memory. A real CSV is only written
        # when an explicit path is supplied for an external workflow.
        file_write_start = perf_counter()
        if self.filePath:
            with open(self.filePath, 'w') as the_file:
                the_file.write(self.imageFolderPath)
                the_file.write("\n")
                the_file.write(",".join(self.grayscale_result_headers))
                the_file.write("\n")
                for row in self.grayscale_result_rows:
                    the_file.write(",".join(str(value) for value in row))
                    the_file.write("\n")
        timing["file_write_seconds"] = perf_counter() - file_write_start

        image_grayscale_data = np.array(gss_table, dtype=float)
        freeze_finder_start = perf_counter()
        self.freeze_result_rows = []
        if len(file_name_list) > 0:
            frame_positions = {
                int(frame_index): position
                for position, frame_index in enumerate(frame_index_list)
            }
            for range_start, range_end in analysis_frame_ranges:
                positions = [
                    frame_positions[frame_index]
                    for frame_index in range(int(range_start), int(range_end) + 1)
                    if frame_index in frame_positions
                ]
                if not positions:
                    continue
                first_position = min(positions)
                last_position = max(positions)
                if optical is not None:
                    for column, cell_id in enumerate(ordered_cell_ids):
                        values = (scores[pos][column] for pos in positions)
                        for onset in optical_event_indexes(values, optical):
                            pos = positions[onset]
                            self.freeze_result_rows.append([
                                f"cell_{cell_id}", str(frame_index_list[pos]), file_name_list[pos],
                            ])
                    continue
                indexes = frame_index_list[first_position:last_position + 1]
                segment_rows, _ = compute_freeze_result_rows(
                    file_name_list[first_position:last_position + 1],
                    None if self.acquisition_times is None else np.asarray(self.acquisition_times)[indexes],
                    image_grayscale_data[first_position:last_position + 1],
                    **self.analysis_finder["parameters"],
                    cell_ids=ordered_cell_ids,
                    frame_indexes=indexes,
                    cycle_ids=None if self.cycle_ids is None else [self.cycle_ids[i] for i in indexes],
                    brightness_events=self.analysis_finder.get("brightness"),
                )
                self.freeze_result_rows.extend(segment_rows)
        timing["freeze_finder_seconds"] = perf_counter() - freeze_finder_start
        freeze_write_start = perf_counter()
        if self.freeze_output_path:
            write_freeze_results_csv(self.freeze_output_path, self.freeze_result_headers, self.freeze_result_rows)
        timing["freeze_write_seconds"] = perf_counter() - freeze_write_start
        timing["total_worker_seconds"] = perf_counter() - total_start
        self.analysis_timing = timing

    def gray_scale_mean(self, frame_index, circle_pixel_positions, circle_sizes):
        image_gray = self.frame_source.get_gray_array(frame_index)
        return self.gray_scale_mean_from_array(frame_index, image_gray, circle_pixel_positions, circle_sizes)

    def gray_scale_mean_from_array(
        self, frame_index, image_gray, circle_pixel_positions, circle_sizes, trackers=None, score_row=None
    ):
        frame_key = self.frame_source.frame_key(frame_index)
        if image_gray is None:
            raise Exception(f"Unable to read frame: {frame_index}")
        raw_height, raw_width = image_gray.shape[:2]
        crop_is_identity = crop_state_is_identity(raw_width, raw_height, self.image_edit_crop_state)
        crop_matrix = None
        if not crop_is_identity:
            _crop_state, crop_matrix, _output_size = build_rotated_crop_affine(
                raw_width,
                raw_height,
                self.image_edit_crop_state or {},
            )
        try:
            effective_exposure = float(self.image_edit_exposure) + float(self.image_edit_uniform_exposure_offsets.get(str(frame_key), 0.0))
        except (TypeError, ValueError):
            effective_exposure = float(self.image_edit_exposure)
        apply_adjustments = (
            not crop_is_identity
            or abs(float(effective_exposure)) >= 1e-9
            or abs(float(self.image_edit_contrast)) >= 1e-9
        )
        if apply_adjustments:
            image_gray = apply_image_adjustments_to_uint8(
                image_gray,
                effective_exposure,
                self.image_edit_contrast,
                crop_state=self.image_edit_crop_state or {},
                apply_crop=True,
            )

        gss_list = [] # gray scale sum table
        image_height, image_width = image_gray.shape[:2]
        for i in range(len(circle_pixel_positions)):
            x = float(circle_pixel_positions[i][0])
            y = float(circle_pixel_positions[i][1])
            if not crop_is_identity:
                x, y = apply_affine_to_point(crop_matrix, x, y)
            radius = float(circle_sizes[i])
            if np.isnan(x) or np.isnan(y) or np.isnan(radius) or radius <= 0:
                gss_list.append(float("nan"))
                continue

            roi_descriptor = self.get_cached_roi_descriptor(
                image_height,
                image_width,
                x,
                y,
                radius,
            )
            if roi_descriptor is None:
                gss_list.append(float("nan"))
                continue

            top, bottom, left, right, patch_mask = roi_descriptor
            image_patch = image_gray[top:bottom, left:right]
            gray_scale_mean = float(cv2.mean(image_patch, mask=patch_mask)[0])
            gss_list.append(gray_scale_mean)
            if trackers is not None:
                score_row[i] = trackers[i].measure(frame_index, image_gray, x, y, radius, roi_descriptor)
        
        return gss_list

    def get_cached_roi_descriptor(self, image_height, image_width, center_x, center_y, radius):
        image_height = int(image_height)
        image_width = int(image_width)
        center_x = float(center_x)
        center_y = float(center_y)
        radius = float(radius)
        descriptor_key = (
            image_height,
            image_width,
            round(center_x, 6),
            round(center_y, 6),
            round(radius, 6),
        )
        cached = self._roi_descriptor_cache.get(descriptor_key)
        if cached is not None:
            return cached

        left = max(0, int(np.floor(center_x - radius)))
        right = min(image_width, int(np.ceil(center_x + radius)) + 1)
        top = max(0, int(np.floor(center_y - radius)))
        bottom = min(image_height, int(np.ceil(center_y + radius)) + 1)
        if (left >= right) or (top >= bottom):
            self._roi_descriptor_cache[descriptor_key] = None
            return None

        patch_mask, mask_count = self.get_cached_circular_mask(
            bottom - top,
            right - left,
            center_x - left,
            center_y - top,
            radius,
        )
        if mask_count == 0:
            self._roi_descriptor_cache[descriptor_key] = None
            return None

        cached = (
            int(top),
            int(bottom),
            int(left),
            int(right),
            patch_mask,
        )
        self._roi_descriptor_cache[descriptor_key] = cached
        return cached

    def get_cached_circular_mask(self, height, width, center_x, center_y, radius):
        mask_key = (
            int(height),
            int(width),
            round(float(center_x), 6),
            round(float(center_y), 6),
            round(float(radius), 6),
        )
        cached = self._circular_mask_cache.get(mask_key)
        if cached is not None:
            return cached

        grid_key = (int(height), int(width))
        cached_grid = self._circular_grid_cache.get(grid_key)
        if cached_grid is None:
            cached_grid = np.ogrid[:height, :width]
            self._circular_grid_cache[grid_key] = cached_grid
        y_grid, x_grid = cached_grid
        patch_mask = ((x_grid - center_x) ** 2 + (y_grid - center_y) ** 2) <= (radius ** 2)
        cached = (patch_mask.astype(np.uint8), int(np.count_nonzero(patch_mask)))
        self._circular_mask_cache[mask_key] = cached
        return cached

class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("About Icescopy")
        self.setFixedSize(420, 540)

        layout = QVBoxLayout()
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        logo_label = QLabel()
        logo_image = QImage(app_icon_path())
        logo_label.setPixmap(QPixmap.fromImage(logo_image).scaledToWidth(132, Qt.SmoothTransformation))
        logo_label.setAlignment(Qt.AlignCenter)
        logo_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(logo_label)

        text_label = QLabel()
        text_label.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        text_label.setText(
            f"Icescopy {__version__}\nA tool for ice freezing array image analysis."
        )
        text_label.setFont(QFont("Arial", 12, QFont.Bold))
        text_label.setWordWrap(True)
        text_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(text_label)

        affiliation_label = QLabel()
        affiliation_label.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        affiliation_label.setText(
            "Developed by Bo Chen during research appointments at\n"
            "Texas A&M University (Ph.D.) and\n"
            "Colorado State University (Postdoctoral Researcher)."
        )
        affiliation_label.setFont(QFont("Arial", 10))
        affiliation_label.setWordWrap(True)
        affiliation_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(affiliation_label)

        disclaimer_label = QLabel()
        disclaimer_label.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        disclaimer_label.setText(
            "Institutional affiliations are listed for attribution only\n"
            "and do not imply institutional endorsement."
        )
        disclaimer_label.setFont(QFont("Arial", 9))
        disclaimer_label.setWordWrap(True)
        disclaimer_label.setStyleSheet("color: rgba(96, 96, 96, 255);")
        disclaimer_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(disclaimer_label)

        rights_label = QLabel()
        rights_label.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        rights_label.setText("Copyright \u00A9 2023-2026 Bo Chen")
        rights_label.setFont(QFont("Arial", 12))
        rights_label.setWordWrap(True)
        rights_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout.addWidget(rights_label)

        licenselabel = QLabel()
        licenselabel.setTextInteractionFlags(Qt.TextBrowserInteraction)  # Makes the label text clickable
        licenselabel.setText('Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the “Software”), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.')
        licenselabel.setWordWrap(True)
        licenselabel.setFont(QFont("Arial", 8))
        licenselabel.setStyleSheet("""color: rgba(127, 127, 127, 255);""")
        licenselabel.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        licenselabel.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)

        layout.addWidget(licenselabel)

        ok_button = QPushButton("OK")
        ok_button.clicked.connect(self.accept)
        layout.addWidget(ok_button)

        self.setLayout(layout)


class PreferencesDialog(QDialog, FinderFields):
    SAMPLE_FIELD_COLUMN_LABEL = 0
    SAMPLE_FIELD_COLUMN_KEY = 1
    SAMPLE_FIELD_COLUMN_TYPE = 2
    SAMPLE_FIELD_COLUMN_EXPORT = 3
    SAMPLE_FIELD_COLUMN_SAME_FOR_ALL = 4
    SAMPLE_FIELD_ORIGINAL_KEY_ROLE = Qt.UserRole
    SAMPLE_FIELD_REQUIRED_TYPES_ROLE = Qt.UserRole + 1
    SAMPLE_FIELD_FIXED_ROLE = Qt.UserRole + 2

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.main_window = main_window
        self.saved_preferences = self.load_saved_preferences()
        
        self.setWindowTitle("Preferences")
        if IS_WINDOWS:
            self.resize(*window_size(self.screen(), 860, 560))
            self.setMinimumWidth(min(self.width(), 780))
        else:
            self.resize(860, 560)
            self.setMinimumWidth(780)
        outer_layout = QVBoxLayout()
        outer_layout.setContentsMargins(16, 16, 16, 16)
        outer_layout.setSpacing(12)
        self.preferences_load_warning_label = QLabel(self.preference_load_warning)
        self.preferences_load_warning_label.setTextFormat(Qt.PlainText)
        self.preferences_load_warning_label.setWordWrap(True)
        self.preferences_load_warning_label.setVisible(bool(self.preference_load_warning))
        outer_layout.addWidget(self.preferences_load_warning_label)
        content_layout = QHBoxLayout()
        content_layout.setSpacing(16)
        self.preference_label_width = 190
        self.preference_field_width = 220
        self.preference_page_width = 640
        self.preference_help_width = self.preference_page_width - self.preference_label_width - 72

        self.default_circle_radius_field = self.make_double_spinbox(0.1, 100000.0, self.pref_value("DefaultCircleRadius"), 1)
        self.pen_width_field = self.make_double_spinbox(0.1, 100.0, self.pref_value("PenWidth"), 1)
        self.maximum_zoom_field = self.make_double_spinbox(0.1, 1000.0, self.pref_value("MaximumZoom"), 1)
        self.slider_maxzoom_pixel_interval_field = self.make_double_spinbox(1.0, 1000.0, self.pref_value("SliderMaxZoomPixelInterval"), 1)
        self.slider_tick_pixel_interval_field = self.make_double_spinbox(1.0, 1000.0, self.pref_value("SliderTickPixelInterval"), 1)
        self.undo_limit_field = self.make_spinbox(1, 1000, self.pref_value("UndoLimit"))
        self.sample_name_pattern_field = QLineEdit(str(self.pref_value("SampleNamePattern")))
        self.sample_metadata_schema_table = QTableWidget(0, 5)
        self.sample_metadata_schema_table.setHorizontalHeaderLabels(
            ["Label", "Key", "Type", "Export", "All"]
        )
        same_for_all_header = self.sample_metadata_schema_table.horizontalHeaderItem(
            self.SAMPLE_FIELD_COLUMN_SAME_FOR_ALL
        )
        if same_for_all_header is not None:
            same_for_all_header.setToolTip("Same for all samples")
        self.sample_metadata_schema_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.sample_metadata_schema_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.sample_metadata_schema_table.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.EditKeyPressed
            | QAbstractItemView.SelectedClicked
        )
        self.sample_metadata_schema_table.verticalHeader().setVisible(False)
        self.sample_metadata_schema_table.verticalHeader().setDefaultSectionSize(34)
        sample_metadata_header = self.sample_metadata_schema_table.horizontalHeader()
        sample_metadata_header.setStretchLastSection(False)
        for column in range(self.sample_metadata_schema_table.columnCount()):
            sample_metadata_header.setSectionResizeMode(column, QHeaderView.Stretch)
        self.sample_metadata_schema_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.sample_metadata_schema_table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.sample_metadata_schema_table.setMinimumWidth(0)
        self.sample_metadata_schema_table.setMaximumWidth(920)
        self.sample_metadata_schema_table.setWordWrap(False)
        self.sample_metadata_schema_table.setFixedHeight(300)
        self.sample_metadata_schema_table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.sample_metadata_schema_table.setAlternatingRowColors(True)
        # Session files can carry experiment-specific fields that differ from
        # the defaults for new sessions. Edit the same schema Save will apply.
        sample_schema = self.pref_value("SampleMetadataSchema")
        if getattr(self.main_window, "session_active", False):
            sample_schema = self.main_window.active_sample_metadata_schema()
        self.populate_sample_metadata_schema_table(sample_schema)
        self.sample_add_field_button = QPushButton("Add Field")
        self.sample_delete_field_button = QPushButton("Delete Field")
        self.sample_move_field_up_button = QPushButton("Move Up")
        self.sample_move_field_down_button = QPushButton("Move Down")
        self.sample_restore_default_fields_button = QPushButton("Restore Default Sample Fields")
        self.sample_add_field_button.clicked.connect(self.add_sample_metadata_field)
        self.sample_delete_field_button.clicked.connect(self.delete_sample_metadata_field)
        self.sample_move_field_up_button.clicked.connect(self.move_sample_metadata_field_up)
        self.sample_move_field_down_button.clicked.connect(self.move_sample_metadata_field_down)
        self.sample_restore_default_fields_button.clicked.connect(self.restore_default_sample_metadata_fields)
        self.sample_metadata_schema_table.itemSelectionChanged.connect(self.update_sample_metadata_field_buttons)
        self.update_sample_metadata_field_buttons()
        self.viewer_image_count_field = QComboBox()
        self.viewer_image_count_field.addItems(["1", "2", "3"])
        self.viewer_image_count_field.setMinimumContentsLength(10)
        self.viewer_image_count_field.setSizeAdjustPolicy(QComboBox.AdjustToContentsOnFirstShow)
        self.viewer_image_count_field.setCurrentText(str(self.pref_value("ViewerImageCount")))
        self.sort_mode_field = QComboBox()
        for value, label in SORT_MODE_LABELS.items():
            self.sort_mode_field.addItem(label, value)
        self.sort_mode_field.setCurrentIndex(max(0, self.sort_mode_field.findData(self.pref_value("SortMode"))))
        self.sort_mode_field.setMinimumContentsLength(20)
        self.sort_mode_field.setSizeAdjustPolicy(QComboBox.AdjustToContentsOnFirstShow)

        self.grid_rows_field = self.make_spinbox(1, 100, self.pref_value("GridRows"))
        self.grid_columns_field = self.make_spinbox(1, 100, self.pref_value("GridColumns"))
        self.grid_horizontal_pitch_field = self.make_double_spinbox(0.1, 100000.0, self.pref_value("GridHorizontalPitch"), 1)
        self.grid_vertical_pitch_field = self.make_double_spinbox(0.1, 100000.0, self.pref_value("GridVerticalPitch"), 1)
        self.grid_rotation_field = self.make_double_spinbox(-180.0, 180.0, self.pref_value("GridRotationDegrees"), 1)
        self.grid_cell_id_direction_field = QComboBox()
        for value, label in GRID_CELL_ID_DIRECTION_LABELS.items():
            self.grid_cell_id_direction_field.addItem(label, value)
        self.grid_cell_id_direction_field.setCurrentIndex(
            max(0, self.grid_cell_id_direction_field.findData(self.pref_value("GridCellIdDirection")))
        )
        self.radius_wheel_step_field = self.make_double_spinbox(0.1, 1000.0, self.pref_value("RadiusWheelStep"), 1)
        self.grid_pitch_wheel_step_field = self.make_double_spinbox(0.1, 1000.0, self.pref_value("GridPitchWheelStep"), 1)
        self.grid_tilt_wheel_step_field = self.make_double_spinbox(0.1, 90.0, self.pref_value("GridTiltWheelStep"), 1)
        self.create_finder_fields()
        self.video_grayscale_mode_field = QComboBox()
        for value, label in VIDEO_GRAYSCALE_MODE_LABELS.items():
            self.video_grayscale_mode_field.addItem(label, value)
        self.video_grayscale_mode_field.setCurrentIndex(
            max(0, self.video_grayscale_mode_field.findData(
                normalize_video_grayscale_mode(self.pref_value("VideoGrayscaleMode"))
            ))
        )
        self.temperature_cycle_warmup_hysteresis_c_field = self.make_double_spinbox(
            0.0,
            10.0,
            self.pref_value("TemperatureCycleWarmupHysteresisC"),
            2,
        )
        self.temperature_cycle_warmup_hysteresis_c_field.setSingleStep(0.01)
        self.temperature_import_stop_at_last_image_field = QCheckBox("Stop at the last loaded image")
        self.temperature_import_stop_at_last_image_field.setChecked(
            bool(self.pref_value("TemperatureImportStopAtLastImage")))
        self.temperature_import_leave_out_warming_field = QCheckBox("Leave out warming")
        self.temperature_import_leave_out_warming_field.setChecked(
            bool(self.pref_value("TemperatureImportLeaveOutWarming")))
        self.temperature_warming_tolerance_c_field = self.make_double_spinbox(
            0.0,
            10.0,
            self.pref_value("TemperatureWarmingToleranceC"),
            2,
        )
        self.temperature_warming_tolerance_c_field.setSingleStep(0.05)
        self.timeseries_palette_field = QComboBox()
        for value, label in PLOT_PALETTE_LABELS.items():
            self.timeseries_palette_field.addItem(label, value)
        self.timeseries_palette_field.setCurrentIndex(
            max(0, self.timeseries_palette_field.findData(self.pref_value("TimeseriesPalette")))
        )
        self.timeseries_line_width_field = self.make_double_spinbox(0.1, 20.0, self.pref_value("TimeseriesLineWidth"), 1)
        self.timeseries_convolution_line_width_field = self.make_double_spinbox(0.1, 20.0, self.pref_value("TimeseriesConvolutionLineWidth"), 1)
        self.timeseries_freeze_line_color_field = ColorPreferenceButton(self.pref_value("TimeseriesFreezeLineColor"), self)
        self.timeseries_freeze_line_width_field = self.make_double_spinbox(0.1, 20.0, self.pref_value("TimeseriesFreezeLineWidth"), 1)
        self.timeseries_current_frame_color_field = ColorPreferenceButton(self.pref_value("TimeseriesCurrentFrameColor"), self)
        self.timeseries_current_frame_line_width_field = self.make_double_spinbox(0.1, 20.0, self.pref_value("TimeseriesCurrentFrameLineWidth"), 1)
        self.preview_handle_size_field = self.make_double_spinbox(2.0, 100.0, self.pref_value("PreviewHandleSize"), 1)
        self.circle_label_font_size_field = self.make_double_spinbox(1.0, 200.0, self.pref_value("CircleLabelFontSize"), 1)
        self.circle_label_offset_x_field = self.make_double_spinbox(-500.0, 500.0, self.pref_value("CircleLabelOffsetX"), 1)
        self.circle_label_offset_y_field = self.make_double_spinbox(-500.0, 500.0, self.pref_value("CircleLabelOffsetY"), 1)
        self.circle_default_color_field = ColorPreferenceButton(self.pref_value("CircleDefaultColor"), self)
        self.circle_hover_color_field = ColorPreferenceButton(self.pref_value("CircleHoverColor"), self)
        self.circle_selected_color_field = ColorPreferenceButton(self.pref_value("CircleSelectedColor"), self)
        self.circle_edit_color_field = ColorPreferenceButton(self.pref_value("CircleEditColor"), self)
        self.circle_pressed_color_field = ColorPreferenceButton(self.pref_value("CirclePressedColor"), self)
        self.grid_preview_outline_color_field = ColorPreferenceButton(self.pref_value("GridPreviewOutlineColor"), self)
        self.grid_preview_fill_color_field = ColorPreferenceButton(self.pref_value("GridPreviewFillColor"), self)

        for widget in [
            self.default_circle_radius_field,
            self.pen_width_field,
            self.maximum_zoom_field,
            self.slider_maxzoom_pixel_interval_field,
            self.slider_tick_pixel_interval_field,
            self.undo_limit_field,
            self.sample_name_pattern_field,
            self.sort_mode_field,
            self.grid_rows_field,
            self.grid_columns_field,
            self.grid_horizontal_pitch_field,
            self.grid_vertical_pitch_field,
            self.grid_rotation_field,
            self.grid_cell_id_direction_field,
            self.radius_wheel_step_field,
            self.grid_pitch_wheel_step_field,
            self.grid_tilt_wheel_step_field,
            *self.optical_fields.values(),
            self.freeze_finder_width_field,
            self.freeze_finder_prominence_field,
            self.freeze_finder_head_extend_points_field,
            self.freeze_finder_tail_extend_points_field,
            self.convolution_half_window_points_field,
            self.convolution_ramp_points_field,
            self.brightness_change,
            self.onset_mode_field,
            self.onset_percent_field,
            self.baseline_start_field,
            self.baseline_end_field,
            self.video_grayscale_mode_field,
            self.temperature_cycle_warmup_hysteresis_c_field,
            self.temperature_import_stop_at_last_image_field,
            self.temperature_import_leave_out_warming_field,
            self.temperature_warming_tolerance_c_field,
            self.timeseries_palette_field,
            self.timeseries_line_width_field,
            self.timeseries_convolution_line_width_field,
            self.timeseries_freeze_line_color_field,
            self.timeseries_freeze_line_width_field,
            self.timeseries_current_frame_color_field,
            self.timeseries_current_frame_line_width_field,
            self.preview_handle_size_field,
            self.circle_label_font_size_field,
            self.circle_label_offset_x_field,
            self.circle_label_offset_y_field,
            self.circle_default_color_field,
            self.circle_hover_color_field,
            self.circle_selected_color_field,
            self.circle_edit_color_field,
            self.circle_pressed_color_field,
            self.grid_preview_outline_color_field,
            self.grid_preview_fill_color_field,
        ]:
            widget.setFixedWidth(self.preference_field_width)

        self.category_list = QListWidget()
        self.category_list.setFixedWidth(160)
        if IS_WINDOWS:
            self.category_list.setSpacing(3)
        self.category_list.addItems(["General", "Samples", "Viewer", "Drawing", "Analysis", "Timeseries", "Timeline", "ML", "INP toolkit client"])
        self.category_list.setCurrentRow(0)

        self.pages = QStackedWidget()
        self.pages.addWidget(self.build_general_page())
        self.pages.addWidget(self.build_samples_page())
        self.pages.addWidget(self.build_viewer_page())
        self.pages.addWidget(self.build_drawing_page())
        self.pages.addWidget(self.build_analysis_page())
        self.pages.addWidget(self.build_timeseries_page())
        self.pages.addWidget(self.build_timeline_page())
        self.pages.addWidget(self.build_ml_page())
        self.pages.addWidget(self.build_inptk_page())
        self.category_list.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.category_list.currentRowChanged.connect(self.reset_page_scroll_position)
        self.category_list.currentRowChanged.connect(self.refresh_ml_page)
        self.category_list.currentRowChanged.connect(self.refresh_inptk_columns)

        self.pages_scroll_area = QScrollArea()
        self.pages_scroll_area.setWidgetResizable(True)
        self.pages_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded if IS_WINDOWS else Qt.ScrollBarAlwaysOff)
        self.pages_scroll_area.setWidget(self.pages)

        content_layout.addWidget(self.category_list)
        content_layout.addWidget(self.pages_scroll_area, 1)

        button_box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.save_preferences)
        button_box.rejected.connect(self.reject)

        outer_layout.addLayout(content_layout)
        outer_layout.addWidget(button_box)
        self.setLayout(outer_layout)

    def load_saved_preferences(self):
        self.preference_load_warning = ""
        try:
            saved = self.main_window.load_preferences_from_xml()
            warnings = list(saved.get("_load_warnings", []))
            if warnings:
                self.preference_load_warning = (
                    "Some saved preferences were invalid and use defaults. Review them before saving.\n"
                    + "\n".join(warnings)
                )
        except (OSError, ParseError, TypeError, ValueError, OverflowError) as err:
            saved = {}
            self.preference_load_warning = (
                "Saved preferences could not be read. Defaults are shown. "
                "The saved file has not been changed. Review these values before saving.\n"
                f"{type(err).__name__}: {err}"
            )
        return saved

    def pref_value(self, key):
        return self.saved_preferences.get(key, DEFAULT_PREFERENCE_VALUES[key])

    def reset_page_scroll_position(self):
        if hasattr(self, "pages_scroll_area"):
            self.pages_scroll_area.verticalScrollBar().setValue(0)

    def make_help_label(self, text):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        label.setStyleSheet("color: palette(text);" if IS_WINDOWS else "color: rgba(110, 110, 110, 220);")
        label.setMaximumWidth(self.preference_help_width)
        return label

    def build_field_with_help(self, widget, help_text):
        container = QWidget()
        container.setMaximumWidth(self.preference_help_width)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        if isinstance(widget, QLabel):
            widget.setWordWrap(True)
            widget.setMaximumWidth(self.preference_help_width)
        layout.addWidget(widget, 0, Qt.AlignLeft)
        layout.addWidget(self.make_help_label(help_text))
        return container

    def build_info_group_box(self, title, paragraphs):
        section = QWidget()
        section.setMaximumWidth(self.preference_page_width)
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(6)

        title_label = QLabel(title, section)
        title_font = title_label.font()
        title_font.setBold(True)
        title_font.setPointSize(title_font.pointSize() + 1)
        title_label.setFont(title_font)
        title_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        section_layout.addWidget(title_label)

        body = QWidget(section)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(16, 0, 0, 0)
        layout.setSpacing(10)

        body_label = self.make_help_label("\n\n".join(paragraphs))
        body_label.setMaximumWidth(self.preference_page_width - 32)
        layout.addWidget(body_label)

        section_layout.addWidget(body)
        return section

    def build_group_box(self, title, rows):
        section = QWidget()
        section.setMaximumWidth(self.preference_page_width)
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(6)

        title_label = QLabel(title, section)
        title_font = title_label.font()
        title_font.setBold(True)
        title_font.setPointSize(title_font.pointSize() + 1)
        title_label.setFont(title_font)
        title_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        section_layout.addWidget(title_label)

        body = QWidget(section)
        form_layout = QFormLayout(body)
        form_layout.setLabelAlignment(Qt.AlignLeft)
        form_layout.setFormAlignment(Qt.AlignTop)
        form_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form_layout.setHorizontalSpacing(20)
        form_layout.setVerticalSpacing(12)
        form_layout.setContentsMargins(16, 0, 0, 0)

        for label_text, widget in rows:
            label = QLabel(label_text)
            label.setFixedWidth(self.preference_label_width)
            label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            form_layout.addRow(label, widget)

        section_layout.addWidget(body)
        return section

    def build_section_separator(self):
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Plain)
        line.setStyleSheet("color: rgba(0, 0, 0, 0.10);")
        line.setFixedHeight(1)
        return line

    def build_preferences_page(self, title, subtitle, groups):
        page = QWidget()
        outer_layout = QHBoxLayout(page)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        content_widget = QWidget(page)
        content_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout = QVBoxLayout(content_widget)
        layout.setContentsMargins(20, 16, 28, 16)
        layout.setSpacing(20)

        title_label = QLabel(title)
        title_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        title_font = title_label.font()
        title_font.setBold(True)
        title_font.setPointSize(title_font.pointSize() + 4)
        title_label.setFont(title_font)
        subtitle_label = QLabel(subtitle)
        subtitle_label.setWordWrap(True)
        subtitle_font = subtitle_label.font()
        subtitle_font.setPointSize(subtitle_font.pointSize())
        subtitle_label.setFont(subtitle_font)
        subtitle_label.setStyleSheet("color: palette(text);" if IS_WINDOWS else "color: rgba(95, 95, 95, 220);")
        subtitle_label.setAlignment(Qt.AlignLeft | Qt.AlignTop)

        layout.addWidget(title_label)
        layout.addWidget(subtitle_label)
        for group_index, (group_title, rows) in enumerate(groups):
            if group_index > 0:
                layout.addWidget(self.build_section_separator())
            layout.addWidget(self.build_group_box(group_title, rows))
        layout.addStretch(1)
        page.content_layout = layout
        outer_layout.addWidget(content_widget, 1)
        return page

    def build_general_page(self):
        return self.build_preferences_page(
            "General",
            "Control overall application behavior and how much session history is kept.",
            [
                ("Session", [
                    ("Undo History Limit", self.undo_limit_field),
                    ("Default Sort", self.sort_mode_field),
                ]),
            ],
        )

    def build_inptk_page(self):
        from icescopy_inptk_panel import InptkPreferencesWidget
        self.inptk_settings = InptkPreferencesWidget(str(self.pref_value("InptkExecutablePath") or ""))
        self.finished.connect(lambda _result: self.inptk_settings.client.shutdown())
        self.inptk_scale_field = QComboBox()
        self.inptk_scale_field.addItem('Logarithmic', True)
        self.inptk_scale_field.addItem('Linear', False)
        self.inptk_scale_field.setCurrentIndex(0 if self.pref_value('InptkLogConcentration') else 1)
        self.inptk_scale_field.setToolTip('Concentration only. Number and fraction frozen always use linear axes.')
        self.inptk_style_fields = {}
        self.inptk_columns = QListWidget()
        self.inptk_range_columns = QListWidget()
        for title, widget in (("Samples table", self.inptk_columns),
                              ("Temperature limits table", self.inptk_range_columns)):
            widget.setAccessibleName(title + " visible catalog fields")
            widget.setMaximumHeight(140)
            widget.setToolTip("Choose catalog columns for this table. Horizontal scrolling keeps columns readable. Calculation controls remain visible.")
        self.refresh_inptk_columns(8)
        groups = [("Table columns", [("Samples tab", self.inptk_columns),
                                    ("Combine tab\nTemperature limits", self.inptk_range_columns)])]
        for title, specs in (
            ('All INP plots', (
                ('InptkGridOpacity', 'Grid opacity (%)', 0, 40,
                 'Horizontal grid for number frozen, fraction frozen, and concentration. Set to 0 to hide it.'),
                ('InptkLegendFontSize', 'Legend text size (pt)', 8, 20,
                 'Legend text in every INP plot, measured in font points.'),
                ('InptkSampleLineWidth', 'Sample line width (px)', 1, 12,
                 'Sample and blank lines in count and fraction plots, and individual dilution lines in concentration plots. Width in pixels.'),
                ('InptkMarkerSize', 'Point size (px)', 0, 16,
                 'Point symbols in every INP plot. Size in pixels; set to 0 to hide them.'),
            )),
            ('Concentration plots', (
                ('InptkCombinedLineWidth', 'Group line width (px)', 1, 12,
                 'Concentration result for the selected group: the combined black curve, or the sole sample if the group has one member. Width in pixels.'),
                ('InptkOutsideOpacity', 'Outside-limit opacity (%)', 10, 80,
                 'Individual concentration curves and their uncertainty outside the sample\'s selected temperature limits. Lower values are more muted.'),
                ('InptkUncertaintyOpacity', 'Uncertainty opacity (%)', 5, 50,
                 'Confidence-limit shading for combined and individual concentrations. Controls opacity, not the calculated uncertainty; toggle visibility above the plot.'),
            )),
        ):
            rows = [('Concentration scale', self.inptk_scale_field)] if title == 'Concentration plots' else []
            for key, label, low, high, tooltip in specs:
                field = self.make_double_spinbox(low, high, self.pref_value(key), 1)
                field.setToolTip(tooltip)
                self.inptk_style_fields[key] = field
                rows.append((label, field))
            groups.append((title, rows))
        page = self.build_preferences_page(
            "INP toolkit client", "Connect a separately installed INP toolkit executable. These display settings apply only to INP Analysis, not Icescopy's brightness Timeseries plot. Calculations and exports are unchanged.",
            groups
        )
        page.content_layout.insertWidget(2, self.inptk_settings)
        return page

    def refresh_inptk_columns(self, index):
        if index != 8 or not hasattr(self, 'inptk_columns'): return
        try:
            schema, renames = self.collect_sample_metadata_schema()
        except (ValueError, SampleMetadataSchemaError):
            return  # Keep both lists while a catalog field is incomplete.
        for widget, preference in ((self.inptk_columns, 'InptkSampleColumns'),
                                   (self.inptk_range_columns, 'InptkRangeColumns')):
            selected = ({widget.item(i).data(Qt.UserRole) for i in range(widget.count())
                         if widget.item(i).checkState() == Qt.Checked} if widget.count()
                        else set(str(self.pref_value(preference)).split(',')))
            selected = {renames.get(key, key) for key in selected}
            widget.clear()
            for field in schema:
                item = QListWidgetItem(field['label'])
                item.setData(Qt.UserRole, field['key'])
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if field['key'] in selected or field['key'] == 'sample_name' else Qt.Unchecked)
                if field['key'] == 'sample_name':
                    item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
                    item.setToolTip("The sample identifier is always shown.")
                widget.addItem(item)

    def build_ml_page(self):
        path = str(self.pref_value("DropletModelPath") or "")
        self.droplet_model_field = QComboBox()
        self.droplet_model_field.addItem("Bundled model", "")
        self.droplet_model_field.setMinimumWidth(0)
        self.droplet_model_field.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.droplet_model_field.setMinimumContentsLength(18)
        if path:
            self.droplet_model_field.addItem(Path(path).name, path)
            self.droplet_model_field.setItemData(1, path, Qt.ToolTipRole)
            self.droplet_model_field.setCurrentIndex(1)
        self.droplet_model_browse_button = QPushButton("Browse...")
        self.droplet_model_browse_button.clicked.connect(self.browse_droplet_model)
        file_widget = QWidget()
        file_layout = QHBoxLayout(file_widget)
        file_layout.setContentsMargins(0, 0, 0, 0)
        file_layout.addWidget(self.droplet_model_field, 1)
        file_layout.addWidget(self.droplet_model_browse_button)
        file_widget.setMaximumWidth(self.preference_help_width)
        self.droplet_model_info_label = QLabel("Model file selected" if path else "Bundled model")
        self.droplet_model_info_label.setTextFormat(Qt.PlainText)
        self.droplet_model_info_label.setWordWrap(True)
        self.droplet_model_info_label.setMaximumWidth(self.preference_help_width)
        self.ml_page = self.build_preferences_page(
            "ML", "Choose the machine learning model used for droplet detection.",
            [("Droplet Detection", [("Model", file_widget),
                                   ("Name and Version", self.droplet_model_info_label)])],
        )
        help_label = self.make_help_label("Browse for a portable .icescopy-model file. Changes take effect after Save.")
        self.ml_page.content_layout.insertWidget(self.ml_page.content_layout.count() - 1, help_label)
        self.droplet_model_field.currentIndexChanged.connect(self.update_ml_model_choice)
        self.update_ml_model_choice()
        return self.ml_page

    def update_ml_model_choice(self):
        self.droplet_model_field.setToolTip(self.selected_droplet_model_path())
        if self.pages.currentWidget() is self.ml_page:
            self.refresh_ml_model_info()

    def refresh_ml_page(self, _row):
        if self.pages.currentWidget() is self.ml_page:
            self.refresh_ml_model_info()

    def selected_droplet_model_path(self):
        path = self.droplet_model_field.currentData() or ""
        return str(Path(path).expanduser().resolve()) if path else ""

    @staticmethod
    def read_droplet_model_config(path, *, validate=False):
        from icescopy_neural_detection import load_model
        config = load_model(path or None)
        if validate:
            from icescopy_neural_detection import validate_model
            validate_model(config)
        return config

    def show_droplet_model_info(self, config):
        self.droplet_model_info_label.setText(f"{config.name}\nVersion {config.version}")

    def refresh_ml_model_info(self):
        try:
            config = self.read_droplet_model_config(self.selected_droplet_model_path())
            self.show_droplet_model_info(config)
        except Exception as error:
            self.droplet_model_info_label.setText(f"Model unavailable: {error}")

    def browse_droplet_model(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, "Load Droplet Model", self.selected_droplet_model_path(),
            "Icescopy model (*.icescopy-model);;All files (*)",
        )
        if not path:
            return
        path = str(Path(path).expanduser().resolve())
        try:
            config = self.read_droplet_model_config(path, validate=True)
        except Exception as error:
            QMessageBox.warning(self, "Load Droplet Model", str(error))
            return
        self.droplet_model_field.blockSignals(True)
        if self.droplet_model_field.count() > 1:
            self.droplet_model_field.removeItem(1)
        self.droplet_model_field.addItem(Path(path).name, path)
        self.droplet_model_field.setItemData(1, path, Qt.ToolTipRole)
        self.droplet_model_field.setCurrentIndex(1)
        self.droplet_model_field.setToolTip(path)
        self.droplet_model_field.blockSignals(False)
        self.show_droplet_model_info(config)

    def build_sample_metadata_editor(self):
        section = QWidget()
        section.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(8)

        title_label = QLabel("Sample Metadata Fields", section)
        title_font = title_label.font()
        title_font.setBold(True)
        title_font.setPointSize(title_font.pointSize() + 1)
        title_label.setFont(title_font)
        title_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        section_layout.addWidget(title_label)

        body = QWidget(section)
        body.setMaximumWidth(960)
        body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(16, 0, 0, 0)
        body_layout.setSpacing(0)
        body_layout.addWidget(self.sample_metadata_schema_table)
        body_layout.addSpacing(8)

        button_row = QWidget(body)
        button_row.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        button_layout = QHBoxLayout(button_row)
        button_layout.setContentsMargins(0, 0, 0, 0)
        button_layout.setSpacing(8)
        for button in [
            self.sample_add_field_button,
            self.sample_delete_field_button,
            self.sample_move_field_up_button,
            self.sample_move_field_down_button,
        ]:
            button_layout.addWidget(button)
        button_row.setFixedSize(button_row.sizeHint())
        body_layout.addWidget(button_row, 0, Qt.AlignLeft)
        body_layout.addSpacing(8)
        body_layout.addWidget(self.sample_restore_default_fields_button, 0, Qt.AlignLeft)
        body_layout.addSpacing(8)
        help_label = self.make_help_label(
            "Fixed identity fields are always present. Custom keys must be lowercase snake_case. "
            "Exported fields appear as metadata rows in exported freeze count timeseries CSV files. "
            "Same-for-all fields copy one edited value to every sample in the catalog."
        )
        help_label.setMaximumWidth(self.sample_metadata_schema_table.maximumWidth())
        body_layout.addWidget(help_label)
        body.setFixedHeight(body_layout.sizeHint().height())

        section_layout.addWidget(body)
        section.setFixedHeight(section_layout.sizeHint().height())
        return section

    def build_samples_page(self):
        description = "Configure default sample names and metadata fields for new sessions."
        if getattr(self.main_window, "session_active", False):
            description = (
                "Sample fields apply to this session and become defaults for new sessions."
            )
        page = self.build_preferences_page(
            "Samples",
            description,
            [
                ("Naming", [
                    ("Sample Name Pattern", self.sample_name_pattern_field),
                ]),
            ],
        )
        insert_index = max(0, page.content_layout.count() - 1)
        page.content_layout.insertWidget(insert_index, self.build_section_separator())
        page.content_layout.insertWidget(insert_index + 1, self.build_sample_metadata_editor())
        return page

    def build_viewer_page(self):
        return self.build_preferences_page(
            "Viewer",
            "Adjust how many frames are visible and how the image viewer behaves.",
            [
                ("Display", [
                    ("Images Shown", self.viewer_image_count_field),
                    ("Maximum Zoom", self.maximum_zoom_field),
                ]),
            ],
        )

    def build_drawing_page(self):
        page = self.build_preferences_page(
            "Drawing",
            "Set circle defaults, grid cell defaults, wheel steps, and preview colors for ROI work.",
            [
                ("Circle Defaults", [
                    ("Default Circle Radius", self.default_circle_radius_field),
                    ("Radius Wheel Step", self.radius_wheel_step_field),
                ]),
                ("Grid Defaults", [
                    ("Default Rows", self.grid_rows_field),
                    ("Default Columns", self.grid_columns_field),
                    ("Default H Pitch", self.grid_horizontal_pitch_field),
                    ("Default V Pitch", self.grid_vertical_pitch_field),
                    ("Default Tilt", self.grid_rotation_field),
                    ("Cell ID Direction", self.grid_cell_id_direction_field),
                    ("Pitch Wheel Step", self.grid_pitch_wheel_step_field),
                    ("Tilt Wheel Step", self.grid_tilt_wheel_step_field),
                ]),
                ("Handles & Labels", [
                    ("Pen Width", self.pen_width_field),
                    ("Preview Handle Size", self.preview_handle_size_field),
                    ("Cell Number Font Size", self.circle_label_font_size_field),
                    ("Label X Offset", self.circle_label_offset_x_field),
                    ("Label Y Offset", self.circle_label_offset_y_field),
                ]),
                ("Colors", [
                    ("Circle Default", self.circle_default_color_field),
                    ("Circle Hover", self.circle_hover_color_field),
                    ("Circle Selected", self.circle_selected_color_field),
                    ("Circle Edit", self.circle_edit_color_field),
                    ("Circle Pressed", self.circle_pressed_color_field),
                    ("Grid Outline", self.grid_preview_outline_color_field),
                    ("Grid Fill", self.grid_preview_fill_color_field),
                ]),
            ],
        )
        reset_visual_button = QPushButton("Restore Visual Defaults", page)
        reset_visual_button.clicked.connect(self.restore_visual_defaults)
        page.content_layout.addWidget(reset_visual_button)
        return page

    def build_timeline_page(self):
        return self.build_preferences_page(
            "Timeline",
            "Tune slider density and navigation granularity for long image sequences.",
            [
                ("Slider", [
                    ("Slider Max Zoom Pixel Interval", self.slider_maxzoom_pixel_interval_field),
                    ("Slider Tick Pixel Interval", self.slider_tick_pixel_interval_field),
                ]),
            ],
        )

    def build_analysis_page(self):
        page = self.build_preferences_page(
            "Analysis",
            "Choose the default method and settings. To preview a cell, open Analysis → Freeze Finding.",
            [],
        )
        layout = page.content_layout
        layout.setSpacing(12)
        method_bar = QWidget()
        bar = QHBoxLayout(method_bar)
        bar.setContentsMargins(0, 4, 0, 0)
        title = QLabel("Default method")
        title.setBuddy(self.freeze_method_field)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        bar.addWidget(title)
        bar.addWidget(self.freeze_method_field)
        bar.addStretch()
        self.reset_finder_button = QPushButton("Restore factory values")
        self.reset_finder_button.clicked.connect(self.reset_finder_defaults)
        bar.addWidget(self.reset_finder_button)
        layout.insertWidget(2, method_bar)
        self.grayscale_group = self.build_grayscale_group()
        self.optical_group = self.build_optical_group()
        layout.insertWidget(3, self.grayscale_group)
        layout.insertWidget(4, self.optical_group)
        self.freeze_method_field.currentIndexChanged.connect(self.update_method_visibility)
        self.update_method_visibility()
        layout.insertWidget(5, self.build_section_separator())
        layout.insertWidget(6, self.build_group_box("Video Grayscale", [
            ("Video Grayscale Source", self.build_field_with_help(
                self.video_grayscale_mode_field,
                "Converted grayscale preserves the current behavior. Video luma plane can be faster for YUV video and falls back to converted grayscale when a usable luma plane is not available.",
            )),
        ]))
        layout.insertWidget(7, self.build_group_box("Temperature and cycles", [
            (
                "Cycle Warm-Up Hysteresis (°C)",
                self.build_field_with_help(
                    self.temperature_cycle_warmup_hysteresis_c_field,
                    "Extra warm-up required above the reset threshold before a new temperature cycle is created. Use this to ignore tiny threshold jitter such as 4.999 to 5.002 C.",
                ),
            ),
            (
                "Temperature Import Rows",
                self.build_field_with_help(
                    self.temperature_import_stop_at_last_image_field,
                    "Default for temperature imports: leave out records logged after the last loaded image, such as a picture taken after the stage warmed up.",
                ),
            ),
            (
                "",
                self.build_field_with_help(
                    self.temperature_import_leave_out_warming_field,
                    "Default for temperature imports: once a cycle is below 0 C, leave out readings warmer than its coldest reading so far plus the warming tolerance.",
                ),
            ),
            (
                "Warming Tolerance (°C)",
                self.build_field_with_help(
                    self.temperature_warming_tolerance_c_field,
                    "How far a reading may rise above the cycle's coldest reading before it counts as warming. Sensor jitter in CSU records stays below about 0.06 C.",
                ),
            ),
        ]))
        layout.insertWidget(3, self.method_hint)
        return page

    def build_timeseries_page(self):
        return self.build_preferences_page(
            "Timeseries",
            "Choose colors and line widths for the Freeze Finding results plot.",
            [
                ("Timeseries Appearance", [
                    ("Timeseries Palette", self.timeseries_palette_field),
                    ("Timeseries Line Width", self.timeseries_line_width_field),
                    ("Detection Line Width", self.timeseries_convolution_line_width_field),
                ]),
                ("Reference Lines", [
                    ("Freeze Event Color", self.timeseries_freeze_line_color_field),
                    ("Freeze Event Width", self.timeseries_freeze_line_width_field),
                    ("Current Frame Color", self.timeseries_current_frame_color_field),
                    ("Current Frame Width", self.timeseries_current_frame_line_width_field),
                ]),
            ],
        )

    def sample_metadata_default_required_types(self):
        return {
            field["key"]: tuple(field.get("required_for_sample_types", ()) or ())
            for field in default_sample_metadata_schema()
        }

    def sample_metadata_table_selected_row(self):
        indexes = self.sample_metadata_schema_table.selectionModel().selectedRows()
        if not indexes:
            return -1
        return int(indexes[0].row())

    def make_sample_metadata_table_item(self, text, *, editable=True, enabled=True, checkable=False, checked=False):
        item = QTableWidgetItem(str(text))
        flags = Qt.ItemIsSelectable
        if enabled:
            flags |= Qt.ItemIsEnabled
        if editable:
            flags |= Qt.ItemIsEditable
        if checkable:
            flags |= Qt.ItemIsUserCheckable
            item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
            item.setTextAlignment(Qt.AlignCenter)
        item.setFlags(flags)
        return item

    def populate_sample_metadata_schema_table(self, schema):
        normalized_schema = normalize_sample_metadata_schema(schema)
        self.sample_metadata_schema_table.setRowCount(0)
        for field in normalized_schema:
            self.append_sample_metadata_schema_row(field, original_key=field["key"])
        self.update_sample_metadata_field_buttons()

    def append_sample_metadata_schema_row(self, field, *, original_key=""):
        row = self.sample_metadata_schema_table.rowCount()
        self.sample_metadata_schema_table.insertRow(row)
        fixed = bool(field.get("fixed", False))
        key = str(field.get("key", ""))
        field_type = str(field.get("type", "text") or "text")

        label_item = self.make_sample_metadata_table_item(
            field.get("label", ""),
            editable=not fixed,
            enabled=True,
        )
        label_item.setData(self.SAMPLE_FIELD_ORIGINAL_KEY_ROLE, str(original_key or key))
        label_item.setData(
            self.SAMPLE_FIELD_REQUIRED_TYPES_ROLE,
            tuple(field.get("required_for_sample_types", ()) or ()),
        )
        label_item.setData(self.SAMPLE_FIELD_FIXED_ROLE, fixed)
        self.sample_metadata_schema_table.setItem(row, self.SAMPLE_FIELD_COLUMN_LABEL, label_item)

        key_item = self.make_sample_metadata_table_item(
            key,
            editable=not fixed,
            enabled=True,
        )
        key_item.setData(self.SAMPLE_FIELD_ORIGINAL_KEY_ROLE, str(original_key or key))
        key_item.setData(
            self.SAMPLE_FIELD_REQUIRED_TYPES_ROLE,
            tuple(field.get("required_for_sample_types", ()) or ()),
        )
        key_item.setData(self.SAMPLE_FIELD_FIXED_ROLE, fixed)
        self.sample_metadata_schema_table.setItem(row, self.SAMPLE_FIELD_COLUMN_KEY, key_item)

        if fixed:
            type_item = self.make_sample_metadata_table_item(field_type, editable=False, enabled=True)
            self.sample_metadata_schema_table.setItem(row, self.SAMPLE_FIELD_COLUMN_TYPE, type_item)
        else:
            type_combo = QComboBox(self.sample_metadata_schema_table)
            for type_name in CUSTOM_SAMPLE_METADATA_FIELD_TYPES:
                type_combo.addItem(type_name, type_name)
            type_combo.setCurrentIndex(max(0, type_combo.findData(field_type)))
            type_combo.setFixedHeight(28)
            type_widget = QWidget(self.sample_metadata_schema_table)
            type_layout = QHBoxLayout(type_widget)
            type_layout.setContentsMargins(6, 2, 6, 2)
            type_layout.setSpacing(0)
            type_layout.addWidget(type_combo)
            self.sample_metadata_schema_table.setCellWidget(row, self.SAMPLE_FIELD_COLUMN_TYPE, type_widget)

        export_item = self.make_sample_metadata_table_item(
            "",
            editable=False,
            enabled=not fixed,
            checkable=True,
            checked=bool(field.get("export", True)),
        )
        self.sample_metadata_schema_table.setItem(row, self.SAMPLE_FIELD_COLUMN_EXPORT, export_item)

        same_for_all_enabled = key != "sample_name"
        same_for_all_item = self.make_sample_metadata_table_item(
            "",
            editable=False,
            enabled=same_for_all_enabled,
            checkable=True,
            checked=bool(field.get("same_for_all", False)) and same_for_all_enabled,
        )
        self.sample_metadata_schema_table.setItem(
            row,
            self.SAMPLE_FIELD_COLUMN_SAME_FOR_ALL,
            same_for_all_item,
        )

    def next_custom_sample_metadata_key(self):
        existing_keys = set()
        for row in range(self.sample_metadata_schema_table.rowCount()):
            key_item = self.sample_metadata_schema_table.item(row, self.SAMPLE_FIELD_COLUMN_KEY)
            if key_item is not None:
                existing_keys.add(str(key_item.text() or "").strip())
        base_key = "custom_field"
        if base_key not in existing_keys:
            return base_key
        suffix = 2
        while f"{base_key}_{suffix}" in existing_keys:
            suffix += 1
        return f"{base_key}_{suffix}"

    def add_sample_metadata_field(self):
        key = self.next_custom_sample_metadata_key()
        self.append_sample_metadata_schema_row(
            {
                "key": key,
                "label": "Custom field",
                "type": "text",
                "fixed": False,
                "export": True,
                "same_for_all": False,
                "required_for_sample_types": (),
            },
            original_key="",
        )
        row = self.sample_metadata_schema_table.rowCount() - 1
        self.sample_metadata_schema_table.selectRow(row)
        self.update_sample_metadata_field_buttons()

    def delete_sample_metadata_field(self):
        row = self.sample_metadata_table_selected_row()
        if row < 0:
            return
        if self.sample_metadata_row_is_fixed(row):
            return
        self.sample_metadata_schema_table.removeRow(row)
        if self.sample_metadata_schema_table.rowCount():
            self.sample_metadata_schema_table.selectRow(min(row, self.sample_metadata_schema_table.rowCount() - 1))
        self.update_sample_metadata_field_buttons()

    def sample_metadata_row_is_fixed(self, row):
        item = self.sample_metadata_schema_table.item(row, self.SAMPLE_FIELD_COLUMN_LABEL)
        return bool(item.data(self.SAMPLE_FIELD_FIXED_ROLE)) if item is not None else False

    def move_sample_metadata_field(self, direction):
        row = self.sample_metadata_table_selected_row()
        target_row = row + int(direction)
        if row < 0 or target_row < 0 or target_row >= self.sample_metadata_schema_table.rowCount():
            return
        if self.sample_metadata_row_is_fixed(row) or self.sample_metadata_row_is_fixed(target_row):
            return
        schema, _rename_map = self.collect_sample_metadata_schema(skip_validation=True)
        schema[row], schema[target_row] = schema[target_row], schema[row]
        original_keys = [
            str(
                self.sample_metadata_schema_table.item(index, self.SAMPLE_FIELD_COLUMN_KEY).data(
                    self.SAMPLE_FIELD_ORIGINAL_KEY_ROLE
                )
                or ""
            )
            for index in range(self.sample_metadata_schema_table.rowCount())
        ]
        original_keys[row], original_keys[target_row] = original_keys[target_row], original_keys[row]
        self.sample_metadata_schema_table.setRowCount(0)
        for field, original_key in zip(schema, original_keys):
            self.append_sample_metadata_schema_row(field, original_key=original_key)
        self.sample_metadata_schema_table.selectRow(target_row)
        self.update_sample_metadata_field_buttons()

    def move_sample_metadata_field_up(self):
        self.move_sample_metadata_field(-1)

    def move_sample_metadata_field_down(self):
        self.move_sample_metadata_field(1)

    def restore_default_sample_metadata_fields(self):
        self.populate_sample_metadata_schema_table(default_sample_metadata_schema())

    def update_sample_metadata_field_buttons(self):
        if not hasattr(self, "sample_delete_field_button"):
            return
        row = self.sample_metadata_table_selected_row()
        has_row = row >= 0
        is_fixed = self.sample_metadata_row_is_fixed(row) if has_row else False
        can_move_up = has_row and not is_fixed and row > 0 and not self.sample_metadata_row_is_fixed(row - 1)
        can_move_down = (
            has_row
            and not is_fixed
            and row < self.sample_metadata_schema_table.rowCount() - 1
            and not self.sample_metadata_row_is_fixed(row + 1)
        )
        self.sample_add_field_button.setEnabled(True)
        self.sample_delete_field_button.setEnabled(has_row and not is_fixed)
        self.sample_move_field_up_button.setEnabled(can_move_up)
        self.sample_move_field_down_button.setEnabled(can_move_down)

    def collect_sample_metadata_schema(self, *, skip_validation=False):
        fields = []
        rename_map = {}
        default_required_types = self.sample_metadata_default_required_types()
        for row in range(self.sample_metadata_schema_table.rowCount()):
            label_item = self.sample_metadata_schema_table.item(row, self.SAMPLE_FIELD_COLUMN_LABEL)
            key_item = self.sample_metadata_schema_table.item(row, self.SAMPLE_FIELD_COLUMN_KEY)
            export_item = self.sample_metadata_schema_table.item(row, self.SAMPLE_FIELD_COLUMN_EXPORT)
            same_for_all_item = self.sample_metadata_schema_table.item(row, self.SAMPLE_FIELD_COLUMN_SAME_FOR_ALL)
            if label_item is None or key_item is None:
                continue

            original_key = str(key_item.data(self.SAMPLE_FIELD_ORIGINAL_KEY_ROLE) or "").strip()
            key = str(key_item.text() or "").strip()
            label = str(label_item.text() or "").strip()
            fixed = self.sample_metadata_row_is_fixed(row)
            type_widget = self.sample_metadata_schema_table.cellWidget(row, self.SAMPLE_FIELD_COLUMN_TYPE)
            type_combo = type_widget.findChild(QComboBox) if type_widget is not None else None
            if isinstance(type_combo, QComboBox):
                field_type = str(type_combo.currentData() or "text")
            else:
                type_item = self.sample_metadata_schema_table.item(row, self.SAMPLE_FIELD_COLUMN_TYPE)
                field_type = str(type_item.text() if type_item is not None else "text")

            if fixed:
                expected_key = FIXED_SAMPLE_METADATA_KEYS[row] if row < len(FIXED_SAMPLE_METADATA_KEYS) else key
                if key != expected_key:
                    raise SampleMetadataSchemaError(
                        f"Fixed sample metadata field '{expected_key}' cannot be renamed."
                    )
                export = True
            else:
                export = export_item is None or export_item.checkState() == Qt.Checked
            same_for_all = (
                key != "sample_name"
                and same_for_all_item is not None
                and same_for_all_item.checkState() == Qt.Checked
            )

            required_types = default_required_types.get(key, ())
            field = {
                "key": key,
                "label": label,
                "type": field_type,
                "fixed": fixed,
                "export": export,
                "same_for_all": same_for_all,
                "required_for_sample_types": required_types,
            }
            fields.append(field)
            if original_key and original_key != key:
                rename_map[original_key] = key

        if skip_validation:
            return fields, rename_map
        return normalize_sample_metadata_schema(fields), rename_map

    def sample_metadata_fields_with_values(self, field_keys):
        field_key_set = {str(field_key) for field_key in field_keys}
        affected = []
        sample_catalog = getattr(self.main_window, "sample_catalog", {}) or {}
        for sample_id, sample_record in sorted(sample_catalog.items(), key=lambda pair: int(pair[0])):
            if not isinstance(sample_record, dict):
                continue
            present_keys = [
                field_key
                for field_key in sorted(field_key_set)
                if str(sample_record.get(field_key, "") or "").strip()
            ]
            if present_keys:
                affected.append((int(sample_id), present_keys))
        return affected

    def confirm_dropped_sample_metadata_fields(self, dropped_keys):
        affected = self.sample_metadata_fields_with_values(dropped_keys)
        if not affected:
            return True
        field_text = ", ".join(str(key) for key in dropped_keys)
        affected_preview = "\n".join(
            f"Sample {sample_id}: {', '.join(keys)}"
            for sample_id, keys in affected[:10]
        )
        if len(affected) > 10:
            affected_preview += "\n..."
        response = QMessageBox.question(
            self,
            "Delete Sample Metadata Fields",
            "Saving these preferences will remove sample metadata values from the current session.\n\n"
            f"Deleted field(s): {field_text}\n\n"
            f"Affected samples:\n{affected_preview}\n\n"
            "Continue?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return response == QMessageBox.Yes

    def save_preferences(self):
        try:
            droplet_model_path = self.selected_droplet_model_path()
            if droplet_model_path:
                self.show_droplet_model_info(self.read_droplet_model_config(droplet_model_path))
        except Exception as error:
            self.droplet_model_info_label.setText(f"Model unavailable: {error}")
            QMessageBox.warning(self, "Droplet Model", str(error))
            return
        try:
            new_sample_metadata_schema, sample_metadata_rename_map = self.collect_sample_metadata_schema()
        except SampleMetadataSchemaError as exc:
            QMessageBox.warning(self, "Sample Metadata Fields", str(exc))
            return

        if hasattr(self.main_window, "active_sample_metadata_schema"):
            current_sample_metadata_schema = self.main_window.active_sample_metadata_schema()
        else:
            current_sample_metadata_schema = sample_metadata_schema_from_payload(
                self.pref_value("SampleMetadataSchema")
            )
        dropped_keys = dropped_sample_metadata_keys(
            current_sample_metadata_schema,
            new_sample_metadata_schema,
            sample_metadata_rename_map,
        )
        if dropped_keys and not self.confirm_dropped_sample_metadata_fields(dropped_keys):
            return

        root = Element('Preferences')

        SubElement(root, "DropletModelPath").text = droplet_model_path
        SubElement(root, "InptkExecutablePath").text = self.inptk_settings.path.text().strip()
        for widget, preference in ((self.inptk_columns, 'InptkSampleColumns'),
                                   (self.inptk_range_columns, 'InptkRangeColumns')):
            selected_columns = {widget.item(i).data(Qt.UserRole) for i in range(widget.count())
                                if widget.item(i).checkState() == Qt.Checked}
            selected_columns = {sample_metadata_rename_map.get(key, key) for key in selected_columns}
            SubElement(root, preference).text = ','.join(
                field['key'] for field in new_sample_metadata_schema
                if field['key'] in selected_columns and field['key'] != 'sample_name')
        SubElement(root, "InptkLogConcentration").text = str(self.inptk_scale_field.currentData()).lower()
        for key, field in self.inptk_style_fields.items():
            SubElement(root, key).text = str(field.value())
        SubElement(root, "DefaultCircleRadius").text = str(self.default_circle_radius_field.value())
        SubElement(root, "PenWidth").text = str(self.pen_width_field.value())
        SubElement(root, "MaximumZoom").text = str(self.maximum_zoom_field.value())
        SubElement(root, "SliderMaxZoomPixelInterval").text = str(self.slider_maxzoom_pixel_interval_field.value())
        SubElement(root, "SliderTickPixelInterval").text = str(self.slider_tick_pixel_interval_field.value())
        SubElement(root, "UndoLimit").text = str(self.undo_limit_field.value())
        SubElement(root, "SampleNamePattern").text = self.sample_name_pattern_field.text()
        SubElement(root, "ViewerImageCount").text = self.viewer_image_count_field.currentText()
        SubElement(root, "SortMode").text = self.sort_mode_field.currentData()
        SubElement(root, "GridRows").text = str(self.grid_rows_field.value())
        SubElement(root, "GridColumns").text = str(self.grid_columns_field.value())
        SubElement(root, "GridHorizontalPitch").text = str(self.grid_horizontal_pitch_field.value())
        SubElement(root, "GridVerticalPitch").text = str(self.grid_vertical_pitch_field.value())
        SubElement(root, "GridRotationDegrees").text = str(self.grid_rotation_field.value())
        SubElement(root, "GridCellIdDirection").text = str(self.grid_cell_id_direction_field.currentData())
        SubElement(root, "RadiusWheelStep").text = str(self.radius_wheel_step_field.value())
        SubElement(root, "GridPitchWheelStep").text = str(self.grid_pitch_wheel_step_field.value())
        SubElement(root, "GridTiltWheelStep").text = str(self.grid_tilt_wheel_step_field.value())
        SubElement(root, "FreezeFinderMethod").text = self.freeze_method_field.currentData()
        for key, field in self.optical_fields.items():
            SubElement(root, key).text = str(field.value())
        SubElement(root, "FreezeFinderWidth").text = str(self.freeze_finder_width_field.value())
        SubElement(root, "FreezeFinderProminence").text = str(self.freeze_finder_prominence_field.value())
        SubElement(root, "FreezeFinderHeadExtendPoints").text = str(self.freeze_finder_head_extend_points_field.value())
        SubElement(root, "FreezeFinderTailExtendPoints").text = str(self.freeze_finder_tail_extend_points_field.value())
        SubElement(root, "ConvolutionHalfWindowPoints").text = str(self.convolution_half_window_points_field.value())
        SubElement(root, "ConvolutionRampPoints").text = str(self.convolution_ramp_points_field.value())
        SubElement(root, "FreezeFinderDetectBrightening").text = "true" if self.brightness_change.currentData() else "false"
        SubElement(root, "FreezeFinderOnsetMode").text = self.onset_mode_field.currentData()
        SubElement(root, "FreezeFinderOnsetPercent").text = str(self.onset_percent_field.value())
        SubElement(root, "FreezeFinderBaselineStartFrames").text = str(self.baseline_start_field.value())
        SubElement(root, "FreezeFinderBaselineEndFrames").text = str(self.baseline_end_field.value())
        SubElement(root, "VideoGrayscaleMode").text = normalize_video_grayscale_mode(
            self.video_grayscale_mode_field.currentData()
        )
        SubElement(root, "TemperatureCycleWarmupHysteresisC").text = str(
            self.temperature_cycle_warmup_hysteresis_c_field.value()
        )
        SubElement(root, "TemperatureImportStopAtLastImage").text = (
            "true" if self.temperature_import_stop_at_last_image_field.isChecked() else "false"
        )
        SubElement(root, "TemperatureImportLeaveOutWarming").text = (
            "true" if self.temperature_import_leave_out_warming_field.isChecked() else "false"
        )
        SubElement(root, "TemperatureWarmingToleranceC").text = str(
            self.temperature_warming_tolerance_c_field.value()
        )
        SubElement(root, "TimeseriesPalette").text = self.timeseries_palette_field.currentData()
        SubElement(root, "TimeseriesLineWidth").text = str(self.timeseries_line_width_field.value())
        SubElement(root, "TimeseriesConvolutionLineWidth").text = str(self.timeseries_convolution_line_width_field.value())
        SubElement(root, "TimeseriesFreezeLineColor").text = self.timeseries_freeze_line_color_field.color_value()
        SubElement(root, "TimeseriesFreezeLineWidth").text = str(self.timeseries_freeze_line_width_field.value())
        SubElement(root, "TimeseriesCurrentFrameColor").text = self.timeseries_current_frame_color_field.color_value()
        SubElement(root, "TimeseriesCurrentFrameLineWidth").text = str(self.timeseries_current_frame_line_width_field.value())
        SubElement(root, "PreviewHandleSize").text = str(self.preview_handle_size_field.value())
        SubElement(root, "CircleLabelFontSize").text = str(self.circle_label_font_size_field.value())
        SubElement(root, "CircleLabelOffsetX").text = str(self.circle_label_offset_x_field.value())
        SubElement(root, "CircleLabelOffsetY").text = str(self.circle_label_offset_y_field.value())
        SubElement(root, "CircleDefaultColor").text = self.circle_default_color_field.color_value()
        SubElement(root, "CircleHoverColor").text = self.circle_hover_color_field.color_value()
        SubElement(root, "CircleSelectedColor").text = self.circle_selected_color_field.color_value()
        SubElement(root, "CircleEditColor").text = self.circle_edit_color_field.color_value()
        SubElement(root, "CirclePressedColor").text = self.circle_pressed_color_field.color_value()
        SubElement(root, "GridPreviewOutlineColor").text = self.grid_preview_outline_color_field.color_value()
        SubElement(root, "GridPreviewFillColor").text = self.grid_preview_fill_color_field.color_value()
        append_sample_metadata_schema_xml(root, new_sample_metadata_schema)

        tree = ElementTree(root)
        while True:
            try:
                write_preferences_tree_atomic(tree)
                break
            except ParseError as err:
                QMessageBox.warning(
                    self,
                    "Invalid Preference Text",
                    "A text setting contains a character that cannot be stored in the preferences file. "
                    "Remove unusual pasted control characters from text fields and try Save again.\n\n"
                    f"{err}",
                )
                return
            except OSError as err:
                if is_save_access_error(err):
                    if prompt_save_access(self, user_preferences_path(), err) == "retry":
                        continue
                else:
                    QMessageBox.critical(
                        self,
                        "Save Preferences Failed",
                        f"Unable to save preferences:\n{err}",
                    )
                return
        try:
            self.main_window.set_preferences(preserve_session_tool_state=True)
            if getattr(self.main_window, "session_active", False) and hasattr(self.main_window, "apply_sample_metadata_schema"):
                self.main_window.apply_sample_metadata_schema(
                    new_sample_metadata_schema,
                    rename_map=sample_metadata_rename_map,
                    record_history=True,
                )
            if hasattr(self.main_window, 'inptk_panel'):
                self.main_window.inptk_panel.refresh_sample_table_columns()
        except Exception as err:
            # The file is already committed; distinguish application failures
            # from failed writes and keep the dialog available for retry.
            traceback.print_exc()
            QMessageBox.critical(
                self,
                "Apply Preferences Failed",
                "Your preferences were saved, but could not be fully applied to the current session.\n"
                "Some settings may already have changed. You can retry Save or cancel this dialog.\n\n"
                f"{type(err).__name__}: {err}",
            )
            return
        self.accept()

    def restore_visual_defaults(self):
        self.pen_width_field.setValue(1.0)
        self.preview_handle_size_field.setValue(float(DEFAULT_PREFERENCE_VALUES["PreviewHandleSize"]))
        self.circle_label_font_size_field.setValue(float(DEFAULT_PREFERENCE_VALUES["CircleLabelFontSize"]))
        self.circle_label_offset_x_field.setValue(float(DEFAULT_PREFERENCE_VALUES["CircleLabelOffsetX"]))
        self.circle_label_offset_y_field.setValue(float(DEFAULT_PREFERENCE_VALUES["CircleLabelOffsetY"]))
        self.circle_default_color_field.set_color_value(DEFAULT_VISUAL_COLORS["CircleDefaultColor"])
        self.circle_hover_color_field.set_color_value(DEFAULT_VISUAL_COLORS["CircleHoverColor"])
        self.circle_selected_color_field.set_color_value(DEFAULT_VISUAL_COLORS["CircleSelectedColor"])
        self.circle_edit_color_field.set_color_value(DEFAULT_VISUAL_COLORS["CircleEditColor"])
        self.circle_pressed_color_field.set_color_value(DEFAULT_VISUAL_COLORS["CirclePressedColor"])
        self.grid_preview_outline_color_field.set_color_value(DEFAULT_VISUAL_COLORS["GridPreviewOutlineColor"])
        self.grid_preview_fill_color_field.set_color_value(DEFAULT_VISUAL_COLORS["GridPreviewFillColor"])


class SortImagesDialog(QDialog):
    SORT_OPTIONS = [
        ("Natural Filename", "natural_filename"),
        ("Filename (A-Z)", "filename_asc"),
        ("Filename (Z-A)", "filename_desc"),
        ("Created Time", "created_time"),
        ("Modified Time", "modified_time"),
        ("EXIF Time", "exif_time"),
    ]

    def __init__(self, main_window, availability, current_mode, parent=None, source_kind_label="images"):
        super().__init__(parent)
        self.main_window = main_window
        self.availability = availability
        self.source_kind_label = source_kind_label
        if source_kind_label == "video_clips":
            self.setWindowTitle("Sort Video Clips")
            intro_text = "Sort loaded video clips or choose the default ordering for new video clips."
            future_text = "Applies the selected ordering to the current video session and future added video clips."
        else:
            self.setWindowTitle("Sort Images")
            intro_text = "Sort loaded images or choose the default ordering for new images."
            future_text = "Applies the selected ordering to the current image session and future added images."
        self._future_text = future_text
        self.resize(460, 260)

        layout = QVBoxLayout(self)

        title = QLabel(intro_text)
        title.setWordWrap(True)
        layout.addWidget(title)

        form_layout = QFormLayout()
        self.sort_mode_combo = QComboBox()
        self.sort_mode_combo.setMinimumWidth(260)
        for label, value in self.SORT_OPTIONS:
            self.sort_mode_combo.addItem(label, value)

        combo_model = self.sort_mode_combo.model()
        for index, (_, value) in enumerate(self.SORT_OPTIONS):
            item = combo_model.item(index)
            if item is not None and not availability.get(value, True):
                item.setEnabled(False)

        current_index = max(0, self.sort_mode_combo.findData(current_mode))
        self.sort_mode_combo.setCurrentIndex(current_index)

        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        self.info_label.setStyleSheet("color: rgba(110, 110, 110, 220);")
        self.sort_mode_combo.currentIndexChanged.connect(self.update_info_label)
        self.update_info_label()

        form_layout.addRow("Sort By", self.sort_mode_combo)
        layout.addLayout(form_layout)
        layout.addWidget(self.info_label)
        layout.addStretch(1)

        button_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def update_info_label(self):
        mode = self.selected_mode()
        if not self.availability.get(mode, True):
            self.info_label.setText("This sort method is not available for the current session.")
        elif mode == "natural_filename":
            self.info_label.setText("Uses human-friendly filename ordering like 1, 2, 10, 20, 100.")
        elif mode == "exif_time":
            self.info_label.setText("Uses EXIF capture timestamps. Disabled if any loaded image is missing EXIF date/time.")
        else:
            self.info_label.setText(self._future_text)

    def selected_mode(self):
        return self.sort_mode_combo.currentData()
