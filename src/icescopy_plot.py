from PySide6.QtCore import QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QLabel, QSizePolicy, QStackedLayout, QWidget, QHBoxLayout, QVBoxLayout
import numpy as np
import pyqtgraph as pg
from icescopy_cell import finder_for_cells
from icescopy_preferences import FINDER_METHODS
from icescopy_freezfinder import compute_convolution_center_offset, compute_convolution_timeseries


class CurrentFrameLineOverlay(QWidget):
    """Lightweight current-frame marker that does not repaint plot curves."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame_x = None
        self._pixel_x = None
        self._color = QColor(255, 204, 0, 220)
        self._width = 2.0
        self._at_mark = False
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.hide()

    def value(self):
        return self._frame_x

    def set_line_style(self, color, width):
        color_values = list(color or [])
        if len(color_values) == 3:
            color_values.append(255)
        if len(color_values) >= 4:
            self._color = QColor(*(int(value) for value in color_values[:4]))
        self._width = float(width)
        self.update()

    def set_frame_position(self, frame_x, pixel_x, at_mark=False):
        old_dirty_rect = self._dirty_rect()
        self._frame_x = float(frame_x)
        self._pixel_x = float(pixel_x)
        self._at_mark = at_mark
        self.show()
        self.raise_()
        new_dirty_rect = self._dirty_rect()
        if old_dirty_rect is not None:
            self.update(old_dirty_rect)
        if new_dirty_rect is not None:
            self.update(new_dirty_rect)

    def clear_frame_position(self):
        self._frame_x = None
        self._pixel_x = None
        self.hide()

    def _dirty_rect(self):
        if self._pixel_x is None:
            return None
        margin = max(7, int(round(self._width)) + 2)
        x = int(round(self._pixel_x)) - self.x() - margin
        return QRect(x, 0, margin * 2 + 1, self.height())

    def paintEvent(self, event):
        if self._pixel_x is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        pen = QPen(self._color)
        pen.setWidthF(self._width)
        painter.setPen(pen)
        x = float(self._pixel_x - self.x())
        # Leave the dashed freeze mark visible when the cursor is on it.
        if self._at_mark:
            painter.drawLine(QPointF(x, 0.0), QPointF(x, 12.0))
            painter.drawLine(QPointF(x, self.height() - 14.0), QPointF(x, float(self.height())))
        else:
            painter.drawLine(QPointF(x, 0.0), QPointF(x, float(self.height())))
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(self._color)
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(QPolygonF([QPointF(x - 5, 0), QPointF(x + 5, 0), QPointF(x, 8)]))
        painter.end()


class GrayscalePlotWidget(QWidget):
    """Pyqtgraph-backed grayscale timeseries viewer for selected circles."""

    LEGEND_CELL_LIMIT = 12

    PALETTES = {
        "bright": [
            (0, 122, 255),
            (52, 199, 89),
            (255, 149, 0),
            (175, 82, 222),
            (255, 45, 85),
            (90, 200, 250),
        ],
        "okabe_ito": [
            (0, 114, 178),
            (213, 94, 0),
            (0, 158, 115),
            (204, 121, 167),
            (230, 159, 0),
            (86, 180, 233),
        ],
        "muted": [
            (78, 121, 167),
            (242, 142, 43),
            (118, 183, 178),
            (225, 87, 89),
            (89, 161, 79),
            (176, 122, 161),
        ],
        "warm_cool": [
            (225, 87, 89),
            (238, 150, 75),
            (249, 213, 111),
            (130, 186, 106),
            (74, 123, 183),
            (155, 99, 182),
        ],
    }

    threshold_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.batch = None
        self.proposal_item = None
        self.threshold_line = None
        self.proposals = {}
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.setMinimumHeight(0)
        self.grayscale_headers = []
        self.grayscale_rows = []
        self.freeze_rows = []
        self.analysis_finder = {}
        self.optical = False
        self.mixed = False
        self.mean_only = False
        self.cell_ids = []
        self.current_image_index = None
        self.current_image_name = None
        self.head_extend_points = 0
        self.tail_extend_points = 0
        self.convolution_half_window_points = 0
        self.convolution_ramp_points = 0
        self.timeseries_palette = "bright"
        self.timeseries_line_width = 2.0
        self.convolution_line_width = 1.0
        self.freeze_line_color = (220, 20, 60, 180)
        self.freeze_line_width = 1.0
        self.current_frame_color = (255, 204, 0, 170)
        self.current_frame_width = 1.25
        self.current_frame_line = None
        self.freeze_segments_item = None
        self.marked_frames = set()
        self._last_grayscale_y_range = None
        self._last_current_frame_widget_x = None
        self._data_signature = None
        self._render_signature = None
        self._invalidate_data_caches()

        self.message_label = QLabel(
            "Run analysis, then select one or more circles to plot grayscale timeseries."
        )
        self.message_label.setAlignment(Qt.AlignCenter)
        self.message_label.setWordWrap(True)
        self.message_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.message_label.setMinimumHeight(0)

        pg.setConfigOptions(antialias=False)
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self.plot_widget.setMinimumHeight(0)
        self.plot_widget.setFocusPolicy(Qt.StrongFocus)
        self.plot_widget.setBackground(None)
        self.plot_widget.showGrid(x=True, y=True, alpha=0.2)
        self.plot_widget.setLabel("bottom", "Frame")
        self.plot_widget.setLabel("left", "Mean Grayscale")
        self.plot_widget.setLabel("right", "Step filter")
        self.plot_widget.setTitle("Grayscale Time Series")

        self.plot_item = self.plot_widget.getPlotItem()
        self.plot_item.setClipToView(True)
        self.plot_item.setDownsampling(auto=True, mode="peak")
        ink = self.palette().windowText().color()
        for side in ("bottom", "left", "right"):
            self.plot_item.getAxis(side).setTextPen(ink)
        background = self.palette().window().color()
        background.setAlpha(215)
        self.plot_item.addLegend(offset=(-8, 8), labelTextColor=ink.name(), brush=background)
        self.plot_item.showAxis("right")
        self.convolution_view_box = pg.ViewBox()
        self.plot_item.scene().addItem(self.convolution_view_box)
        self.plot_item.getAxis("right").linkToView(self.convolution_view_box)
        self.convolution_view_box.setXLink(self.plot_item.vb)
        self.plot_item.vb.sigResized.connect(self.update_convolution_view_geometry)
        self.plot_item.vb.sigTransformChanged.connect(self._sync_current_frame_position)
        self.update_convolution_view_geometry()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(1)
        controls = QHBoxLayout()
        controls.setSpacing(12)
        self.method_label = QLabel()
        self.method_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.frame_readout = QLabel()
        controls.addWidget(self.method_label, 1)
        controls.addWidget(self.frame_readout)
        layout.addLayout(controls)
        self.stack = QStackedLayout()
        layout.addLayout(self.stack, 1)
        self.stack.addWidget(self.message_label)
        self.stack.addWidget(self.plot_widget)
        self.stack.setCurrentWidget(self.message_label)

    def sizeHint(self):
        return QSize(480, 180)

    def minimumSizeHint(self):
        return QSize(240, 120)

    def invalidate_render_cache(self):
        self._data_signature = None
        self._render_signature = None
        self._invalidate_data_caches()

    def update_plot_data(
        self,
        grayscale_headers,
        grayscale_rows,
        freeze_rows,
        cell_ids,
        current_image_index=None,
        head_extend_points=0,
        tail_extend_points=0,
        convolution_half_window_points=0,
        convolution_ramp_points=0,
        timeseries_palette="bright",
        timeseries_line_width=2.0,
        convolution_line_width=1.0,
        freeze_line_color=(220, 20, 60, 180),
        freeze_line_width=1.0,
        current_frame_color=(255, 204, 0, 170),
        current_frame_width=1.5,
        current_image_name=None,
        analysis_finder=None,
        batch=None,
    ):
        same_cells = tuple(self.cell_ids) == tuple(sorted(set(cell_ids or [])))
        preserve_x = same_cells and self.grayscale_rows is grayscale_rows and self.stack.currentWidget() is self.plot_widget
        self.batch = batch
        self.analysis_finder = finder_for_cells(analysis_finder, cell_ids or [])
        self.mixed = self.analysis_finder.get("method") == "mixed"
        self.mean_only = self.mixed or self.analysis_finder.get("method") == "pending"
        self.optical = self.analysis_finder.get("method") == "optical"
        params = self.analysis_finder.get("parameters", {})
        if self.analysis_finder.get("method") == "grayscale":
            head_extend_points = params["head_extend_points"]
            tail_extend_points = params["tail_extend_points"]
            convolution_half_window_points = params["convolution_half_window_points"]
            convolution_ramp_points = params["convolution_ramp_points"]
        normalized_headers = list(grayscale_headers or [])
        normalized_rows = grayscale_rows if isinstance(grayscale_rows, list) else list(grayscale_rows or [])
        normalized_freeze_rows = freeze_rows if isinstance(freeze_rows, list) else list(freeze_rows or [])
        normalized_cell_ids = tuple(sorted(set(cell_ids or [])))

        data_signature = self._build_data_signature(
            normalized_headers,
            normalized_rows,
            normalized_freeze_rows,
        ) + (id(batch),)
        style_signature = (
            int(max(0, head_extend_points)),
            int(max(0, tail_extend_points)),
            int(max(0, convolution_half_window_points)),
            int(max(0, convolution_ramp_points)),
            timeseries_palette,
            float(timeseries_line_width),
            float(convolution_line_width),
            tuple(freeze_line_color),
            float(freeze_line_width),
            tuple(current_frame_color),
            float(current_frame_width),
        )
        render_signature = (
            data_signature,
            normalized_cell_ids,
            style_signature,
            self.analysis_finder.get("method"),
            params.get("threshold"),
        )

        data_changed = data_signature != self._data_signature
        if data_changed:
            self._data_signature = data_signature
            self._invalidate_data_caches()

        self.grayscale_headers = normalized_headers
        self.grayscale_rows = normalized_rows
        self.freeze_rows = normalized_freeze_rows
        self.cell_ids = list(normalized_cell_ids)
        self.head_extend_points = style_signature[0]
        self.tail_extend_points = style_signature[1]
        self.convolution_half_window_points = style_signature[2]
        self.convolution_ramp_points = style_signature[3]
        self.timeseries_palette = style_signature[4]
        self.timeseries_line_width = style_signature[5]
        self.convolution_line_width = style_signature[6]
        self.freeze_line_color = style_signature[7]
        self.freeze_line_width = style_signature[8]
        self.current_frame_color = style_signature[9]
        self.current_frame_width = style_signature[10]

        # Fast path: if plot content/style/selected cells are unchanged, only move
        # the current-frame indicator instead of rebuilding all curves.
        if render_signature == self._render_signature:
            self.set_current_image_index(current_image_index, current_image_name)
            return

        self.current_image_index = current_image_index
        self.current_image_name = current_image_name
        self._render_signature = render_signature
        if not normalized_rows:
            summary = ""
        elif self.mixed:
            summary = "Different settings   ·   Select one circle to see its detection signal"
        elif self.optical:
            summary = (
                f"{FINDER_METHODS['optical']}   ·   Spatial SD > {params['threshold']:g} for {params['persistence']} frames"
                f"   ·   Reference {params['history']} frames   ·   σ {params['sigma']:g} px"
            )
        elif params:
            polarity = "brightening" if params["detect_brightening"] else "darkening"
            half = params["convolution_half_window_points"]
            window = f"Half window {half} frames" if half else "Whole series"
            summary = (f"{FINDER_METHODS['grayscale']}   ·   {polarity}   ·   Width {params['width']:g} frames"
                       f"   ·   Prominence {params['prominence']:g}   ·   {window}")
        else:
            summary = f"{FINDER_METHODS['grayscale']}   ·   Original settings unavailable"
        self.method_label.setText(summary)
        self.method_label.setToolTip(summary)
        self.refresh_plot(preserve_x=preserve_x)
        self._update_readout(self._current_frame_x())

    def _update_readout(self, frame_x):
        if (
            not self.optical or len(self.cell_ids) != 1 or frame_x is None
            or (self.batch is not None and f"cell_{self.cell_ids[0]}" not in self.batch.columns)
            or self.stack.currentWidget() is not self.plot_widget
        ):
            self.frame_readout.clear()
            return
        frame = int(frame_x)
        cell = self.cell_ids[0]
        scores = self._scores_for_cell(cell)
        value = f"{scores[frame]:.2f}" if np.isfinite(scores[frame]) else "—"
        mark = "   ·   Freeze mark" if frame in self._freeze_index_map().get(cell, ()) else ""
        self.frame_readout.setText(f"Frame {frame}   ·   SD {value}{mark}")

    def set_current_image_index(self, current_image_index, current_image_name=None, force=False):
        self.current_image_index = current_image_index
        self.current_image_name = current_image_name
        frame_x = self._current_frame_x()
        self._update_readout(frame_x)
        if self.current_frame_line is None:
            if frame_x is not None and self.stack.currentWidget() is self.plot_widget:
                self._add_current_frame_line(frame_x, include_legend=False)
            return
        if frame_x is None:
            self._remove_current_frame_line()
            return
        if self._current_frame_line_update_is_invisible(frame_x, force=force):
            return
        self._move_current_frame_line(frame_x)

    def _palette_colors(self):
        return self.PALETTES.get(self.timeseries_palette, self.PALETTES["bright"])

    def _timeseries_pen(self, series_index):
        palette = self._palette_colors()
        red, green, blue = palette[series_index % len(palette)]
        return pg.mkPen((red, green, blue), width=self.timeseries_line_width)

    def _convolution_pen(self, series_index):
        if self.optical and len(self.cell_ids) == 1:
            return pg.mkPen("#008d79", width=self.convolution_line_width, style=Qt.DashLine)
        palette = self._palette_colors()
        red, green, blue = palette[series_index % len(palette)]
        return pg.mkPen((red, green, blue, 210), width=self.convolution_line_width, style=Qt.DashLine)

    def _freeze_pen(self):
        return pg.mkPen(self.freeze_line_color, width=self.freeze_line_width, style=Qt.DashLine)

    def _current_frame_pen(self):
        return pg.mkPen(self.current_frame_color, width=self.current_frame_width)

    def _show_message(self, message):
        self.message_label.setText(message)
        self.stack.setCurrentWidget(self.message_label)

    def _show_plot(self):
        self.stack.setCurrentWidget(self.plot_widget)

    def _clear_plot(self):
        self.marked_frames.clear()
        # Clear plotted items while preserving the existing legend object.
        self.plot_item.clear()
        self.convolution_view_box.clear()
        self.proposal_item = None
        self.brightness_guides = []
        self.proposals = {}
        self.threshold_line = None
        self._remove_current_frame_line()
        self.freeze_segments_item = None
        self._last_grayscale_y_range = None
        self.plot_item.setTitle(None)
        self.plot_item.setLabel("bottom", "Frame")
        self.plot_item.showAxis("right", not self.mean_only)
        # Identify the two curves at their scales, including when settings are hidden.
        for side, title, pen, hint in (
            ("left", "Mean grayscale", self._timeseries_pen(0), "Solid line · Mean grayscale"),
            ("right", "Spatial SD" if self.optical else "Step filter", self._convolution_pen(0),
             "Dashed line · Detection signal"),
        ):
            axis = self.plot_item.getAxis(side)
            color = self.palette().windowText().color()
            if len(self.cell_ids) == 1:
                color = pen.color()
                color = color.darker(125) if self.palette().base().color().lightness() > 128 else color.lighter(140)
            axis.setLabel(title, color=color.name())
            axis.setToolTip(hint)

    def _build_data_signature(self, headers, rows, freeze_rows):
        row_count = len(rows)
        freeze_row_count = len(freeze_rows)
        first_row = tuple(rows[0]) if row_count else ()
        last_row = tuple(rows[-1]) if row_count else ()
        first_freeze_row = tuple(freeze_rows[0]) if freeze_row_count else ()
        last_freeze_row = tuple(freeze_rows[-1]) if freeze_row_count else ()
        return (
            tuple(headers),
            id(rows),
            row_count,
            first_row,
            last_row,
            id(freeze_rows),
            freeze_row_count,
            first_freeze_row,
            last_freeze_row,
        )

    def _file_name_column_index(self):
        if self._file_name_column_index_cache is not None:
            if self._file_name_column_index_cache < 0:
                return None
            return self._file_name_column_index_cache
        for index, header in enumerate(self.grayscale_headers):
            if str(header).strip().casefold() == "file_name":
                self._file_name_column_index_cache = index
                return index
        self._file_name_column_index_cache = -1
        return None

    def _row_indexes_by_file_name(self):
        if self._row_indexes_by_file_name_cache is not None:
            return self._row_indexes_by_file_name_cache
        file_name_column = self._file_name_column_index()
        mapping = {}
        if file_name_column is not None:
            for row_index, row in enumerate(self.grayscale_rows):
                try:
                    file_name = str(row[file_name_column])
                except IndexError:
                    continue
                mapping.setdefault(file_name, []).append(row_index)
        self._row_indexes_by_file_name_cache = mapping
        return mapping

    def _current_frame_x(self):
        if self.batch is not None:
            index = self.current_image_index
            return float(index) if index is not None and 0 <= index < len(self.batch.means) else None
        if not self.grayscale_rows:
            return None

        current_image_name = None
        if self.current_image_name is not None:
            current_image_name = str(self.current_image_name)

        file_name_column = self._file_name_column_index()
        if file_name_column is not None and current_image_name:
            try:
                current_image_index = int(self.current_image_index)
            except (TypeError, ValueError):
                current_image_index = None

            if (
                current_image_index is not None
                and 0 <= current_image_index < len(self.grayscale_rows)
            ):
                row = self.grayscale_rows[current_image_index]
                if (
                    file_name_column < len(row)
                    and str(row[file_name_column]) == current_image_name
                ):
                    return float(current_image_index)

            row_indexes = self._row_indexes_by_file_name().get(current_image_name, [])
            if row_indexes:
                return float(row_indexes[0])
            return None

        try:
            current_image_index = int(self.current_image_index)
        except (TypeError, ValueError):
            return None
        if not (0 <= current_image_index < len(self.grayscale_rows)):
            return None
        return float(current_image_index)

    def _invalidate_data_caches(self):
        self._column_map_cache = None
        self._file_name_column_index_cache = None
        self._row_indexes_by_file_name_cache = None
        self._freeze_map_cache = None
        self._series_cache_by_cell = {}
        self._scores_by_cell = {}
        self._convolution_cache = {}

    def _add_current_frame_line(self, frame_x, include_legend):
        self.current_frame_line = CurrentFrameLineOverlay(self.plot_widget)
        self.current_frame_line.set_line_style(self.current_frame_color, self.current_frame_width)
        self._move_current_frame_line(frame_x)
        if include_legend:
            self._configure_data_item(
                self.plot_item.plot(
                    np.empty(0, dtype=float),
                    np.empty(0, dtype=float),
                    pen=self._current_frame_pen(),
                    name="Current Frame",
                )
            )

    def _remove_current_frame_line(self):
        if self.current_frame_line is not None:
            self.current_frame_line.clear_frame_position()
            self.current_frame_line.deleteLater()
        self.current_frame_line = None
        self._last_current_frame_widget_x = None

    def _sync_current_frame_overlay_geometry(self):
        if self.current_frame_line is None:
            return
        bounds = self.plot_item.vb.sceneBoundingRect()
        self.current_frame_line.setGeometry(self.plot_widget.mapFromScene(bounds).boundingRect())
        self.current_frame_line.raise_()

    def frame_handle_contains(self, position, scene):
        marker = self.current_frame_line
        if marker is None or not marker.geometry().contains(position):
            return False
        if abs(position.x() - marker._pixel_x) > 6:
            return False
        if self.threshold_line is not None and position.y() > marker.y() + 10:
            # The horizontal threshold retains its own grab area at the crossing.
            return not self.threshold_line.sceneBoundingRect().contains(scene)
        return True

    def _current_frame_widget_x(self, frame_x):
        try:
            scene_point = self.plot_item.vb.mapViewToScene(QPointF(float(frame_x), 0.0))
            return float(self.plot_widget.mapFromScene(scene_point).x())
        except Exception:
            return None

    def _current_frame_line_update_is_invisible(self, frame_x, force=False):
        if force:
            return False
        if self._last_current_frame_widget_x is None:
            return False
        widget_x = self._current_frame_widget_x(frame_x)
        if widget_x is None:
            return False
        return abs(widget_x - self._last_current_frame_widget_x) < 1.0

    def _move_current_frame_line(self, frame_x):
        widget_x = self._current_frame_widget_x(frame_x)
        if widget_x is None:
            return
        self._sync_current_frame_overlay_geometry()
        self.current_frame_line.set_frame_position(frame_x, widget_x, frame_x in self.marked_frames)
        self._last_current_frame_widget_x = widget_x

    def _sync_current_frame_position(self):
        if self.current_frame_line is None:
            return
        frame_x = self._current_frame_x()
        if frame_x is not None:
            # The overlay stores pixels, so remap after the plot transform changes.
            self._move_current_frame_line(frame_x)

    def update_convolution_view_geometry(self):
        self.convolution_view_box.setGeometry(self.plot_item.vb.sceneBoundingRect())
        self.convolution_view_box.linkedViewChanged(self.plot_item.vb, self.convolution_view_box.XAxis)
        self._sync_current_frame_position()

    def _grayscale_column_map(self):
        if self._column_map_cache is not None:
            return self._column_map_cache
        mapping = {}
        for index, header in enumerate(self.grayscale_headers):
            if (not header.endswith("_grayscale")) or ("_" not in header):
                continue
            parts = header.split("_")
            if len(parts) < 3:
                continue
            if parts[0] != "cell":
                continue
            try:
                cell_id = int(parts[1])
            except (TypeError, ValueError):
                continue
            mapping[cell_id] = index
        self._column_map_cache = mapping
        return mapping

    def _freeze_index_map(self):
        if self._freeze_map_cache is not None:
            return self._freeze_map_cache
        freeze_map = {}
        for row in self.freeze_rows:
            if len(row) < 2:
                continue
            label = str(row[0])
            parts = label.split("_")
            if len(parts) < 2 or parts[0] != "cell":
                continue
            try:
                cell_id = int(parts[1])
                image_index = int(float(row[1]))
            except (IndexError, ValueError):
                continue
            freeze_map.setdefault(cell_id, []).append(image_index)
        self._freeze_map_cache = freeze_map
        return freeze_map

    def _scores_for_cell(self, cell_id):
        if self.batch is not None:
            return self.batch.scores[:, self.batch.columns[f"cell_{cell_id}"]]
        if cell_id not in self._scores_by_cell:
            header = f"cell_{cell_id}_spatial_sd"
            column = self.grayscale_headers.index(header)
            self._scores_by_cell[cell_id] = np.array([row[column] for row in self.grayscale_rows], dtype=float)
        return self._scores_by_cell[cell_id]

    def _series_for_cell(self, cell_id):
        cached = self._series_cache_by_cell.get(cell_id)
        if cached is not None:
            return cached

        if self.batch is not None:
            column = self.batch.columns.get(f"cell_{cell_id}")
            if column is None:
                return None
            y_array = self.batch.means[:, column]
        else:
            column_index = self._grayscale_column_map().get(cell_id)
            if column_index is None:
                return None

            y_values = []
            for row in self.grayscale_rows:
                try:
                    value = float(row[column_index])
                except (IndexError, TypeError, ValueError):
                    value = np.nan
                y_values.append(value)
            if not y_values:
                return None

            y_array = np.asarray(y_values, dtype=float)
        finite_mask = np.isfinite(y_array)
        if not np.any(finite_mask):
            return None

        x_array = np.arange(len(y_array), dtype=float)

        series = (x_array, y_array)
        self._series_cache_by_cell[cell_id] = series
        return series

    @staticmethod
    def _finite_runs(x_values, y_values):
        x_values = np.asarray(x_values, dtype=float)
        y_values = np.asarray(y_values, dtype=float)
        finite_mask = np.isfinite(x_values) & np.isfinite(y_values)
        finite_indexes = np.flatnonzero(finite_mask)
        if not len(finite_indexes):
            return []

        runs = []
        run_start = int(finite_indexes[0])
        previous = int(finite_indexes[0])
        for index in finite_indexes[1:]:
            index = int(index)
            if index != previous + 1:
                runs.append((run_start, previous + 1))
                run_start = index
            previous = index
        runs.append((run_start, previous + 1))
        return runs

    def _convolution_for_cell(self, cell_id, y_values, x_values=None):
        y_values = np.asarray(y_values, dtype=float)
        if x_values is None:
            x_values = np.arange(len(y_values), dtype=float)
        else:
            x_values = np.asarray(x_values, dtype=float)
        conv_key = (
            int(cell_id),
            len(y_values),
            int(max(0, self.head_extend_points)),
            int(max(0, self.tail_extend_points)),
            int(max(0, self.convolution_half_window_points)),
            int(max(0, self.convolution_ramp_points)),
            tuple(self._finite_runs(x_values, y_values)),
        )
        cached = self._convolution_cache.get(conv_key)
        if cached is not None:
            return cached

        conv_x_parts = []
        conv_y_parts = []
        for run_start, run_stop in self._finite_runs(x_values, y_values):
            run_y = y_values[run_start:run_stop]
            run_x = x_values[run_start:run_stop]
            _, convolved_values = compute_convolution_timeseries(
                run_y,
                head_extend_points=self.head_extend_points,
                tail_extend_points=self.tail_extend_points,
                convolution_half_window_points=self.convolution_half_window_points,
                convolution_ramp_points=self.convolution_ramp_points,
            )
            if not len(convolved_values):
                continue
            head_extend_count = int(max(0, self.head_extend_points))
            conv_offset = compute_convolution_center_offset(
                len(run_y) + head_extend_count + int(max(0, self.tail_extend_points)),
                convolution_half_window_points=self.convolution_half_window_points,
                convolution_ramp_points=self.convolution_ramp_points,
            ) - head_extend_count
            if conv_x_parts:
                conv_x_parts.append(np.asarray([np.nan], dtype=float))
                conv_y_parts.append(np.asarray([np.nan], dtype=float))
            conv_x_parts.append(float(run_x[0]) + np.arange(len(convolved_values), dtype=float) + conv_offset)
            conv_y_parts.append(np.asarray(convolved_values, dtype=float))

        if conv_x_parts:
            conv_x_values = np.concatenate(conv_x_parts)
            convolved_values = np.concatenate(conv_y_parts)
        else:
            conv_x_values = np.empty(0, dtype=float)
            convolved_values = np.empty(0, dtype=float)
        conv_data = (conv_x_values, np.asarray(convolved_values, dtype=float))
        self._convolution_cache[conv_key] = conv_data
        return conv_data

    def _selected_series(self):
        series = []
        for cell_id in self.cell_ids:
            series_data = self._series_for_cell(cell_id)
            if series_data is None:
                continue
            x_values, y_values = series_data
            series.append((cell_id, x_values, y_values))
        return series

    def _configure_data_item(self, data_item):
        data_item.setClipToView(True)
        data_item.setDownsampling(auto=True, method="peak")
        data_item.setSkipFiniteCheck(True)
        if hasattr(data_item, "setDynamicRangeLimit"):
            data_item.setDynamicRangeLimit(1e6)
        return data_item

    def _display_point_budget(self, series_count=1):
        width = 0
        try:
            width = int(self.plot_widget.width())
        except RuntimeError:
            width = 0
        curve_count = max(1, int(series_count) * 2)
        per_curve_budget = int(max(1, width) * 8 / curve_count)
        return max(1200, min(12000, per_curve_budget))

    @staticmethod
    def _peak_downsample_finite_arrays(x_values, y_values, max_points):
        x_values = np.asarray(x_values, dtype=float)
        y_values = np.asarray(y_values, dtype=float)
        point_count = len(y_values)
        if point_count <= max_points:
            return x_values, y_values

        bucket_count = max(1, max_points // 2)
        edges = np.linspace(0, point_count, bucket_count + 1, dtype=int)
        sampled_x = []
        sampled_y = []
        for start, stop in zip(edges[:-1], edges[1:]):
            if stop <= start:
                continue
            y_bucket = y_values[start:stop]
            x_bucket = x_values[start:stop]
            finite_mask = np.isfinite(y_bucket)
            if not np.any(finite_mask):
                continue
            finite_indexes = np.flatnonzero(finite_mask)
            finite_values = y_bucket[finite_mask]
            min_local = int(finite_indexes[int(np.argmin(finite_values))])
            max_local = int(finite_indexes[int(np.argmax(finite_values))])
            ordered = sorted((min_local, max_local))
            for local_index in ordered:
                sampled_x.append(float(x_bucket[local_index]))
                sampled_y.append(float(y_bucket[local_index]))

        if not sampled_x:
            return np.empty(0, dtype=float), np.empty(0, dtype=float)
        return np.asarray(sampled_x, dtype=float), np.asarray(sampled_y, dtype=float)

    def _peak_downsample_arrays(self, x_values, y_values, max_points=None):
        x_values = np.asarray(x_values, dtype=float)
        y_values = np.asarray(y_values, dtype=float)
        point_count = len(y_values)
        if max_points is None:
            max_points = self._display_point_budget()
        max_points = int(max(2, max_points))
        if point_count <= max_points:
            return x_values, y_values

        runs = self._finite_runs(x_values, y_values)
        if not runs:
            return np.empty(0, dtype=float), np.empty(0, dtype=float)
        if len(runs) == 1:
            start, stop = runs[0]
            return self._peak_downsample_finite_arrays(x_values[start:stop], y_values[start:stop], max_points)

        total_finite = sum(stop - start for start, stop in runs)
        sampled_x_parts = []
        sampled_y_parts = []
        for start, stop in runs:
            run_length = stop - start
            run_budget = max(2, int(max_points * run_length / max(1, total_finite)))
            run_x, run_y = self._peak_downsample_finite_arrays(
                x_values[start:stop],
                y_values[start:stop],
                run_budget,
            )
            if len(run_x) == 0:
                continue
            if sampled_x_parts:
                sampled_x_parts.append(np.asarray([np.nan], dtype=float))
                sampled_y_parts.append(np.asarray([np.nan], dtype=float))
            sampled_x_parts.append(run_x)
            sampled_y_parts.append(run_y)

        if not sampled_x_parts:
            return np.empty(0, dtype=float), np.empty(0, dtype=float)
        return np.concatenate(sampled_x_parts), np.concatenate(sampled_y_parts)

    def _freeze_segment_arrays(self, freeze_indices, y_min, y_max):
        segment_count = len(freeze_indices)
        x_values = np.repeat(np.asarray(sorted(freeze_indices), dtype=float), 2)
        y_values = np.empty(segment_count * 2, dtype=float)
        y_values[0::2] = float(y_min)
        y_values[1::2] = float(y_max)
        return x_values, y_values

    def _selected_freeze_indices(self):
        freeze_map = self._freeze_index_map()
        unique_freeze_indices = set()
        for cell_id in self.cell_ids:
            unique_freeze_indices.update(freeze_map.get(cell_id, []))
        return unique_freeze_indices

    def _remove_freeze_segments_item(self):
        if self.freeze_segments_item is None:
            return
        try:
            self.plot_item.removeItem(self.freeze_segments_item)
        except Exception:
            pass
        self.freeze_segments_item = None

    def _add_freeze_segments_item(self, freeze_indices, y_min, y_max):
        self.marked_frames = set(freeze_indices)
        if not freeze_indices:
            return
        freeze_x_values, freeze_y_values = self._freeze_segment_arrays(
            freeze_indices,
            y_min,
            y_max,
        )
        self.freeze_segments_item = self.plot_item.plot(
            freeze_x_values,
            freeze_y_values,
            pen=self._freeze_pen(),
            connect="pairs",
        )
        self.freeze_segments_item.setClipToView(False)
        self.freeze_segments_item.setDownsampling(auto=False)
        self.freeze_segments_item.setSkipFiniteCheck(True)

    def update_freeze_rows(self, freeze_rows):
        """Update only the red freeze-frame marker layer."""
        self.freeze_rows = freeze_rows if isinstance(freeze_rows, list) else list(freeze_rows or [])
        self._freeze_map_cache = None
        if self.optical:
            self._update_readout(self._current_frame_x())
        if self.stack.currentWidget() is not self.plot_widget:
            return
        if not self.cell_ids or self._last_grayscale_y_range is None:
            return

        y_min, y_max = self._last_grayscale_y_range
        if y_min is None or y_max is None:
            return

        self.plot_widget.setUpdatesEnabled(False)
        try:
            self._remove_freeze_segments_item()
            self._add_freeze_segments_item(self._selected_freeze_indices(), y_min, y_max)
            if self.current_frame_line is not None:
                self._sync_current_frame_position()
        finally:
            self.plot_widget.setUpdatesEnabled(True)

    def set_brightness_guides(self, event, color):
        """Overlay the selected cell's peak and brightness levels on its mean trace."""
        for guide in getattr(self, "brightness_guides", ()):
            self.plot_item.removeItem(guide)
        self.brightness_guides = []
        if event:
            neutral = pg.mkPen(self.palette().text().color(), style=Qt.DotLine)
            self.brightness_guides.append(pg.InfiniteLine(pos=event["peak"], angle=90, pen=neutral))
            if "threshold" in event:
                for key in ("liquid", "frozen", "threshold"):
                    pen = pg.mkPen(color, style=Qt.DashLine) if key == "threshold" else neutral
                    self.brightness_guides.append(pg.InfiniteLine(pos=event[key], angle=0, pen=pen))
        for guide in self.brightness_guides:
            self.plot_item.addItem(guide, ignoreBounds=True)

    def set_proposed_marks(self, proposals, color):
        """Only draw proposed marks for cells plotted in the current selection."""
        if self.proposal_item is not None:
            self.plot_item.removeItem(self.proposal_item)
            self.proposal_item = None
        self.proposals = {cell: proposals[cell] for cell in self.cell_ids if cell in proposals}
        points = []
        for cell, frames in self.proposals.items():
            series = self._series_for_cell(cell)
            if series is not None:
                points.extend((i, series[1][i]) for i in frames)
        if points:
            self.proposal_item = pg.ScatterPlotItem(
                pos=points, size=10, brush=color, pen=pg.mkPen("w"), name="Proposed",
            )
            self.proposal_item.setZValue(5)
            self.plot_item.addItem(self.proposal_item, ignoreBounds=True)

    def refresh_plot(self, *, preserve_x=False):
        self.plot_widget.setUpdatesEnabled(False)
        try:
            if self.batch is None and (not self.grayscale_headers or not self.grayscale_rows):
                self._clear_plot()
                self._show_message("Run analysis to generate grayscale timeseries.")
                return

            if not self.cell_ids:
                self._clear_plot()
                self._show_message("Select one or more circles to inspect the freeze detection signal.")
                return

            series = self._selected_series()
            if not series:
                self._clear_plot()
                self._show_message("No grayscale timeseries matched the currently selected cells.")
                return

            self._clear_plot()
            legend = getattr(self.plot_item, "legend", None)
            show_legend = 1 < len(series) <= self.LEGEND_CELL_LIMIT
            if legend is not None:
                legend.setVisible(show_legend)
            freeze_map = self._freeze_index_map()
            grayscale_y_min = None
            grayscale_y_max = None
            convolution_y_min = None
            convolution_y_max = None
            unique_freeze_indices = set()
            display_point_budget = self._display_point_budget(len(series))

            for series_index, (cell_id, x_values, y_values) in enumerate(series):
                pen = self._timeseries_pen(series_index)
                display_x_values, display_y_values = self._peak_downsample_arrays(
                    x_values,
                    y_values,
                    max_points=display_point_budget,
                )
                self._configure_data_item(
                    self.plot_item.plot(
                        display_x_values,
                        display_y_values,
                        pen=pen,
                        name=f"Cell {cell_id}" if show_legend else None,
                    )
                )
                finite_y_values = y_values[np.isfinite(y_values)]
                if not len(finite_y_values):
                    continue
                series_y_min = float(np.min(finite_y_values))
                series_y_max = float(np.max(finite_y_values))
                grayscale_y_min = series_y_min if grayscale_y_min is None else min(grayscale_y_min, series_y_min)
                grayscale_y_max = series_y_max if grayscale_y_max is None else max(grayscale_y_max, series_y_max)

                unique_freeze_indices.update(freeze_map.get(cell_id, []))
                if self.mean_only:
                    continue
                if self.optical:
                    conv_x_values, convolved_values = x_values, self._scores_for_cell(cell_id)
                else:
                    conv_x_values, convolved_values = self._convolution_for_cell(cell_id, y_values, x_values)
                if len(convolved_values):
                    finite_convolved_values = convolved_values[np.isfinite(convolved_values)]
                    if len(finite_convolved_values):
                        conv_pen = self._convolution_pen(series_index)
                        conv_display_x, conv_display_y = self._peak_downsample_arrays(
                            conv_x_values,
                            convolved_values,
                            max_points=display_point_budget,
                        )
                        conv_curve_item = pg.PlotCurveItem(
                            conv_display_x,
                            conv_display_y,
                            pen=conv_pen,
                            connect="finite",
                        )
                        self.convolution_view_box.addItem(conv_curve_item)
                        if show_legend:
                            self._configure_data_item(
                                self.plot_item.plot(
                                    np.empty(0, dtype=float),
                                    np.empty(0, dtype=float),
                                    pen=conv_pen,
                                    name=f"Cell {cell_id} SD" if self.optical else f"Cell {cell_id} filter",
                                )
                            )
                        series_conv_min = float(np.min(finite_convolved_values))
                        series_conv_max = float(np.max(finite_convolved_values))
                        convolution_y_min = (
                            series_conv_min if convolution_y_min is None else min(convolution_y_min, series_conv_min)
                        )
                        convolution_y_max = (
                            series_conv_max if convolution_y_max is None else max(convolution_y_max, series_conv_max)
                        )

            self._last_grayscale_y_range = (grayscale_y_min, grayscale_y_max)
            if (
                unique_freeze_indices
                and grayscale_y_min is not None
                and grayscale_y_max is not None
            ):
                self._add_freeze_segments_item(
                    unique_freeze_indices,
                    grayscale_y_min,
                    grayscale_y_max,
                )
            if show_legend and unique_freeze_indices:
                self._configure_data_item(
                    self.plot_item.plot(
                        np.empty(0, dtype=float),
                        np.empty(0, dtype=float),
                        pen=self._freeze_pen(),
                        name="Freeze mark",
                    )
                )

            current_frame_x = self._current_frame_x()
            if current_frame_x is not None:
                self._add_current_frame_line(current_frame_x, include_legend=show_legend)

            if grayscale_y_min is not None and grayscale_y_max is not None:
                padding = max((grayscale_y_max - grayscale_y_min) * 0.08, 1.0)
                self.plot_item.setYRange(grayscale_y_min - padding, grayscale_y_max + padding, padding=0)

            if self.optical:
                threshold = self.analysis_finder["parameters"]["threshold"]
                if convolution_y_max is None:
                    self.plot_item.setTitle("No spatial scores. Check the reference length and analysis windows.")
                self.threshold_line = pg.InfiniteLine(
                    pos=threshold, angle=0, pen=pg.mkPen("#cd811e", width=2, style=Qt.DashLine),
                    movable=True, bounds=(0.01, 255), hoverPen=pg.mkPen("#e88710", width=3),
                )
                self.threshold_line.setToolTip(f"Threshold {threshold:.2f} · Drag to adjust")
                self.threshold_line.setZValue(10)
                self.threshold_line.sigPositionChangeFinished.connect(
                    lambda line: self.threshold_changed.emit(round(line.value(), 2))
                )
                self.convolution_view_box.addItem(self.threshold_line)
                convolution_y_min = 0.0
                convolution_y_max = max(threshold, convolution_y_max or 0.0)
            if (
                convolution_y_min is not None
                and convolution_y_max is not None
            ):
                conv_padding = max((convolution_y_max - convolution_y_min) * 0.08, 0.02 if self.optical else 1.0)
                self.convolution_view_box.setYRange(
                    convolution_y_min - conv_padding,
                    convolution_y_max + conv_padding,
                    padding=0,
                )

            if not preserve_x:
                self.plot_item.enableAutoRange(axis="x")
            self.update_convolution_view_geometry()
            self._show_plot()
        finally:
            self.plot_widget.setUpdatesEnabled(True)
