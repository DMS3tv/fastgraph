"""
The Measure tab's widgets.

``MeasureTab`` is the Measure page: it builds the queue bar, the controls
between the two plots and the export row around the window's measurement
workspace, and the device controls inside the Inputs overlay. The widgets are
its public attributes; their signals go straight to the window and its
controllers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from dms.audio_engine import is_windows_audio_host
from dms.processing import (
    DEFAULT_GATE_MS,
    DEFAULT_GATE_PRE_MS,
    FEET_TO_METERS,
    GATE_MS_MAX,
    GATE_MS_MIN,
    GATE_PRE_MS_MAX,
    GATE_PRE_MS_MIN,
    TimeGate,
    cutoff_hz_to_gate_ms,
    gate_from_geometry,
    gate_ms_to_cutoff_hz,
)
from dms.style_tokens import mode_tokens
from dms.ui.level_meter import LevelMeterWidget
from dms.ui.measure_controls import _MeasureSubmodeControl, _ResponsiveQueueBar
from dms.ui.modern_button import ModernButton as QPushButton
from dms.ui.modern_spinbox import (
    ModernDoubleSpinBox as QDoubleSpinBox,
)
from dms.ui.modern_spinbox import (
    ModernSpinBox as QSpinBox,
)
from dms.ui.toggle_switch import ToggleSwitch

if TYPE_CHECKING:
    from dms.settings_manager import SettingsManager
    from dms.ui.main_window import MainWindow


class _CollapsedSidebarRail(QFrame):
    """Slim vertical rail shown when the Measurements sidebar is collapsed."""

    expand_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("measure_sidebar_rail")
        self.setProperty("surfaceLevel", "panel")
        self.setFixedWidth(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Expand Measurements sidebar (L)")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 6, 4, 8)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)

        self.expand_btn = QPushButton("»")
        self.expand_btn.setFixedSize(26, 26)
        self.expand_btn.setToolTip("Expand Measurements sidebar (L)")
        self.expand_btn.clicked.connect(self.expand_requested.emit)
        layout.addWidget(self.expand_btn)
        layout.addStretch(1)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.expand_requested.emit()
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        app = QApplication.instance()
        tokens = mode_tokens(app.property("fastgraphVisualMode") if app is not None else "light")
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setPen(QColor(tokens.muted))
        painter.translate(self.width() / 2.0 + 4.0, 96.0)
        painter.rotate(-90.0)
        painter.drawText(-72, 0, "Measurements")
        painter.end()


class MeasureTab(QWidget):
    def __init__(self, window: MainWindow, settings: SettingsManager) -> None:
        super().__init__()
        self._window = window
        self._settings = settings
        self._build_inputs_overlay()

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar_rail = _CollapsedSidebarRail()
        self.sidebar_rail.expand_requested.connect(lambda: self.set_sidebar_visible(True))
        self.sidebar_rail.setVisible(False)
        root.addWidget(self.sidebar_rail)

        self.workspace_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.workspace_splitter.setChildrenCollapsible(True)
        self.workspace_splitter.setHandleWidth(1)

        self.sidebar_container = QWidget()
        self.sidebar_container.setObjectName("measure_sidebar_container")
        self.sidebar_container.setMinimumWidth(340)
        self.sidebar_container.setMaximumWidth(540)
        self._sidebar_container_layout = QVBoxLayout(self.sidebar_container)
        self._sidebar_container_layout.setContentsMargins(0, 0, 0, 0)
        self._sidebar_container_layout.setSpacing(0)

        sidebar_header = QHBoxLayout()
        sidebar_header.setContentsMargins(10, 6, 8, 6)
        sidebar_header.setSpacing(6)
        sidebar_title = QLabel("Measurements")
        sidebar_title.setProperty("tone", "muted")
        sidebar_header.addWidget(sidebar_title, 1)
        self.sidebar_collapse_btn = QPushButton("«")
        self.sidebar_collapse_btn.setFixedSize(26, 26)
        self.sidebar_collapse_btn.setToolTip("Collapse Measurements sidebar (L)")
        self.sidebar_collapse_btn.clicked.connect(lambda: self.set_sidebar_visible(False))
        sidebar_header.addWidget(self.sidebar_collapse_btn)
        self._sidebar_header_widget = QWidget()
        self._sidebar_header_widget.setObjectName("measure_sidebar_header")
        self._sidebar_header_widget.setLayout(sidebar_header)
        self._sidebar_container_layout.addWidget(self._sidebar_header_widget, 0)

        self._sidebar_body_layout = QVBoxLayout()
        self._sidebar_body_layout.setContentsMargins(0, 0, 0, 0)
        self._sidebar_body_layout.setSpacing(0)
        self._sidebar_container_layout.addLayout(self._sidebar_body_layout, 1)
        self.workspace_splitter.addWidget(self.sidebar_container)

        plots = window._plots
        plots.set_header_widget(self._build_queue_bar())
        plots.set_between_plots_widget(self._build_plot_controls())
        plots.set_footer_widget(self._build_export_controls())
        plots.set_two_channel_enabled(window.measure.two_channel_enabled)
        plots.two.set_bottom_mode(window.measure.two_channel_bottom_mode)
        self.workspace_splitter.addWidget(plots)
        self.workspace_splitter.setStretchFactor(0, 0)
        self.workspace_splitter.setStretchFactor(1, 1)
        self.workspace_splitter.setSizes([350, 1050])
        root.addWidget(self.workspace_splitter, 1)

    def set_sidebar_widget(self, widget: QWidget) -> None:
        while self._sidebar_body_layout.count():
            item = self._sidebar_body_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().setParent(None)
        self._sidebar_body_layout.addWidget(widget, 1)

    def set_sidebar_visible(self, visible: bool) -> None:
        visible = bool(visible)
        self.sidebar_container.setVisible(visible)
        self.sidebar_rail.setVisible(not visible)

    def _build_inputs_overlay(self) -> None:
        overlay = QFrame(self._window._tabs)
        overlay.setObjectName("inputs_overlay")
        overlay.setProperty("surfaceLevel", "raised")
        overlay.setMinimumWidth(430)
        overlay.hide()
        layout = QVBoxLayout(overlay)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        layout.addWidget(QLabel("Output Device"))
        self.out_dev_combo = QComboBox()
        self.out_dev_combo.currentIndexChanged.connect(
            self._window.devices.on_output_device_changed
        )
        layout.addWidget(self.out_dev_combo)

        layout.addWidget(QLabel("Input Device"))
        self.in_dev_combo = QComboBox()
        self.in_dev_combo.currentIndexChanged.connect(self._window.devices.on_input_device_changed)
        layout.addWidget(self.in_dev_combo)

        layout.addWidget(QLabel("Input Channel"))
        self.ch_combo = QComboBox()
        self.ch_combo.currentIndexChanged.connect(self._window.devices.on_channel_changed)
        layout.addWidget(self.ch_combo)

        self.active_ch_label = QLabel("Active input channel: —")
        self.active_ch_label.setObjectName("label_channel_active")
        layout.addWidget(self.active_ch_label)

        self.swap_inputs_toggle = ToggleSwitch("Swap L/R inputs")
        self.swap_inputs_toggle.setChecked(
            bool(self._window._settings.get("measure_two_channel_swap_inputs"))
        )
        self.swap_inputs_toggle.setToolTip(
            "Two-channel only. Record output 1 (L) on input 2 and output 2 (R) on "
            "input 1, for a headphone worn backwards or ear inputs wired the other "
            "way round. Results stay labelled by the L/R driver."
        )
        self.swap_inputs_toggle.setVisible(self._window.measure.two_channel_enabled)
        self.swap_inputs_toggle.toggled.connect(
            lambda on: self._window._settings.set("measure_two_channel_swap_inputs", bool(on))
        )
        layout.addWidget(self.swap_inputs_toggle)

        self.advanced_windows_drivers_toggle = ToggleSwitch("Advanced Windows Drivers")
        self.advanced_windows_drivers_toggle.setChecked(
            bool(self._settings.get("windows_advanced_audio_drivers"))
        )
        self.advanced_windows_drivers_toggle.setVisible(is_windows_audio_host())
        self.advanced_windows_drivers_toggle.stateChanged.connect(
            self._window.devices.on_advanced_windows_drivers_changed
        )
        layout.addWidget(self.advanced_windows_drivers_toggle)

        self.refresh_devices_btn = QPushButton("Refresh Devices")
        self.refresh_devices_btn.clicked.connect(self._window.devices.manual_refresh_devices)
        layout.addWidget(self.refresh_devices_btn)

        self.inputs_overlay = overlay
        self.inputs_overlay_animation = QPropertyAnimation(
            overlay,
            b"geometry",
            self._window,
        )
        self.inputs_overlay_animation.setDuration(180)
        self.inputs_overlay_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.inputs_overlay_animation.finished.connect(
            self._window._on_inputs_overlay_animation_finished
        )

    def _build_queue_bar(self) -> QWidget:
        bar = _ResponsiveQueueBar()
        self.queue_bar = bar
        bar.setObjectName("measure_queue_bar")
        bar.setProperty("surfaceLevel", "raised")
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(6)

        primary_widget = QWidget()
        primary_widget.setProperty("layoutRole", "transparent")
        primary = QHBoxLayout(primary_widget)
        primary.setContentsMargins(0, 0, 0, 0)
        primary.setSpacing(8)
        primary.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        progress_widget = QWidget()
        progress_widget.setProperty("layoutRole", "transparent")
        progress = QHBoxLayout(progress_widget)
        progress.setContentsMargins(0, 0, 0, 0)
        progress.setSpacing(8)
        progress.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        outer.addWidget(primary_widget)
        outer.addWidget(progress_widget)

        self.start_queue_btn = QPushButton("Measure")
        self.start_queue_btn.setObjectName("btn_start")
        self.start_queue_btn.clicked.connect(self._window.measure.start_queue)
        primary.addWidget(self.start_queue_btn)

        self.cancel_queue_btn = QPushButton("Cancel Queue")
        self.cancel_queue_btn.setObjectName("btn_cancel")
        self.cancel_queue_btn.clicked.connect(self._window.measure.cancel_queue)
        primary.addWidget(self.cancel_queue_btn)

        self.two_channel_toggle = ToggleSwitch("Two Channel")
        self.two_channel_toggle.setChecked(self._window.measure.two_channel_enabled)
        self.two_channel_toggle.setToolTip(
            "Measure output/input channel 1 as L and channel 2 as R."
        )
        self.two_channel_toggle.stateChanged.connect(self._window.measure.on_two_channel_toggled)
        primary.addWidget(self.two_channel_toggle)

        self.measure_submode_control = _MeasureSubmodeControl()
        self.measure_frequency_button = self.measure_submode_control.frequency_button
        self.measure_balance_button = self.measure_submode_control.balance_button
        self.measure_submode_control.balance_toggled.connect(
            self._window.measure.on_measure_submode_toggled
        )
        self.measure_submode_control.minimum_width_changed.connect(
            self.sync_queue_bar_submode_width
        )
        self.measure_submode_control.setVisible(self._window.measure.two_channel_enabled)
        primary.addWidget(self.measure_submode_control)

        primary.addStretch(1)
        self._add_queue_count_and_level(primary)

        self._add_queue_progress(progress)

        self.queue_primary_widget = primary_widget
        self.queue_primary_layout = primary
        self.queue_progress_widget = progress_widget
        self.queue_progress_layout = progress
        bar.compact_changed.connect(self._set_queue_bar_compact)
        self.queue_bar_compact = True
        self._set_queue_bar_compact(True)
        self.sync_queue_bar_submode_width()
        return bar

    def _add_queue_count_and_level(self, primary: QHBoxLayout) -> None:
        n_label = QLabel("Count")
        n_label.setProperty("tone", "muted")
        primary.addWidget(n_label)
        self.queue_n_spin = QSpinBox()
        self.queue_n_spin.setObjectName("queue_count_spin")
        self.queue_n_spin.setRange(1, 100)
        self.queue_n_spin.setValue(int(self._settings.get("queue_count") or 5))
        self.queue_n_spin.setFixedWidth(84)
        self.queue_n_spin.valueChanged.connect(self._window.measure.on_queue_count_changed)
        primary.addWidget(self.queue_n_spin)

        level_label = QLabel("Output")
        level_label.setProperty("tone", "muted")
        primary.addWidget(level_label)
        self.queue_level_spin = QDoubleSpinBox()
        self.queue_level_spin.setRange(-120.0, 0.0)
        self.queue_level_spin.setSingleStep(0.5)
        self.queue_level_spin.setDecimals(1)
        self.queue_level_spin.setSuffix(" dB")
        self.queue_level_spin.setFixedWidth(100)
        persist_output_level = bool(self._settings.get("queue_output_level_persist"))
        initial_output_level = float(self._settings.get("queue_output_level_db") or -6.0)
        if not persist_output_level:
            initial_output_level = -6.0
        self.queue_level_spin.setValue(max(-120.0, min(0.0, initial_output_level)))
        self.queue_level_spin.valueChanged.connect(self._window.measure.on_queue_level_changed)
        primary.addWidget(self.queue_level_spin)
        self.queue_level_persist_toggle = ToggleSwitch("")
        self.queue_level_persist_toggle.setChecked(persist_output_level)
        self.queue_level_persist_toggle.stateChanged.connect(
            self._window.measure.on_queue_level_persist_changed
        )
        primary.addWidget(
            self.queue_level_persist_toggle,
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )
        self.queue_level_persist_label = QLabel("Remember")
        self.queue_level_persist_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        primary.addWidget(self.queue_level_persist_label)

    def _add_queue_progress(self, progress: QHBoxLayout) -> None:
        self.queue_progress_label = QLabel("Kept: 0")
        progress.addWidget(self.queue_progress_label)

        self.queue_progress_bar = QProgressBar()
        self.queue_progress_bar.setRange(0, 1)
        self.queue_progress_bar.setValue(0)
        self.queue_progress_bar.setMinimumWidth(120)
        progress.addWidget(self.queue_progress_bar, 1)

        sweep_label = QLabel("Sweep")
        self.queue_sweep_label = sweep_label
        progress.addWidget(sweep_label)
        self.sweep_progress = QProgressBar()
        self.sweep_progress.setRange(0, 100)
        self.sweep_progress.setValue(0)
        self.sweep_progress.setMinimumWidth(120)
        progress.addWidget(self.sweep_progress, 1)

    def sync_queue_bar_submode_width(self, _width: int | None = None) -> None:
        bar = getattr(self, "queue_bar", None)
        control = getattr(self, "measure_submode_control", None)
        if bar is None or control is None:
            return
        reservation = 0 if control.isHidden() else control.minimum_control_width
        bar.set_additional_compact_width(reservation)

    def _set_queue_bar_compact(self, compact: bool) -> None:
        self.queue_bar_compact = bool(compact)
        widgets = (
            self.queue_progress_label,
            self.queue_progress_bar,
            self.queue_sweep_label,
            self.sweep_progress,
        )
        if compact:
            for widget in widgets:
                self.queue_primary_layout.removeWidget(widget)
            self.queue_progress_layout.addWidget(self.queue_progress_label)
            self.queue_progress_layout.addWidget(self.queue_progress_bar, 1)
            self.queue_progress_layout.addWidget(self.queue_sweep_label)
            self.queue_progress_layout.addWidget(self.sweep_progress, 1)
            self.queue_progress_widget.setVisible(True)
            return
        for widget in widgets:
            self.queue_progress_layout.removeWidget(widget)
        self.queue_primary_layout.addWidget(
            self.queue_progress_label, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.queue_primary_layout.addWidget(
            self.queue_progress_bar, 1, Qt.AlignmentFlag.AlignVCenter
        )
        self.queue_primary_layout.addWidget(
            self.queue_sweep_label, 0, Qt.AlignmentFlag.AlignVCenter
        )
        self.queue_primary_layout.addWidget(self.sweep_progress, 1, Qt.AlignmentFlag.AlignVCenter)
        self.queue_progress_widget.setVisible(False)

    def _add_level_meters(self, row: QHBoxLayout) -> None:
        input_label = QLabel("Input")
        input_label.setProperty("tone", "muted")
        row.addWidget(input_label)
        self.level_meter = LevelMeterWidget(orientation=Qt.Orientation.Horizontal)
        self.level_meter.setMinimumWidth(160)
        row.addWidget(self.level_meter, 1, Qt.AlignmentFlag.AlignVCenter)
        self.level_status_label = QLabel("RMS")
        self.level_status_label.setProperty("tone", "muted")
        self.level_status_label.setMinimumWidth(30)
        self.level_status_label.setToolTip("Live input RMS monitor")
        row.addWidget(self.level_status_label)

        self.level_meter_2 = LevelMeterWidget(orientation=Qt.Orientation.Horizontal)
        self.level_meter_2.setMinimumWidth(120)
        self.level_meter_2.setVisible(self._window.measure.two_channel_enabled)
        row.addWidget(self.level_meter_2, 1, Qt.AlignmentFlag.AlignVCenter)
        self.level_status_label_2 = QLabel("R")
        self.level_status_label_2.setProperty("tone", "muted")
        self.level_status_label_2.setVisible(self._window.measure.two_channel_enabled)
        row.addWidget(self.level_status_label_2)

    def _build_plot_controls(self) -> QWidget:
        from dms.ui.measure_controller import _DISTORTION_MIN_SNR_DB

        container = QWidget()
        container.setObjectName("measure_interplot_controls")
        container.setProperty("layoutRole", "transparent")
        outer = QVBoxLayout(container)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(6)

        row_top = QHBoxLayout()
        row_top.setContentsMargins(0, 0, 0, 0)
        row_top.setSpacing(8)
        self._add_level_meters(row_top)

        self.bottom_layout_label = QLabel("Bottom")
        self.bottom_layout_label.setProperty("tone", "muted")
        self.bottom_layout_label.setVisible(self._window.measure.two_channel_enabled)
        row_top.addWidget(self.bottom_layout_label)
        self.bottom_layout_combo = QComboBox()
        self.bottom_layout_combo.addItem("Combined", "combined")
        self.bottom_layout_combo.addItem("Separate", "separate")
        self.bottom_layout_combo.setCurrentIndex(
            1 if self._window.measure.two_channel_bottom_mode == "separate" else 0
        )
        self.bottom_layout_combo.setVisible(self._window.measure.two_channel_enabled)
        self.bottom_layout_combo.currentIndexChanged.connect(
            self._window.measure.on_two_channel_bottom_mode_changed
        )
        row_top.addWidget(self.bottom_layout_combo)

        self.hrtf_toggle = ToggleSwitch("HRTF")
        self.hrtf_toggle.setToolTip("Apply the selected HRTF to the measurements.")
        self.hrtf_toggle.stateChanged.connect(self._window.measure.refresh)
        row_top.addWidget(self.hrtf_toggle)

        self.hrtf_combo = QComboBox()
        self.hrtf_combo.setMinimumWidth(140)
        self.hrtf_combo.setToolTip("Select the HRTF used for compensation.")
        self.hrtf_combo.currentIndexChanged.connect(self._window.measure.on_hrtf_selected)
        row_top.addWidget(self.hrtf_combo)
        self.hrtf_label = QLabel("None")
        self.hrtf_label.setProperty("tone", "muted")
        self.hrtf_label.setMaximumWidth(90)
        self.hrtf_label.hide()
        row_top.addWidget(self.hrtf_label)

        self.level_mode_label = QLabel("Level")
        self.level_mode_label.setProperty("tone", "muted")
        row_top.addWidget(self.level_mode_label)
        self.level_mode_combo = QComboBox()
        self.level_mode_combo.addItem("1 kHz ref", "ref_1khz")
        self.level_mode_combo.addItem("dB SPL", "dbspl")
        self.level_mode_combo.setCurrentIndex(
            1 if self._window.measure.level_mode() == "dbspl" else 0
        )
        self.level_mode_combo.setToolTip(
            "1 kHz ref normalizes every curve to 0 dB at 1 kHz. dB SPL keeps "
            "the absolute level and needs a calibrated input device."
        )
        self.level_mode_combo.currentIndexChanged.connect(
            self._window.measure.on_level_mode_changed
        )
        row_top.addWidget(self.level_mode_combo)
        outer.addLayout(row_top)

        row_bottom = QHBoxLayout()
        row_bottom.setContentsMargins(0, 0, 0, 0)
        row_bottom.setSpacing(10)

        self.variation_toggle = ToggleSwitch("Variation")
        self.variation_toggle.setToolTip(
            "Show the confidence-style spread of kept measurements instead of the sweeps."
        )
        self.variation_toggle.stateChanged.connect(self._window.measure.refresh)
        row_bottom.addWidget(self.variation_toggle)

        self.distortion_toggle = ToggleSwitch("Distortion")
        self.distortion_toggle.setToolTip(
            "Overlay THD and the 2nd/3rd harmonics of the last sweep on a "
            "secondary axis on the single-channel graph. Needs at "
            f"least {_DISTORTION_MIN_SNR_DB:.0f} dB SNR; lower-SNR sweeps "
            "skip harmonic analysis."
        )
        self.distortion_toggle.setChecked(bool(self._settings.get("measure_distortion_overlay")))
        self.distortion_toggle.stateChanged.connect(
            self._window.measure.on_distortion_overlay_changed
        )
        row_bottom.addWidget(self.distortion_toggle)
        self.distortion_toggle.setVisible(not self._window.measure.two_channel_enabled)

        self.bounds_toggle = ToggleSwitch("Bounds")
        self.bounds_toggle.setToolTip("Show preference bounds on the Measure graph.")
        self.bounds_toggle.setChecked(bool(self._settings.get("measure_preference_bounds")))
        self.bounds_toggle.stateChanged.connect(self._window.measure.on_preference_bounds_changed)
        row_bottom.addWidget(self.bounds_toggle)

        row_bottom.addStretch(1)
        self._add_plot_action_buttons(row_bottom)
        outer.addLayout(row_bottom)
        return container

    def _add_plot_action_buttons(self, row: QHBoxLayout) -> None:
        self.gate_menu_btn = self._build_time_gate_menu()
        self.gate_menu_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.gate_menu_btn.setMinimumWidth(118)
        row.addWidget(self.gate_menu_btn)

        self.decay_btn = QPushButton("Decay…")
        self.decay_btn.setToolTip(
            "Open Room & Decay Analysis (RT60, Waterfall / CSD, Schroeder EDC)."
        )
        self.decay_btn.clicked.connect(self._window.open_decay_dialog)
        row.addWidget(self.decay_btn)

        self.compare_menu_btn = self._window.measure_compare.build_menu()
        self.compare_menu_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.compare_menu_btn.setMinimumWidth(98)
        row.addWidget(self.compare_menu_btn)

        self.undo_btn = QPushButton("Undo")
        self.undo_btn.clicked.connect(self._window.measure.undo_last_measurement)
        row.addWidget(self.undo_btn)

    def _build_time_gate_menu(self) -> QToolButton:
        button = QToolButton()
        button.setText("Gate ▾")
        button.setProperty("menuButton", True)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        button.setToolTip("Configure impulse-response time gating to reject reflections.")

        menu = QMenu(button)
        panel = QWidget(menu)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        self.time_gate_target_label = QLabel("Select a measurement or group in the list.")
        self.time_gate_target_label.setProperty("tone", "muted")
        self.time_gate_target_label.setWordWrap(True)
        layout.addWidget(self.time_gate_target_label)

        self.time_gate_toggle = ToggleSwitch("Enable Time Gate")
        self.time_gate_toggle.setChecked(False)
        layout.addWidget(self.time_gate_toggle)

        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        initial_ms = float(self._settings.get("measure_time_gate_ms") or DEFAULT_GATE_MS)
        initial_ms = max(GATE_MS_MIN, min(GATE_MS_MAX, initial_ms))
        initial_pre = float(self._settings.get("measure_time_gate_pre_ms") or DEFAULT_GATE_PRE_MS)
        initial_pre = max(GATE_PRE_MS_MIN, min(GATE_PRE_MS_MAX, initial_pre))

        self.time_gate_ms_spin = QDoubleSpinBox()
        self.time_gate_ms_spin.setRange(GATE_MS_MIN, GATE_MS_MAX)
        self.time_gate_ms_spin.setSingleStep(0.5)
        self.time_gate_ms_spin.setDecimals(1)
        self.time_gate_ms_spin.setSuffix(" ms")
        self.time_gate_ms_spin.setValue(initial_ms)
        form.addRow("Length", self.time_gate_ms_spin)

        self.time_gate_hz_spin = QDoubleSpinBox()
        self.time_gate_hz_spin.setRange(3.3, 2000.0)
        self.time_gate_hz_spin.setSingleStep(10.0)
        self.time_gate_hz_spin.setDecimals(1)
        self.time_gate_hz_spin.setSuffix(" Hz")
        self.time_gate_hz_spin.setValue(gate_ms_to_cutoff_hz(initial_ms))
        form.addRow("Cutoff", self.time_gate_hz_spin)

        self.time_gate_pre_spin = QDoubleSpinBox()
        self.time_gate_pre_spin.setRange(GATE_PRE_MS_MIN, GATE_PRE_MS_MAX)
        self.time_gate_pre_spin.setSingleStep(0.2)
        self.time_gate_pre_spin.setDecimals(1)
        self.time_gate_pre_spin.setSuffix(" ms")
        self.time_gate_pre_spin.setValue(initial_pre)
        form.addRow("Pre-window", self.time_gate_pre_spin)

        self.ir_view_toggle = ToggleSwitch("Show Impulse Response")
        self.ir_view_toggle.setChecked(bool(self._settings.get("measure_ir_view_visible")))
        layout.addLayout(form)

        ir_divider = QFrame()
        ir_divider.setFrameShape(QFrame.Shape.HLine)
        ir_divider.setFrameShadow(QFrame.Shadow.Sunken)
        layout.addWidget(ir_divider)

        layout.addWidget(self.ir_view_toggle)

        ir_scale_form = QFormLayout()
        ir_scale_form.setContentsMargins(0, 0, 0, 0)
        ir_scale_form.setSpacing(6)
        self.ir_scale_combo = QComboBox()
        self.ir_scale_combo.addItem("dB (ETC)", "db")
        self.ir_scale_combo.addItem("Linear", "linear")
        stored_scale = str(self._settings.get("measure_ir_view_scale") or "db").lower()
        self.ir_scale_combo.setCurrentIndex(1 if stored_scale == "linear" else 0)
        ir_scale_form.addRow("IR Scale", self.ir_scale_combo)
        layout.addLayout(ir_scale_form)

        hint = QLabel(
            "Windows the impulse response after the direct peak to reject reflections. "
            "Valid above 1000 / ms Hz. Applies to new sweeps."
        )
        hint.setWordWrap(True)
        hint.setProperty("tone", "muted")
        hint.setMaximumWidth(230)
        layout.addWidget(hint)

        self._build_time_gate_geometry_section(layout)

        action = QWidgetAction(menu)
        action.setDefaultWidget(panel)
        menu.addAction(action)
        button.setMenu(menu)
        self._time_gate_menu = menu

        self.time_gate_toggle.toggled.connect(
            lambda checked: self._window.measure.set_time_gate(enabled=bool(checked))
        )
        self.time_gate_ms_spin.valueChanged.connect(self._on_time_gate_ms_changed)
        self.time_gate_hz_spin.valueChanged.connect(self._on_time_gate_hz_changed)
        self.time_gate_pre_spin.valueChanged.connect(
            lambda value: self._window.measure.set_time_gate(pre_ms=float(value))
        )
        self.ir_view_toggle.toggled.connect(self._window.measure.on_ir_view_toggled)
        self.ir_scale_combo.currentIndexChanged.connect(self._window.measure.on_ir_scale_changed)
        return button

    def _build_time_gate_geometry_section(self, layout: QVBoxLayout) -> None:
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setFrameShadow(QFrame.Shadow.Sunken)
        layout.addWidget(divider)

        header = QLabel("Geometry Helper")
        header.setProperty("tone", "muted")
        layout.addWidget(header)

        units = "ft" if str(self._settings.get("measure_gate_units") or "m") == "ft" else "m"
        scale = 1.0 / FEET_TO_METERS if units == "ft" else 1.0
        suffix = " ft" if units == "ft" else " m"

        geom_form = QFormLayout()
        geom_form.setContentsMargins(0, 0, 0, 0)
        geom_form.setSpacing(6)

        self.gate_units_combo = QComboBox()
        self.gate_units_combo.addItem("Meters (m)", "m")
        self.gate_units_combo.addItem("Feet (ft)", "ft")
        self.gate_units_combo.setCurrentIndex(1 if units == "ft" else 0)
        geom_form.addRow("Units", self.gate_units_combo)

        def _make_dist_spin(setting_key: str) -> QDoubleSpinBox:
            spin = QDoubleSpinBox()
            spin.setRange(0.10, 50.00)
            spin.setSingleStep(0.05)
            spin.setDecimals(2)
            spin.setSuffix(suffix)
            raw_m = max(0.05, float(self._settings.get(setting_key) or 1.0))
            spin.setValue(max(0.10, min(50.00, raw_m * scale)))
            return spin

        self.gate_mic_dist_spin = _make_dist_spin("measure_gate_mic_distance_m")
        self.gate_spk_bound_spin = _make_dist_spin("measure_gate_speaker_boundary_m")
        self.gate_mic_bound_spin = _make_dist_spin("measure_gate_mic_boundary_m")
        geom_form.addRow("Mic distance", self.gate_mic_dist_spin)
        geom_form.addRow("Spk boundary", self.gate_spk_bound_spin)
        geom_form.addRow("Mic boundary", self.gate_mic_bound_spin)
        layout.addLayout(geom_form)

        self.gate_geometry_preview_label = QLabel("")
        self.gate_geometry_preview_label.setProperty("tone", "muted")
        self.gate_geometry_preview_label.setWordWrap(True)
        layout.addWidget(self.gate_geometry_preview_label)

        self.apply_geometry_gate_btn = QPushButton("Apply Geometry Gate")
        self.apply_geometry_gate_btn.setRole("primary")
        layout.addWidget(self.apply_geometry_gate_btn)

        self.gate_units_combo.currentIndexChanged.connect(self._on_gate_units_changed)
        for spin in (
            self.gate_mic_dist_spin,
            self.gate_spk_bound_spin,
            self.gate_mic_bound_spin,
        ):
            spin.valueChanged.connect(self._on_gate_geometry_changed)
        self.apply_geometry_gate_btn.clicked.connect(self._on_apply_geometry_gate_clicked)
        self._refresh_gate_geometry_preview()

    def _gate_geometry_meters(self) -> tuple[float, float, float]:
        factor = FEET_TO_METERS if self.gate_units_combo.currentData() == "ft" else 1.0
        return (
            float(self.gate_mic_dist_spin.value()) * factor,
            float(self.gate_spk_bound_spin.value()) * factor,
            float(self.gate_mic_bound_spin.value()) * factor,
        )

    def _on_gate_units_changed(self, _index: int) -> None:
        new_units = "ft" if self.gate_units_combo.currentData() == "ft" else "m"
        old_units = "ft" if str(self._settings.get("measure_gate_units") or "m") == "ft" else "m"
        if new_units == old_units:
            return
        self._settings.set("measure_gate_units", new_units)
        scale = 1.0 / FEET_TO_METERS if new_units == "ft" else 1.0
        suffix = " ft" if new_units == "ft" else " m"
        keys = (
            (self.gate_mic_dist_spin, "measure_gate_mic_distance_m"),
            (self.gate_spk_bound_spin, "measure_gate_speaker_boundary_m"),
            (self.gate_mic_bound_spin, "measure_gate_mic_boundary_m"),
        )
        for spin, key in keys:
            spin.blockSignals(True)
            spin.setSuffix(suffix)
            raw_m = max(0.05, float(self._settings.get(key) or 1.0))
            spin.setValue(max(0.10, min(50.00, raw_m * scale)))
            spin.blockSignals(False)
        self._refresh_gate_geometry_preview()

    def _on_gate_geometry_changed(self, _value: float) -> None:
        d_m, h1_m, h2_m = self._gate_geometry_meters()
        self._settings.set("measure_gate_mic_distance_m", d_m)
        self._settings.set("measure_gate_speaker_boundary_m", h1_m)
        self._settings.set("measure_gate_mic_boundary_m", h2_m)
        self._refresh_gate_geometry_preview()

    def _refresh_gate_geometry_preview(self) -> None:
        d_m, h1_m, h2_m = self._gate_geometry_meters()
        try:
            result = gate_from_geometry(d_m, h1_m, h2_m)
        except ValueError as exc:
            self.gate_geometry_preview_label.setText(str(exc))
            self.apply_geometry_gate_btn.setEnabled(False)
            return
        self.gate_geometry_preview_label.setText(
            f"First reflection: {result.reflection_ms:.1f} ms ({result.cutoff_hz:.0f} Hz)"
        )
        self.apply_geometry_gate_btn.setEnabled(True)

    def _on_apply_geometry_gate_clicked(self) -> None:
        d_m, h1_m, h2_m = self._gate_geometry_meters()
        try:
            self._window.measure.apply_geometry_gate(d_m, h1_m, h2_m)
        except ValueError as exc:
            self.gate_geometry_preview_label.setText(str(exc))
            self.apply_geometry_gate_btn.setEnabled(False)

    def _on_time_gate_ms_changed(self, value: float) -> None:
        ms = max(GATE_MS_MIN, min(GATE_MS_MAX, float(value)))
        self.time_gate_hz_spin.blockSignals(True)
        self.time_gate_hz_spin.setValue(gate_ms_to_cutoff_hz(ms))
        self.time_gate_hz_spin.blockSignals(False)
        self._window.measure.set_time_gate(post_ms=ms)

    def _on_time_gate_hz_changed(self, value: float) -> None:
        ms = max(GATE_MS_MIN, min(GATE_MS_MAX, cutoff_hz_to_gate_ms(max(0.1, float(value)))))
        self.time_gate_ms_spin.blockSignals(True)
        self.time_gate_ms_spin.setValue(ms)
        self.time_gate_ms_spin.blockSignals(False)
        self._window.measure.set_time_gate(post_ms=ms)

    def sync_time_gate_ui(
        self,
        gate: TimeGate,
        *,
        target_label: str = "",
        has_selection: bool = False,
        has_ir: bool = False,
    ) -> None:
        ms = max(GATE_MS_MIN, min(GATE_MS_MAX, float(gate.post_ms)))
        pre = max(GATE_PRE_MS_MIN, min(GATE_PRE_MS_MAX, float(gate.pre_ms)))
        hz = gate_ms_to_cutoff_hz(ms)
        for widget in (
            self.time_gate_toggle,
            self.time_gate_ms_spin,
            self.time_gate_hz_spin,
            self.time_gate_pre_spin,
        ):
            widget.blockSignals(True)
        try:
            self.time_gate_toggle.setChecked(bool(gate.enabled))
            self.time_gate_ms_spin.setValue(ms)
            self.time_gate_hz_spin.setValue(hz)
            self.time_gate_pre_spin.setValue(pre)
        finally:
            for widget in (
                self.time_gate_toggle,
                self.time_gate_ms_spin,
                self.time_gate_hz_spin,
                self.time_gate_pre_spin,
            ):
                widget.blockSignals(False)

        can_gate = has_selection and has_ir
        self.time_gate_toggle.setEnabled(can_gate)
        self.time_gate_ms_spin.setEnabled(can_gate)
        self.time_gate_hz_spin.setEnabled(can_gate)
        self.time_gate_pre_spin.setEnabled(can_gate)
        if hasattr(self, "apply_geometry_gate_btn"):
            self._refresh_gate_geometry_preview()
            if not can_gate:
                self.apply_geometry_gate_btn.setEnabled(False)

        if not has_selection:
            self.time_gate_target_label.setText("Select a measurement or group in the list.")
        elif not has_ir:
            self.time_gate_target_label.setText(
                f"Target: {target_label} (no live impulse response)"
            )
        else:
            self.time_gate_target_label.setText(f"Target: {target_label}")

        if has_selection and gate.enabled:
            self.gate_menu_btn.setText(f"Gate: {ms:.1f} ms ▾")
            self.gate_menu_btn.setToolTip(
                f"Time gating on for {target_label}: {ms:.1f} ms (valid above {hz:.0f} Hz)."
            )
        else:
            self.gate_menu_btn.setText("Gate ▾")
            self.gate_menu_btn.setToolTip(
                "Configure non-destructive time gating for the selected measurement or group."
            )

    def _build_export_controls(self) -> QWidget:
        row_widget = QWidget()
        row_widget.setObjectName("measure_export_controls")
        row_widget.setProperty("surfaceLevel", "panel")
        row = QHBoxLayout(row_widget)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(8)

        self.session_menu_btn = self._window.measure_io.build_session_menu()
        row.addWidget(self.session_menu_btn)

        export_dir_label = QLabel("Folder")
        export_dir_label.setProperty("tone", "muted")
        row.addWidget(export_dir_label)
        self.export_dir_input = QLineEdit()
        self.export_dir_input.setPlaceholderText("Choose at export…")
        self.export_dir_input.setText(str(self._settings.get("export_directory") or ""))
        self.export_dir_input.setMinimumWidth(140)
        self.export_dir_input.setMaximumWidth(220)
        row.addWidget(self.export_dir_input)
        export_dir_btn = QPushButton("Browse…")
        export_dir_btn.clicked.connect(self._window.measure_io.choose_export_directory)
        row.addWidget(export_dir_btn)

        row.addStretch(1)

        self.send_to_rnd_btn = QPushButton("Save to List")
        self.send_to_rnd_btn.setToolTip(
            "Save the current average or variation curves into the Measurements sidebar."
        )
        self.send_to_rnd_btn.clicked.connect(lambda: self._window.rnd.send_measure_to_rnd())
        row.addWidget(self.send_to_rnd_btn)

        self.send_to_curator_btn = QPushButton("Send to Curator")
        self.send_to_curator_btn.clicked.connect(lambda: self._window.rnd.send_to_curator())
        self.send_to_curator_btn.setToolTip("Add the current average or variation view to Curator.")
        row.addWidget(self.send_to_curator_btn)

        self.export_btn = QPushButton("Export Average…")
        self.export_btn.setObjectName("btn_export")
        self.export_btn.clicked.connect(self._window.measure_io.export)
        row.addWidget(self.export_btn)

        self.upload_btn = QPushButton("Upload to Squiglink")
        self.upload_btn.setObjectName("btn_upload")
        self.upload_btn.clicked.connect(self._window.measure_io.run_upload_action)
        row.addWidget(self.upload_btn)
        return row_widget
