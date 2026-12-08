from __future__ import annotations

import logging
import sys
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from dms import branding
from dms.curator.export_image import (
    DEFAULT_EXPORT_SIZE,
    EXPORT_SIZES,
    MAX_EXPORT_WEIGHT,
    MIN_EXPORT_WEIGHT,
    ExportStyle,
    export_graph_image,
)
from dms.curator.metadata import automatic_export_values, metadata_has_identity
from dms.curator.models import CurveData, ExportText, GraphState, LayerState, PreferenceBounds
from dms.curator.parser import load_preference_bounds, parse_measurement_txt
from dms.curator.transforms import (
    apply_layer_transform,
    can_combine_layers,
    combine_variation_layers,
    normalization_offset_at_1khz_with_warning,
    visible_display_layers,
)
from dms.hrtf import HRTFCurve
from dms.processing import DEFAULT_SMOOTHING
from dms.style_tokens import THEME_DEFINITIONS
from dms.theme import (
    DARK,
    colors_for,
    ensure_graph_color,
    theme_trace_palette,
)
from dms.ui.curator_graph_widget import (
    AspectRatioWidget,
    BoundsSnapshot,
    GraphWidget,
    LayerSnapshot,
)
from dms.ui.modern_button import ModernButton as QPushButton
from dms.ui.modern_spinbox import ModernDoubleSpinBox as QDoubleSpinBox
from dms.ui.rounded_viewport import RoundedViewportFrame
from dms.ui.theme_surface import DitherSurface
from dms.ui.toggle_switch import ToggleSwitch

logger = logging.getLogger(__name__)

ACCENT_COLOR = "#FCBE11"
ROOT_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
HRTF_DIR = ROOT_DIR / "HRTFs"
BOUNDS_DIR = ROOT_DIR / "Bounds"
UPPER_BOUNDS_PATH = BOUNDS_DIR / "- Upper Bounds.txt"
LOWER_BOUNDS_PATH = BOUNDS_DIR / "- Lower Bounds.txt"
DEFAULT_Y_MIN = -17.5
DEFAULT_Y_MAX = 17.5
SMOOTHING_OPTIONS = [48, 24, 12, 6, 3]
_STANDARD_SWATCH_PREFIX_SIZE = max(
    len(definition.tokens.trace_palette) for definition in THEME_DEFINITIONS
)
_DEFAULT_STANDARD_SWATCHES = tuple(
    QColor(QColorDialog.standardColor(index)) for index in range(_STANDARD_SWATCH_PREFIX_SIZE)
)


class LayerListRow(QWidget):
    def __init__(
        self,
        layer: LayerState,
        hrtf_options: list[tuple[str, str]],
        on_visible_changed,
        on_color_clicked,
        on_name_changed,
        on_offset_changed,
        on_hrtf_changed,
        swatch_color: str | None = None,
        swatch_border: str = "#242a35",
    ) -> None:
        super().__init__()
        self.layer_id = layer.id
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.visible_check = ToggleSwitch()
        self.visible_check.setChecked(layer.visible)
        self.visible_check.stateChanged.connect(
            lambda _state, layer_id=layer.id: on_visible_changed(
                layer_id, self.visible_check.isChecked()
            )
        )
        top.addWidget(self.visible_check)

        self.color_btn = QPushButton()
        self.color_btn.setObjectName("colorSwatch")
        self.color_btn.setToolTip("Choose layer color")
        self.color_btn.setFixedSize(22, 22)
        self.swatch_color = swatch_color or layer.color
        self.color_btn.setStyleSheet(
            f"background-color: {self.swatch_color}; "
            f"border: 1px solid {swatch_border}; border-radius: 4px;"
        )
        self.color_btn.clicked.connect(
            lambda _checked=False, layer_id=layer.id: on_color_clicked(layer_id, self.color_btn)
        )
        top.addWidget(self.color_btn)

        self.name_edit = QLineEdit(layer.name)
        self.name_edit.setStyleSheet("font-weight: 600;")
        self.name_edit.setToolTip("Rename this graph layer")
        self.name_edit.editingFinished.connect(
            lambda layer_id=layer.id: on_name_changed(
                layer_id, self.name_edit.text(), self.name_edit
            )
        )
        top.addWidget(self.name_edit, 1)

        displays_variation = layer.curve.kind == "variation" or getattr(
            layer.hrtf, "is_variation", False
        )
        kind = QLabel("VAR" if displays_variation else "FR")
        kind.setStyleSheet(f"color: {ACCENT_COLOR}; font-weight: 700;")
        top.addWidget(kind)
        if layer.is_combined:
            derived = QLabel("COMBO")
            derived.setStyleSheet("color: #aeb7c7; font-weight: 700;")
            top.addWidget(derived)
        if layer.stale:
            stale = QLabel("STALE")
            stale.setObjectName("layerStaleBadge")
            stale.setStyleSheet(f"color: {ACCENT_COLOR}; font-weight: 700;")
            stale.setToolTip(
                "A source layer changed since this combination was created. "
                "Combine the sources again to refresh it."
            )
            top.addWidget(stale)
        layout.addLayout(top)

        controls = QHBoxLayout()
        controls.setSpacing(5)
        controls.addWidget(QLabel("Offset"))

        self.offset_spin = QDoubleSpinBox()
        self.offset_spin.setRange(-120.0, 120.0)
        self.offset_spin.setDecimals(2)
        self.offset_spin.setSingleStep(0.5)
        self.offset_spin.setSuffix(" dB")
        self.offset_spin.setFixedWidth(92)
        self.offset_spin.blockSignals(True)
        self.offset_spin.setValue(layer.vertical_offset_db)
        self.offset_spin.blockSignals(False)
        self.offset_spin.valueChanged.connect(
            lambda value, layer_id=layer.id: on_offset_changed(layer_id, float(value))
        )
        controls.addWidget(self.offset_spin)

        controls.addWidget(QLabel("HRTF"))
        self.hrtf_combo = QComboBox()
        self.hrtf_combo.setMinimumWidth(120)
        self.hrtf_combo.blockSignals(True)
        for label, value in hrtf_options:
            if value == "__combined__" and not layer.is_combined:
                continue
            self.hrtf_combo.addItem(label, value)
        if layer.is_combined:
            index = self.hrtf_combo.findData("__combined__")
            self.hrtf_combo.setCurrentIndex(index if index >= 0 else 0)
            self.hrtf_combo.setEnabled(False)
        else:
            selected_path = str(layer.hrtf.path) if layer.hrtf is not None else ""
            index = self.hrtf_combo.findData(selected_path)
            self.hrtf_combo.setCurrentIndex(index if index >= 0 else 0)
        self.hrtf_combo.blockSignals(False)
        self.hrtf_combo.currentIndexChanged.connect(
            lambda _index, layer_id=layer.id: on_hrtf_changed(
                layer_id, self.hrtf_combo.currentData()
            )
        )
        controls.addWidget(self.hrtf_combo, 1)
        layout.addLayout(controls)


