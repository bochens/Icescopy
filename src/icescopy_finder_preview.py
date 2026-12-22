"""Show proposed freeze frames on the selected cells’ existing plot."""

from dataclasses import asdict

import cv2
import numpy as np
from PySide6.QtCore import QEvent, Qt, Signal, QSize
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QBoxLayout, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from icescopy_cell import finder_for_cells
from icescopy_freezfinder import compute_freeze_event_indexes
from icescopy_optical_onset import optical_event_indexes


class DifferenceImages:
    """Display pixels only. The detection score always uses the original float pixels."""

    def __init__(self, count, side):
        self.side = side
        self.pixels = np.empty((count, side, side), dtype=np.int8)
        self.shapes = np.zeros((count, 2), dtype=np.uint8)

    def add(self, frame, change, valid):
        pixels = np.where(valid, change, 0)
        if max(change.shape) > self.side:
            scale = self.side / max(change.shape)
            size = tuple(max(1, round(n * scale)) for n in change.shape[::-1])
            pixels = cv2.resize(pixels, size, interpolation=cv2.INTER_AREA)
            valid = cv2.resize(valid.astype(np.uint8), size, interpolation=cv2.INTER_NEAREST).astype(bool)
        values = np.rint(np.clip(pixels / 6, -1, 1) * 127).astype(np.int8)
        values[~valid] = -128
        h, w = values.shape
        self.pixels[frame, :h, :w] = values
        self.shapes[frame] = h, w

    def has_frame(self, frame):
        return 0 <= frame < len(self.shapes) and self.shapes[frame, 0] > 0

    def pixmap(self, frame):
        h, w = self.shapes[frame]
        values = self.pixels[frame, :h, :w]
        strength = values[..., None].astype(np.float32) / 127
        white = np.array([250, 249, 245])
        color = np.where(strength < 0, [18, 72, 159], [202, 50, 35])
        rgba = np.empty((*values.shape, 4), dtype=np.uint8)
        rgba[..., :3] = white + np.minimum(abs(strength), 1) * (color - white)
        rgba[..., 3] = np.where(values == -128, 0, 255)
        image = QImage(rgba.data, rgba.shape[1], rgba.shape[0], rgba.strides[0], QImage.Format_RGBA8888)
        return QPixmap.fromImage(image).scaled(70, 70, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def preview_context(window):
    """Identify the pixels and trajectories used for measurement, independent of selection and marks."""
    def geometry(items):
        return tuple((int(c.cell_id), tuple(c.circle_pixel_positions), c.circle_sizes) for c in items)

    keys = getattr(window, "keyframe_list", ())
    tracks = tuple((t, geometry(window.keyframe_cell_items_dict[t])) for t in keys)
    return (
        id(window.imagePaths), id(getattr(window, "frame_source", None)),
        window.frame_count(), tuple(window.analysis_frame_ranges()), window.video_grayscale_mode,
        window.image_edit_exposure, window.image_edit_contrast,
        dict(getattr(window, "image_edit_uniform_exposure_offsets", {})),
        window.current_image_edit_crop_state() if window.frame_count() else None,
        tracks or geometry(window.cell_items),
    )


class PreviewBatch:
    """Collect all circles in one pass. Only a completed batch reaches the widgets."""

    def __init__(self, context, settings):
        self.context = context
        self.optical_key = (settings.history, settings.sigma) if settings else None
        self.images = {}

    def prepare(self, count, ids):
        self.columns = {f"cell_{cell_id}": i for i, cell_id in enumerate(ids)}
        self.means = np.full((count, len(ids)), np.nan)
        if self.optical_key:
            self.scores = np.full_like(self.means, np.nan)
            # Share one thumbnail budget across the recording, not one per droplet.
            side = min(64, max(1, int(np.sqrt(32_000_000 / max(1, count * len(ids))))))
            self.images = {label: DifferenceImages(count, side) for label in self.columns}


def finder_button(text):
    """Use the platform push button metrics for every text action in the dock."""
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setFixedHeight(button.sizeHint().height())
    return button


class TraceKey(QLabel):
    """A legend sample drawn with the pen used on the plot."""

    def __init__(self, shape="line"):
        super().__init__()
        self.shape = shape
        self.pen = QPen()
        self.setContentsMargins(22 if shape == "line" else 14, 0, 0, 0)

    def configure(self, label, pen):
        self.pen = pen
        self.setText(label)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(self.pen)
        y = self.height() // 2
        if self.shape == "point":
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setBrush(self.pen.color())
            painter.drawEllipse(1, y - 4, 8, 8)
        else:
            painter.drawLine(0, y, 17, y)
        painter.end()


class FinderPreview(QWidget):
    """Compare proposed events with the recorded marks without writing either."""

    CURRENT_TILE_COLOR = "#ffcc00"
    CURRENT_CAPTION = (f"background-color: {CURRENT_TILE_COLOR}; color: black; "
                       "font-weight: bold; border-radius: 2px;")

    threshold_changed = Signal(float)
    frame_requested = Signal(int)

    def __init__(self, window):
        super().__init__()
        self.rows = None
        self.source_paths = None
        self.batch = None
        self.images = None
        self.image_key = None
        self.selection = ()
        self.marks = ()
        self.style = {}
        self.context = None
        self.current_frame = None
        self.zoomed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 8)
        layout.setSpacing(4)
        self.header = QBoxLayout(QBoxLayout.LeftToRight)
        self.header.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(16)
        self.comparison = bar
        self.plot = window.grayscale_plot_widget
        self.chart = self.plot.plot_widget
        self.plot.threshold_changed.connect(self.threshold_changed)
        self.plot.method_label.hide()
        self.plot.frame_readout.hide()
        self.calculate = finder_button("Retry")
        self.calculate.setToolTip("Retry the preview for the selected circles.")
        self.calculate.hide()
        bar.addWidget(self.calculate)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        self.recorded_key = TraceKey()
        self.proposed_key = TraceKey("point")
        self.shift = QLabel()
        for label in (self.summary, self.recorded_key, self.proposed_key, self.shift):
            bar.addWidget(label)
        bar.addStretch()
        self.header.addLayout(bar, 1)
        self.tools = QHBoxLayout()
        self.tools.setSpacing(8)
        self.header.addLayout(self.tools)
        layout.addLayout(self.header)
        self.panel = QWidget()
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(6)
        self.empty = QLabel()
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty, 1)
        dark = self.palette().window().color().lightness() < 128
        self.shift.setStyleSheet("color: #bfc1c4;" if dark else "color: #55595e;")
        self.preview_color = "#69e7d6" if dark else "#00756b"
        self.chart.setBackground(self.palette().base().color())
        self.plot.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.plot.setMinimumHeight(82)
        self.chart.showGrid(x=True, y=True, alpha=0.12)
        self.chart.scene().sigMouseClicked.connect(self.inspect_frame)
        self.main_window = window
        self.dragging_frame = False
        self.chart.viewport().installEventFilter(self)
        self.plot.layout().setContentsMargins(0, 0, 0, 0)
        panel_layout.addWidget(self.plot, 1)
        self.brightness_readout = QLabel()
        self.brightness_readout.setAlignment(Qt.AlignCenter)
        self.brightness_readout.setWordWrap(True)
        self.brightness_readout.hide()
        panel_layout.addWidget(self.brightness_readout)
        self.strip = QWidget()
        self.strip.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        strip_layout = QHBoxLayout(self.strip)
        strip_layout.setContentsMargins(0, 0, 0, 0)
        strip_layout.setSpacing(0)
        self.go_to_onset = finder_button("Go to proposed")
        self.go_to_onset.clicked.connect(lambda: self.request_frame(self.events[0]))
        self.tools.addWidget(self.go_to_onset)
        self.view_button = finder_button("View")
        view_menu = QMenu(self.view_button)
        self.view_button.setMenu(view_menu)
        self.tools.addWidget(self.view_button)
        self.zoom = view_menu.addAction("Zoom to proposed frame")
        self.zoom.setCheckable(True)
        self.zoom.setToolTip("Show 15 frames on either side of the first proposed freeze mark.")
        self.differences = view_menu.addAction("Frame differences")
        self.differences.setCheckable(True)
        self.differences.setChecked(True)
        self.differences.toggled.connect(self.update_strip)
        self.reveal_settings = view_menu.addAction("Detection settings")
        self.reveal_settings.setCheckable(True)
        self.reveal_settings.setChecked(True)
        self.scale = QLabel()
        self.scale.setAlignment(Qt.AlignCenter)
        self.scale.setContentsMargins(0, 0, 16, 0)
        self.scale.setFixedWidth(self.scale.fontMetrics().horizontalAdvance("Spatial SD     255.00") + 16)
        self.scale.setToolTip("Spatial SD for the current frame. Each image shows the change from its preceding average. "
                              "Color saturates at ±6 gray levels.")
        self.darker = "#79b9ff" if dark else "#165aaf"
        self.brighter = "#ff9388" if dark else "#b52c23"
        strip_layout.addStretch()
        strip_layout.addWidget(self.scale)
        self.tile_row = QHBoxLayout()
        self.tile_row.setSpacing(8)
        self.tiles = []
        self.tile_count = 0
        self.first_tile = 0
        self.tile_icons = {}
        strip_layout.addLayout(self.tile_row)
        strip_layout.addStretch()
        panel_layout.addWidget(self.strip)
        layout.addWidget(self.panel, 1)

    def add_tile(self):
        index = len(self.tiles)
        column = QVBoxLayout()
        column.setSpacing(2)
        picture, caption = QToolButton(), QLabel()
        picture.setAutoRaise(True)
        picture.clicked.connect(lambda: self.request_frame(self.first_tile + index))
        caption.setAlignment(Qt.AlignCenter)
        font = caption.font()
        font.setPointSizeF(max(10, font.pointSizeF() - 1))
        caption.setFont(font)
        column.addWidget(picture, 0, Qt.AlignCenter)
        column.addWidget(caption, 0, Qt.AlignCenter)
        self.tile_row.addLayout(column)
        self.tiles.append((picture, caption))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.align_header()
        self.update_strip()

    def align_header(self):
        available = self.contentsRect().width() - self.tools.sizeHint().width() - 8
        wrap = self.comparison.sizeHint().width() > available
        self.header.setDirection(QBoxLayout.TopToBottom if wrap else QBoxLayout.LeftToRight)
        self.header.setSpacing(2 if wrap else 8)
        self.tools.setAlignment(Qt.AlignRight)

    def update_strip(self):
        visible = self.images is not None and self.differences.isChecked() and self.height() >= 235
        self.strip.setVisible(visible)
        if not visible:
            self.tile_icons.clear()
            return

        side = 48 if self.height() < 308 else 64
        gap = self.tile_row.spacing()
        available = self.contentsRect().marginsRemoved(self.layout().contentsMargins()).width()
        self.scale.setVisible(self.width() >= 720)
        if not self.scale.isHidden():
            available -= self.scale.width()
        self.tile_count = min(self.last_frame + 1, max(1, (available + gap) // (side + gap)))
        while len(self.tiles) < self.tile_count:
            self.add_tile()
        for i, (image, caption) in enumerate(self.tiles):
            image.setVisible(i < self.tile_count)
            caption.setVisible(i < self.tile_count)
            if image.minimumWidth() != side:
                image.setFixedSize(side, side)
                image.setIconSize(QSize(side - 8, side - 8))
                caption.setFixedWidth(side)
        self.draw_images()

    def refresh_cells(self, window):
        groups = [window.cell_items, *getattr(window, "keyframe_cell_items_dict", {}).values()]
        active = {int(item.cell_id) for group in groups for item in group}
        ranges = window.analysis_frame_ranges()
        selection = tuple(window.cell_controller.selected_scene_cell_ids())
        context = preview_context(window)
        batch = getattr(window, "preview_batch", None)
        if batch is not None and batch.context != context:
            window.preview_batch = batch = None
        style = window.freeze_plot_style()
        marks = tuple((row[0], row[1]) for row in window.freeze_results_rows if len(row) >= 2)
        changed = (self.source_paths is not window.imagePaths or self.rows is not window.grayscale_results_rows
                   or self.context != context or self.batch is not batch or self.selection != selection
                   or self.marks != marks or self.style != style)
        self.batch = batch
        self.source_paths = window.imagePaths
        self.context = context
        self.active_ids = active
        self.rows = window.grayscale_results_rows
        timing_rows = getattr(window, "freeze_count_timeseries_rows", None)
        changed |= getattr(self, "timing_rows", None) is not timing_rows
        self.timing_rows = timing_rows
        self.columns = set(window.grayscale_results_headers)
        self.run = window.analysis_finder or {}
        self.ranges = ranges
        self.selection = selection
        self.marks = marks
        self.style = style
        self.current_frame = window.get_plot_current_image_index()
        # A zoomed timeline covers only part of the recording.
        self.last_frame = max(0, window.frame_count() - 1)
        return changed

    def request_frame(self, index):
        index = max(0, min(index, self.last_frame))
        self.set_current_frame(index)
        self.frame_requested.emit(index)

    def set_current_frame(self, index, *, force=False):
        self.current_frame = index
        if not self.selection:
            return
        self.plot.set_current_image_index(index, force=force)
        if getattr(self, "brightness_events", None):
            nearest = min(self.brightness_events, key=lambda event: abs(event["peak"] - index))
            if nearest is not self.shown_peak:
                self.shown_peak = nearest
                self.plot.set_brightness_guides(nearest, self.preview_color)
                self.brightness_readout.setText(self.brightness_lines[nearest["peak"]])
        self.draw_images()

    def eventFilter(self, watched, event):
        if watched is not self.chart.viewport():
            return super().eventFilter(watched, event)
        timeline = self.main_window.image_slider
        kind = event.type()
        if kind in (QEvent.Hide, QEvent.UngrabMouse) and self.dragging_frame:
            self.dragging_frame = False
            timeline.setSliderDown(False)
        if kind not in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease):
            return False

        # The existing slider coalesces image reads and records just one history
        # step on release. Keep panning and threshold drags elsewhere on the plot.
        position = event.position().toPoint()
        scene = self.chart.mapToScene(position)
        view = self.chart.getViewBox()
        if self.dragging_frame:
            if kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                self.dragging_frame = False
            scene.setX(scene.x() + self.drag_offset)
            index = round(view.mapSceneToView(scene).x())
            self.main_window.ensure_slider_window_contains_index(index)
            timeline.setSliderPosition(index)
            self.set_current_frame(timeline.sliderPosition(), force=True)
            if not self.dragging_frame:
                timeline.setSliderDown(False)
            return True
        if kind == QEvent.MouseButtonRelease:
            return False
        hit = self.plot.frame_handle_contains(position, scene) and timeline.isEnabled()
        if kind == QEvent.MouseMove:
            if hit:
                watched.setCursor(Qt.SizeHorCursor)
            elif watched.cursor().shape() == Qt.SizeHorCursor:
                watched.unsetCursor()
        elif hit and event.button() == Qt.LeftButton:
            self.dragging_frame = True
            self.drag_offset = self.plot.current_frame_line._pixel_x - position.x()
            timeline.setSliderDown(True)
            return True
        return False

    def inspect_frame(self, event):
        if not self.selection or event.button() != Qt.LeftButton:
            return
        view = self.chart.getViewBox()
        if view.sceneBoundingRect().contains(event.scenePos()):
            self.request_frame(round(view.mapSceneToView(event.scenePos()).x()))

    def draw_images(self):
        if self.images is None or self.strip.isHidden() or self.current_frame is None:
            return
        center = self.current_frame
        score = f"{self.scores[center]:.2f}" if self.images.has_frame(center) else "—"
        self.scale.setText(
            f"Spatial SD &nbsp; <b>{score}</b><br>"
            f'<span style="color:{self.darker}">Darker</span> &nbsp; '
            f'<span style="color:{self.brighter}">Brighter</span>'
        )
        # Center the current frame, then slide the row inward at either end.
        last_start = self.last_frame + 1 - self.tile_count
        self.first_tile = max(0, min(center - self.tile_count // 2, last_start))
        # Reuse overlapping images while scrubbing, retaining just one row.
        icons = {}
        for t, (image, caption) in enumerate(self.tiles[:self.tile_count], self.first_tile):
            caption.setText(str(t))
            # The yellow caption remains visible when a freeze mark owns the border.
            caption_style = self.CURRENT_CAPTION if t == center else ""
            if caption.styleSheet() != caption_style:
                caption.setStyleSheet(caption_style)
                image.setAccessibleDescription("Current frame" if t == center else "")
            if self.images.has_frame(t):
                key = (self.images, t)
                icons[key] = self.tile_icons.get(key) or QIcon(self.images.pixmap(t))
                image.setText("")
                image.setIcon(icons[key])
                score = self.scores[t]
                onset = " · Proposed onset" if t in self.events else ""
                image.setAccessibleName(f"Frame {t} · Spatial SD {score:.3f}{onset}")
                image.setToolTip(image.accessibleName())
            else:
                image.setIcon(QIcon())
                image.setText("—")
                image.setAccessibleName(f"Frame {t} · No difference image")
                image.setToolTip("Insufficient reference pixels or outside the analysis window.")
            if t in self.events:
                border = f"2px solid {self.preview_color}"
            elif t in self.recorded_frames:
                border = f"2px dashed {self.recorded_color}"
            elif t == center:
                border = f"2px solid {self.CURRENT_TILE_COLOR}"
            else:
                border = "1px solid transparent"
            style = ("QToolButton {background: palette(base); border: " + border + ";}"
                     "QToolButton:hover {background: palette(midlight);}"
                     "QToolButton:focus {border-color: palette(highlight);}")
            if image.styleSheet() != style:
                image.setStyleSheet(style)
        self.tile_icons = icons

    def _saved_run(self, label, video_mode):
        run = finder_for_cells(self.run, [label[5:]])
        saved = [tuple(pair) for pair in run.get("ranges", [(0, len(self.rows) - 1)])]
        if saved != self.ranges or run.get("video_mode", video_mode) != video_mode:
            return None
        return run

    def _can_use_saved(self, cell, mode, optical):
        label = f"cell_{cell}"
        run = self._saved_run(label, mode)
        if run is None or f"{label}_grayscale" not in self.columns:
            return False
        if optical is None:
            return True
        params = run.get("parameters", {})
        return (run.get("method") == "optical" and f"{label}_spatial_sd" in self.columns
                and params.get("history") == optical.history and params.get("sigma") == optical.sigma)

    def show_signal(self, window, *, optical, grayscale, mixed):
        self.image_key = (optical.history, optical.sigma) if optical else None
        self.images = None
        self.events = []
        self.calculate.hide()
        self.summary.clear()
        self.summary.setToolTip("")
        self.go_to_onset.setToolTip("")
        self.shift.clear()
        self.shift.hide()
        self.recorded_key.hide()
        self.proposed_key.hide()
        single = len(self.selection) == 1
        cached = self.batch is not None and (not optical or self.batch.optical_key == self.image_key)
        available = cached or all(self._can_use_saved(c, window.video_grayscale_mode, optical)
                                  for c in self.selection)
        self.needs_data = bool(self.selection and not mixed and
                               (not available or (single and optical and not cached)))
        if mixed or not available:
            # Keep the measured grayscale history visible while preparing another filter.
            finder = {"method": "mixed" if mixed else "pending"}
        elif optical:
            finder = {"method": "optical", "parameters": asdict(optical)}
        else:
            finder = {"method": "grayscale", "parameters": grayscale}
        # A previous filter's batch can supply the mean while we wait, but its
        # scores must never override saved scores for the chosen settings.
        use_batch = self.selection and (cached or not available)
        self.plot.update_plot_data(
            window.grayscale_results_headers, self.rows, window.freeze_results_rows, self.selection,
            current_image_index=self.current_frame, analysis_finder=finder,
            batch=self.batch if use_batch else None, **self.style,
        )
        series = self.plot._selected_series()
        proposals = {}
        self.brightness_events = []
        self.shown_peak = None
        self.brightness_readout.hide()
        timing = None
        if available and not mixed:
            if not optical and grayscale["onset_mode"] == "total" and series:
                timing = window.brightness_timing()
            for cell_id, _, means in series:
                values = self.plot._scores_for_cell(cell_id) if optical else means
                proposals[cell_id] = self._events(values, optical, grayscale, timing,
                                                   self.brightness_events if single else None)
        self.plot.set_proposed_marks(proposals, self.preview_color)
        if not self.brightness_events:
            self.plot.set_brightness_guides(None, self.preview_color)
        self.panel.setVisible(bool(series))
        self.empty.setVisible(not series)
        self.go_to_onset.setVisible(single and bool(series))
        if not series:
            if not self.active_ids:
                self.empty.setText("Draw a circle to inspect its history.")
            elif not self.selection:
                self.empty.setText("Select one or more circles to see their history.")
            elif self.needs_data:
                self.empty.setText("Preparing the selected signal…")
            else:
                self.empty.setText("No measurements for this selection in the analysis windows.")
        elif single:
            cell = self.selection[0]
            self.events = proposals.get(cell, [])
            self.recorded_frames = set(self.plot._freeze_index_map().get(cell, ()))
            if optical and cached and not mixed:
                self.images = self.batch.images[f"cell_{cell}"]
                self.scores = self.plot._scores_for_cell(cell)
            self._summarize(cell, optical, grayscale, cell in proposals)
        elif mixed:
            self.summary.setText(f"{len(self.selection)} cells with different recorded settings")
        else:
            self.summary.setText(f"{len(self.selection)} cells selected")
        if self.needs_data and series:
            status = "Preparing frame differences…" if optical else "Preparing grayscale…"
            self.summary.setText(self.summary.text() + "    ·    " + status)
        self.zoom.setEnabled(bool(self.events))
        self.go_to_onset.setEnabled(bool(self.events))
        self.differences.setEnabled(self.images is not None)
        self.align_header()
        self.update_strip()
        if not series:
            self.zoomed = False
            return
        if self.zoom.isChecked() and self.events:
            first = self.events[0]
            self.chart.setXRange(max(0, first - 15), min(self.last_frame, first + 15), padding=0.025)
            self.zoomed = True
        elif self.zoomed:
            self.plot.plot_item.enableAutoRange(axis="x")
            self.zoomed = False
        self.set_current_frame(self.current_frame)
        labels = [self.summary, self.recorded_key, self.proposed_key, self.shift]
        detail = ". ".join(label.text() for label in labels if not label.isHidden())
        self.chart.setAccessibleName(f"Mean grayscale by frame. {detail}")

    def _events(self, values, settings=None, parameters=None, timing=None, details=None):
        events = []
        for start, end in self.ranges:
            if settings:
                events.extend(start + i for i in optical_event_indexes(values[start:end + 1], settings))
            else:
                section = slice(start, end+1)
                marks = compute_freeze_event_indexes(
                    values[section], **parameters, frame_indexes=range(start, end+1),
                    image_datetime_array=timing[0][section] if timing else None,
                    cycle_ids=timing[1][section] if timing and timing[1] is not None else None,
                    brightness_events=details,
                )
                events.extend(start + int(i) for i in marks)
        return events

    def _summarize(self, cell, optical, grayscale, has_proposal):
        current = sorted(self.recorded_frames)
        events = self.events

        def frames(indices):
            if not indices:
                return "none"
            return ", ".join(map(str, indices[:3])) + ("…" if len(indices) > 3 else "")

        self.summary.setText(f"Cell {cell}")
        self.recorded_color = QColor(*self.plot.freeze_line_color).name()
        self.recorded_key.configure(f"Recorded {frames(current)}", self.plot._freeze_pen())
        saved = finder_for_cells(self.run, [cell]).get("parameters", {})
        legacy = {"auto": "Automatic", "relative": f"{saved.get('onset_percent', 50)}% of max change"}
        recorded = legacy.get(saved.get("onset_mode"))
        if saved.get("onset_mode") == "total" and "baseline_start_frames" not in saved:
            recorded = "based on elapsed seconds"
        self.recorded_key.setToolTip(f"Saved timing was {recorded}. Run uses the timing shown in the panel."
                                     if recorded else "")
        self.recorded_key.show()
        if not has_proposal:
            return

        self.proposed_key.configure(f"Proposed {frames(events)}", QPen(QColor(self.preview_color)))
        self.proposed_key.show()
        if len(current) == len(events) == 1:
            shift = events[0] - current[0]
            if shift:
                unit = "frame" if abs(shift) == 1 else "frames"
                self.shift.setText(f"{abs(shift)} {unit} {'later' if shift > 0 else 'earlier'}")
                self.shift.show()
        evidence = "Only Run changes recorded marks."
        if optical and events:
            first = events[0]
            last = first + optical.persistence - 1
            span = f"Frames {first}–{last}" if last > first else f"Frame {first}"
            evidence = f"{span} above {optical.threshold:.2f}. {evidence}"
        elif self.brightness_events:
            self.brightness_lines = {}
            for item in self.brightness_events:
                parts = [f"Peak {item['peak']}"]
                if "threshold" in item:
                    parts.extend([f"Liquid {item['liquid']:.1f}",
                                  f"{grayscale['onset_percent']}% level {item['threshold']:.1f}",
                                  f"Frozen {item['frozen']:.1f}"])
                if item["review"]:
                    parts.append("Review — " + ", ".join(item["review"]))
                self.brightness_lines[item["peak"]] = "    ·    ".join(parts)
            lines = list(self.brightness_lines.values())
            self.brightness_readout.setToolTip("\n".join(lines))
            self.brightness_readout.show()
            evidence = "\n".join([*lines, evidence])
        elif events:
            evidence = f"Filtered peak with half frames rounded up. {evidence}"
        self.proposed_key.setToolTip(evidence)
        self.proposed_key.setAccessibleDescription(evidence)
        self.go_to_onset.setToolTip(evidence)
