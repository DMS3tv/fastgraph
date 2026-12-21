from __future__ import annotations

import logging
import sys
from collections.abc import Iterable
from functools import partial
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QBoxLayout,
    QComboBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QToolButton,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dms.curator.models import PreferenceBounds
from dms.curator.parser import load_preference_bounds, load_two_column_txt_curve
from dms.graph_display import (
    add_bounds_band,
    add_variation_band,
    retro_step_group,
    retro_step_series,
    stipple_trace_pen,
    uses_retro_steps,
)
from dms.processing import (
    DEFAULT_SMOOTHING,
    F_HIGH,
    F_LOW,
    F_REF,
    SweepDeconvolution,
    TimeGate,
    VariationBand,
    downsample_to_log_points,
    frequency_response_from_ir,
    normalize_at_1khz,
    window_impulse_response,
)
from dms.rnd.models import (
    DEFAULT_COLORS,
    RnDGroup,
    RnDMeasurement,
    RnDSession,
    group_variation,
)
from dms.rnd.photos import RnDPhotoStore
from dms.style_tokens import tokens_for
from dms.theme_colors import colors_for, ensure_graph_color, normalize_theme, theme_trace_palette
from dms.ui import rnd_display, rnd_group_ops, rnd_tree_items
from dms.ui.dual_plot_widget import _configure_plot_widget, _NoWheelPlotWidget
from dms.ui.modern_button import ModernButton as QPushButton
from dms.ui.modern_spinbox import ModernDoubleSpinBox as QDoubleSpinBox
from dms.ui.rnd_display import (
    cached_hrtf_curve,  # noqa: F401 - re-exported; a test calls it through rnd_widget
)
from dms.ui.rnd_photos_panel import RnDPhotosPanel
from dms.ui.rnd_tree_items import (  # noqa: F401 - re-exported; tests reach them here
    KIND_GROUP,
    KIND_MEASUREMENT,
    ROLE_ID,
    ROLE_KIND,
)
from dms.ui.rounded_viewport import RoundedViewportFrame
from dms.ui.theme_surface import DitherSurface
from dms.ui.toggle_switch import ToggleSwitch

ROOT_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
HRTF_DIR = ROOT_DIR / "HRTFs"
BOUNDS_DIR = ROOT_DIR / "Bounds"
UPPER_BOUNDS_PATH = BOUNDS_DIR / "- Upper Bounds.txt"
LOWER_BOUNDS_PATH = BOUNDS_DIR / "- Lower Bounds.txt"

VARIATION_COLOR = "#FCBE11"
SMOOTHING_OPTIONS = [48, 24, 12, 6, 3]

logger = logging.getLogger(__name__)


def _configure_plot(plot: pg.PlotWidget) -> None:
    _configure_plot_widget(plot)
    for pos, angle in ((np.log10(F_REF), 90), (0.0, 0)):
        plot.addItem(
            pg.InfiniteLine(
                pos=pos,
                angle=angle,
                pen=pg.mkPen(color=(75, 75, 75), style=Qt.PenStyle.DashLine),
            )
        )