class PosterPreview(QWidget):
    """Scaled preview that uses the brand's final poster renderer."""

    def __init__(self, state: GraphState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = state
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        try:
            brand = branding.active()
            if brand is not None:
                brand.draw_poster(painter, self._state, (self.width(), self.height()))
        finally:
            painter.end()


class GraphStage(QWidget):
    def __init__(
        self, graph: GraphWidget, state: GraphState, on_text_changed, *, present: bool = False
    ) -> None:
        super().__init__()
        self._present = present
        self._graph = graph
        self._rounded_graph = RoundedViewportFrame(graph)
        self._graph_frame = AspectRatioWidget(
            self._rounded_graph,
            ratio=16.0 / 9.0,
        )
        self._graph_frame.setParent(self)
        self._poster_preview = PosterPreview(state, self)
        self._poster_preview.hide()
        self._brand_mode = False
        self._on_text_changed = on_text_changed

        self.title_input = QLineEdit(state.export_text.title, self)
        self.fixture_input = QLineEdit(state.export_text.fixture, self)
        self.hrtf_note_input = QLineEdit(state.export_text.hrtf_note, self)
        for widget in (self.title_input, self.fixture_input, self.hrtf_note_input):
            widget.textChanged.connect(self._on_text_changed)
            widget.setObjectName("viewportTextInput")
        self.title_input.setObjectName("viewportTitleInput")
        self.fixture_input.setObjectName("viewportFixtureInput")
        self.hrtf_note_input.setObjectName("viewportFooterInput")
        if present:
            for widget in (self.title_input, self.fixture_input, self.hrtf_note_input):
                widget.hide()

        self._default_placeholders = {
            "title": self.title_input.placeholderText(),
            "fixture": self.fixture_input.placeholderText(),
            "hrtf_note": self.hrtf_note_input.placeholderText(),
        }
        self._default_tooltips = {
            "fixture": self.fixture_input.toolTip(),
            "hrtf_note": self.hrtf_note_input.toolTip(),
        }

    @property
    def graph_frame(self) -> AspectRatioWidget:
        return self._graph_frame

    def set_brand_mode(self, enabled: bool) -> None:
        # Present mode keeps the live plot; brand colours still apply to it.
        self._brand_mode = bool(enabled) and not self._present
        self._graph_frame.setVisible(not self._brand_mode)
        self._poster_preview.setVisible(self._brand_mode)
        if enabled:
            self.title_input.setPlaceholderText("FREQUENCY RESPONSE & VARIATION")
            self.fixture_input.setPlaceholderText("MODEL | ANC ON | STANDARD | BLUETOOTH")
            self.fixture_input.setToolTip("Pipe-separated subtitle segments")
            self.hrtf_note_input.setPlaceholderText("B&K 5128, miniDSP EARS PRO(711)")
            self.hrtf_note_input.setToolTip("Footer center text")
        else:
            self.title_input.setPlaceholderText(self._default_placeholders["title"])
            self.fixture_input.setPlaceholderText(self._default_placeholders["fixture"])
            self.fixture_input.setToolTip(self._default_tooltips["fixture"])
            self.hrtf_note_input.setPlaceholderText(self._default_placeholders["hrtf_note"])
            self.hrtf_note_input.setToolTip(self._default_tooltips["hrtf_note"])
        self._poster_preview.update()

    def refresh_preview(self) -> None:
        if self._brand_mode:
            self._poster_preview.update()

    def start_wipe(
        self,
        *,
        entering_layer_ids: set[str] | None = None,
        entering_bounds: bool = False,
        exiting_layers: list[LayerSnapshot] | None = None,
        exiting_bounds: BoundsSnapshot | None = None,
    ) -> None:
        if self._brand_mode:
            self._graph.wipeProgress = 1.0
            self._poster_preview.update()
            return
        self._graph.start_data_wipe(
            entering_layer_ids=entering_layer_ids,
            entering_bounds=entering_bounds,
            exiting_layers=exiting_layers,
            exiting_bounds=exiting_bounds,
        )
        QTimer.singleShot(250, self._finish_stalled_wipe)

    def _finish_stalled_wipe(self) -> None:
        if self._graph.wipeProgress < 0.98:
            self._graph.wipeProgress = 1.0

    def resizeEvent(self, event) -> None:
        width = self.width()
        height = self.height()
        graph_top, reserve = (0, 0) if self._present else (92, 104)
        graph_height = max(240, height - reserve)
        graph_width = min(width, int(round(graph_height * (16.0 / 9.0))))
        if graph_width > width:
            graph_width = width
            graph_height = int(round(graph_width / (16.0 / 9.0)))
        graph_left = (width - graph_width) // 2
        self._graph_frame.setGeometry(QRect(graph_left, graph_top, graph_width, graph_height))
        self._poster_preview.setGeometry(QRect(graph_left, graph_top, graph_width, graph_height))

        left = graph_left + 36
        top_width = min(520, max(260, graph_width - 72))
        self.title_input.setGeometry(QRect(left, 8, top_width, 34))
        self.fixture_input.setGeometry(QRect(left, 46, min(420, top_width), 30))
        footer_top = min(height - 38, graph_top + graph_height + 12)
        self.hrtf_note_input.setGeometry(QRect(left, footer_top, min(420, graph_width - 72), 30))
        super().resizeEvent(event)


class CuratorWidget(QWidget):
    present_requested = pyqtSignal()

    def __init__(
        self,
        theme: str = DARK,
        parent: QWidget | None = None,
        *,
        brand_mode: bool = False,
        present: bool = False,
    ) -> None:
        super().__init__(parent)
        self._present = bool(present)
        self._theme = theme
        self._brand_mode = bool(brand_mode)
        self._custom_background = False
        self._manual_export_fields: set[str] = set()
        self._primary_metadata_layer_id: str | None = None
        self._applying_auto_text = False
        self._state = GraphState()
        self._state.background = colors_for(theme, brand_mode=self._brand_mode)["plot_bg"]
        self._selected_layer_id: str | None = None
        self._hrtf_options: list[tuple[str, str]] = []
        self._last_import_warnings: list[str] = []
        self.setAcceptDrops(True)
        self._build_ui()
        self._configure_export_fields()
        self._refresh_hrtf_options()
        self._load_default_bounds()
        self._sync_ui()
        self.apply_theme(theme, brand_mode=self._brand_mode)
        self._redraw()

    @property
    def graph_state(self) -> GraphState:
        return self._state

    def panel_layout(self) -> QVBoxLayout:
        return self._panel_layout

    def display_curves(self) -> list[tuple[str, np.ndarray, np.ndarray]]:
        """Visible layers as drawn: (name, log10 Hz, dB), the median for variations."""
        curves = []
        for layer, curve in visible_display_layers(
            self._state.layers, self._state.smoothing_fraction
        ):
            values = curve.mag_db if curve.kind == "fr" else curve.median_db
            if values is not None:
                curves.append((layer.name, np.log10(curve.freqs), np.asarray(values)))
        return curves

    def _show_status(self, message: str, severity: str = "INFO") -> None:
        logger.log(logging.getLevelName(severity), message, extra={"source": "curator"})
        window = self.window()
        if hasattr(window, "statusBar"):
            window.statusBar().showMessage(message)

    def apply_theme(self, theme: str, brand_mode: bool = False) -> None:
        self._theme = theme
        self._brand_mode = bool(brand_mode)
        if not self._custom_background:
            self._state.background = colors_for(theme, brand_mode=self._brand_mode)["plot_bg"]
        self._graph.apply_theme(theme, brand_mode=self._brand_mode)
        self._sync_export_rows_to_brand_mode()
        self._poster_section.setVisible(self._brand_mode and not self._present)
        self._graph_stage.set_brand_mode(self._brand_mode)
        if self._brand_mode:
            self._apply_auto_export_text()
        self._redraw()

    def reset_background_to_theme(self) -> None:
        self._custom_background = False
        self._state.background = colors_for(self._theme, brand_mode=self._brand_mode)["plot_bg"]
        self._redraw()
        logger.info(
            "Graph background reset to theme",
            extra={"source": "curator", "details": {"theme": self._theme}},
        )

    def add_curve(
        self,
        curve: CurveData,
        name: str,
        *,
        source_path: str | Path = "<fastgraph>",
        hrtf=None,
        normalize: bool = True,
        animate: bool = True,
        warnings: list[str] | None = None,
    ) -> LayerState:
        copied = CurveData(
            kind=curve.kind,
            freqs=np.array(curve.freqs, dtype=float, copy=True),
            mag_db=_copy_optional(curve.mag_db),
            p10_db=_copy_optional(curve.p10_db),
            p25_db=_copy_optional(curve.p25_db),
            median_db=_copy_optional(curve.median_db),
            p75_db=_copy_optional(curve.p75_db),
            p90_db=_copy_optional(curve.p90_db),
            p0_db=_copy_optional(curve.p0_db),
            p100_db=_copy_optional(curve.p100_db),
            metadata=dict(curve.metadata),
        )
        colors = theme_trace_palette(self._theme, brand_mode=self._brand_mode)
        color = colors[len(self._state.layers) % len(colors)]
        offset = 0.0
        if normalize:
            offset, normalization_warning = normalization_offset_at_1khz_with_warning(copied)
            if normalization_warning is not None:
                message = f"{name}: {normalization_warning}"
                if warnings is not None:
                    warnings.append(message)
                logger.warning(
                    "Layer was not normalized at 1 kHz",
                    extra={"source": "curator", "details": {"name": str(name)}},
                )
        layer = LayerState(
            curve=copied,
            source_path=Path(source_path),
            name=str(name),
            color=color,
            vertical_offset_db=offset,
            hrtf=hrtf,
        )
        self._state.layers.append(layer)
        self._selected_layer_id = layer.id
        if self._primary_metadata_layer_id is None:
            self._primary_metadata_layer_id = layer.id
        if animate:
            self._sync_ui()
            self._redraw_with_wipe(entering_layer_ids={layer.id})
        else:
            self._refresh_metadata_source_combo()
        self._apply_auto_export_text()
        logger.info(
            "Layer added",
            extra={
                "source": "curator",
                "details": {
                    "layer": len(self._state.layers),
                    "name": layer.name,
                    "kind": layer.curve.kind,
                    "hrtf": layer.hrtf.name if layer.hrtf else None,
                },
            },
        )
        return layer

    def offset_layer_to_zero_at_1khz(self, layer: LayerState) -> None:
        """Normalize the displayed layer with an offset, preserving source arrays."""
        transformed = apply_layer_transform(layer)
        offset, warning = normalization_offset_at_1khz_with_warning(transformed)
        if warning is not None:
            self._show_status(f"{layer.name}: {warning}", severity="WARNING")
        layer.vertical_offset_db += offset
        self._sync_ui()
        self._redraw()
        logger.info(
            "Transferred layer offset to 0 dB at 1 kHz",
            extra={
                "source": "curator",
                "details": {
                    "layer": self._layer_number(layer),
                    "offset_db": layer.vertical_offset_db,
                },
            },
        )

    def import_files(
        self, paths: list[str | Path], *, show_errors: bool = True
    ) -> tuple[int, list[str]]:
        loaded = 0
        loaded_layer_ids: set[str] = set()
        failures: list[str] = []
        warnings: list[str] = []
        for path in paths:
            try:
                curve = parse_measurement_txt(path)
            except Exception as exc:
                failures.append(f"{Path(path).name}: {exc}")
                continue
            warnings.extend(curve.warnings)
            layer = self.add_curve(
                curve,
                Path(path).stem,
                source_path=path,
                normalize=True,
                animate=False,
                warnings=warnings,
            )
            loaded_layer_ids.add(layer.id)
            loaded += 1

        if loaded:
            self._selected_layer_id = self._state.layers[-1].id
            self._sync_ui()
            self._redraw_with_wipe(entering_layer_ids=loaded_layer_ids)
        self._last_import_warnings = list(warnings)
        messages = failures + warnings
        if messages and show_errors:
            QMessageBox.warning(self, "Import Warnings", "\n".join(messages[:8]))
        if paths and loaded == 0:
            self._show_status(
                f"Import failed: none of the {len(paths)} selected file(s) could be read.",
                severity="ERROR",
            )
        else:
            self._show_status(f"Imported {loaded} file(s).")
        if failures:
            logger.warning(
                "Some Curator imports failed",
                extra={"source": "curator", "details": {"failures": failures}},
            )
        if warnings:
            logger.warning(
                "Curator import warnings",
                extra={"source": "curator", "details": {"warnings": warnings}},
            )
        return loaded, failures

    def layer_at(self, number: int) -> LayerState:
        if number < 1 or number > len(self._state.layers):
            raise ValueError(f"Layer number must be between 1 and {len(self._state.layers)}.")
        return self._state.layers[number - 1]

    def layer_summary(self) -> str:
        if not self._state.layers:
            return "No Curator layers."
        lines = []
        for number, layer in enumerate(self._state.layers, 1):
            flags = ["visible" if layer.visible else "hidden", layer.curve.kind]
            if layer.is_combined:
                flags.append("combined")
            if layer.stale:
                flags.append("stale")
            hrtf = layer.hrtf.name if layer.hrtf else "none"
            lines.append(
                f"{number}: {layer.name} [{', '.join(flags)}] "
                f"offset={layer.vertical_offset_db:g} dB hrtf={hrtf} color={layer.color}"
            )
        return "\n".join(lines)

    def remove_layer_number(self, number: int) -> None:
        layer = self.layer_at(number)
        self._selected_layer_id = layer.id
        self._remove_selected_layer()

    def set_layer_number_visible(self, number: int, visible: bool) -> None:
        self._set_layer_visible(self.layer_at(number).id, visible)

    def set_layer_number_offset(self, number: int, value: float) -> None:
        if not -120.0 <= value <= 120.0:
            raise ValueError("Layer offset must be between -120 and 120 dB.")
        self._set_layer_offset(self.layer_at(number).id, value)
        self._sync_ui()

    def set_layer_number_color(self, number: int, color: str) -> None:
        if not QColor.isValidColor(color) or not color.startswith("#"):
            raise ValueError("Color must be a valid hex color such as #15f4ee.")
        layer = self.layer_at(number)
        layer.color = QColor(color).name()
        self._sync_ui()
        self._redraw()
        logger.info(
            "Layer color changed",
            extra={"source": "curator", "details": {"layer": number, "color": layer.color}},
        )

    def set_layer_number_hrtf(self, number: int, name: str) -> None:
        layer = self.layer_at(number)
        if layer.is_combined:
            raise ValueError("Combined variation layers cannot receive another HRTF.")
        requested = name.strip()
        if requested.lower() == "none":
            self._set_layer_hrtf(layer.id, "")
            self._sync_ui()
            return
        matches = [
            path
            for label, path in self._hrtf_options
            if path and path != "__combined__" and label.lower() == requested.lower()
        ]
        if len(matches) != 1:
            raise ValueError(f"Unknown HRTF: {name}")
        self._set_layer_hrtf(layer.id, matches[0])

    def combine_layer_numbers(self, numbers: list[int]) -> LayerState:
        layers = [self.layer_at(number) for number in numbers]
        if len({layer.id for layer in layers}) != len(layers):
            raise ValueError("Each layer may be listed only once.")
        return self._combine_layers(layers)

    def set_bounds_enabled(self, enabled: bool) -> None:
        self._bounds_enabled.setChecked(bool(enabled))

    def set_aspect_locked(self, enabled: bool) -> None:
        self._aspect_lock_enabled.setChecked(bool(enabled))

    def set_background(self, color: str) -> None:
        if not QColor.isValidColor(color) or not color.startswith("#"):
            raise ValueError("Background must be a valid hex color.")
        self._state.background = QColor(color).name()
        self._custom_background = True
        self._redraw()
        logger.info(
            "Graph background changed",
            extra={"source": "curator", "details": {"color": self._state.background}},
        )

    def set_export_text(self, field: str, value: str) -> None:
        widgets = {
            "title": self._graph_stage.title_input,
            "fixture": self._graph_stage.fixture_input,
            "footer": self._graph_stage.hrtf_note_input,
            "footer1": self._poster_footer1_edit,
            "footer2": self._poster_footer2_edit,
            "legend_bounds": self._poster_legend_bounds_edit,
            "legend_variation": self._poster_legend_variation_edit,
        }
        if field not in widgets:
            raise ValueError(
                "Text field must be title, fixture, footer, footer1, footer2, "
                "legend_bounds, or legend_variation."
            )
        self._manual_export_fields.add(field)
        widgets[field].setText(value)
        if field in ("footer1", "footer2", "legend_bounds", "legend_variation"):
            self._on_poster_text_changed()
        else:
            self._on_export_text_changed()
        self._set_export_field_state(field)
        self._update_metadata_status()
        self._graph_stage.refresh_preview()
        logger.info(
            "Export text changed",
            extra={"source": "curator", "details": {"field": field, "value": value}},
        )

    def clear_layers(self) -> None:
        self._clear_layers()

    def reset_view(self) -> None:
        self._reset_view()

    def export_png(self, path: str | Path) -> Path:
        output = Path(path).expanduser()
        if not output.parent.exists():
            raise ValueError(f"Export directory does not exist: {output.parent}")
        if output.suffix.lower() != ".png":
            output = output.with_suffix(".png")
        self._on_export_text_changed()
        size, style = self._export_request()
        brand = branding.active() if self._brand_mode else None
        if brand is not None:
            warnings = brand.export_warnings(self._state, size)
            if warnings:
                logger.warning(
                    f"{brand.short_label} export text is below the preferred readable size",
                    extra={"source": "curator", "details": {"warnings": warnings}},
                )
                self._show_status(f"{brand.short_label} export has a text-size warning.")
            export_graph_image(self._state, output, size=size, brand_mode=True)
        else:
            export_graph_image(
                self._state,
                output,
                size=size,
                theme=self._theme,
                style=style,
            )
        self._show_status(f"Exported Curator PNG ({size[0]}\u00d7{size[1]}): {output}")
        logger.info("PNG exported", extra={"source": "curator", "details": {"path": str(output)}})
        return output

    def set_y_limits(self, y_min: float, y_max: float) -> None:
        if y_max <= y_min:
            raise ValueError("Upper dB limit must be greater than lower dB limit.")
        self._state.y_min = float(y_min)
        self._state.y_max = float(y_max)
        self._y_min_spin.blockSignals(True)
        self._y_max_spin.blockSignals(True)
        self._y_min_spin.setValue(self._state.y_min)
        self._y_max_spin.setValue(self._state.y_max)
        self._y_min_spin.blockSignals(False)
        self._y_max_spin.blockSignals(False)
        self._redraw()
        logger.info(
            "Graph limits changed",
            extra={
                "source": "curator",
                "details": {"y_min": self._state.y_min, "y_max": self._state.y_max},
            },
        )

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        root.addWidget(splitter, 1)
        self._splitter = splitter

        self._graph = GraphWidget()
        self._graph_stage = GraphStage(
            self._graph, self._state, self._on_export_text_changed, present=self._present
        )
        self._graph_stage.setProperty("surfaceLevel", "viewport")
        self._graph_frame = self._graph_stage.graph_frame
        self._graph_frame.setMinimumHeight(430)
        self._graph_stage.setMinimumHeight(540)
        splitter.addWidget(self._graph_stage)
        controls_scroll = QScrollArea()
        controls_scroll.setObjectName("curatorControlsScroll")
        controls_scroll.setWidgetResizable(True)
        controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        controls_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        controls_scroll.setMinimumWidth(410)
        controls_scroll.setWidget(self._build_panel())
        self._controls_scroll = controls_scroll
        splitter.addWidget(controls_scroll)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([1100, 500])

    def _build_panel(self) -> QWidget:
        panel = DitherSurface()
        panel.setObjectName("controlPanel")
        panel.setProperty("surfaceLevel", "panel")
        panel.setMinimumWidth(390)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        self._panel_layout = layout

        self._build_data_box(layout)
        self._build_view_section(layout)
        self._build_poster_section(layout)
        return panel

    def _build_data_box(self, layout: QVBoxLayout) -> None:
        self._data_box = QGroupBox("Data")
        import_box = self._data_box
        import_layout = QVBoxLayout(import_box)
        import_layout.setContentsMargins(8, 8, 8, 8)
        import_layout.setSpacing(5)
        add_btn = QPushButton("Add TXT Files...")
        add_btn.clicked.connect(self._choose_import_files)
        add_row = QHBoxLayout()
        add_row.addWidget(add_btn, 1)
        if not self._present:
            self._present_btn = QPushButton("Present…")
            self._present_btn.setToolTip("Open these layers in a presentation window")
            self._present_btn.clicked.connect(self.present_requested.emit)
            add_row.addWidget(self._present_btn)
        import_layout.addLayout(add_row)
        self._layer_list = QListWidget()
        self._layer_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        if self._present:
            # The presenter panel is tall; keep several layer rows in view.
            self._layer_list.setMinimumHeight(240)
        self._layer_list.currentItemChanged.connect(self._on_layer_selected)
        self._layer_list.itemSelectionChanged.connect(self._sync_combine_button)
        import_layout.addWidget(self._layer_list, 1)
        order_row = QHBoxLayout()
        self._move_up_btn = QPushButton("Move Up")
        self._move_up_btn.setToolTip("Move the selected layer earlier in the draw order")
        self._move_up_btn.clicked.connect(lambda: self._move_selected_layer(-1))
        self._move_down_btn = QPushButton("Move Down")
        self._move_down_btn.setToolTip("Move the selected layer later in the draw order")
        self._move_down_btn.clicked.connect(lambda: self._move_selected_layer(1))
        order_row.addWidget(self._move_up_btn)
        order_row.addWidget(self._move_down_btn)
        import_layout.addLayout(order_row)
        row = QHBoxLayout()
        self._combine_btn = QPushButton("Create Combined Variation")
        self._combine_btn.clicked.connect(self._create_combined_variation)
        remove_btn = QPushButton("Remove")
        remove_btn.clicked.connect(self._remove_selected_layer)
        clear_btn = QPushButton("Clear All")
        clear_btn.clicked.connect(self._clear_layers)
        row.addWidget(self._combine_btn)
        row.addWidget(remove_btn)
        row.addWidget(clear_btn)
        import_layout.addLayout(row)
        layout.addWidget(import_box, 1)

    def _build_view_section(self, layout: QVBoxLayout) -> None:
        self._view_box = QGroupBox("View")
        view_box = self._view_box
        view_form = QFormLayout(view_box)
        view_form.setContentsMargins(8, 8, 8, 8)
        view_form.setVerticalSpacing(5)
        self._y_min_spin = QDoubleSpinBox()
        self._y_max_spin = QDoubleSpinBox()
        for spin in (self._y_min_spin, self._y_max_spin):
            spin.setRange(-180.0, 180.0)
            spin.setDecimals(1)
            spin.setSingleStep(1.0)
            spin.setSuffix(" dB")
            spin.valueChanged.connect(self._on_y_limit_changed)
        view_form.addRow("Lower", self._y_min_spin)
        view_form.addRow("Upper", self._y_max_spin)
        bg_btn = QPushButton("Choose Background")
        bg_btn.clicked.connect(self._choose_background)
        view_form.addRow("Background", bg_btn)
        self._bounds_enabled = ToggleSwitch()
        self._bounds_enabled.stateChanged.connect(self._on_bounds_enabled_changed)
        view_form.addRow("Preference Bounds", self._bounds_enabled)
        self._aspect_lock_enabled = ToggleSwitch()
        self._aspect_lock_enabled.stateChanged.connect(self._on_aspect_lock_changed)
        view_form.addRow("25 dB/decade", self._aspect_lock_enabled)
        self._smoothing_combo = QComboBox()
        for fraction in SMOOTHING_OPTIONS:
            self._smoothing_combo.addItem(f"1/{fraction}", fraction)
        self._smoothing_combo.currentIndexChanged.connect(self._on_smoothing_changed)
        view_form.addRow("Smoothing", self._smoothing_combo)
        self._show_names_enabled = ToggleSwitch()
        self._show_names_enabled.stateChanged.connect(self._on_show_names_changed)
        view_form.addRow("Show Names", self._show_names_enabled)
        reset_btn = QPushButton("Reset View")
        reset_btn.clicked.connect(self._reset_view)
        view_form.addRow("Reset", reset_btn)
        self._export_btn = QPushButton("Export 1080p PNG...")
        self._export_btn.setObjectName("exportButton")
        self._export_btn.clicked.connect(self._choose_export_path)
        view_form.addRow("Export", self._export_btn)
        self._export_form = view_form
        self._build_export_rows(view_form)
        if self._present:
            view_form.setRowVisible(self._export_btn, False)
        self._view_section, self._view_section_toggle = self._make_collapsible_section(
            "View",
            view_box,
        )
        layout.addWidget(self._view_section, 0)

    def _build_export_rows(self, view_form: QFormLayout) -> None:
        """Canvas size and the two export weights, under the Export button."""
        self._export_size_combo = QComboBox()
        for index, (label, size) in enumerate(EXPORT_SIZES):
            self._export_size_combo.addItem(f"{label}  {size[0]}\u00d7{size[1]}", index)
        self._export_size_combo.setToolTip(
            "Pixel size of the exported PNG. The layout is the same at every "
            "size; a larger canvas simply has more pixels."
        )
        self._plain_export_size = DEFAULT_EXPORT_SIZE
        self._select_export_size(DEFAULT_EXPORT_SIZE)
        self._export_size_combo.currentIndexChanged.connect(self._on_export_options_changed)
        self._export_size_row = view_form.rowCount()
        view_form.addRow("Export size", self._export_size_combo)

        self._export_trace_spin = QDoubleSpinBox()
        self._export_trace_spin.setRange(MIN_EXPORT_WEIGHT, MAX_EXPORT_WEIGHT)
        self._export_trace_spin.setSingleStep(0.25)
        self._export_trace_spin.setDecimals(2)
        self._export_trace_spin.setValue(1.0)
        self._export_trace_spin.setSuffix("\u00d7")
        self._export_trace_spin.setToolTip(
            "Thickness of the measured curves in the export only. "
            "The plot, its axes and the data are untouched."
        )
        self._export_trace_spin.valueChanged.connect(self._on_export_options_changed)
        view_form.addRow("Trace width", self._export_trace_spin)

        self._export_text_spin = QDoubleSpinBox()
        self._export_text_spin.setRange(MIN_EXPORT_WEIGHT, MAX_EXPORT_WEIGHT)
        self._export_text_spin.setSingleStep(0.25)
        self._export_text_spin.setDecimals(2)
        self._export_text_spin.setValue(1.0)
        self._export_text_spin.setSuffix("\u00d7")
        self._export_text_spin.setToolTip(
            "Size of the titles, tick labels, legend and footer in the export "
            "only. The plot, its axes and the data are untouched."
        )
        self._export_text_spin.valueChanged.connect(self._on_export_options_changed)
        view_form.addRow("Text size", self._export_text_spin)

    def _select_export_size(self, size: tuple[int, int]) -> None:
        index = next(
            (
                position
                for position, (_label, candidate) in enumerate(EXPORT_SIZES)
                if candidate == tuple(size)
            ),
            -1,
        )
        if index >= 0:
            self._export_size_combo.setCurrentIndex(index)

    def _export_size(self) -> tuple[int, int]:
        index = self._export_size_combo.currentData()
        return EXPORT_SIZES[int(index) if index is not None else 0][1]

    def _export_size_label(self, size: tuple[int, int] | None = None) -> str:
        for label, candidate in EXPORT_SIZES:
            if candidate == tuple(size or self._export_size()):
                return label
        width, height = size or self._export_size()
        return f"{width}x{height}"

    def _export_request(self) -> tuple[tuple[int, int], ExportStyle]:
        """The canvas and weights one export will use.

        A brand owns its poster canvas, so the size choices in the View section
        are ignored while brand mode is on.
        """
        brand = branding.active() if self._brand_mode else None
        if brand is not None:
            return tuple(brand.poster_size), ExportStyle()
        return self._export_size(), self.export_style()

    def _update_export_button_label(self) -> None:
        size, _style = self._export_request()
        self._export_btn.setText(f"Export {self._export_size_label(size)} PNG...")

    def export_style(self) -> ExportStyle:
        """The trace and text weights chosen in the View section."""
        return ExportStyle(
            trace_width=float(self._export_trace_spin.value()),
            text_size=float(self._export_text_spin.value()),
        )

    def _on_export_options_changed(self, _value: object = None) -> None:
        if not self._brand_mode:
            self._plain_export_size = self._export_size()
        self._update_export_button_label()
        logger.info(
            "Export options changed",
            extra={
                "source": "curator",
                "details": {
                    "size": list(self._export_size()),
                    "trace_width": float(self._export_trace_spin.value()),
                    "text_size": float(self._export_text_spin.value()),
                },
            },
        )

    def _sync_export_rows_to_brand_mode(self) -> None:
        """A brand draws its own poster, so its canvas and typography are fixed."""
        brand = branding.active() if self._brand_mode else None
        for widget in (self._export_size_combo, self._export_trace_spin, self._export_text_spin):
            self._export_form.setRowVisible(widget, brand is None)
        if brand is not None:
            self._export_size_combo.setToolTip(
                f"The branded poster sets its own {brand.poster_size[0]}"
                f"\u00d7{brand.poster_size[1]} canvas."
            )
        else:
            self._export_size_combo.setToolTip(
                "Pixel size of the exported PNG. The layout is the same at "
                "every size; a larger canvas simply has more pixels."
            )
        self._update_export_button_label()

    def _build_poster_section(self, layout: QVBoxLayout) -> None:
        brand = branding.active()
        short_label = brand.short_label if brand is not None else ""
        poster_title = f"{short_label} Poster Text".strip()
        self._poster_box = QGroupBox(poster_title)
        self._poster_box.setObjectName("posterBox")
        poster_form = QFormLayout(self._poster_box)
        self._poster_form = poster_form
        poster_form.setContentsMargins(12, 12, 12, 12)
        poster_form.setHorizontalSpacing(12)
        poster_form.setVerticalSpacing(8)
        poster_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        poster_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        poster_form.setFormAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        poster_form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._poster_metadata_source_combo = QComboBox()
        self._poster_metadata_source_combo.currentIndexChanged.connect(
            self._on_metadata_source_changed
        )
        poster_form.addRow("Metadata source", self._poster_metadata_source_combo)

        self._poster_fill_metadata_btn = QPushButton("Fill from Metadata")
        self._poster_fill_metadata_btn.clicked.connect(self._fill_from_metadata)
        poster_form.addRow("Automatic text", self._poster_fill_metadata_btn)

        self._poster_clean_slate_enabled = ToggleSwitch()
        self._poster_clean_slate_enabled.stateChanged.connect(self._on_poster_clean_slate_changed)
        self._poster_clean_slate_enabled.setToolTip(
            f"Hide all {short_label} poster text and guide boxes. Keep the graph, "
            f"{short_label} logo, "
            "and optional layer names."
        )
        poster_form.addRow("Clean Slate", self._poster_clean_slate_enabled)

        self._poster_metadata_status = QLabel("Field status: All fields are automatic.")
        self._poster_metadata_status.setObjectName("posterMetadataStatus")
        self._poster_metadata_status.setWordWrap(False)
        self._poster_metadata_status.setProperty("tone", "muted")
        poster_form.addRow(self._poster_metadata_status)

        status = brand.font_status() if brand is not None else None
        uses_fallback = bool(status is not None and status.missing_families)
        if status is None:
            font_text = ""
        elif uses_fallback:
            missing = ", ".join(status.missing_families)
            font_text = (
                f"Missing fonts: {missing}. Fallbacks: {status.heading_family} headings, "
                f"{status.mono_family} body."
            )
        else:
            font_text = f"Fonts: {status.heading_family} headings, {status.mono_family} body text."
        self._poster_font_status = QLabel(font_text)
        self._poster_font_status.setObjectName("posterFontStatus")
        self._poster_font_status.setWordWrap(True)
        self._poster_font_status.setMinimumHeight(30 if not uses_fallback else 48)
        self._poster_font_status.setProperty(
            "tone",
            "warning" if uses_fallback else "muted",
        )
        poster_form.addRow(self._poster_font_status)

        self._poster_footer1_edit = QLineEdit(self._state.export_text.poster_footer_1)
        self._poster_footer2_edit = QLineEdit(self._state.export_text.poster_footer_2)
        self._poster_legend_bounds_edit = QLineEdit(self._state.export_text.poster_legend_bounds)
        self._poster_legend_variation_edit = QLineEdit(
            self._state.export_text.poster_legend_variation
        )
        self._poster_footer1_edit.textChanged.connect(self._on_poster_text_changed)
        self._poster_footer2_edit.textChanged.connect(self._on_poster_text_changed)
        self._poster_legend_bounds_edit.textChanged.connect(self._on_poster_text_changed)
        self._poster_legend_variation_edit.textChanged.connect(self._on_poster_text_changed)
        poster_form.addRow("Footer line 1", self._poster_footer1_edit)
        poster_form.addRow("Footer line 2", self._poster_footer2_edit)
        poster_form.addRow("Legend: bounds", self._poster_legend_bounds_edit)
        poster_form.addRow("Legend: variation", self._poster_legend_variation_edit)
        self._poster_section, self._poster_section_toggle = self._make_collapsible_section(
            poster_title, self._poster_box
        )
        self._poster_section.setVisible(False)
        layout.addWidget(self._poster_section, 0)

    def _make_collapsible_section(
        self,
        title: str,
        content: QWidget,
    ) -> tuple[QWidget, QToolButton]:
        content.setTitle("")
        section = QWidget()
        section.setProperty("layoutRole", "transparent")
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(0, 0, 0, 0)
        section_layout.setSpacing(6)

        toggle = QToolButton()
        toggle.setObjectName("section_toggle")
        toggle.setText(title)
        toggle.setCheckable(True)
        toggle.setChecked(True)
        toggle.setArrowType(Qt.ArrowType.DownArrow)
        toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        def on_toggle(expanded: bool) -> None:
            toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
            content.setVisible(expanded)

        toggle.toggled.connect(on_toggle)
        section_layout.addWidget(toggle)
        section_layout.addWidget(content)
        return section, toggle

    def _configure_export_fields(self) -> None:
        self._export_field_widgets: dict[str, QLineEdit] = {
            "title": self._graph_stage.title_input,
            "fixture": self._graph_stage.fixture_input,
            "footer": self._graph_stage.hrtf_note_input,
            "footer1": self._poster_footer1_edit,
            "footer2": self._poster_footer2_edit,
            "legend_bounds": self._poster_legend_bounds_edit,
            "legend_variation": self._poster_legend_variation_edit,
        }
        for field, editor in self._export_field_widgets.items():
            editor.textEdited.connect(
                lambda _text, field_name=field: self._mark_export_field_manual(field_name)
            )
            editor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            editor.customContextMenuRequested.connect(
                lambda position, field_name=field, widget=editor: self._show_export_field_menu(
                    field_name,
                    widget,
                    position,
                )
            )
            self._set_export_field_state(field)

    def _show_export_field_menu(self, field: str, editor: QLineEdit, position) -> None:
        menu = editor.createStandardContextMenu()
        menu.addSeparator()
        reset_action = menu.addAction("Reset to Metadata")
        reset_action.triggered.connect(
            lambda _checked=False, field_name=field: self._reset_export_field(field_name)
        )
        menu.exec(editor.mapToGlobal(position))

    def _mark_export_field_manual(self, field: str) -> None:
        if self._applying_auto_text:
            return
        self._manual_export_fields.add(field)
        self._set_export_field_state(field)
        self._update_metadata_status()
        self._graph_stage.refresh_preview()

    def _reset_export_field(self, field: str) -> None:
        self._manual_export_fields.discard(field)
        self._apply_auto_export_text(fields={field})

    def _fill_from_metadata(self) -> None:
        self._manual_export_fields.clear()
        self._apply_auto_export_text()
        self._show_status("Poster text filled from metadata.")

    def _set_export_field_state(self, field: str) -> None:
        editor = self._export_field_widgets.get(field)
        if editor is None:
            return
        state = "manual" if field in self._manual_export_fields else "auto"
        editor.setProperty("metadataState", state)
        editor.setToolTip(
            f"{'Manually edited' if state == 'manual' else 'Filled from metadata when available'}. "
            "Right-click to reset this field."
        )
        editor.style().unpolish(editor)
        editor.style().polish(editor)

    def _update_metadata_status(self) -> None:
        labels = {
            "title": "Title",
            "fixture": "Headphone details",
            "footer": "Center footer",
            "footer1": "Footer line 1",
            "footer2": "Footer line 2",
            "legend_bounds": "Bounds legend",
            "legend_variation": "Variation legend",
        }
        manual = [labels[field] for field in labels if field in self._manual_export_fields]
        if manual:
            automatic_count = len(labels) - len(manual)
            self._poster_metadata_status.setText(
                f"Field status: {len(manual)} manual, {automatic_count} automatic."
            )
            self._poster_metadata_status.setToolTip("Manual fields: " + ", ".join(manual) + ".")
        else:
            self._poster_metadata_status.setText("Field status: All fields are automatic.")
            self._poster_metadata_status.setToolTip(
                "Each field updates from the selected metadata source."
            )
        for field in self._export_field_widgets:
            self._set_export_field_state(field)

    def _primary_metadata_layer(self) -> LayerState | None:
        layer = self._layer_by_id(self._primary_metadata_layer_id or "")
        if layer is not None:
            return layer
        layer = next(
            (item for item in self._state.layers if metadata_has_identity(item.curve.metadata)),
            self._state.layers[0] if self._state.layers else None,
        )
        self._primary_metadata_layer_id = layer.id if layer is not None else None
        return layer

    def _refresh_metadata_source_combo(self) -> None:
        if not hasattr(self, "_poster_metadata_source_combo"):
            return
        primary = self._primary_metadata_layer()
        self._poster_metadata_source_combo.blockSignals(True)
        self._poster_metadata_source_combo.clear()
        if not self._state.layers:
            self._poster_metadata_source_combo.addItem("No layers", "")
            self._poster_metadata_source_combo.setEnabled(False)
        else:
            self._poster_metadata_source_combo.setEnabled(True)
            for number, layer in enumerate(self._state.layers, 1):
                self._poster_metadata_source_combo.addItem(
                    f"Layer {number}: {layer.name}",
                    layer.id,
                )
            index = self._poster_metadata_source_combo.findData(primary.id if primary else "")
            self._poster_metadata_source_combo.setCurrentIndex(max(0, index))
        self._poster_metadata_source_combo.blockSignals(False)

    def _on_metadata_source_changed(self, _index: int) -> None:
        layer_id = str(self._poster_metadata_source_combo.currentData() or "")
        self._primary_metadata_layer_id = layer_id or None
        self._apply_auto_export_text()

    def _apply_auto_export_text(self, fields: set[str] | None = None) -> None:
        if not self._brand_mode or not hasattr(self, "_export_field_widgets"):
            return
        primary = self._primary_metadata_layer()
        values = automatic_export_values(self._state, primary)
        selected_fields = fields or set(values)
        self._applying_auto_text = True
        try:
            for field in selected_fields:
                if field in self._manual_export_fields:
                    continue
                value = values.get(field, "")
                editor = self._export_field_widgets.get(field)
                if editor is None:
                    continue
                if editor.text() != value:
                    editor.setText(value)
            self._on_export_text_changed()
            self._on_poster_text_changed()
        finally:
            self._applying_auto_text = False
        self._update_metadata_status()
        self._graph_stage.refresh_preview()

    def _sync_ui(self) -> None:
        layer_scroll = self._layer_list.verticalScrollBar().value()
        panel_scroll = (
            self._controls_scroll.verticalScrollBar().value()
            if hasattr(self, "_controls_scroll")
            else 0
        )
        selected_ids = {
            item.data(256) for item in self._layer_list.selectedItems() if item.data(256)
        }
        self._refresh_stale_flags()
        swatch_border = colors_for(self._theme, brand_mode=self._brand_mode)["border"]
        self._layer_list.blockSignals(True)
        self._layer_list.clear()
        selected_row = -1
        for index, layer in enumerate(self._state.layers):
            item = QListWidgetItem()
            item.setData(256, layer.id)
            row = LayerListRow(
                layer,
                self._hrtf_options,
                self._set_layer_visible,
                self._choose_layer_color,
                self._set_layer_name,
                self._set_layer_offset,
                self._set_layer_hrtf,
                swatch_color=ensure_graph_color(layer.color, self._state.background).name(),
                swatch_border=swatch_border,
            )
            item.setSizeHint(row.sizeHint())
            self._layer_list.addItem(item)
            self._layer_list.setItemWidget(item, row)
            item.setSelected(layer.id in selected_ids)
            if layer.id == self._selected_layer_id:
                selected_row = index
        if selected_row >= 0:
            self._layer_list.setCurrentRow(selected_row)
        self._layer_list.blockSignals(False)

        self._y_min_spin.blockSignals(True)
        self._y_max_spin.blockSignals(True)
        self._y_min_spin.setValue(self._state.y_min)
        self._y_max_spin.setValue(self._state.y_max)
        self._y_min_spin.blockSignals(False)
        self._y_max_spin.blockSignals(False)

        self._sync_bounds_controls()
        self._sync_aspect_lock_controls()
        self._smoothing_combo.blockSignals(True)
        self._smoothing_combo.setCurrentIndex(
            max(0, self._smoothing_combo.findData(self._state.smoothing_fraction))
        )
        self._smoothing_combo.blockSignals(False)
        self._show_names_enabled.blockSignals(True)
        self._show_names_enabled.setChecked(self._state.show_layer_names)
        self._show_names_enabled.blockSignals(False)
        self._poster_clean_slate_enabled.blockSignals(True)
        self._poster_clean_slate_enabled.setChecked(self._state.poster_clean_slate)
        self._poster_clean_slate_enabled.blockSignals(False)
        self._sync_poster_text_controls()
        self._sync_combine_button()
        self._refresh_metadata_source_combo()
        self._restore_curator_scroll_positions(layer_scroll, panel_scroll)

    def _restore_curator_scroll_positions(
        self,
        layer_scroll: int,
        panel_scroll: int,
    ) -> None:
        def restore() -> None:
            try:
                self._layer_list.verticalScrollBar().setValue(layer_scroll)
                self._controls_scroll.verticalScrollBar().setValue(panel_scroll)
            except RuntimeError:
                return

        restore()
        QTimer.singleShot(0, restore)

    def _sync_bounds_controls(self) -> None:
        self._bounds_enabled.blockSignals(True)
        self._bounds_enabled.setChecked(self._state.bounds.enabled)
        self._bounds_enabled.blockSignals(False)

    def _sync_aspect_lock_controls(self) -> None:
        self._aspect_lock_enabled.blockSignals(True)
        self._aspect_lock_enabled.setChecked(self._state.aspect_locked_25db)
        self._aspect_lock_enabled.blockSignals(False)

    def _refresh_hrtf_options(self) -> None:
        self._hrtf_options = [
            ("None", ""),
            ("Combined (HRTF locked)", "__combined__"),
        ]
        for path in sorted(HRTF_DIR.glob("*.txt")):
            self._hrtf_options.append((path.stem, str(path)))

    def _load_default_bounds(self) -> None:
        if not (UPPER_BOUNDS_PATH.exists() and LOWER_BOUNDS_PATH.exists()):
            self._state.bounds = PreferenceBounds(enabled=False)
            return
        try:
            self._state.bounds = load_preference_bounds(
                UPPER_BOUNDS_PATH,
                LOWER_BOUNDS_PATH,
            )
            self._state.bounds.enabled = False
        except Exception as exc:
            self._state.bounds = PreferenceBounds(enabled=False)
            logger.error(
                "Preference bounds could not load",
                extra={"source": "curator", "details": {"error": str(exc)}},
            )
            self._show_status(f"Preference bounds could not load: {exc}")

    def _redraw(self) -> None:
        if self._refresh_stale_flags():
            # A source layer changed: rebuild the rows so the badge appears.
            self._sync_ui()
        self._graph.redraw(self._state)
        self._graph_stage.refresh_preview()

    def _redraw_with_wipe(
        self,
        *,
        entering_layer_ids: set[str] | None = None,
        entering_bounds: bool = False,
        exiting_layers: list[LayerSnapshot] | None = None,
        exiting_bounds: BoundsSnapshot | None = None,
    ) -> None:
        self._redraw()
        self._graph_stage.start_wipe(
            entering_layer_ids=entering_layer_ids,
            entering_bounds=entering_bounds,
            exiting_layers=exiting_layers,
            exiting_bounds=exiting_bounds,
        )

    def _selected_layer(self) -> LayerState | None:
        for layer in self._state.layers:
            if layer.id == self._selected_layer_id:
                return layer
        return None

    def _choose_import_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Import FR or Variation TXT",
            "",
            "Text Files (*.txt);;All Files (*)",
        )
        if paths:
            self.import_files(paths)

    def _on_layer_selected(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        self._selected_layer_id = current.data(256) if current else None
        self._sync_combine_button()

    def _remove_selected_layer(self) -> None:
        """Remove every selected row, not only the one with keyboard focus."""
        targets = self._selected_layers()
        if not targets:
            layer = self._selected_layer()
            if layer is None:
                return
            targets = [layer]
        numbers = [self._layer_number(layer) for layer in targets]
        names = [layer.name for layer in targets]
        removed_ids = {layer.id for layer in targets}
        exiting = [
            snapshot
            for layer in targets
            if (snapshot := self._graph.snapshot_visible_layer(layer.id)) is not None
        ]
        self._state.layers = [item for item in self._state.layers if item.id not in removed_ids]
        if self._primary_metadata_layer_id in removed_ids:
            self._primary_metadata_layer_id = None
        self._selected_layer_id = self._state.layers[-1].id if self._state.layers else None
        self._sync_ui()
        self._apply_auto_export_text()
        self._redraw_with_wipe(exiting_layers=exiting or None)
        logger.info(
            "Layers removed",
            extra={"source": "curator", "details": {"layers": numbers, "names": names}},
        )

    def _refresh_stale_flags(self) -> bool:
        """Flag combined layers whose sources changed; True when a flag moved."""
        signatures = {layer.id: _layer_signature(layer) for layer in self._state.layers}
        changed = False
        for layer in self._state.layers:
            if not layer.is_combined or not layer.source_layer_ids:
                stale = False
            else:
                recorded = layer.source_signature
                stale = any(
                    source_id not in signatures
                    or (source_id in recorded and signatures[source_id] != recorded[source_id])
                    for source_id in layer.source_layer_ids
                )
            if stale != layer.stale:
                layer.stale = stale
                changed = True
        return changed

    def move_layer_number(self, number: int, delta: int) -> None:
        """Move one layer up (-1) or down (+1) in the draw and list order."""
        layer = self.layer_at(number)
        index = number - 1
        target = index + int(delta)
        if not 0 <= target < len(self._state.layers):
            return
        layers = self._state.layers
        layers[index], layers[target] = layers[target], layers[index]
        self._selected_layer_id = layer.id
        self._sync_ui()
        self._apply_auto_export_text()
        self._redraw()
        logger.info(
            "Layer order changed",
            extra={"source": "curator", "details": {"name": layer.name, "position": target + 1}},
        )

    def _move_selected_layer(self, delta: int) -> None:
        layer = self._selected_layer()
        if layer is None:
            self._show_status("Select a layer to move.")
            return
        self.move_layer_number(self._layer_number(layer), delta)

    def _clear_layers(self) -> None:
        count = len(self._state.layers)
        exiting_layers = [
            snapshot
            for layer in self._state.layers
            if (snapshot := self._graph.snapshot_visible_layer(layer.id)) is not None
        ]
        self._state.layers.clear()
        self._selected_layer_id = None
        self._primary_metadata_layer_id = None
        self._manual_export_fields.clear()
        self._sync_ui()
        self._apply_auto_export_text()
        self._redraw_with_wipe(exiting_layers=exiting_layers)
        logger.info("All layers cleared", extra={"source": "curator", "details": {"count": count}})

    def _set_layer_visible(self, layer_id: str, visible: bool) -> None:
        layer = next((item for item in self._state.layers if item.id == layer_id), None)
        if layer is None:
            return
        exiting = self._graph.snapshot_visible_layer(layer_id) if not visible else None
        layer.visible = visible
        self._sync_ui()
        self._apply_auto_export_text()
        if visible:
            self._redraw_with_wipe(entering_layer_ids={layer_id})
        else:
            self._redraw_with_wipe(exiting_layers=[exiting] if exiting is not None else None)
        logger.info(
            "Layer visibility changed",
            extra={
                "source": "curator",
                "details": {"layer": self._layer_number(layer), "visible": visible},
            },
        )

    def _selected_layers(self) -> list[LayerState]:
        selected_ids = {
            item.data(256) for item in self._layer_list.selectedItems() if item.data(256)
        }
        return [layer for layer in self._state.layers if layer.id in selected_ids]

    def _sync_combine_button(self) -> None:
        if not hasattr(self, "_combine_btn"):
            return
        self._combine_btn.setEnabled(can_combine_layers(self._selected_layers()))

    def _create_combined_variation(self) -> None:
        selected = self._selected_layers()
        if not can_combine_layers(selected):
            QMessageBox.warning(
                self,
                "Cannot Combine",
                "Select at least two complete variation layers to create a combined variation.",
            )
            return
        try:
            self._combine_layers(selected)
        except Exception as exc:
            logger.error(
                "Combined variation failed",
                extra={"source": "curator", "details": {"error": str(exc)}},
            )
            QMessageBox.warning(self, "Cannot Combine", str(exc))
        return

    def _combine_layers(self, selected: list[LayerState]) -> LayerState:
        if not can_combine_layers(selected):
            raise ValueError("Select at least two complete variation layers to combine.")
        combined_curve = combine_variation_layers(selected)

        exiting_layers = [
            snapshot
            for layer in selected
            if (snapshot := self._graph.snapshot_visible_layer(layer.id)) is not None
        ]
        for layer in selected:
            layer.visible = False

        existing = sum(1 for layer in self._state.layers if layer.is_combined)
        colors = theme_trace_palette(self._theme, brand_mode=self._brand_mode)
        color = colors[len(self._state.layers) % len(colors)]
        combined = LayerState(
            curve=combined_curve,
            source_path=Path("<combined>"),
            name=f"Combined Variation {existing + 1}",
            color=color,
            vertical_offset_db=0.0,
            hrtf=None,
            is_combined=True,
            source_layer_ids=[layer.id for layer in selected],
            source_signature={layer.id: _layer_signature(layer) for layer in selected},
        )
        self._state.layers.append(combined)
        self._selected_layer_id = combined.id
        self._sync_ui()
        self._apply_auto_export_text()
        for index in range(self._layer_list.count()):
            item = self._layer_list.item(index)
            item.setSelected(item.data(256) == combined.id)
        self._redraw_with_wipe(entering_layer_ids={combined.id}, exiting_layers=exiting_layers)
        logger.info(
            "Combined variation created",
            extra={
                "source": "curator",
                "details": {
                    "layer": len(self._state.layers),
                    "sources": [self._layer_number(layer) for layer in selected],
                },
            },
        )
        return combined

    def _choose_layer_color(self, layer_id: str, button: QPushButton) -> None:
        layer = self._layer_by_id(layer_id)
        if layer is None:
            return
        brand = branding.active() if self._brand_mode else None
        if brand is not None:
            menu = QMenu(self)
            for hex_color in brand.menu_colors(layer.color):
                pixmap = QPixmap(14, 14)
                pixmap.fill(QColor(hex_color))
                label = hex_color
                if hex_color.lower() == layer.color.lower():
                    label = f"{hex_color} (current)"
                action = menu.addAction(QIcon(pixmap), label)
                action.triggered.connect(
                    lambda _checked=False, c=hex_color: self._apply_layer_color(layer, c)
                )
            menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
            return
        self._set_theme_standard_swatches()
        color = QColorDialog.getColor(QColor(layer.color), self, "Choose Layer Color")
        if not color.isValid():
            return
        self._apply_layer_color(layer, color.name())

    def _apply_layer_color(self, layer: LayerState, hex_color: str) -> None:
        layer.color = hex_color
        self._sync_ui()
        self._redraw()
        logger.info(
            "Layer color changed",
            extra={
                "source": "curator",
                "details": {"layer": self._layer_number(layer), "color": layer.color},
            },
        )

    def _set_layer_name(self, layer_id: str, value: str, editor: QLineEdit | None = None) -> None:
        layer = self._layer_by_id(layer_id)
        if layer is None:
            return
        name = value.strip()
        if not name:
            if editor is not None:
                editor.setText(layer.name)
            return
        if name == layer.name:
            return
        layer.name = name
        self._redraw()
        logger.info(
            "Layer renamed",
            extra={
                "source": "curator",
                "details": {"layer": self._layer_number(layer), "name": name},
            },
        )

    def _set_layer_offset(self, layer_id: str, value: float) -> None:
        layer = self._layer_by_id(layer_id)
        if layer is None:
            return
        layer.vertical_offset_db = float(value)
        self._redraw()
        logger.info(
            "Layer offset changed",
            extra={
                "source": "curator",
                "details": {
                    "layer": self._layer_number(layer),
                    "offset_db": layer.vertical_offset_db,
                },
            },
        )

    def _set_layer_hrtf(self, layer_id: str, path: str) -> None:
        layer = self._layer_by_id(layer_id)
        if layer is None:
            return
        if layer.is_combined:
            return
        if not path or path == "__combined__":
            layer.hrtf = None
            self._apply_auto_export_text()
            self._redraw()
            logger.info(
                "Layer HRTF changed",
                extra={
                    "source": "curator",
                    "details": {"layer": self._layer_number(layer), "hrtf": None},
                },
            )
            return
        try:
            layer.hrtf = HRTFCurve(str(path))
        except Exception as exc:
            logger.error(
                "Layer HRTF failed",
                extra={
                    "source": "curator",
                    "details": {"layer": self._layer_number(layer), "error": str(exc)},
                },
            )
            QMessageBox.warning(self, "HRTF Error", str(exc))
            layer.hrtf = None
            self._sync_ui()
            return
        self._sync_ui()
        self._apply_auto_export_text()
        self._redraw()
        logger.info(
            "Layer HRTF changed",
            extra={
                "source": "curator",
                "details": {"layer": self._layer_number(layer), "hrtf": layer.hrtf.name},
            },
        )

    def _layer_by_id(self, layer_id: str) -> LayerState | None:
        return next((item for item in self._state.layers if item.id == layer_id), None)

    def _layer_number(self, layer: LayerState) -> int:
        return next(
            index
            for index, candidate in enumerate(self._state.layers, 1)
            if candidate.id == layer.id
        )

    def _on_y_limit_changed(self, _value: float) -> None:
        try:
            self.set_y_limits(self._y_min_spin.value(), self._y_max_spin.value())
        except ValueError:
            self._show_status("Upper dB limit must be greater than lower limit.")

    def _choose_background(self) -> None:
        self._set_theme_standard_swatches()
        color = QColorDialog.getColor(QColor(self._state.background), self, "Choose Background")
        if not color.isValid():
            return
        self._state.background = color.name()
        self._custom_background = True
        self._redraw()
        logger.info(
            "Graph background changed",
            extra={"source": "curator", "details": {"color": self._state.background}},
        )

    def _set_theme_standard_swatches(self) -> None:
        for index, color in enumerate(_DEFAULT_STANDARD_SWATCHES):
            QColorDialog.setStandardColor(index, color)
        for index, hex_color in enumerate(
            theme_trace_palette(self._theme, brand_mode=self._brand_mode)
        ):
            QColorDialog.setStandardColor(index, QColor(hex_color))

    def _on_bounds_enabled_changed(self, _state: int) -> None:
        enabling = self._bounds_enabled.isChecked()
        exiting_bounds = self._graph.snapshot_bounds() if not enabling else None
        if enabling and (self._state.bounds.upper is None or self._state.bounds.lower is None):
            self._load_default_bounds()
        if enabling and (self._state.bounds.upper is None or self._state.bounds.lower is None):
            # Nothing to draw: refuse to latch instead of showing an ON toggle
            # over an empty graph.
            self._state.bounds.enabled = False
            self._sync_bounds_controls()
            message = (
                "Preference bounds are unavailable: "
                f"expected {UPPER_BOUNDS_PATH.name} and {LOWER_BOUNDS_PATH.name} "
                f"in {BOUNDS_DIR}."
            )
            self._show_status(message, severity="WARNING")
            QMessageBox.warning(self, "Preference Bounds Unavailable", message)
            return
        self._state.bounds.enabled = enabling
        self._sync_bounds_controls()
        self._apply_auto_export_text()
        self._redraw_with_wipe(entering_bounds=enabling, exiting_bounds=exiting_bounds)
        logger.info(
            "Preference bounds changed",
            extra={"source": "curator", "details": {"enabled": enabling}},
        )

    def _on_aspect_lock_changed(self, _state: int) -> None:
        self._state.aspect_locked_25db = self._aspect_lock_enabled.isChecked()
        self._redraw()
        logger.info(
            "25 dB/decade aspect changed",
            extra={"source": "curator", "details": {"enabled": self._state.aspect_locked_25db}},
        )

    def _on_smoothing_changed(self, _index: int) -> None:
        self._state.smoothing_fraction = int(
            self._smoothing_combo.currentData() or DEFAULT_SMOOTHING
        )
        self._redraw()
        logger.info(
            "Curator smoothing changed",
            extra={"source": "curator", "details": {"fraction": self._state.smoothing_fraction}},
        )

    def _on_show_names_changed(self, _state: int) -> None:
        self._state.show_layer_names = self._show_names_enabled.isChecked()
        self._redraw()
        logger.info(
            "Layer names changed",
            extra={"source": "curator", "details": {"visible": self._state.show_layer_names}},
        )

    def _on_poster_clean_slate_changed(self, _state: int) -> None:
        self._state.poster_clean_slate = self._poster_clean_slate_enabled.isChecked()
        self._sync_poster_text_controls()
        self._redraw()
        logger.info(
            "Poster clean slate changed",
            extra={"source": "curator", "details": {"enabled": self._state.poster_clean_slate}},
        )

    def _sync_poster_text_controls(self) -> None:
        enabled = not self._state.poster_clean_slate
        for editor in self._export_field_widgets.values():
            editor.setEnabled(enabled)
        self._poster_metadata_source_combo.setEnabled(enabled and bool(self._state.layers))
        self._poster_fill_metadata_btn.setEnabled(enabled)

    def _reset_view(self) -> None:
        self._state.aspect_locked_25db = True
        self._state.smoothing_fraction = DEFAULT_SMOOTHING
        self._state.show_layer_names = True
        self.set_y_limits(DEFAULT_Y_MIN, DEFAULT_Y_MAX)
        self.reset_background_to_theme()
        self._sync_aspect_lock_controls()
        self._sync_ui()
        logger.info("View reset", extra={"source": "curator"})

    def dragEnterEvent(self, event) -> None:
        mime = event.mimeData()
        if mime.hasUrls() and any(url.isLocalFile() for url in mime.urls()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        local_paths = [
            Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()
        ]
        txt_paths = [path for path in local_paths if path.suffix.lower() == ".txt"]
        unsupported = [path.name for path in local_paths if path.suffix.lower() != ".txt"]
        self._last_import_warnings = []
        loaded, failures = self.import_files(txt_paths, show_errors=False) if txt_paths else (0, [])
        messages = (
            [f"{name}: unsupported file type" for name in unsupported]
            + failures
            + list(self._last_import_warnings)
        )
        if messages:
            QMessageBox.warning(self, "Import Warnings", "\n".join(messages[:8]))
        if loaded or local_paths:
            event.acceptProposedAction()
        else:
            event.ignore()

    def _on_export_text_changed(self) -> None:
        previous = self._state.export_text
        self._state.export_text = ExportText(
            title=self._graph_stage.title_input.text(),
            fixture=self._graph_stage.fixture_input.text(),
            hrtf_note=self._graph_stage.hrtf_note_input.text(),
            notes=previous.notes,
            poster_footer_1=previous.poster_footer_1,
            poster_footer_2=previous.poster_footer_2,
            poster_legend_bounds=previous.poster_legend_bounds,
            poster_legend_variation=previous.poster_legend_variation,
        )
        if hasattr(self, "_graph_stage"):
            self._graph_stage.refresh_preview()

    def _on_poster_text_changed(self, _value: str = "") -> None:
        previous = self._state.export_text
        self._state.export_text = ExportText(
            title=previous.title,
            fixture=previous.fixture,
            hrtf_note=previous.hrtf_note,
            notes=previous.notes,
            poster_footer_1=self._poster_footer1_edit.text(),
            poster_footer_2=self._poster_footer2_edit.text(),
            poster_legend_bounds=self._poster_legend_bounds_edit.text(),
            poster_legend_variation=self._poster_legend_variation_edit.text(),
        )
        if hasattr(self, "_graph_stage"):
            self._graph_stage.refresh_preview()

    def _choose_export_path(self) -> None:
        self._on_export_text_changed()
        if self._brand_mode:
            default_name = "curator_export_4k.png"
        else:
            width, height = self._export_request()[0]
            default_name = f"curator_export_{width}x{height}.png"
        # A bare file name lets the native dialog open wherever it likes (the
        # root folder on macOS); start where the last export went, else home.
        start_dir = getattr(self, "_last_export_dir", None) or Path.home()
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Curator PNG",
            str(Path(start_dir) / default_name),
            "PNG Image (*.png)",
        )
        if not path:
            return
        self._last_export_dir = Path(path).parent
        brand = branding.active() if self._brand_mode else None
        if brand is not None:
            warnings = brand.export_warnings(self._state, brand.poster_size)
            if warnings:
                QMessageBox.warning(
                    self,
                    f"{brand.short_label} Export Text Warning",
                    "\n".join(warnings),
                )
        try:
            self.export_png(path)
        except Exception as exc:
            logger.error(
                "PNG export failed",
                extra={"source": "curator", "details": {"path": path, "error": str(exc)}},
            )
            QMessageBox.warning(self, "Export Error", str(exc))
            return
        self._show_status(f"Exported Curator PNG: {path}")


def _layer_signature(layer: LayerState) -> tuple:
    """Inputs that change what a combined layer would look like if rebuilt."""
    return (
        round(float(layer.vertical_offset_db), 6),
        str(layer.hrtf.path) if layer.hrtf is not None else "",
        bool(layer.visible),
    )


def _copy_optional(values: np.ndarray | None) -> np.ndarray | None:
    if values is None:
        return None
    return np.array(values, dtype=float, copy=True)
