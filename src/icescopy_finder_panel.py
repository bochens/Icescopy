"""Detection settings and the selected cells’ time series."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from icescopy_cell import finder_for_cells
from icescopy_cell_items import CellSnapshot
from icescopy_finder_preview import FinderPreview, PreviewBatch, finder_button, preview_context
from icescopy_optical_onset import OpticalSettings
from icescopy_preferences import DEFAULT_PREFERENCE_VALUES, FINDER_METHODS, ONSET_MODES
from icescopy_stylesheet import IS_WINDOWS


METHOD_HINTS = {
    "grayscale": "Find a step in mean brightness. Mark the peak or a percentage of the total change.",
    "optical": "Measure the spatial standard deviation (SD) of each frame minus the preceding average.",
}


def separator(right=0):
    rule = QFrame()
    rule.setFrameShape(QFrame.HLine)
    rule.setFixedHeight(1)
    rule.setStyleSheet(f"background: palette(mid); border: none; margin-right: {right}px")
    return rule


class FinderScrollArea(QScrollArea):
    """Keep the controls and graph together when the dock floats."""

    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        panel = self.widget()
        if panel is None:
            return
        panel.arrange(self.viewport().width())


class FinderMethodPicker(QComboBox):
    """Shared menu for session tuning and default preferences."""

    def __init__(self, method):
        super().__init__()
        self.setAccessibleName("Detection method")
        for key, name in FINDER_METHODS.items():
            self.addItem(name, key)
            self.setItemData(self.count() - 1, METHOD_HINTS[key], Qt.ToolTipRole)
        self.set_method(method)

    def set_method(self, method):
        self.setCurrentIndex(self.findData(method))


class FinderFields:
    """Use the same units, ranges and help in Preferences and Freeze Finding."""

    compact = False
    reset_values = DEFAULT_PREFERENCE_VALUES

    def create_finder_fields(self):
        self.freeze_method_field = FinderMethodPicker(self.pref_value("FreezeFinderMethod"))
        self.method_hint = QLabel()
        self.method_hint.setWordWrap(True)
        self.method_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.optical_fields = {
            "OpticalHistoryFrames": self.make_spinbox(1, 1000, self.pref_value("OpticalHistoryFrames")),
            "OpticalSigmaPixels": self.make_double_spinbox(0, 20, self.pref_value("OpticalSigmaPixels"), 2),
            "OpticalThreshold": self.make_double_spinbox(0.01, 255, self.pref_value("OpticalThreshold"), 2),
            "OpticalPersistenceFrames": self.make_spinbox(1, 1000, self.pref_value("OpticalPersistenceFrames")),
            "OpticalResetFrames": self.make_spinbox(0, 10000, self.pref_value("OpticalResetFrames")),
        }
        self.optical_fields["OpticalResetFrames"].setSpecialValueText("Once per window")
        self.freeze_finder_width_field = self.make_double_spinbox(0.1, 100000.0, self.pref_value("FreezeFinderWidth"), 1)
        self.freeze_finder_prominence_field = self.make_double_spinbox(0.1, 1000000.0, self.pref_value("FreezeFinderProminence"), 1)
        self.freeze_finder_head_extend_points_field = self.make_spinbox(0, 1000, self.pref_value("FreezeFinderHeadExtendPoints"))
        self.freeze_finder_tail_extend_points_field = self.make_spinbox(0, 1000, self.pref_value("FreezeFinderTailExtendPoints"))
        self.convolution_half_window_points_field = self.make_spinbox(0, 100000, self.pref_value("ConvolutionHalfWindowPoints"))
        self.convolution_ramp_points_field = self.make_spinbox(0, 1000, self.pref_value("ConvolutionRampPoints"))
        self.brightness_change = QComboBox()
        self.brightness_change.addItem("Darker", False)
        self.brightness_change.addItem("Brighter", True)
        self.brightness_change.setCurrentIndex(int(self.pref_value("FreezeFinderDetectBrightening")))
        self.onset_mode_field = QComboBox()
        for mode, label in ONSET_MODES.items():
            self.onset_mode_field.addItem(label, mode)
        self.set_onset_mode(self.pref_value("FreezeFinderOnsetMode"))
        self.onset_percent_field = self.make_spinbox(1, 100, self.pref_value("FreezeFinderOnsetPercent"))
        self.onset_percent_field.setSuffix("%")
        self.baseline_start_field = self.make_spinbox(1, 9999, self.pref_value("FreezeFinderBaselineStartFrames"))
        self.baseline_end_field = self.make_spinbox(1, 9999, self.pref_value("FreezeFinderBaselineEndFrames"))
        self.baseline_start_field.valueChanged.connect(
            lambda value: self.baseline_end_field.setValue(max(value, self.baseline_end_field.value())))
        self.baseline_end_field.valueChanged.connect(
            lambda value: self.baseline_start_field.setValue(min(value, self.baseline_start_field.value())))

    def set_onset_mode(self, mode):
        # Older rules remain in the recorded run. Stage Peak for the next run.
        self.onset_mode_field.setCurrentIndex(self.onset_mode_field.findData(mode if mode in ONSET_MODES else "off"))

    def update_method_visibility(self):
        optical = self.freeze_method_field.currentData() == "optical"
        hint = METHOD_HINTS[self.freeze_method_field.currentData()]
        self.freeze_method_field.setToolTip(hint)
        self.freeze_method_field.setAccessibleDescription(hint)
        self.method_hint.setText(hint)
        self.optical_group.setVisible(optical)
        self.grayscale_group.setVisible(not optical)

    def make_spinbox(self, minimum, maximum, value):
        widget = QSpinBox()
        widget.setRange(minimum, maximum)
        widget.setValue(int(value))
        return widget

    def make_double_spinbox(self, minimum, maximum, value, decimals):
        widget = QDoubleSpinBox()
        widget.setRange(minimum, maximum)
        widget.setDecimals(decimals)
        widget.setSingleStep(0.1 if decimals else 1.0)
        widget.setValue(float(value))
        return widget

    def reset_finder_defaults(self, *, both=False):
        if both or self.freeze_method_field.currentData() == "optical":
            for key, field in self.optical_fields.items():
                field.setValue(self.reset_values[key])
        if both or self.freeze_method_field.currentData() == "grayscale":
            for key, field in (
                ("FreezeFinderWidth", self.freeze_finder_width_field),
                ("FreezeFinderProminence", self.freeze_finder_prominence_field),
                ("FreezeFinderHeadExtendPoints", self.freeze_finder_head_extend_points_field),
                ("FreezeFinderTailExtendPoints", self.freeze_finder_tail_extend_points_field),
                ("ConvolutionHalfWindowPoints", self.convolution_half_window_points_field),
                ("ConvolutionRampPoints", self.convolution_ramp_points_field),
                ("FreezeFinderOnsetPercent", self.onset_percent_field),
                ("FreezeFinderBaselineStartFrames", self.baseline_start_field),
                ("FreezeFinderBaselineEndFrames", self.baseline_end_field),
            ):
                field.setValue(self.reset_values[key])
            self.brightness_change.setCurrentIndex(int(self.reset_values["FreezeFinderDetectBrightening"]))
            self.set_onset_mode(self.reset_values["FreezeFinderOnsetMode"])

    def build_finder_controls(self, rows):
        section = QWidget()
        grid = QGridLayout(section)
        grid.setContentsMargins(0, 0 if self.compact else 4, 0, 0 if self.compact else 4)
        grid.setHorizontalSpacing(8 - self.popup_inset if self.compact else 14)
        if self.compact:
            grid.setColumnMinimumWidth(1, 156 + 2 * self.popup_inset)
        grid.setVerticalSpacing(4 if self.compact else 10)
        grid.setColumnStretch(0 if self.compact else 2, 1)
        for i, (name, field, hint) in enumerate(rows):
            label = QLabel(name)
            label.setBuddy(field)
            field.setAccessibleName(name)
            field.setToolTip(hint)
            label.setToolTip(hint)
            if field is self.onset_mode_field:
                # Match the method menu width so the full timing choice fits.
                timing = QHBoxLayout()
                timing.setSpacing(8 - self.popup_inset if self.compact else 14)
                timing.addWidget(label)
                timing.addWidget(field, 1)
                if self.compact:
                    field.setAttribute(Qt.WA_LayoutUsesWidgetRect)
                    field.setMinimumHeight(24)
                grid.addLayout(timing, i, 0, 1, 2)
            elif self.compact:
                # Account for the native bezel once, without Qt also subtracting
                # its focus margins from the shared column.
                field.setAttribute(Qt.WA_LayoutUsesWidgetRect)
                field.setFixedWidth(156 + 2 * self.popup_inset if isinstance(field, QComboBox) else 156)
                field.setMinimumHeight(24)
                if self.popup_inset and isinstance(field, QComboBox):
                    # Keep the preceding rows still when the percentage control appears.
                    field.setFixedHeight(26)
                label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            else:
                field.setFixedWidth(155)
            if isinstance(field, (QDoubleSpinBox, QSpinBox)):
                field.setAlignment(Qt.AlignRight)
            if field is not self.onset_mode_field:
                grid.addWidget(label, i, 0)
                grid.addWidget(field, i, 1, Qt.AlignHCenter)
            if self.compact:
                continue
            text = QLabel(hint)
            text.setWordWrap(True)
            font = text.font()
            if font.pointSizeF() > 0:
                font.setPointSizeF(max(10, font.pointSizeF() - 1))
                text.setFont(font)
            text.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            grid.addWidget(text, i, 2)
        return section

    def build_grayscale_group(self):
        for field in (self.freeze_finder_width_field, self.convolution_half_window_points_field,
                      self.convolution_ramp_points_field, self.freeze_finder_head_extend_points_field,
                      self.freeze_finder_tail_extend_points_field):
            field.setSuffix(" frames")
        self.convolution_half_window_points_field.setSpecialValueText("Whole series")
        baseline = QWidget()
        baseline.setFocusProxy(self.baseline_start_field)
        span = QHBoxLayout(baseline)
        span.setContentsMargins(0, 0, 0, 0)
        span.setSpacing(4)
        for field, name in ((self.baseline_start_field, "Nearest baseline frame"),
                            (self.baseline_end_field, "Farthest baseline frame")):
            if span.count():
                span.addWidget(QLabel("–"))
            field.setAccessibleName(name)
            field.setAlignment(Qt.AlignRight)
            field.setKeyboardTracking(False)
            field.setAttribute(Qt.WA_LayoutUsesWidgetRect)
            span.addWidget(field, 1)
        main = [
            ("Brightness change", self.brightness_change,
             "Choose the brightness change you see when a droplet freezes."),
            ("Peak width", self.freeze_finder_width_field,
             "Ignore peaks narrower than this many frames."),
            ("Peak prominence", self.freeze_finder_prominence_field,
             "Minimum rise of the filtered peak above its surroundings, in step filter units."),
            ("Half window", self.convolution_half_window_points_field,
             "Frames on each side of the change. Zero uses the whole series."),
            ("Timing", self.onset_mode_field,
             "Mark the filtered peak or the first confirmed crossing of a brightness level."),
            ("Total change", self.onset_percent_field,
             "Fraction of the change between the two median brightness levels. "
             "The next image must confirm the crossing."),
            ("Baseline (frames)", baseline,
             "Use frames this far before and after the peak for the two medians. "
             "The outer frame also limits the search for the crossing."),
        ]
        advanced = [
            ("Ramp", self.convolution_ramp_points_field,
             "Length of the transition in the step filter. Increase for more gradual changes."),
            ("Extend start", self.freeze_finder_head_extend_points_field,
             "Repeat the first value to detect events near the start."),
            ("Extend end", self.freeze_finder_tail_extend_points_field,
             "Repeat the last value to detect events near the end."),
        ]
        group = self.build_finder_controls(main + advanced)
        grid = group.layout()
        self.total_controls = []
        for field in (self.onset_percent_field, baseline):
            row = grid.getItemPosition(grid.indexOf(field))[0]
            self.total_controls.extend(grid.itemAtPosition(row, col).widget() for col in range(grid.columnCount()))
        self.onset_mode_field.currentIndexChanged.connect(self.update_onset_controls)
        self.update_onset_controls()
        if not self.compact:
            return group
        self.advanced_button = finder_button("Show advanced")
        self.advanced_button.setToolTip("Show or hide the ramp and extension settings.")
        self.advanced_rows = [group.layout().itemAtPosition(row, col).widget()
                              for row in range(len(main), len(main + advanced)) for col in (0, 1)]
        for widget in self.advanced_rows:
            widget.hide()
        self.advanced_button.clicked.connect(self.toggle_advanced)
        return group

    def update_onset_controls(self):
        show_percent = self.onset_mode_field.currentData() == "total"
        for widget in self.total_controls:
            widget.setVisible(show_percent)

    def toggle_advanced(self):
        show = self.advanced_rows[0].isHidden()
        for widget in self.advanced_rows:
            widget.setVisible(show)
        self.advanced_button.setText("Hide advanced" if show else "Show advanced")
        self.update_hint_visibility()

    def build_optical_group(self):
        fields = self.optical_fields
        fields["OpticalHistoryFrames"].setSuffix(" frames")
        fields["OpticalPersistenceFrames"].setSuffix(" frames")
        fields["OpticalResetFrames"].setSuffix(" quiet frames")
        fields["OpticalHistoryFrames"].setPrefix("Last ")
        fields["OpticalSigmaPixels"].setSuffix(" px")
        fields["OpticalThreshold"].setSingleStep(0.05)
        return self.build_finder_controls([
            ("Threshold (SD)", fields["OpticalThreshold"],
             "Minimum spatial standard deviation (SD) of pixel changes. Motion or melting may also trigger a mark."),
            ("Persistence", fields["OpticalPersistenceFrames"],
             "Mark the first of this many consecutive frames above the threshold."),
            ("Repeat detection", fields["OpticalResetFrames"],
             "Zero gives one mark per window. To detect another event, require this many frames at or below the threshold."),
            ("Compare with", fields["OpticalHistoryFrames"],
             "Average this many preceding frames. Gaps restart the reference."),
            ("Smoothing (σ)", fields["OpticalSigmaPixels"],
             "Gaussian smoothing in pixels. Zero turns it off. Larger values can hide small changes."),
        ])


class FreezeFindingPanel(QWidget, FinderFields):
    """Tune the current selection directly on the freeze finding plot."""

    compact = True

    def __init__(self, window):
        super().__init__()
        self.main_window = window
        self.preview_job = None
        self.close_after_preview = False
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(100)
        self.preview_timer.timeout.connect(self.prepare_previews)
        # macOS paints the popup bezel six points inside each edge. Reserve
        # that much space for the other controls so the visible edges line up.
        self.popup_inset = 6 if QApplication.style().objectName() == "macos" else 0
        self.create_finder_fields()
        self.optical_group = self.build_optical_group()
        self.grayscale_group = self.build_grayscale_group()
        self.reset_finder_button = finder_button("Reset settings")
        self.reset_finder_button.setToolTip("Restore the current method’s values from Preferences.")
        self.reset_finder_button.clicked.connect(self.reset_finder_defaults)
        self.selected_button = finder_button("Run on selected")
        self.selected_button.clicked.connect(lambda: window.outputData(selected_only=True))
        self.run_button = finder_button("Run all")
        self.run_button.setToolTip("Replace the freeze marks for all circles using these settings. Undo is available.")
        self.run_button.clicked.connect(window.outputData)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.settings = QWidget()
        layout.setSpacing(0)
        self.settings_grid = QGridLayout(self.settings)
        self.settings_grid.setContentsMargins(12, 6, 12 - self.popup_inset, 8)
        self.settings_grid.setSpacing(6)
        self.method_row = QWidget()
        method = QHBoxLayout(self.method_row)
        method.setContentsMargins(0, 0, 0, 0)
        method.setSpacing(8 - self.popup_inset)
        title = QLabel("Method")
        title.setBuddy(self.freeze_method_field)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        method.addWidget(title)
        method.addWidget(self.freeze_method_field, 1)
        hint_font = self.method_hint.font()
        hint_font.setPointSizeF(max(10, hint_font.pointSizeF() - 1))
        self.method_hint.setFont(hint_font)
        self.method_hint.setContentsMargins(0, 0, self.popup_inset, 0)
        self.method_rule = separator(self.popup_inset)

        fields = QWidget()
        settings = QVBoxLayout(fields)
        settings.setContentsMargins(0, 0, 0, 0)
        settings.setSpacing(0)
        settings.addWidget(self.optical_group)
        settings.addWidget(self.grayscale_group)
        settings.addStretch()
        self.fields_scroll = QScrollArea()
        self.fields_scroll.setWidgetResizable(True)
        self.fields_scroll.setFrameShape(QFrame.NoFrame)
        self.fields_scroll.setWidget(fields)
        fields.setAutoFillBackground(False)
        self.fields_scroll.viewport().setAutoFillBackground(False)
        self.fields_scroll.setMinimumHeight(70)
        if IS_WINDOWS:
            # On short screens scroll the parameters, keeping actions and plot visible.
            self.fields_scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)

        self.footer = QWidget()
        footer = QVBoxLayout(self.footer)
        footer.setContentsMargins(0, 0, self.popup_inset, 0)
        footer.setSpacing(2)
        scope = QHBoxLayout()
        scope.setSpacing(8)
        policy = self.advanced_button.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.advanced_button.setSizePolicy(policy)
        scope.addWidget(self.advanced_button, 1)
        scope.addWidget(self.reset_finder_button, 1)
        footer.addLayout(scope)
        footer.addWidget(separator())
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.selected_button, 3)
        actions.addWidget(self.run_button, 2)
        footer.addLayout(actions)

        self.finder_preview = FinderPreview(window)
        layout.addWidget(self.settings)
        self.divider = QFrame()
        self.divider.setStyleSheet("background: palette(mid); border: none")
        layout.addWidget(self.divider)
        layout.addWidget(self.finder_preview, 1)
        self.column_width = max(328, self.method_row.sizeHint().width() + 24,
                                self.footer.minimumSizeHint().width() + 24)
        self.arrangement = None
        self.arrange(self.column_width + 640)
        self.finder_preview.reveal_settings.toggled.connect(self.settings.setVisible)
        self.finder_preview.reveal_settings.toggled.connect(self.divider.setVisible)
        self.finder_preview.threshold_changed.connect(self.optical_fields["OpticalThreshold"].setValue)
        self.finder_preview.calculate.clicked.connect(self.prepare_previews)
        self.finder_preview.frame_requested.connect(window.navigate_to_image)
        self.freeze_method_field.currentIndexChanged.connect(self.settings_changed)
        self.finder_preview.zoom.toggled.connect(self.update_finder_preview)
        for field in (*self.optical_fields.values(), *self.grayscale_fields().values()):
            field.valueChanged.connect(self.settings_changed)
        self.brightness_change.currentIndexChanged.connect(self.settings_changed)
        self.onset_mode_field.currentIndexChanged.connect(self.settings_changed)
        self.loading_settings = False
        self.tuned = False
        self.refresh_context()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange(event.size().width())
        self.update_hint_visibility()

    def update_hint_visibility(self):
        # Preserve room for the parameters first. The method tooltip is
        # available even when the dock is too short for the inline explanation.
        stacked, split = self.arrangement
        advanced = not self.grayscale_group.isHidden() and not self.advanced_rows[0].isHidden()
        show_percent = not self.grayscale_group.isHidden() and not self.onset_percent_field.isHidden()
        min_height = 380 if show_percent else 324
        self.method_hint.setVisible(split or (not stacked and self.height() >= min_height and not advanced))

    def arrange(self, width):
        # A floating dock can fit two short columns above the plot before it
        # needs to stack the whole form. Keep related labels and values together.
        # At 150% scaling even a 1440-pixel screen has only 960 logical
        # pixels. The preview wraps its legend and tools at narrow widths.
        stacked = width < self.column_width + (480 if IS_WINDOWS else 640)
        split = stacked and width >= 2 * self.column_width
        if self.arrangement == (stacked, split):
            return
        self.arrangement = (stacked, split)
        self.layout().setDirection(QBoxLayout.TopToBottom if stacked else QBoxLayout.LeftToRight)
        self.settings.setFixedWidth(self.column_width * (2 if split else 1))
        self.layout().setAlignment(self.settings, Qt.AlignHCenter if stacked else Qt.Alignment())
        self.settings.setMinimumHeight((184 if split else 302) if stacked else 0)
        self.settings.setMaximumHeight((216 if split else 352) if stacked else 16777215)
        self.finder_preview.setMinimumHeight(260 if stacked else 0)
        if stacked:
            self.divider.setMinimumSize(0, 1)
            self.divider.setMaximumSize(16777215, 1)
        else:
            self.divider.setMinimumSize(1, 0)
            self.divider.setMaximumSize(1, 16777215)
        grid = self.settings_grid
        for item in (self.method_row, self.method_hint, self.method_rule, self.fields_scroll, self.footer):
            grid.removeWidget(item)
        grid.addWidget(self.method_row, 0, 0)
        grid.addWidget(self.method_hint, 1, 0)
        grid.addWidget(self.method_rule, 2, 0)
        grid.setRowStretch(3, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1 if split else 0)
        if split:
            grid.addWidget(self.fields_scroll, 0, 1, 5, 1)
        else:
            grid.addWidget(self.fields_scroll, 3, 0)
        grid.addWidget(self.footer, 4, 0)
        self.update_hint_visibility()

    @property
    def reset_values(self):
        return self.main_window.finder_defaults

    def pref_value(self, key):
        return self.reset_values[key]

    def load_run_settings(self):
        run = finder_for_cells(self.main_window.analysis_finder, self.finder_preview.selection)
        if run.get("method") == "mixed":
            return
        method = run.get("method", self.pref_value("FreezeFinderMethod"))
        self.freeze_method_field.set_method(method)
        params = run.get("parameters", {})
        if method == "optical":
            for name, key in (("history", "OpticalHistoryFrames"), ("sigma", "OpticalSigmaPixels"),
                              ("threshold", "OpticalThreshold"), ("persistence", "OpticalPersistenceFrames"),
                              ("reset", "OpticalResetFrames")):
                if name in params:
                    self.optical_fields[key].setValue(params[name])
        else:
            for name, field in self.grayscale_fields().items():
                if name == "onset_percent" and params.get("onset_mode") != "total":
                    continue
                if name in params:
                    field.setValue(params[name])
            if "detect_brightening" in params:
                self.brightness_change.setCurrentIndex(int(params["detect_brightening"]))
            if "onset_mode" in params:
                self.set_onset_mode(params["onset_mode"])

    def grayscale_fields(self):
        return {
            "width": self.freeze_finder_width_field,
            "prominence": self.freeze_finder_prominence_field,
            "head_extend_points": self.freeze_finder_head_extend_points_field,
            "tail_extend_points": self.freeze_finder_tail_extend_points_field,
            "convolution_half_window_points": self.convolution_half_window_points_field,
            "convolution_ramp_points": self.convolution_ramp_points_field,
            "onset_percent": self.onset_percent_field,
            "baseline_start_frames": self.baseline_start_field,
            "baseline_end_frames": self.baseline_end_field,
        }

    def grayscale_parameters(self):
        parameters = {key: field.value() for key, field in self.grayscale_fields().items()}
        parameters["detect_brightening"] = self.brightness_change.currentData()
        parameters["onset_mode"] = self.onset_mode_field.currentData()
        return parameters

    def refresh_context(self):
        window = self.main_window
        preview = self.finder_preview
        new_results = window.grayscale_results_rows is not preview.rows
        new_source = preview.source_paths is not window.imagePaths
        previous_selection = preview.selection
        changed = preview.refresh_cells(window)
        if new_results or new_source:
            self.tuned = False
        if new_results or new_source or (previous_selection != preview.selection and not self.tuned):
            self.loading_settings = True
            try:
                if new_source or "by_cell" in (window.analysis_finder or {}):
                    self.reset_finder_defaults(both=True)
                self.load_run_settings()
            finally:
                self.loading_settings = False
        available = bool(preview.active_ids and window.frame_count()) and not window.output_state
        self.run_button.setEnabled(available)
        ids = preview.selection
        self.selected_button.setEnabled(available and bool(ids))
        self.run_button.setText(f"Run all ({len(preview.active_ids)})")
        self.selected_button.setText(f"Run on selected ({len(ids)})")
        label = "Cell" if len(ids) == 1 else "Cells"
        names = ", ".join(map(str, ids))
        self.selected_button.setToolTip(
            f"Replace marks for {label} {names} using these settings. Undo is available." if ids else
            "Select circles in the image or Cells list."
        )
        if changed:
            self.update_finder_preview()

    def settings_changed(self):
        if self.loading_settings:
            return
        self.tuned = True
        self.update_finder_preview()

    def update_finder_preview(self):
        self.update_method_visibility()
        grayscale = self.freeze_method_field.currentData() == "grayscale"
        self.advanced_button.setVisible(grayscale)
        self.update_hint_visibility()
        run = finder_for_cells(self.main_window.analysis_finder, self.finder_preview.selection)
        self.finder_preview.show_signal(
            self.main_window,
            optical=self.optical_settings() if self.freeze_method_field.currentData() == "optical" else None,
            grayscale=self.grayscale_parameters(),
            mixed=not self.tuned and run.get("method") == "mixed",
        )
        self.schedule_previews()

    def optical_settings(self):
        return OpticalSettings.from_preferences({
            key: field.value() for key, field in self.optical_fields.items()
        })

    def showEvent(self, event):
        super().showEvent(event)
        self.schedule_previews()

    def cancel_previews(self):
        self.preview_timer.stop()
        if self.preview_job is not None:
            self.preview_cancelled = True
            self.preview_job.requestInterruption()

    def schedule_previews(self):
        preview = self.finder_preview
        self.preview_timer.stop()
        if self.preview_job is not None:
            batch = self.preview_job.preview_batch
            if batch.context != preview.context or batch.optical_key != preview.image_key:
                self.cancel_previews()
        if not preview.needs_data or not self.isVisible() or self.main_window.output_state:
            return
        if not preview.ranges:
            preview.empty.setText("No frames inside the analysis windows.")
            return
        if self.preview_job is None:
            self.preview_timer.start()

    def prepare_previews(self):
        window = self.main_window
        preview = self.finder_preview
        self.preview_timer.stop()
        if self.preview_job is not None or window.output_state or not self.isVisible() or not preview.needs_data:
            return
        if preview.context != preview_context(window):
            self.refresh_context()
            return
        # The viewer stays editable during preparation. The worker must not hold
        # references to graphics items which might be moved or deleted.
        def snapshot(items):
            return [CellSnapshot(c.circle_positions, c.circle_sizes, c.circle_pixel_positions, c.cell_id)
                    for c in items]

        ranges = preview.ranges
        frames = [[] for _ in range(window.frame_count())]
        fixed = None if getattr(window, "keyframe_list", ()) else snapshot(window.cell_items)
        for start, end in ranges:
            for t in range(start, end + 1):
                frames[t] = fixed if fixed is not None else snapshot(window.keyframe_interpolation(t))
        worker = window.create_analysis_worker(frames, ranges, self)
        worker.preview_only = True
        worker.preview_batch = PreviewBatch(preview.context, worker.optical_settings)
        self.preview_job = worker
        self.preview_cancelled = False
        preview.calculate.hide()
        worker.finished.connect(self.finish_previews)
        worker.start()

    def finish_previews(self):
        worker = self.preview_job
        worker.wait()
        self.preview_job = None
        worker.deleteLater()
        window = self.main_window
        if self.close_after_preview:
            self.close_after_preview = False
            window.close()
            return
        if window.output_state:
            return
        preview = self.finder_preview
        batch = worker.preview_batch
        if batch.context != preview_context(window):
            self.refresh_context()
        elif self.preview_cancelled or batch.optical_key != preview.image_key:
            self.update_finder_preview()
        elif worker.analysis_error is not None:
            preview.summary.setText(f"Preview failed · {worker.analysis_error}")
            preview.empty.setText("Unable to prepare previews.")
            preview.calculate.show()
            window.log(worker.analysis_traceback)
        else:
            window.preview_batch = batch
            self.refresh_context()