class RnDPlotWidget(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._theme = "dark"
        self._brand_mode = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.top_plot = _NoWheelPlotWidget(title="View 1")
        self.bottom_plot = _NoWheelPlotWidget(title="View 2")
        _configure_plot(self.top_plot)
        _configure_plot(self.bottom_plot)
        self.top_frame = RoundedViewportFrame(self.top_plot)
        self.bottom_frame = RoundedViewportFrame(self.bottom_plot)
        layout.addWidget(self.top_frame, 1)
        self._between_plots_widget: QWidget | None = None
        self._curve_sources: dict[pg.PlotDataItem, tuple[np.ndarray, np.ndarray]] = {}
        layout.addWidget(self.bottom_frame, 1)
        self._items: list[object] = []

    def set_between_plots_widget(self, widget: QWidget) -> None:
        if self._between_plots_widget is not None:
            self.layout().removeWidget(self._between_plots_widget)
            self._between_plots_widget.setParent(None)
        self._between_plots_widget = widget
        self.layout().insertWidget(1, widget)

    def apply_theme(self, theme: str, brand_mode: bool = False) -> None:
        self._theme = normalize_theme(theme)
        self._brand_mode = bool(brand_mode)
        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        for plot in (self.top_plot, self.bottom_plot):
            plot.setBackground(colors["plot_bg"])
            for axis_name in ("left", "bottom"):
                axis = plot.getAxis(axis_name)
                axis.setPen(pg.mkPen(colors["plot_fg"]))
                axis.setTextPen(pg.mkPen(colors["plot_fg"]))
            plot.getPlotItem().titleLabel.setAttr("color", colors["accent"])
        for item, (freqs, values) in self._curve_sources.items():
            display_freqs, display_values = self._display_curve(freqs, values)
            item.setData(display_freqs, display_values, antialias=True)

    def _accent_color(self) -> str:
        if self._brand_mode:
            return tokens_for(self._theme, brand_mode=True).accent
        palette = theme_trace_palette(self._theme)
        return palette[0] if tokens_for(self._theme).trace_palette else VARIATION_COLOR

    def _display_color(self, color: object) -> QColor:
        colors = colors_for(self._theme, brand_mode=self._brand_mode)
        return ensure_graph_color(color, colors["plot_bg"])

    def _uses_retro_steps(self) -> bool:
        return uses_retro_steps(self._theme, brand_mode=self._brand_mode)

    def _display_curve(
        self, freqs: np.ndarray, values: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        if self._uses_retro_steps():
            return retro_step_series(freqs, values)
        return freqs, values

    def _plot_curve(self, plot: pg.PlotWidget, freqs, values, *, pen) -> pg.PlotDataItem:
        source_freqs = np.asarray(freqs, dtype=float)
        source_values = np.asarray(values, dtype=float)
        display_freqs, display_values = self._display_curve(source_freqs, source_values)
        item = plot.plot(display_freqs, display_values, pen=pen, antialias=True)
        self._curve_sources[item] = (source_freqs, source_values)
        return item

    def redraw(
        self,
        *,
        top_measurements: list[tuple[RnDMeasurement, np.ndarray]],
        pinned_measurements: list[tuple[RnDMeasurement, np.ndarray]],
        top_group_variations: list[
            tuple[
                RnDGroup,
                VariationBand,
            ]
        ],
        bottom_group_variations: list[
            tuple[
                RnDGroup,
                VariationBand,
            ]
        ],
        delta_mode_active: bool = False,
        delta_measurements: list[tuple[RnDMeasurement, np.ndarray, np.ndarray]] | None = None,
        delta_group_variations: list[
            tuple[
                RnDGroup,
                VariationBand,
            ]
        ]
        | None = None,
        preference_bounds: PreferenceBounds | None = None,
        target_curve: tuple[str, np.ndarray, np.ndarray] | None = None,
        review_curve: tuple[np.ndarray, np.ndarray] | None = None,
    ) -> None:
        for item in self._items:
            try:
                self.top_plot.removeItem(item)
                self.bottom_plot.removeItem(item)
            except Exception:
                pass
        self._items.clear()
        self._curve_sources.clear()

        trace_tokens = tokens_for(self._theme, brand_mode=self._brand_mode)
        trace_palette = theme_trace_palette(self._theme, brand_mode=self._brand_mode)
        top_curves = self._plot_measurement_traces(
            self.top_plot,
            [(measurement, measurement.freqs, mag_db) for measurement, mag_db in top_measurements],
            1.2,
            trace_tokens,
            trace_palette,
        )
        if review_curve is not None:
            top_curves.append(self._plot_review_curve(review_curve, trace_tokens))
        delta_measurements = delta_measurements or []
        delta_group_variations = delta_group_variations or []
        if delta_mode_active:
            bottom_curves = self._plot_measurement_traces(
                self.bottom_plot, delta_measurements, 1.5, trace_tokens, trace_palette
            )
            for group, variation in delta_group_variations:
                bottom_curves.extend(self._draw_variation(self.bottom_plot, group, variation))
        else:
            bottom_curves = self._plot_measurement_traces(
                self.bottom_plot,
                [
                    (measurement, measurement.freqs, mag_db)
                    for measurement, mag_db in pinned_measurements
                ],
                1.5,
                trace_tokens,
                trace_palette,
            )

        for group, variation in top_group_variations:
            top_curves.extend(self._draw_variation(self.top_plot, group, variation))

        if not delta_mode_active:
            for group, variation in bottom_group_variations:
                bottom_curves.extend(self._draw_variation(self.bottom_plot, group, variation))

        if preference_bounds is not None and preference_bounds.enabled:
            bounds_curves = self._draw_preference_bounds(self.top_plot, preference_bounds)
            top_curves.extend(bounds_curves)
            if not delta_mode_active:
                bounds_curves = self._draw_preference_bounds(self.bottom_plot, preference_bounds)
                bottom_curves.extend(bounds_curves)

        if target_curve is not None:
            _name, freqs, mag_db = target_curve
            top_curves.extend(self._draw_target(self.top_plot, freqs, mag_db))
            if not delta_mode_active:
                bottom_curves.extend(self._draw_target(self.bottom_plot, freqs, mag_db))

        self._auto_center(self.top_plot, top_curves)
        self._auto_center(self.bottom_plot, bottom_curves)

    def _plot_measurement_traces(
        self,
        plot: pg.PlotWidget,
        traces: list[tuple[RnDMeasurement, np.ndarray, np.ndarray]],
        width: float,
        trace_tokens,
        trace_palette: list[str],
    ) -> list[tuple[np.ndarray, np.ndarray]]:
        curves = []
        for fallback_index, (measurement, freqs, mag_db) in enumerate(traces):
            try:
                trace_index = trace_palette.index(measurement.color)
            except ValueError:
                trace_index = fallback_index
            item = self._plot_curve(
                plot,
                freqs,
                mag_db,
                pen=stipple_trace_pen(
                    pg.mkPen(
                        self._display_color(measurement.color),
                        width=2.4 if measurement.milestone else width,
                    ),
                    trace_index,
                    trace_tokens,
                ),
            )
            self._items.append(item)
            curves.append((freqs, mag_db))
        return curves

    def _plot_review_curve(
        self, review_curve: tuple[np.ndarray, np.ndarray], trace_tokens
    ) -> tuple[np.ndarray, np.ndarray]:
        freqs, mag_db = review_curve
        color = self._display_color(self._accent_color())
        glow_color = QColor(color)
        glow_color.setAlpha(72)
        glow = self._plot_curve(
            self.top_plot,
            freqs,
            mag_db,
            pen=pg.mkPen(glow_color, width=8.0),
        )
        item = self._plot_curve(
            self.top_plot,
            freqs,
            mag_db,
            pen=stipple_trace_pen(
                pg.mkPen(color, width=2.5),
                0,
                trace_tokens,
            ),
        )
        self._items.extend([glow, item])
        return freqs, mag_db

    def _draw_variation(
        self,
        plot: pg.PlotWidget,
        group: RnDGroup,
        variation: VariationBand,
    ) -> list[tuple[np.ndarray, np.ndarray]]:
        qcolor = self._display_color(
            "#ff5078" if group.milestone else group.color or self._accent_color()
        )
        outer = QColor(qcolor)
        outer.setAlpha(55 if not group.milestone else 75)
        inner = QColor(qcolor)
        inner.setAlpha(95 if not group.milestone else 118)
        glow = QColor(qcolor)
        glow.setAlpha(58)
        extrema = QColor(outer)
        extrema.setAlpha(round(outer.alpha() * 0.4))
        self._items.extend(
            add_variation_band(
                plot,
                variation,
                outer_brush=outer,
                inner_brush=inner,
                median_pen=pg.mkPen(qcolor, width=2.2 if not group.milestone else 2.8),
                median_glow_pen=pg.mkPen(glow, width=7.0),
                plot_curve=partial(self._plot_curve, plot),
                extrema_brush=extrema,
            )
        )
        return [(variation.freqs, variation.p10), (variation.freqs, variation.p90)]

    def _draw_preference_bounds(
        self,
        plot: pg.PlotWidget,
        bounds: PreferenceBounds,
    ) -> list[tuple[np.ndarray, np.ndarray]]:
        if bounds.upper is None or bounds.lower is None:
            return []
        if bounds.upper.mag_db is None or bounds.lower.mag_db is None:
            return []
        freqs = np.array(bounds.upper.freqs, dtype=float, copy=True)
        upper = np.array(bounds.upper.mag_db, dtype=float, copy=True)
        lower = np.interp(freqs, bounds.lower.freqs, bounds.lower.mag_db)
        if len(freqs) < 2:
            return []
        tokens = tokens_for(self._theme, brand_mode=self._brand_mode)
        shown = (freqs, upper, lower)
        if tokens.dither_chrome:
            shown = retro_step_group(freqs, (upper, lower))
        self._items.extend(
            add_bounds_band(
                plot,
                *shown,
                tokens=tokens,
                color=self._display_color("#969696"),
                plot_curve=partial(self._plot_curve, plot),
            )
        )
        return [(freqs, upper), (freqs, lower)]

    def _draw_target(
        self,
        plot: pg.PlotWidget,
        freqs: np.ndarray,
        mag_db: np.ndarray,
    ) -> list[tuple[np.ndarray, np.ndarray]]:
        if len(freqs) < 2:
            return []
        target_color = self._display_color("#F5F5F5")
        glow_color = QColor(target_color)
        glow_color.setAlpha(48)
        line_color = QColor(target_color)
        line_color.setAlpha(225)
        glow = self._plot_curve(plot, freqs, mag_db, pen=pg.mkPen(glow_color, width=5.0))
        item = self._plot_curve(
            plot,
            freqs,
            mag_db,
            pen=pg.mkPen(color=line_color, width=1.8, style=Qt.PenStyle.DashLine),
        )
        self._items.extend([glow, item])
        return [(freqs, mag_db)]

    @staticmethod
    def _auto_center(plot: pg.PlotWidget, curves: list[tuple[np.ndarray, np.ndarray]]) -> None:
        if not curves:
            plot.setYRange(-15.0, 15.0, padding=0)
            return
        values = np.concatenate([mag for _freqs, mag in curves if len(mag)])
        if len(values) == 0:
            plot.setYRange(-15.0, 15.0, padding=0)
            return
        hi = max(15.0, float(np.nanmax(values)) + 1.0)
        plot.setYRange(hi - 30.0, hi, padding=0)


class RnDWidget(QWidget):
    measure_requested = pyqtSignal()
    cancel_requested = pyqtSignal()
    export_requested = pyqtSignal()
    send_to_curator_requested = pyqtSignal()
    save_requested = pyqtSignal()
    load_requested = pyqtSignal()
    selection_changed = pyqtSignal()
    view_state_changed = pyqtSignal()
    state_changed = pyqtSignal()
    input_channel_changed = pyqtSignal(int)
    notes_expanded_changed = pyqtSignal(bool)
    splitter_ratio_changed = pyqtSignal(float)
    overlay_changed = pyqtSignal()

    def __init__(
        self,
        parent=None,
        *,
        notes_expanded: bool = True,
        splitter_ratio: float = 0.5,
    ) -> None:
        super().__init__(parent)
        self.session = RnDSession()
        self.photo_store = RnDPhotoStore()
        self._theme = "dark"
        self._brand_mode = False
        self._syncing = False
        self._busy = False
        self._normal_status = "Ready"
        self._recovery_warning = ""
        self._notes_expanded = bool(notes_expanded)
        self._splitter_ratio = min(0.8, max(0.2, float(splitter_ratio)))
        self._applying_splitter_ratio = False
        self._splitter_save_timer = QTimer(self)
        self._splitter_save_timer.setSingleShot(True)
        self._splitter_save_timer.setInterval(250)
        self._splitter_save_timer.timeout.connect(
            lambda: self.splitter_ratio_changed.emit(self._splitter_ratio)
        )
        self._hrtf_options = self._load_hrtf_options()
        self._preference_bounds = self._load_preference_bounds()
        self._deconvolutions: dict[str, tuple[SweepDeconvolution, float | None]] = {}
        self._gated_curve_cache: dict[tuple[str, float, float], tuple[np.ndarray, np.ndarray]] = {}
        self._missing_hrtf_names: set[str] = set()
        self._review_curve: tuple[np.ndarray, np.ndarray] | None = None
        self._build_ui()
        self._sync_tree()
        self.apply_theme(self._theme)

    def apply_theme(self, theme: str, brand_mode: bool = False) -> None:
        self._theme = normalize_theme(theme)
        self._brand_mode = bool(brand_mode)
        self._plots.apply_theme(theme, brand_mode=self._brand_mode)
        self._apply_accent_stylesheets()
        self._redraw()

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._measure_btn.setEnabled(not busy)
        self._cancel_btn.setEnabled(busy)
        self._tree.setEnabled(not busy)
        self._notes_edit.setEnabled(not busy)
        self._bounds_enabled.setEnabled(not busy)
        self._smoothing_combo.setEnabled(not busy)
        self._delta_mode_toggle.setEnabled(not busy)
        self._target_enabled.setEnabled(not busy)
        self._target_import_btn.setEnabled(not busy)
        self._target_offset_spin.setEnabled(not busy and len(self.session.target_freqs) >= 2)
        self._default_hrtf_combo.setEnabled(not busy)
        self._input_channel_combo.setEnabled(not busy and self._input_channel_combo.count() > 0)
        for button in self._editing_buttons:
            button.setEnabled(not busy)
        self._photos_panel.set_busy(busy)

    def add_measurement(self, measurement: RnDMeasurement) -> None:
        self.add_measurement_batch([measurement])

    def set_review_curve(self, curve: tuple[np.ndarray, np.ndarray] | None) -> None:
        """Show a temporary measurement in View 1 without changing the session."""
        if curve is None:
            self._review_curve = None
        else:
            freqs, mag_db = curve
            self._review_curve = (
                np.array(freqs, dtype=float, copy=True),
                np.array(mag_db, dtype=float, copy=True),
            )
        self._redraw()

    def add_measurement_batch(
        self,
        measurements: Iterable[RnDMeasurement],
        *,
        group: RnDGroup | None = None,
        inherit_default_hrtf: bool = True,
    ) -> None:
        measurements = list(measurements)
        if not measurements:
            return
        colors = theme_trace_palette(self._theme, brand_mode=self._brand_mode)
        start_index = len(self.session.measurements)
        for index, measurement in enumerate(measurements):
            measurement.color = colors[(start_index + index) % len(colors)]
            if inherit_default_hrtf and not measurement.hrtf_path and self.session.hrtf_path:
                measurement.hrtf_path = str(self.session.hrtf_path)
                measurement.hrtf_name = self.session.hrtf_name or rnd_display.hrtf_label(
                    measurement.hrtf_path,
                    "",
                )
            elif measurement.hrtf_path and not measurement.hrtf_name:
                measurement.hrtf_name = rnd_display.hrtf_label(measurement.hrtf_path, "")
            self.session.measurements.append(measurement)
        if group is None:
            self.session.ungrouped_order.extend(item.id for item in measurements)
            selected_id = measurements[-1].id
        else:
            group.measurement_ids = [item.id for item in measurements]
            self.session.groups.append(group)
            selected_id = group.id
        self.session.selected_id = selected_id
        self.session.repair_ordering()
        self._sync_tree()
        signals_blocked = self._tree.blockSignals(True)
        try:
            self._select_id(selected_id)
        finally:
            self._tree.blockSignals(signals_blocked)
        self._sync_detail_panel()
        self._redraw()
        self.state_changed.emit()

    def add_measurement_to_group(
        self,
        measurement: RnDMeasurement,
        group_id: str,
        *,
        inherit_default_hrtf: bool = False,
    ) -> RnDGroup | None:
        """Append a single measurement to an existing group in the list."""
        group = self.session.group_by_id(group_id)
        if group is None:
            return None
        colors = theme_trace_palette(self._theme, brand_mode=self._brand_mode)
        measurement.color = colors[len(self.session.measurements) % len(colors)]
        if inherit_default_hrtf and not measurement.hrtf_path and self.session.hrtf_path:
            measurement.hrtf_path = str(self.session.hrtf_path)
            measurement.hrtf_name = self.session.hrtf_name or rnd_display.hrtf_label(
                measurement.hrtf_path,
                "",
            )
        elif measurement.hrtf_path and not measurement.hrtf_name:
            measurement.hrtf_name = rnd_display.hrtf_label(measurement.hrtf_path, "")
        self.session.measurements.append(measurement)
        group.measurement_ids.append(measurement.id)
        self.session.selected_id = measurement.id
        self.session.repair_ordering()
        self._sync_tree()
        signals_blocked = self._tree.blockSignals(True)
        try:
            self._select_id(measurement.id)
        finally:
            self._tree.blockSignals(signals_blocked)
        self._sync_detail_panel()
        self._redraw()
        self.state_changed.emit()
        return group

    def remove_measurement_by_id(
        self,
        measurement_id: str,
        *,
        remove_empty_group: bool = True,
    ) -> bool:
        """Remove one measurement by id, optionally dropping its group if now empty."""
        if self.session.measurement_by_id(measurement_id) is None:
            return False
        parent_group_id = self.session.parent_group_id(measurement_id)
        self.session.measurements = [
            item for item in self.session.measurements if item.id != measurement_id
        ]
        self._clear_deconvolution(measurement_id)
        self.session.ungrouped_order = [
            item_id for item_id in self.session.ungrouped_order if item_id != measurement_id
        ]
        for group in self.session.groups:
            group.measurement_ids = [
                item_id for item_id in group.measurement_ids if item_id != measurement_id
            ]
        if remove_empty_group and parent_group_id is not None:
            group = self.session.group_by_id(parent_group_id)
            if group is not None and not group.measurement_ids:
                self.session.groups = [
                    item for item in self.session.groups if item.id != parent_group_id
                ]
        self.session.repair_ordering()
        self._sync_tree()
        self._sync_detail_panel()
        self._redraw()
        self.state_changed.emit()
        return True

    def selected_measurement(self) -> RnDMeasurement | None:
        item = self._tree.currentItem()
        if item is None or item.data(0, ROLE_KIND) != KIND_MEASUREMENT:
            return None
        return self.session.measurement_by_id(item.data(0, ROLE_ID))

    def selected_group(self) -> RnDGroup | None:
        item = self._tree.currentItem()
        if item is None or item.data(0, ROLE_KIND) != KIND_GROUP:
            return None
        return self.session.group_by_id(item.data(0, ROLE_ID))

    def selected_id(self) -> str | None:
        item = self._tree.currentItem()
        return item.data(0, ROLE_ID) if item is not None else None

    def _selected_photos(self) -> list | None:
        """The photo list the panel edits: the selection's own, or nothing."""
        if measurement := self.selected_measurement():
            return measurement.photos
        if group := self.selected_group():
            return group.photos
        return None

    def selected_group_measurements(self) -> list[RnDMeasurement]:
        group = self.selected_group()
        if group is None:
            return []
        return [
            measurement
            for measurement_id in group.measurement_ids
            if (measurement := self.session.measurement_by_id(measurement_id)) is not None
        ]

    def replace_session(self, session: RnDSession) -> None:
        self.session = session
        self._deconvolutions.clear()
        self._gated_curve_cache.clear()
        self._sync_bounds_control()
        self._sync_view_controls()
        self._sync_target_controls()
        self._sync_default_hrtf_control()
        self._sync_tree()
        if self.session.selected_id:
            self._select_id(self.session.selected_id)
        self._redraw()
        self.state_changed.emit()

    def merge_session(self, incoming: RnDSession) -> None:
        existing_ids = {item.id for item in self.session.measurements}
        existing_group_ids = {item.id for item in self.session.groups}
        existing_names = {item.name for item in self.session.measurements}
        id_map: dict[str, str] = {}
        for measurement in incoming.measurements:
            old_id = measurement.id
            if measurement.id in existing_ids:
                measurement.id = rnd_group_ops.new_id(existing_ids)
            existing_ids.add(measurement.id)
            id_map[old_id] = measurement.id
            if measurement.name in existing_names:
                measurement.name = rnd_group_ops.unique_name(measurement.name, existing_names)
            existing_names.add(measurement.name)
            self.session.measurements.append(measurement)
        for group in incoming.groups:
            if group.id in existing_group_ids:
                group.id = rnd_group_ops.new_id(existing_group_ids)
            existing_group_ids.add(group.id)
            group.measurement_ids = [
                id_map[item] for item in group.measurement_ids if item in id_map
            ]
            self.session.groups.append(group)
        self.session.ungrouped_order.extend(
            id_map[item] for item in incoming.ungrouped_order if item in id_map
        )
        self.session.repair_ordering()
        self._sync_bounds_control()
        self._sync_view_controls()
        self._sync_target_controls()
        self._sync_default_hrtf_control()
        self._sync_tree()
        self._redraw()
        self.state_changed.emit()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)
        self._splitter = splitter
        splitter.splitterMoved.connect(self._on_splitter_moved)

        viewport_panel = QWidget()
        viewport_panel.setMinimumWidth(360)
        viewport_panel.setProperty("surfaceLevel", "viewport")
        self._viewport_panel = viewport_panel
        viewport_layout = QVBoxLayout(viewport_panel)
        viewport_layout.setContentsMargins(8, 8, 8, 8)
        viewport_layout.setSpacing(6)
        toolbar = QWidget()
        toolbar.setObjectName("rnd_top_toolbar")
        toolbar.setProperty("surfaceLevel", "raised")
        toolbar.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Maximum,
        )
        self._top_toolbar_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, toolbar)
        self._top_toolbar_layout.setContentsMargins(4, 2, 4, 2)
        self._top_toolbar_layout.setSpacing(10)

        measure_controls = self._build_measure_controls()
        target_controls = self._build_target_controls()
        self._top_toolbar_layout.addWidget(measure_controls, 1)
        self._top_toolbar_layout.addWidget(target_controls, 1)
        viewport_layout.addWidget(toolbar)
        self._top_toolbar = toolbar
        self._plots = RnDPlotWidget()
        self._plots.set_between_plots_widget(self._build_interplot_controls())
        viewport_layout.addWidget(self._plots, 1)
        viewport_layout.addWidget(self._build_footer_controls())
        splitter.addWidget(viewport_panel)

        panel = DitherSurface()
        panel.setObjectName("controlPanel")
        panel.setProperty("surfaceLevel", "panel")
        panel.setMinimumWidth(310)
        self._sidebar_panel = panel
        panel_layout = QVBoxLayout(panel)
        self._sidebar_layout = panel_layout
        panel_layout.setContentsMargins(8, 8, 8, 8)
        panel_layout.setSpacing(8)
        splitter.addWidget(panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        QTimer.singleShot(0, self._apply_splitter_ratio)

        data_box = self._build_measurements_box()
        panel_layout.addWidget(data_box, 1)

        notes_panel = self._build_notes_panel()
        panel_layout.addWidget(notes_panel)
        self._sync_notes_expanded()
        self._editing_buttons = [
            self._new_group_btn,
            self._math_btn,
            self._remove_btn,
            self._up_btn,
            self._down_btn,
            self._export_btn,
            self._curator_btn,
            self._save_btn,
            self._load_btn,
        ]
        self._apply_accent_stylesheets()

    def _build_measure_controls(self) -> QWidget:
        measure_controls = QWidget()
        measure_controls.setObjectName("rnd_measure_controls")
        measure_controls.setProperty("layoutRole", "transparent")
        measure_controls.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        measure_row = QHBoxLayout(measure_controls)
        measure_row.setContentsMargins(0, 0, 0, 0)
        measure_row.setSpacing(6)
        self._status_label = QLabel("Ready")
        self._status_label.setProperty("tone", "muted")
        measure_row.addWidget(self._status_label)
        measure_row.addSpacing(12)
        self._measure_btn = QPushButton("Measure")
        self._measure_btn.setObjectName("btn_start")
        self._measure_btn.clicked.connect(self.measure_requested)
        measure_row.addWidget(self._measure_btn)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setObjectName("btn_cancel")
        self._cancel_btn.clicked.connect(self.cancel_requested)
        self._cancel_btn.setEnabled(False)
        measure_row.addWidget(self._cancel_btn)
        measure_row.addWidget(QLabel("Input Channel"))
        self._input_channel_combo = QComboBox()
        self._input_channel_combo.setMinimumWidth(78)
        self._input_channel_combo.currentIndexChanged.connect(self._emit_input_channel_changed)
        measure_row.addWidget(self._input_channel_combo)
        measure_row.addWidget(QLabel("HRTF"))
        self._default_hrtf_combo = QComboBox()
        self._default_hrtf_combo.setToolTip("Default HRTF for newly kept R&D measurements")
        self._default_hrtf_combo.setMinimumWidth(132)
        for label, value in self._hrtf_options:
            self._default_hrtf_combo.addItem(label, value)
        rnd_tree_items.ensure_combo_option(
            self._default_hrtf_combo,
            self.session.hrtf_path or "",
            self.session.hrtf_name,
            self.resolve_hrtf_path,
        )
        hrtf_index = self._default_hrtf_combo.findData(self.session.hrtf_path or "")
        self._default_hrtf_combo.setCurrentIndex(hrtf_index if hrtf_index >= 0 else 0)
        self._default_hrtf_combo.currentIndexChanged.connect(self._on_default_hrtf_changed)
        measure_row.addWidget(self._default_hrtf_combo, 1)
        return measure_controls

    def _build_target_controls(self) -> QWidget:
        target_controls = QWidget()
        target_controls.setObjectName("rnd_target_controls")
        target_controls.setProperty("layoutRole", "transparent")
        target_controls.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        view_controls = QHBoxLayout(target_controls)
        view_controls.setContentsMargins(0, 0, 0, 0)
        view_controls.addWidget(QLabel("Preference Bounds"))
        self._bounds_enabled = ToggleSwitch()
        self._bounds_enabled.setToolTip("Show preference bounds in both R&D viewports")
        self._bounds_enabled.setChecked(self.session.preference_bounds_enabled)
        self._bounds_enabled.stateChanged.connect(self._on_bounds_enabled_changed)
        view_controls.addWidget(self._bounds_enabled)
        view_controls.addSpacing(12)
        view_controls.addWidget(QLabel("Target"))
        self._target_enabled = ToggleSwitch()
        self._target_enabled.setToolTip("Show the imported target in both R&D viewports")
        self._target_enabled.setChecked(self.session.target_visible)
        self._target_enabled.stateChanged.connect(self._on_target_enabled_changed)
        view_controls.addWidget(self._target_enabled)
        self._target_import_btn = QPushButton("Import Target...")
        self._target_import_btn.clicked.connect(self._import_target)
        view_controls.addWidget(self._target_import_btn)
        self._target_offset_spin = QDoubleSpinBox()
        self._target_offset_spin.setRange(-120.0, 120.0)
        self._target_offset_spin.setDecimals(2)
        self._target_offset_spin.setSingleStep(0.5)
        self._target_offset_spin.setSuffix(" dB")
        self._target_offset_spin.setFixedWidth(92)
        self._target_offset_spin.setValue(self.session.target_offset_db)
        self._target_offset_spin.valueChanged.connect(self._set_target_offset)
        view_controls.addWidget(self._target_offset_spin)
        self._target_label = QLabel("No target")
        self._target_label.setProperty("tone", "muted")
        view_controls.addWidget(self._target_label, 1)
        return target_controls

    def _build_measurements_box(self) -> QGroupBox:
        data_box = QGroupBox("Measurements")
        self._data_box = data_box
        data_layout = QVBoxLayout(data_box)
        self._tree = rnd_tree_items.RnDTree()
        self._tree.setHeaderLabels(
            ["Name", "View 1", "View 2", "Var", "Milestone", "Offset", "HRTF"]
        )
        header = self._tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in {
            1: 56,
            2: 56,
            3: 48,
            4: 80,
            5: 96,
            6: 108,
        }.items():
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self._tree.setColumnWidth(column, width)
        self._tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._tree.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self._tree.setDefaultDropAction(Qt.DropAction.MoveAction)
        self._tree.itemChanged.connect(self._on_item_changed)
        self._tree.currentItemChanged.connect(self._on_selection_changed)
        self._tree.itemExpanded.connect(lambda item: self._on_group_expansion_changed(item, True))
        self._tree.itemCollapsed.connect(lambda item: self._on_group_expansion_changed(item, False))
        self._tree.structure_changed.connect(self._on_tree_structure_changed)
        data_layout.addWidget(self._tree, 1)

        edit_row = QHBoxLayout()
        self._new_group_btn = QPushButton("New Group")
        self._new_group_btn.clicked.connect(self._new_group)
        edit_row.addWidget(self._new_group_btn)
        self._math_btn = QPushButton("Math…")
        self._math_btn.setToolTip(
            "Compute A − B, A + B, averages, sums, invert, scale, or offset from list traces."
        )
        self._math_btn.clicked.connect(self.open_trace_math)
        edit_row.addWidget(self._math_btn)
        self._remove_btn = QPushButton("Remove")
        self._remove_btn.clicked.connect(self._remove_selected)
        edit_row.addWidget(self._remove_btn)
        self._up_btn = QPushButton("Up")
        self._up_btn.clicked.connect(lambda: self._move_selected(-1))
        edit_row.addWidget(self._up_btn)
        self._down_btn = QPushButton("Down")
        self._down_btn.clicked.connect(lambda: self._move_selected(1))
        edit_row.addWidget(self._down_btn)
        data_layout.addLayout(edit_row)
        return data_box

    def _build_notes_panel(self) -> QWidget:
        notes_panel = QWidget()
        notes_panel.setProperty("layoutRole", "transparent")
        notes_layout = QVBoxLayout(notes_panel)
        notes_layout.setContentsMargins(0, 0, 0, 0)
        notes_layout.setSpacing(4)
        self._notes_toggle = QToolButton()
        self._notes_toggle.setObjectName("section_toggle")
        self._notes_toggle.setText("Notes")
        self._notes_toggle.setCheckable(True)
        self._notes_toggle.setChecked(self._notes_expanded)
        self._notes_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._notes_toggle.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        self._notes_toggle.clicked.connect(self._on_notes_toggled)
        notes_layout.addWidget(self._notes_toggle)
        self._notes_content = QGroupBox()
        detail_layout = QVBoxLayout(self._notes_content)
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("Name")
        self._name_edit.editingFinished.connect(self._save_selected_name)
        detail_layout.addWidget(self._name_edit)
        self._notes_edit = QTextEdit()
        self._notes_edit.setPlaceholderText("Notes")
        self._notes_edit.setMaximumHeight(110)
        self._notes_edit.textChanged.connect(self._save_selected_notes)
        detail_layout.addWidget(self._notes_edit)
        self._photos_panel = RnDPhotosPanel(
            self.photo_store, self._selected_photos, self._notes_content
        )
        self._photos_panel.changed.connect(self.state_changed.emit)
        detail_layout.addWidget(self._photos_panel)
        notes_layout.addWidget(self._notes_content)
        return notes_panel

    def _accent_color(self) -> str:
        return tokens_for(self._theme, brand_mode=True).accent if self._brand_mode else "#FCBE11"

    def _apply_accent_stylesheets(self) -> None:
        self._tree.setStyleSheet("")
        self._export_btn.setRole("default")

    def _build_footer_controls(self) -> QWidget:
        footer = QWidget()
        footer.setObjectName("rnd_footer_controls")
        footer.setProperty("surfaceLevel", "raised")
        row = QHBoxLayout(footer)
        row.setContentsMargins(6, 4, 6, 4)
        row.setSpacing(8)
        row.addStretch(1)
        self._export_btn = QPushButton("Export Selected...")
        self._export_btn.clicked.connect(self.export_requested)
        row.addWidget(self._export_btn)
        self._curator_btn = QPushButton("Send to Curator")
        self._curator_btn.clicked.connect(self.send_to_curator_requested)
        row.addWidget(self._curator_btn)
        self._save_btn = QPushButton("Save Session...")
        self._save_btn.setObjectName("btn_upload")
        self._save_btn.clicked.connect(self.save_requested)
        row.addWidget(self._save_btn)
        self._load_btn = QPushButton("Load Session...")
        self._load_btn.clicked.connect(self.load_requested)
        row.addWidget(self._load_btn)
        return footer

    def _on_notes_toggled(self, checked: bool) -> None:
        self._notes_expanded = bool(checked)
        self._sync_notes_expanded()
        self.notes_expanded_changed.emit(self._notes_expanded)

    def _sync_notes_expanded(self) -> None:
        self._notes_content.setVisible(self._notes_expanded)
        self._notes_toggle.setArrowType(
            Qt.ArrowType.DownArrow if self._notes_expanded else Qt.ArrowType.RightArrow
        )

    def set_input_channels(self, channels: list[tuple[str, int]], selected: int) -> None:
        self._input_channel_combo.blockSignals(True)
        self._input_channel_combo.clear()
        for label, value in channels:
            self._input_channel_combo.addItem(label, value)
        index = self._input_channel_combo.findData(selected)
        self._input_channel_combo.setCurrentIndex(index if index >= 0 else -1)
        self._input_channel_combo.blockSignals(False)
        self._input_channel_combo.setEnabled(not self._busy and bool(channels))

    def set_input_channel(self, selected: int) -> None:
        index = self._input_channel_combo.findData(selected)
        if index < 0:
            return
        self._input_channel_combo.blockSignals(True)
        self._input_channel_combo.setCurrentIndex(index)
        self._input_channel_combo.blockSignals(False)

    def _emit_input_channel_changed(self, index: int) -> None:
        if index >= 0:
            self.input_channel_changed.emit(int(self._input_channel_combo.itemData(index)))

    def _build_interplot_controls(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("rnd_interplot_controls")
        panel.setProperty("layoutRole", "transparent")
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(8)
        layout.addStretch(1)
        layout.addWidget(QLabel("Smoothing"))
        self._smoothing_combo = QComboBox()
        for fraction in SMOOTHING_OPTIONS:
            self._smoothing_combo.addItem(f"1/{fraction}", fraction)
        index = self._smoothing_combo.findData(self.session.smoothing_fraction)
        self._smoothing_combo.setCurrentIndex(index if index >= 0 else 0)
        self._smoothing_combo.currentIndexChanged.connect(self._on_smoothing_changed)
        layout.addWidget(self._smoothing_combo)
        layout.addSpacing(14)
        layout.addWidget(QLabel("Delta Mode"))
        self._delta_mode_toggle = ToggleSwitch()
        self._delta_mode_toggle.setToolTip(
            "Show bottom viewport curves as deltas from the first bottom item"
        )
        self._delta_mode_toggle.setChecked(self.session.delta_mode_enabled)
        self._delta_mode_toggle.stateChanged.connect(self._on_delta_mode_changed)
        layout.addWidget(self._delta_mode_toggle)
        layout.addStretch(1)
        return panel

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._apply_splitter_ratio)

    def resizeEvent(self, event) -> None:
        intended_viewport_width = event.size().width() * self._splitter_ratio
        stacked = intended_viewport_width < 1100
        direction = (
            QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight
        )
        self._top_toolbar_layout.setDirection(direction)
        stretch = 0 if stacked else 1
        self._top_toolbar_layout.setStretch(0, stretch)
        self._top_toolbar_layout.setStretch(1, stretch)
        self._top_toolbar_layout.setAlignment(
            Qt.AlignmentFlag.AlignTop if stacked else Qt.AlignmentFlag.AlignVCenter
        )
        self._top_toolbar_layout.invalidate()
        self._top_toolbar.updateGeometry()
        super().resizeEvent(event)
        QTimer.singleShot(0, self._apply_splitter_ratio)

    def _apply_splitter_ratio(self) -> None:
        available = self._splitter.width() - self._splitter.handleWidth()
        if available <= 1:
            return
        first = max(1, int(round(available * self._splitter_ratio)))
        second = max(1, available - first)
        self._applying_splitter_ratio = True
        try:
            self._splitter.setSizes([first, second])
        finally:
            self._applying_splitter_ratio = False

    def _on_splitter_moved(self, _position: int, _index: int) -> None:
        if self._applying_splitter_ratio:
            return
        sizes = self._splitter.sizes()
        total = sum(sizes)
        if len(sizes) < 2 or total <= 0:
            return
        self._splitter_ratio = min(0.8, max(0.2, sizes[0] / total))
        self._splitter_save_timer.start()

    def _sync_tree(self) -> None:
        self._syncing = True
        try:
            self._refresh_group_colors()
            self._tree.clear()
            for measurement_id in self.session.ungrouped_order:
                measurement = self.session.measurement_by_id(measurement_id)
                if measurement is not None:
                    item = rnd_tree_items.measurement_item(measurement)
                    self._tree.addTopLevelItem(item)
                    self._install_toggles(item, measurement)
            for group in self.session.groups:
                tree_item = rnd_tree_items.group_item(group)
                self._tree.addTopLevelItem(tree_item)
                rnd_tree_items.install_group_toggles(
                    self._tree, tree_item, group, self._set_group_field
                )
                for measurement_id in group.measurement_ids:
                    measurement = self.session.measurement_by_id(measurement_id)
                    if measurement is not None:
                        child = rnd_tree_items.measurement_item(measurement)
                        tree_item.addChild(child)
                        self._install_toggles(child, measurement)
                tree_item.setExpanded(group.expanded)
        finally:
            self._syncing = False
        self._sync_detail_panel()

    def _refresh_group_colors(self) -> None:
        colors = theme_trace_palette(self._theme, brand_mode=self._brand_mode)
        for index, group in enumerate(self.session.groups):
            if not group.color or group.color == DEFAULT_COLORS[0]:
                group.color = colors[index % len(colors)]

    def _install_toggles(self, item, measurement) -> None:
        rnd_tree_items.install_measurement_toggles(
            self._tree,
            item,
            measurement,
            self._set_measurement_field,
            hrtf_options=self._hrtf_options,
            resolve_hrtf=self.resolve_hrtf_path,
            on_hrtf_change=self._set_measurement_hrtf,
        )

    def _set_measurement_field(self, field: str, measurement_id: str, value) -> None:
        measurement = self.session.measurement_by_id(measurement_id)
        if measurement is None:
            return
        setattr(measurement, field, value)
        self._redraw()
        self.state_changed.emit()

    def _set_group_field(self, field: str, group_id: str, value) -> None:
        group = self.session.group_by_id(group_id)
        if group is None:
            return
        setattr(group, field, value)
        self._redraw()
        self.state_changed.emit()

    def _set_measurement_offset(self, measurement_id: str, value: float) -> None:
        self._set_measurement_field("vertical_offset_db", measurement_id, float(value))

    def _set_group_offset(self, group_id: str, value: float) -> None:
        self._set_group_field("vertical_offset_db", group_id, float(value))

    def _set_measurement_hrtf(self, measurement_id: str, path: str, name: str = "") -> None:
        measurement = self.session.measurement_by_id(measurement_id)
        if measurement is None:
            return
        measurement.hrtf_path = path
        measurement.hrtf_name = name
        self._redraw()
        self.state_changed.emit()

    def _on_group_expansion_changed(
        self,
        item: QTreeWidgetItem,
        expanded: bool,
    ) -> None:
        if self._syncing or item.data(0, ROLE_KIND) != KIND_GROUP:
            return
        group = self.session.group_by_id(item.data(0, ROLE_ID))
        if group is None or group.expanded == expanded:
            return
        group.expanded = expanded
        self.view_state_changed.emit()

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._syncing:
            return
        kind = item.data(0, ROLE_KIND)
        item_id = item.data(0, ROLE_ID)
        if kind == KIND_MEASUREMENT:
            measurement = self.session.measurement_by_id(item_id)
            if measurement is None:
                return
            if column == 0:
                measurement.name = item.text(0).strip() or measurement.name
        elif kind == KIND_GROUP:
            group = self.session.group_by_id(item_id)
            if group is None:
                return
            if column == 0:
                text = rnd_tree_items.GROUP_COUNT_SUFFIX.sub("", item.text(0).strip()).strip()
                if text:
                    group.name = text
        self._redraw()
        self.state_changed.emit()

    def _on_selection_changed(
        self, current: QTreeWidgetItem | None, _previous: QTreeWidgetItem | None
    ) -> None:
        if self._syncing:
            return
        self.session.selected_id = current.data(0, ROLE_ID) if current is not None else None
        self._sync_detail_panel()
        self.selection_changed.emit()

    def _sync_detail_panel(self) -> None:
        self._syncing = True
        try:
            measurement = self.selected_measurement()
            group = self.selected_group()
            if measurement is not None:
                self._name_edit.setEnabled(True)
                self._notes_edit.setEnabled(True)
                self._name_edit.setText(measurement.name)
                self._notes_edit.setPlainText(measurement.notes)
            elif group is not None:
                self._name_edit.setEnabled(True)
                self._notes_edit.setEnabled(True)
                self._name_edit.setText(group.name)
                self._notes_edit.setPlainText(group.notes)
            else:
                self._name_edit.clear()
                self._notes_edit.clear()
                self._name_edit.setEnabled(False)
                self._notes_edit.setEnabled(False)
            self._photos_panel.refresh()
        finally:
            self._syncing = False

    def _save_selected_name(self) -> None:
        if self._syncing:
            return
        text = self._name_edit.text().strip()
        if not text:
            return
        if measurement := self.selected_measurement():
            measurement.name = text
        elif group := self.selected_group():
            group.name = text
        self._sync_tree()
        if self.session.selected_id:
            self._select_id(self.session.selected_id)
        self.state_changed.emit()

    def _save_selected_notes(self) -> None:
        if self._syncing:
            return
        notes = self._notes_edit.toPlainText()
        if measurement := self.selected_measurement():
            measurement.notes = notes
        elif group := self.selected_group():
            group.notes = notes
        self.state_changed.emit()

    def _on_bounds_enabled_changed(self, _state: int) -> None:
        if self._syncing:
            return
        self.session.preference_bounds_enabled = self._bounds_enabled.isChecked()
        self._preference_bounds.enabled = self.session.preference_bounds_enabled
        self._redraw()
        self.state_changed.emit()

    def _on_smoothing_changed(self, _index: int) -> None:
        if self._syncing:
            return
        self.session.smoothing_fraction = int(
            self._smoothing_combo.currentData() or DEFAULT_SMOOTHING
        )
        self._redraw()
        self.state_changed.emit()

    def _on_delta_mode_changed(self, _state: int) -> None:
        if self._syncing:
            return
        self.session.delta_mode_enabled = self._delta_mode_toggle.isChecked()
        self._redraw()
        self.state_changed.emit()

    def _on_target_enabled_changed(self, _state: int) -> None:
        if self._syncing:
            return
        self.session.target_visible = self._target_enabled.isChecked()
        self._sync_target_controls()
        self._redraw()
        self.state_changed.emit()

    def _set_target_offset(self, value: float) -> None:
        if self._syncing:
            return
        self.session.target_offset_db = float(value)
        self._redraw()
        self.state_changed.emit()

    def _import_target(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import R&D Target",
            "",
            "Text Files (*.txt);;All Files (*)",
        )
        if not path:
            return
        try:
            freqs, mag_db = load_two_column_txt_curve(path, label="Target")
        except Exception as exc:
            QMessageBox.warning(self, "Target Import Failed", str(exc))
            return
        self.session.target_freqs = freqs
        self.session.target_mag_db = mag_db
        self.session.target_path = path
        self.session.target_name = Path(path).stem
        self.session.target_visible = True
        self._sync_target_controls()
        self._redraw()
        self.state_changed.emit()

    def _on_default_hrtf_changed(self, _index: int) -> None:
        if self._syncing:
            return
        self.session.hrtf_path = str(self._default_hrtf_combo.currentData() or "")
        self.session.hrtf_name = rnd_tree_items.combo_hrtf_name(self._default_hrtf_combo)
        self.session.hrtf_enabled = bool(self.session.hrtf_path)
        self.state_changed.emit()

    def _sync_bounds_control(self) -> None:
        self._syncing = True
        try:
            self._bounds_enabled.setChecked(self.session.preference_bounds_enabled)
            self._preference_bounds.enabled = self.session.preference_bounds_enabled
        finally:
            self._syncing = False

    def _sync_view_controls(self) -> None:
        self._syncing = True
        try:
            index = self._smoothing_combo.findData(
                int(self.session.smoothing_fraction or DEFAULT_SMOOTHING)
            )
            self._smoothing_combo.setCurrentIndex(index if index >= 0 else 0)
            self._delta_mode_toggle.setChecked(bool(self.session.delta_mode_enabled))
        finally:
            self._syncing = False

    def _sync_target_controls(self) -> None:
        self._syncing = True
        try:
            self._target_enabled.setChecked(self.session.target_visible)
            self._target_offset_spin.setValue(self.session.target_offset_db)
            has_target = (
                len(self.session.target_freqs) >= 2 and len(self.session.target_mag_db) >= 2
            )
            self._target_offset_spin.setEnabled(has_target)
            self._target_label.setText(self.session.target_name or "No target")
            self._target_label.setToolTip(self.session.target_path)
        finally:
            self._syncing = False

    def _sync_default_hrtf_control(self) -> None:
        self._syncing = True
        try:
            resolved = self.resolve_hrtf_path(self.session.hrtf_path or "", self.session.hrtf_name)
            rnd_tree_items.ensure_combo_option(
                self._default_hrtf_combo,
                self.session.hrtf_path or "",
                self.session.hrtf_name,
                self.resolve_hrtf_path,
            )
            index = self._default_hrtf_combo.findData(resolved or self.session.hrtf_path or "")
            self._default_hrtf_combo.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self._syncing = False

    def _new_group(self) -> None:
        names = {group.name for group in self.session.groups}
        name = rnd_group_ops.unique_name("New Group", names)
        group = RnDGroup(name=name)
        colors = theme_trace_palette(self._theme, brand_mode=self._brand_mode)
        group.color = colors[len(self.session.groups) % len(colors)]
        selected_ids = rnd_group_ops.selected_measurement_ids(self._tree)
        if selected_ids:
            rnd_group_ops.remove_ids_from_orders(self.session, selected_ids)
            group.measurement_ids = selected_ids
        self.session.groups.append(group)
        self.session.selected_id = group.id
        self.session.repair_ordering()
        self._sync_tree()
        self._select_id(group.id)
        self._redraw()
        self.state_changed.emit()

    def _remove_selected(self) -> None:
        items = list(self._tree.selectedItems())
        current = self._tree.currentItem()
        if not items and current is not None:
            items = [current]
        measurement_ids: list[str] = []
        group_ids: list[str] = []
        for item in items:
            kind = item.data(0, ROLE_KIND)
            item_id = item.data(0, ROLE_ID)
            if kind == KIND_MEASUREMENT and item_id not in measurement_ids:
                measurement_ids.append(item_id)
            elif kind == KIND_GROUP and item_id not in group_ids:
                group_ids.append(item_id)
        count = len(measurement_ids) + len(group_ids)
        if not count:
            return
        if not self._confirm_removal(measurement_ids, group_ids):
            return
        rnd_group_ops.apply_removal(self.session, measurement_ids, group_ids)
        self.session.repair_ordering()
        self._sync_tree()
        self._redraw()
        self.state_changed.emit()

    def _confirm_removal(self, measurement_ids: list[str], group_ids: list[str]) -> bool:
        """Ask once, naming exactly what is about to be removed."""
        parts = []
        if measurement_ids:
            count = len(measurement_ids)
            parts.append(f"{count} measurement{'s' if count != 1 else ''}")
        if group_ids:
            count = len(group_ids)
            parts.append(f"{count} group{'s' if count != 1 else ''}")
        choice = QMessageBox.question(
            self,
            "Remove From R&D Session",
            f"Remove {' and '.join(parts)} from this R&D session?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return choice == QMessageBox.StandardButton.Yes

    def _move_selected(self, delta: int) -> None:
        item = self._tree.currentItem()
        if item is None:
            return
        kind = item.data(0, ROLE_KIND)
        item_id = item.data(0, ROLE_ID)
        if kind == KIND_GROUP:
            order = [group.id for group in self.session.groups]
            collection = self.session.groups
        else:
            parent = item.parent()
            if parent is None:
                order = self.session.ungrouped_order
                collection = None
            else:
                group = self.session.group_by_id(parent.data(0, ROLE_ID))
                if group is None:
                    return
                order = group.measurement_ids
                collection = None
        try:
            index = order.index(item_id)
        except ValueError:
            return
        new_index = max(0, min(len(order) - 1, index + delta))
        if new_index == index:
            return
        if kind == KIND_GROUP and collection is not None:
            collection[index], collection[new_index] = collection[new_index], collection[index]
        else:
            order[index], order[new_index] = order[new_index], order[index]
        self._sync_tree()
        self._select_id(item_id)
        self._redraw()
        self.state_changed.emit()

    def _on_tree_structure_changed(self) -> None:
        if self._syncing:
            return
        rnd_group_ops.apply_structure_from_tree(self.session, self._tree)
        self._sync_tree()
        self._redraw()
        self.state_changed.emit()

    def _visible_measurements_for_group(
        self, group_id: str | None, *, top: bool
    ) -> list[tuple[RnDMeasurement, np.ndarray]]:
        if group_id is None:
            ids = self.session.ungrouped_order
            group_visible = True
        else:
            group = self.session.group_by_id(group_id)
            if group is None:
                return []
            ids = group.measurement_ids
            group_visible = group.visible if top else group.pinned
        if not group_visible:
            return []
        measurements = []
        for measurement_id in ids:
            measurement = self.session.measurement_by_id(measurement_id)
            if measurement is None:
                continue
            group = self.session.group_by_id(group_id) if group_id is not None else None
            freqs, displayed = self.displayed_measurement_curve(measurement, group=group)
            shown = rnd_display.with_mag(measurement, displayed)
            shown.freqs = np.array(freqs, dtype=float, copy=True)
            if top and measurement.top_visible:
                measurements.append((shown, displayed))
            if not top and measurement.pinned:
                measurements.append((shown, displayed))
        return measurements

    def _measurements_for_group_view(self, group: RnDGroup, *, top: bool) -> list[RnDMeasurement]:
        if top and not group.visible:
            return []
        if not top and not group.pinned:
            return []
        result = []
        for measurement_id in group.measurement_ids:
            measurement = self.session.measurement_by_id(measurement_id)
            if measurement is None:
                continue
            if top and not measurement.top_visible:
                continue
            if not top and not measurement.pinned:
                continue
            result.append(measurement)
        return result

    def _redraw(self) -> None:
        self._missing_hrtf_names.clear()
        variation_needs_more: set[str] = set()
        self._refresh_group_colors()
        top = self._visible_measurements_for_group(None, top=True)
        pinned = self._visible_measurements_for_group(None, top=False)
        top_variations = []
        bottom_variations = []
        bottom_items: list[tuple[str, object, object]] = [
            ("measurement", measurement, (measurement.freqs, mag)) for measurement, mag in pinned
        ]
        for group in self.session.groups:
            group_top = self._visible_measurements_for_group(group.id, top=True)
            group_pinned = self._visible_measurements_for_group(group.id, top=False)
            top_variation = None
            bottom_variation = None
            if group.visible and group.variation_enabled:
                measurements = [
                    rnd_display.with_mag(measurement, self._display_mag(measurement, group))
                    for measurement in self._measurements_for_group_view(group, top=True)
                ]
                top_variation = group_variation(
                    measurements,
                    smoothing_fraction=int(self.session.smoothing_fraction or DEFAULT_SMOOTHING),
                )
                if top_variation is not None:
                    top_variations.append((group, top_variation))
                elif len(measurements) < 2:
                    variation_needs_more.add(group.name)
            if group.pinned and group.variation_enabled:
                measurements = [
                    rnd_display.with_mag(measurement, self._display_mag(measurement, group))
                    for measurement in self._measurements_for_group_view(group, top=False)
                ]
                bottom_variation = group_variation(
                    measurements,
                    smoothing_fraction=int(self.session.smoothing_fraction or DEFAULT_SMOOTHING),
                )
                if bottom_variation is not None:
                    bottom_variations.append((group, bottom_variation))
                    bottom_items.append(("variation", group, bottom_variation))
                elif len(measurements) < 2:
                    variation_needs_more.add(group.name)
            if not group.variation_enabled:
                top.extend(group_top)
                pinned.extend(group_pinned)
                bottom_items.extend(
                    ("measurement", measurement, (measurement.freqs, mag))
                    for measurement, mag in group_pinned
                )
        target_curve = None
        if (
            self.session.target_visible
            and len(self.session.target_freqs) >= 2
            and len(self.session.target_mag_db) >= 2
        ):
            target_curve = (
                self.session.target_name,
                self.session.target_freqs,
                self.session.target_mag_db + float(self.session.target_offset_db),
            )
        delta_measurements = []
        delta_variations = []
        delta_needs_more = False
        if self.session.delta_mode_enabled:
            delta_measurements, delta_variations, delta_needs_more = rnd_display.bottom_delta_items(
                bottom_items
            )
        self._plots.redraw(
            top_measurements=top,
            pinned_measurements=pinned,
            top_group_variations=top_variations,
            bottom_group_variations=bottom_variations,
            delta_mode_active=bool(self.session.delta_mode_enabled),
            delta_measurements=delta_measurements,
            delta_group_variations=delta_variations,
            preference_bounds=self._preference_bounds
            if self.session.preference_bounds_enabled
            else None,
            target_curve=target_curve,
            review_curve=self._review_curve,
        )
        if self._missing_hrtf_names:
            missing = ", ".join(sorted(self._missing_hrtf_names))
            self.set_status(f"Ready - missing HRTF: {missing}")
        elif delta_needs_more:
            self.set_status("Ready - Delta Mode needs at least 2 bottom items")
        elif variation_needs_more:
            groups = ", ".join(sorted(variation_needs_more))
            self.set_status(f"Ready - Var needs 2 measurements: {groups}")
        elif self._status_label.text().startswith("Ready - "):
            self.set_status("Ready")
        self.overlay_changed.emit()

    def configure_for_sidebar(self) -> QWidget:
        """Adapt the measurements/notes panel for embedding as Measure's left sidebar."""
        self._tree.setHeaderLabels(["Name", "Show", "View 2", "Var", "★", "Offset", "HRTF"])
        self._tree.setColumnHidden(2, True)
        self._tree.setColumnHidden(4, True)
        self._tree.setColumnHidden(6, True)
        for column, width in {1: 56, 3: 46, 5: 86}.items():
            self._tree.setColumnWidth(column, width)
        self._data_box.setTitle("")
        self._data_box.setProperty("sidebarSection", True)
        if self._data_box.layout() is not None:
            self._data_box.layout().setContentsMargins(0, 0, 0, 0)
            self._data_box.layout().setSpacing(6)
        self._notes_content.setProperty("sidebarSection", True)
        if self._notes_content.layout() is not None:
            self._notes_content.layout().setContentsMargins(0, 4, 0, 0)
            self._notes_content.layout().setSpacing(6)
        self._new_group_btn.setText("+ Group")
        self._up_btn.setText("↑")
        self._up_btn.setFixedWidth(34)
        self._up_btn.setToolTip("Move selected item up")
        self._down_btn.setText("↓")
        self._down_btn.setFixedWidth(34)
        self._down_btn.setToolTip("Move selected item down")
        self._sidebar_panel.setProperty("layoutRole", "transparent")
        self._sidebar_layout.setContentsMargins(8, 8, 8, 8)
        self._sidebar_layout.setSpacing(8)
        self._sidebar_panel.setMinimumWidth(330)
        if not getattr(self, "_sidebar_footer_added", False):
            self._sidebar_footer_added = True
            footer_row = QHBoxLayout()
            footer_row.setContentsMargins(0, 2, 0, 0)
            footer_row.setSpacing(6)
            for btn in (self._save_btn, self._load_btn, self._export_btn, self._curator_btn):
                btn.setText(
                    btn.text()
                    .replace("Save Session...", "Save")
                    .replace("Load Session...", "Load")
                    .replace("Export Selected...", "Export")
                    .replace("Send to Curator", "Curator")
                )
                footer_row.addWidget(btn)
            self._sidebar_layout.addLayout(footer_row)
        return self._sidebar_panel

    def visible_overlay_layers(self) -> list[tuple[str, np.ndarray, np.ndarray, str]]:
        """Return currently checked measurements and groups for overlaying on Measure."""
        layers, _bands = self.visible_overlay_data()
        return layers

    def trace_math_entries(self) -> list[tuple[str, str, np.ndarray, np.ndarray]]:
        """Return available measurement and group-average traces for trace arithmetic."""
        entries: list[tuple[str, str, np.ndarray, np.ndarray]] = []
        for measurement in self.session.measurements:
            freqs, mag = self.displayed_measurement_curve(measurement)
            entries.append((measurement.id, measurement.name, freqs, mag))
        for group in self.session.groups:
            members = self._measurements_for_group_view(group, top=True)
            if len(members) < 2:
                continue
            displayed = [rnd_display.with_mag(m, self._display_mag(m, group)) for m in members]
            band = group_variation(displayed, smoothing_fraction=self.session.smoothing_fraction)
            if band is not None:
                freqs, median = rnd_display.smooth_curve(
                    band.freqs, band.median, self.session.smoothing_fraction
                )
                entries.append((f"group:{group.id}", f"{group.name} (avg)", freqs, median))
        return entries

    def run_trace_math(
        self,
        op: str,
        key_a: str,
        key_b: str | None = None,
        *,
        scalar: float = 1.0,
        normalize_1khz: bool = False,
        name: str | None = None,
    ) -> RnDMeasurement:
        """Compute a trace arithmetic operation and add the result to the list."""
        from dms.trace_math import compute_trace_math, default_result_name

        entries = {key: (label, freqs, mag) for key, label, freqs, mag in self.trace_math_entries()}
        if key_a not in entries:
            raise ValueError(f"Trace A not found: {key_a}")
        label_a, fa, ma = entries[key_a]
        trace_b = None
        label_b = ""
        if key_b is not None:
            if key_b not in entries:
                raise ValueError(f"Trace B not found: {key_b}")
            label_b, fb, mb = entries[key_b]
            trace_b = (fb, mb)
        freqs, mag_db = compute_trace_math(
            op,
            (fa, ma),
            trace_b,
            scalar=scalar,
            normalize_1khz=normalize_1khz,
        )
        base_name = (name or "").strip() or default_result_name(op, label_a, label_b, scalar)
        unique = rnd_group_ops.unique_name(
            base_name, {item.name for item in self.session.measurements}
        )
        measurement = RnDMeasurement(
            name=unique,
            freqs=np.array(freqs, dtype=float, copy=True),
            mag_db=np.array(mag_db, dtype=float, copy=True),
            metadata={},
            rig="",
            input_device_label="",
            input_channel_index=0,
            input_channel_label="",
            output_device_label="",
            notes=f"Trace math: {op} (A={label_a}{f', B={label_b}' if label_b else ''})",
            top_visible=True,
            pinned=False,
        )
        self.add_measurement_batch([measurement], inherit_default_hrtf=False)
        return measurement

    def open_trace_math(self) -> RnDMeasurement | None:
        from dms.ui.trace_math_dialog import TraceMathDialog

        entries = self.trace_math_entries()
        if not entries:
            QMessageBox.information(
                self,
                "Trace Arithmetic",
                "Add at least one measurement to the list before running trace math.",
            )
            return None
        preselected: list[str] = []
        for item in self._tree.selectedItems():
            kind = item.data(0, ROLE_KIND)
            item_id = str(item.data(0, ROLE_ID) or "")
            if kind == KIND_MEASUREMENT and item_id:
                preselected.append(item_id)
            elif kind == KIND_GROUP and item_id:
                preselected.append(f"group:{item_id}")
        dialog = TraceMathDialog(entries, preselected=preselected[:2], parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            dialog.deleteLater()
            return None
        payload = dialog.result_payload()
        dialog.deleteLater()
        if payload is None:
            return None
        name, freqs, mag_db, notes = payload
        unique = rnd_group_ops.unique_name(name, {item.name for item in self.session.measurements})
        measurement = RnDMeasurement(
            name=unique,
            freqs=np.array(freqs, dtype=float, copy=True),
            mag_db=np.array(mag_db, dtype=float, copy=True),
            metadata={},
            rig="",
            input_device_label="",
            input_channel_index=0,
            input_channel_label="",
            output_device_label="",
            notes=notes,
            top_visible=True,
            pinned=False,
        )
        self.add_measurement_batch([measurement], inherit_default_hrtf=False)
        return measurement

    def visible_overlay_data(
        self,
        *,
        fallback_hrtf=None,
        force_group_variation: bool = False,
    ) -> tuple[
        list[tuple[str, np.ndarray, np.ndarray, str]],
        list[tuple[str, VariationBand, str]],
    ]:
        """Return visible curve layers and variation bands for the Measure graph."""
        layers: list[tuple[str, np.ndarray, np.ndarray, str]] = []
        bands: list[tuple[str, VariationBand, str]] = []
        variation_hrtf = fallback_hrtf is not None and getattr(fallback_hrtf, "is_variation", False)

        def _measurement_curve(
            measurement: RnDMeasurement, group: RnDGroup | None = None
        ) -> tuple[np.ndarray, np.ndarray]:
            freqs, base_mag = self._base_curve_for_measurement(measurement, group)
            freqs = np.array(freqs, dtype=float, copy=True)
            base_m = rnd_display.with_mag(measurement, base_mag)
            base_m.freqs = freqs
            mag = rnd_display.display_mag(
                base_m,
                group,
                session=self.session,
                resolve_hrtf=self.resolve_hrtf_path,
                missing_names=self._missing_hrtf_names,
            )
            if (
                fallback_hrtf is not None
                and not variation_hrtf
                and not (measurement.hrtf_path or measurement.hrtf_name)
            ):
                mag = fallback_hrtf.apply(freqs, mag)
            return rnd_display.smooth_curve(freqs, mag, self.session.smoothing_fraction)

        for measurement, _mag in self._visible_measurements_for_group(None, top=True):
            freqs, mag = _measurement_curve(measurement, group=None)
            layers.append((measurement.name, freqs, mag, measurement.color))

        for group in self.session.groups:
            if not group.visible:
                continue
            members = self._measurements_for_group_view(group, top=True)
            if not members:
                continue
            use_variation = (group.variation_enabled or force_group_variation) and len(members) >= 2
            if use_variation:
                displayed = []
                for measurement in members:
                    freqs, base_mag = self._base_curve_for_measurement(measurement, group)
                    freqs = np.array(freqs, dtype=float, copy=True)
                    base_m = rnd_display.with_mag(measurement, base_mag)
                    base_m.freqs = freqs
                    mag = rnd_display.display_mag(
                        base_m,
                        group,
                        session=self.session,
                        resolve_hrtf=self.resolve_hrtf_path,
                        missing_names=self._missing_hrtf_names,
                    )
                    if (
                        fallback_hrtf is not None
                        and not variation_hrtf
                        and not (measurement.hrtf_path or measurement.hrtf_name)
                    ):
                        mag = fallback_hrtf.apply(freqs, mag)
                    base_m.mag_db = np.array(mag, dtype=float, copy=True)
                    displayed.append(base_m)
                band = group_variation(
                    displayed, smoothing_fraction=self.session.smoothing_fraction
                )
                if band is not None:
                    if variation_hrtf:
                        band = fallback_hrtf.apply_to_variation(band)
                    bands.append((f"{group.name} (var)", band, group.color))
                    continue
            for measurement in members:
                freqs, mag = _measurement_curve(measurement, group=group)
                layers.append((f"{group.name} · {measurement.name}", freqs, mag, measurement.color))
        return layers, bands

    def displayed_measurement_curve(
        self,
        measurement: RnDMeasurement,
        *,
        group: RnDGroup | None = None,
    ) -> tuple[np.ndarray, np.ndarray]:
        freqs, base_mag = self._base_curve_for_measurement(measurement, group)
        freqs = np.array(freqs, dtype=float, copy=True)
        base_m = rnd_display.with_mag(measurement, base_mag)
        base_m.freqs = freqs
        mag = rnd_display.display_mag(
            base_m,
            group,
            session=self.session,
            resolve_hrtf=self.resolve_hrtf_path,
            missing_names=self._missing_hrtf_names,
        )
        return rnd_display.smooth_curve(freqs, mag, self.session.smoothing_fraction)

    def displayed_group_measurements(self, group: RnDGroup) -> list[RnDMeasurement]:
        measurements = (
            self.selected_group_measurements()
            if self.selected_group() is group
            else [
                measurement
                for measurement_id in group.measurement_ids
                if (measurement := self.session.measurement_by_id(measurement_id)) is not None
            ]
        )
        return [
            rnd_display.with_mag(
                measurement,
                self._display_mag(measurement, group),
            )
            for measurement in measurements
        ]

    def _display_mag(
        self, measurement: RnDMeasurement, group: RnDGroup | None = None
    ) -> np.ndarray:
        freqs, mag = self._base_curve_for_measurement(measurement, group)
        base_measurement = rnd_display.with_mag(measurement, mag)
        base_measurement.freqs = np.array(freqs, dtype=float, copy=True)
        return rnd_display.display_mag(
            base_measurement,
            group,
            session=self.session,
            resolve_hrtf=self.resolve_hrtf_path,
            missing_names=self._missing_hrtf_names,
        )

    def register_deconvolution(
        self,
        measurement_id: str,
        deconv: SweepDeconvolution | None,
        *,
        spl_offset_db: float | None = None,
    ) -> None:
        self._clear_deconvolution(measurement_id)
        if deconv is not None:
            self._deconvolutions[measurement_id] = (deconv, spl_offset_db)

    def _clear_deconvolution(self, measurement_id: str) -> None:
        self._deconvolutions.pop(measurement_id, None)
        stale_keys = [key for key in self._gated_curve_cache if key[0] == measurement_id]
        for key in stale_keys:
            self._gated_curve_cache.pop(key, None)

    def effective_gate_for_measurement(
        self,
        measurement: RnDMeasurement,
        group: RnDGroup | None = None,
    ) -> TimeGate:
        if measurement.gate_enabled:
            return TimeGate(
                enabled=True,
                post_ms=float(measurement.gate_post_ms),
                pre_ms=float(measurement.gate_pre_ms),
            )
        if group is None:
            parent_id = self.session.parent_group_id(measurement.id)
            group = self.session.group_by_id(parent_id) if parent_id is not None else None
        if group is not None and group.gate_enabled:
            return TimeGate(
                enabled=True,
                post_ms=float(group.gate_post_ms),
                pre_ms=float(group.gate_pre_ms),
            )
        return TimeGate(enabled=False)

    def _base_curve_for_measurement(
        self,
        measurement: RnDMeasurement,
        group: RnDGroup | None = None,
    ) -> tuple[np.ndarray, np.ndarray]:
        gate = self.effective_gate_for_measurement(measurement, group)
        if not gate.enabled:
            return measurement.freqs, measurement.mag_db
        entry = self._deconvolutions.get(measurement.id)
        if entry is None:
            return measurement.freqs, measurement.mag_db
        deconv, spl_offset_db = entry
        cache_key = (measurement.id, round(float(gate.post_ms), 3), round(float(gate.pre_ms), 3))
        cached = self._gated_curve_cache.get(cache_key)
        if cached is not None:
            return cached
        ir_window = window_impulse_response(
            deconv,
            f_low=F_LOW,
            f_high=F_HIGH,
            **gate.window_kwargs(),
        )
        freqs, mag_db = frequency_response_from_ir(
            ir_window,
            deconv.fs,
            f_low=F_LOW,
            f_high=F_HIGH,
        )
        if spl_offset_db is None:
            mag_db = normalize_at_1khz(freqs, mag_db, f_ref=F_REF)
        else:
            mag_db = mag_db + float(spl_offset_db)
        result = downsample_to_log_points(
            freqs,
            mag_db,
            n_points=600,
            f_ref=F_REF,
            normalize_ref=spl_offset_db is None,
        )
        self._gated_curve_cache[cache_key] = result
        return result

    def selected_gate_target(
        self,
    ) -> tuple[str | None, RnDMeasurement | RnDGroup | None, SweepDeconvolution | None]:
        measurement = self.selected_measurement()
        if measurement is not None:
            entry = self._deconvolutions.get(measurement.id)
            return "measurement", measurement, (entry[0] if entry is not None else None)
        group = self.selected_group()
        if group is not None:
            deconv: SweepDeconvolution | None = None
            for member_id in group.measurement_ids:
                entry = self._deconvolutions.get(member_id)
                if entry is not None:
                    deconv = entry[0]
                    break
            return "group", group, deconv
        return None, None, None

    def selected_time_gate(self) -> TimeGate:
        _kind, target, _deconv = self.selected_gate_target()
        if target is None:
            return TimeGate(enabled=False)
        return TimeGate(
            enabled=bool(target.gate_enabled),
            post_ms=float(target.gate_post_ms),
            pre_ms=float(target.gate_pre_ms),
        )

    def apply_gate_to_selected(
        self,
        *,
        enabled: bool | None = None,
        post_ms: float | None = None,
        pre_ms: float | None = None,
    ) -> TimeGate | None:
        kind, target, _deconv = self.selected_gate_target()
        if target is None:
            return None
        if enabled is not None:
            target.gate_enabled = bool(enabled)
        if post_ms is not None:
            target.gate_post_ms = float(post_ms)
        if pre_ms is not None:
            target.gate_pre_ms = float(pre_ms)
        if kind == "group" and isinstance(target, RnDGroup):
            for member_id in target.measurement_ids:
                member = self.session.measurement_by_id(member_id)
                if member is not None:
                    member.gate_enabled = False
        self._redraw()
        self.state_changed.emit()
        return TimeGate(
            enabled=bool(target.gate_enabled),
            post_ms=float(target.gate_post_ms),
            pre_ms=float(target.gate_pre_ms),
        )

    def displayed_offset_db(
        self, measurement: RnDMeasurement, group: RnDGroup | None = None
    ) -> float:
        """Vertical offset applied to the displayed curve: measurement plus group."""
        return rnd_display.displayed_offset_db(measurement, group, self.session)

    def resolve_hrtf_path(self, path: str | None, name: str | None = "") -> str:
        return rnd_display.resolve_hrtf_path(path, name, self._hrtf_options)

    @staticmethod
    def _load_hrtf_options() -> list[tuple[str, str]]:
        options = [("None", "")]
        for path in sorted(HRTF_DIR.glob("*.txt")):
            options.append((path.stem, str(path)))
        return options

    @staticmethod
    def _load_preference_bounds() -> PreferenceBounds:
        if not (UPPER_BOUNDS_PATH.exists() and LOWER_BOUNDS_PATH.exists()):
            return PreferenceBounds(enabled=False)
        try:
            bounds = load_preference_bounds(UPPER_BOUNDS_PATH, LOWER_BOUNDS_PATH)
        except Exception:
            return PreferenceBounds(enabled=False)
        bounds.enabled = False
        return bounds

    def set_status(self, text: str) -> None:
        self._normal_status = text
        self._status_label.setText(self._recovery_warning or text)

    def set_recovery_warning(self, text: str) -> None:
        self._recovery_warning = text.strip()
        self._status_label.setText(self._recovery_warning or self._normal_status)

    def _select_id(self, item_id: str) -> None:
        for item in self._walk_items():
            if item.data(0, ROLE_ID) == item_id:
                self._tree.setCurrentItem(item)
                return

    def _walk_items(self) -> Iterable[QTreeWidgetItem]:
        for i in range(self._tree.topLevelItemCount()):
            item = self._tree.topLevelItem(i)
            yield item
            for child_index in range(item.childCount()):
                yield item.child(child_index)
