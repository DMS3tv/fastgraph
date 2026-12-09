import math
from pathlib import Path

import numpy as np
import pytest
from helpers import variation_graph_state
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QImage

import dms.curator.export_image as export_image_module
from dms.curator.export_image import (
    ACCENT_COLOR,
    DITHER_FOOTER_HEIGHT,
    PLOT_INSET_BOTTOM,
    PLOT_INSET_LEFT,
    PLOT_INSET_RIGHT,
    PLOT_INSET_TOP,
    ExportStyle,
    _curve_path,
    _draw_legend,
    _y_for_db,
    aligned_bounds,
    aspect_locked_rect,
    export_canvas_scale,
    export_graph_image,
    fit_title,
    reference_size,
)
from dms.curator.models import CurveData, GraphState, LayerState, PreferenceBounds
from dms.style_tokens import DITHER_TOKENS, THEME_DEFINITIONS
from dms.theme_colors import DARK, DITHER, FASTGRAPH_95_DARK


class _PenRecorder:
    def __init__(self) -> None:
        self.widths: list[float] = []
        self.pens = []

    def setBrush(self, _brush) -> None:
        pass

    def save(self) -> None:
        pass

    def restore(self) -> None:
        pass

    def setRenderHint(self, _hint, _enabled=True) -> None:
        pass

    def setPen(self, pen) -> None:
        if hasattr(pen, "widthF"):
            self.widths.append(pen.widthF())
            self.pens.append(pen)

    def drawPath(self, _path) -> None:
        pass


def test_standard_export_curve_uses_only_solid_stroke(monkeypatch) -> None:
    painter = _PenRecorder()
    curve = CurveData(
        kind="variation",
        freqs=np.array([100.0, 1000.0]),
        p10_db=np.array([-2.0, -1.0]),
        p25_db=np.array([-1.0, 0.0]),
        median_db=np.array([0.0, 1.0]),
        p75_db=np.array([1.0, 2.0]),
        p90_db=np.array([2.0, 3.0]),
    )
    monkeypatch.setattr(export_image_module, "_fill_between", lambda *_args, **_kwargs: None)

    export_image_module._draw_curve_data(
        painter,
        QRectF(0.0, 0.0, 100.0, 100.0),
        curve,
        QColor("#CC3344"),
        -10.0,
        10.0,
        trace_index=1,
        trace_tokens=DITHER_TOKENS,
    )

    assert painter.widths == [pytest.approx(3.0)]
    assert painter.pens[0].style() == Qt.PenStyle.SolidLine
    assert painter.pens[0].dashPattern() == []


def test_export_title_shrinks_then_elides(qapp) -> None:
    short, short_font = fit_title("Short title", 1200)
    long, long_font = fit_title("Very long title " * 40, 500)

    assert short == "Short title"
    assert short_font.pointSize() == 42
    assert long_font.pointSize() == 24
    assert long.endswith("…")


def test_export_legend_expands_and_never_elides_layer_names(qapp) -> None:
    class _Layer:
        color = "#39FF14"

        def __init__(self, name: str) -> None:
            self.name = name

    class _Painter:
        def __init__(self) -> None:
            self.boxes = []
            self.text = []

        def setFont(self, *_args) -> None:
            pass

        def setPen(self, *_args) -> None:
            pass

        def setBrush(self, *_args) -> None:
            pass

        def drawRoundedRect(self, rect, *_args) -> None:
            self.boxes.append(QRectF(rect))

        def drawLine(self, *_args) -> None:
            pass

        def drawText(self, _rect, _flags, text) -> None:
            self.text.append(text)

    long_name = "Unknown Unknown COMP with a complete measurement description"
    painter = _Painter()
    _draw_legend(
        painter,
        QRectF(0, 0, 1800, 700),
        [(_Layer(long_name), None)],
        False,
    )

    assert painter.text == [long_name]
    assert painter.boxes[0].width() > 290


def test_export_graph_image_writes_16_by_9_png(make_curator, qapp, tmp_path: Path) -> None:
    source = tmp_path / "curve.txt"
    source.write_text("100 1\n1000 2\n", encoding="utf-8")
    window = make_curator()
    window.import_files([source])
    output = tmp_path / "poster.png"

    export_graph_image(window.graph_state, output, size=(1920, 1080))

    image = QImage(str(output))
    assert output.stat().st_size > 0
    assert image.width() == 1920
    assert image.height() == 1080


def test_fastgraph95_dark_export_uses_classic_frame_and_safe_bottom_margin(
    make_curator, qapp, tmp_path: Path
) -> None:
    source = tmp_path / "curve.txt"
    source.write_text("100 1\n1000 2\n", encoding="utf-8")
    window = make_curator(theme=FASTGRAPH_95_DARK)
    window.import_files([source])
    output = tmp_path / "poster-dark.png"

    export_graph_image(
        window.graph_state,
        output,
        size=(1920, 1080),
        theme=FASTGRAPH_95_DARK,
    )

    image = QImage(str(output))
    assert image.pixelColor(1880, 40).name().upper() == "#315B85"
    assert image.pixelColor(10, 1068).name().upper() == "#3C3C3C"
    assert image.pixelColor(100, 1018).name().upper() != "#202020"
    window.close()


def test_existing_export_themes_keep_matching_classic_and_retro_flags() -> None:
    for definition in THEME_DEFINITIONS:
        if definition.key == DITHER:
            continue
        assert definition.tokens.classic_controls is definition.tokens.retro_graph


def test_dither_export_uses_tokens_and_excludes_gold_accent(
    make_curator, qapp, tmp_path: Path
) -> None:
    source = tmp_path / "dither-curve.txt"
    source.write_text("100 1\n1000 2\n", encoding="utf-8")
    window = make_curator(theme=DITHER)
    window.import_files([source])
    window.graph_state.export_text.title = "Dither Export"
    window.graph_state.export_text.fixture = "Fixture"
    output = tmp_path / "poster-dither.png"

    export_graph_image(
        window.graph_state,
        output,
        size=(1920, 1080),
        theme=DITHER,
    )

    image = QImage(str(output)).convertToFormat(QImage.Format.Format_RGBA8888)
    assert image.pixelColor(10, 1068).name().upper() == DITHER_TOKENS.text
    assert image.pixelColor(0, 0).name().upper() == DITHER_TOKENS.text
    assert image.pixelColor(1919, 117).name().upper() == DITHER_TOKENS.text
    assert image.pixelColor(100, 124).name().upper() == DITHER_TOKENS.background
    assert image.pixelColor(200, 200).name().upper() == DITHER_TOKENS.plot_bg
    assert image.pixelColor(1800, 1018).name().upper() == DITHER_TOKENS.text

    bits = image.constBits()
    bits.setsize(image.sizeInBytes())
    rows = np.frombuffer(bits, dtype=np.uint8).reshape(image.height(), image.bytesPerLine())
    pixels = rows[:, : image.width() * 4].reshape(image.height(), image.width(), 4)
    gold = np.array(QColor(ACCENT_COLOR).getRgb()[:3], dtype=np.uint8)
    assert not np.any(np.all(pixels[:, :, :3] == gold, axis=2))
    window.close()


def test_dither_export_masthead_is_filled_with_knocked_out_text(qapp, tmp_path: Path) -> None:
    state = GraphState()
    state.export_text.title = "Test Masthead"
    state.export_text.fixture = "711 Fixture"
    output = tmp_path / "masthead.png"
    export_graph_image(state, output, size=(1920, 1080), theme=DITHER)

    image = QImage(str(output)).convertToFormat(QImage.Format.Format_RGBA8888)
    block = DITHER_TOKENS.text
    knockout = QColor(DITHER_TOKENS.background).rgba()
    assert image.pixelColor(0, 0).name().upper() == block
    assert image.pixelColor(1919, 0).name().upper() == block
    assert image.pixelColor(0, 117).name().upper() == block
    assert image.pixelColor(1919, 117).name().upper() == block
    assert (
        sum(
            image.pixelColor(x, y).rgba() == knockout
            for y in range(20, 100)
            for x in range(30, 1890)
        )
        > 500
    )
    assert image.pixelColor(100, 124).name().upper() == DITHER_TOKENS.background


def test_dither_export_footer_is_square_filled_and_uses_knockout_text(qapp, tmp_path: Path) -> None:
    state = GraphState()
    state.export_text.hrtf_note = "Test Fixture"
    state.export_text.notes = ""
    output = tmp_path / "footer.png"
    export_graph_image(state, output, size=(1920, 1080), theme=DITHER)

    image = QImage(str(output)).convertToFormat(QImage.Format.Format_RGBA8888)
    footer_top = image.height() - int(DITHER_FOOTER_HEIGHT)
    ink = QColor(DITHER_TOKENS.text).rgba()
    knockout = QColor(DITHER_TOKENS.background).rgba()

    assert all(image.pixelColor(x, footer_top).rgba() == ink for x in range(image.width()))
    assert all(image.pixelColor(x, image.height() - 1).rgba() == ink for x in range(image.width()))
    assert all(
        image.pixelColor(0, y).rgba() == ink
        and image.pixelColor(image.width() - 1, y).rgba() == ink
        for y in range(footer_top, image.height())
    )

    text_pixels = [
        (x, y)
        for y in range(footer_top + 1, image.height() - 1)
        for x in range(1, image.width() - 1)
        if image.pixelColor(x, y).rgba() == knockout
    ]
    assert text_pixels
    assert 40 <= min(x for x, _y in text_pixels) <= 45
    assert max(x for x, _y in text_pixels) < image.width() - 40
    assert min(y for _x, y in text_pixels) > footer_top
    assert max(y for _x, y in text_pixels) < image.height() - 1


def test_dither_export_bounds_density_varies_from_edge_to_center(qapp, tmp_path: Path) -> None:
    freqs = np.array([20.0, 20000.0])
    state = GraphState(y_min=-10.0, y_max=10.0)
    state.bounds = PreferenceBounds(
        enabled=True,
        upper=CurveData(kind="fr", freqs=freqs, mag_db=np.array([5.0, 5.0])),
        lower=CurveData(kind="fr", freqs=freqs, mag_db=np.array([-5.0, -5.0])),
    )
    output = tmp_path / "bounds-dither.png"
    export_graph_image(state, output, size=(800, 600), theme=DITHER)

    image = QImage(str(output)).convertToFormat(QImage.Format.Format_RGBA8888)
    ink = QColor(DITHER_TOKENS.plot_grid).rgba()
    plot_rect = _poster_plot_rect(state, (800, 600))
    upper_y = round(_y_for_db(plot_rect, 5.0, state.y_min, state.y_max))
    lower_y = round(_y_for_db(plot_rect, -5.0, state.y_min, state.y_max))
    center_y = round(_y_for_db(plot_rect, 0.0, state.y_min, state.y_max))

    def coverage(y_start: int, y_stop: int) -> int:
        return sum(
            image.pixelColor(x, y).rgba() == ink
            for y in range(y_start, y_stop)
            for x in range(140, 640)
        )

    near_edges = coverage(upper_y + 2, upper_y + 10) + coverage(lower_y - 10, lower_y - 2)
    center = 2 * coverage(center_y - 4, center_y + 4)
    assert near_edges > center * 2


def test_export_uses_gold_accent_constant() -> None:
    assert ACCENT_COLOR == "#FCBE11"


def _poster_plot_rect(state: GraphState, size: tuple[int, int]) -> QRectF:
    """The data rectangle ``_draw_poster`` uses, in device pixels.

    The poster is laid out in reference units and scaled once onto the canvas,
    so the rectangle follows the same two steps.
    """
    scale = export_canvas_scale(size)
    width, height = reference_size(size)
    frame = QRectF(72, 150, width - 144, height - 280).adjusted(
        PLOT_INSET_LEFT,
        PLOT_INSET_TOP,
        -PLOT_INSET_RIGHT,
        -PLOT_INSET_BOTTOM,
    )
    rect = (
        aspect_locked_rect(frame, state.y_min, state.y_max) if state.aspect_locked_25db else frame
    )
    return QRectF(
        rect.left() * scale,
        rect.top() * scale,
        rect.width() * scale,
        rect.height() * scale,
    )


def test_out_of_band_points_are_dropped_instead_of_clamped() -> None:
    rect = QRectF(0.0, 0.0, 300.0, 100.0)
    freqs = np.array([5.0, 20.0, 1000.0, 20000.0, 48000.0])
    mags = np.array([-40.0, 0.0, 1.0, 0.0, 40.0])

    path = _curve_path(rect, freqs, mags, -10.0, 10.0)

    assert path.elementCount() == 3
    xs = [path.elementAt(index).x for index in range(path.elementCount())]
    assert xs[0] == pytest.approx(rect.left())
    assert xs[-1] == pytest.approx(rect.right())
    # The clamped version drew a vertical spike from the 5 Hz point at x = left.
    ys = [path.elementAt(index).y for index in range(path.elementCount())]
    assert all(rect.top() <= y <= rect.bottom() for y in ys)


def test_out_of_band_points_do_not_spike_the_exported_png(qapp, tmp_path: Path) -> None:
    freqs = np.array([5.0, 20.0, 1000.0, 20000.0, 40000.0])
    state = GraphState(y_min=-10.0, y_max=10.0)
    state.layers.append(
        LayerState(
            curve=CurveData(
                kind="fr",
                freqs=freqs,
                mag_db=np.array([-9.0, 0.0, 0.0, 0.0, 9.0]),
            ),
            source_path=Path("spike.txt"),
            name="Spike",
            color="#ff0000",
        )
    )
    state.show_layer_names = False
    output = tmp_path / "spike.png"

    export_graph_image(state, output, size=(800, 600), theme=DARK)

    image = QImage(str(output)).convertToFormat(QImage.Format.Format_RGBA8888)
    plot_rect = _poster_plot_rect(state, (800, 600))
    top = int(plot_rect.top()) + 1
    bottom = int(plot_rect.bottom()) - 1

    def trace_pixels(x: int) -> int:
        return sum(
            1
            for y in range(top, bottom)
            if image.pixelColor(x, y).red() > 150 and image.pixelColor(x, y).green() < 80
        )

    left = int(round(plot_rect.left()))
    right = int(round(plot_rect.right())) - 1
    assert trace_pixels(left) > 0
    assert trace_pixels(right) > 0
    # Clamping the 5 Hz and 40 kHz points onto the edges drew a tall vertical
    # spike there; only the pen width should be lit now.
    assert trace_pixels(left) <= 6
    assert trace_pixels(right) <= 6


def test_poster_honours_the_25db_per_decade_lock(qapp, tmp_path: Path) -> None:
    locked = variation_graph_state(y_min=-10.0, y_max=10.0, aspect_locked_25db=True)
    free = variation_graph_state(y_min=-10.0, y_max=10.0, aspect_locked_25db=False)
    locked.show_layer_names = False
    free.show_layer_names = False
    locked_path = tmp_path / "locked.png"
    free_path = tmp_path / "free.png"

    export_graph_image(locked, locked_path, size=(800, 600), theme=DARK)
    export_graph_image(free, free_path, size=(800, 600), theme=DARK)

    assert locked_path.read_bytes() != free_path.read_bytes()
    locked_rect = _poster_plot_rect(locked, (800, 600))
    free_rect = _poster_plot_rect(free, (800, 600))
    assert locked_rect.height() < free_rect.height()
    # 25 dB must span exactly one decade of width.
    db_per_pixel = (locked.y_max - locked.y_min) / locked_rect.height()
    decades_per_pixel = 3.0 / locked_rect.width()
    assert db_per_pixel / decades_per_pixel == pytest.approx(25.0, rel=1e-6)


def test_aspect_lock_widens_instead_of_cropping_a_tall_db_range() -> None:
    rect = QRectF(0.0, 0.0, 900.0, 300.0)

    locked = aspect_locked_rect(rect, -60.0, 60.0)

    assert locked.height() == pytest.approx(rect.height())
    assert locked.width() < rect.width()
    assert locked.center().x() == pytest.approx(rect.center().x())


def test_bounds_renderers_interpolate_the_lower_bound_onto_the_upper_grid() -> None:
    upper = CurveData(
        kind="fr",
        freqs=np.array([20.0, 200.0, 2000.0, 20000.0]),
        mag_db=np.array([5.0, 5.0, 5.0, 5.0]),
    )
    lower = CurveData(
        kind="fr",
        freqs=np.array([20.0, 20000.0]),
        mag_db=np.array([-5.0, -1.0]),
    )

    freqs, upper_values, lower_values = aligned_bounds(upper, lower)

    assert np.array_equal(freqs, upper.freqs)
    assert np.array_equal(upper_values, upper.mag_db)
    assert lower_values.shape == freqs.shape
    assert np.allclose(lower_values, np.interp(upper.freqs, lower.freqs, lower.mag_db))
    assert lower_values[0] == pytest.approx(-5.0)
    assert lower_values[-1] == pytest.approx(-1.0)


def test_mismatched_bounds_grids_no_longer_zip_by_index(qapp, tmp_path: Path) -> None:
    state = GraphState(y_min=-10.0, y_max=10.0)
    state.show_layer_names = False
    state.bounds = PreferenceBounds(
        enabled=True,
        upper=CurveData(
            kind="fr",
            freqs=np.array([20.0, 200.0, 2000.0, 20000.0]),
            mag_db=np.array([5.0, 5.0, 5.0, 5.0]),
        ),
        lower=CurveData(
            kind="fr",
            freqs=np.array([20.0, 20000.0]),
            mag_db=np.array([-5.0, -5.0]),
        ),
    )
    output = tmp_path / "bounds.png"

    export_graph_image(state, output, size=(800, 600), theme=DARK)

    image = QImage(str(output)).convertToFormat(QImage.Format.Format_RGBA8888)
    plot_rect = _poster_plot_rect(state, (800, 600))
    right = int(round(plot_rect.right())) - 3
    inside = int(round(_y_for_db(plot_rect, -4.0, state.y_min, state.y_max)))
    outside = int(round(_y_for_db(plot_rect, -8.0, state.y_min, state.y_max)))
    background = image.pixelColor(right, outside)
    band = image.pixelColor(right, inside)
    assert band != background


@pytest.mark.parametrize("retro", [False, True])
def test_export_draws_the_extrema_fill_outside_p10_p90(qapp, retro: bool) -> None:
    from dataclasses import replace

    from PyQt6.QtGui import QPainter

    freqs = np.geomspace(20.0, 20000.0, 400)
    flat = np.zeros_like(freqs)
    plain = CurveData(
        kind="variation",
        freqs=freqs,
        p10_db=flat - 2,
        p25_db=flat - 1,
        median_db=flat,
        p75_db=flat + 1,
        p90_db=flat + 2,
    )
    wide = replace(plain, p0_db=flat - 8, p100_db=flat + 8)
    rect = QRectF(0, 0, 400, 400)

    def render(curve: CurveData) -> QImage:
        image = QImage(400, 400, QImage.Format.Format_ARGB32)
        image.fill(QColor("black"))
        painter = QPainter(image)
        export_image_module._draw_curve_data(
            painter, rect, curve, QColor("white"), -10.0, 10.0, retro=retro
        )
        painter.end()
        return image

    y_outer = int(_y_for_db(rect, 5.0, -10.0, 10.0))
    y_p90_band = int(_y_for_db(rect, 1.5, -10.0, 10.0))
    without, with_extrema = render(plain), render(wide)
    assert without.pixelColor(200, y_outer).red() == 0
    extrema_level = with_extrema.pixelColor(200, y_outer).red()
    assert 0 < extrema_level < with_extrema.pixelColor(200, y_p90_band).red()


class _GeometryRecorder:
    """Records the geometry a poster draws, in the units it was given."""

    def __init__(self) -> None:
        self.pens: list[float] = []
        self.text_boxes: list[QRectF] = []
        self.text: list[str] = []
        self.font_sizes: list[float] = []
        self.lines: list[tuple[float, float, float, float]] = []

    def setRenderHint(self, _hint, _enabled=True) -> None:
        pass

    def setBrush(self, _brush) -> None:
        pass

    def setPen(self, pen) -> None:
        if hasattr(pen, "widthF"):
            self.pens.append(pen.widthF())

    def setFont(self, font) -> None:
        self.font_sizes.append(float(font.pointSizeF()))

    def save(self) -> None:
        pass

    def restore(self) -> None:
        pass

    def setClipRect(self, _rect) -> None:
        pass

    def drawPath(self, _path) -> None:
        pass

    def drawLine(self, start, end) -> None:
        self.lines.append((start.x(), start.y(), end.x(), end.y()))

    def drawRoundedRect(self, rect, *_args) -> None:
        pass

    def drawRect(self, _rect, *_args) -> None:
        pass

    def fillRect(self, _rect, *_args) -> None:
        pass

    def drawImage(self, *_args) -> None:
        pass

    def drawText(self, *_args) -> None:
        # drawText(rect, text) and drawText(rect, flags, text) both appear.
        self.text_boxes.append(QRectF(_args[0]))
        self.text.append(_args[2] if len(_args) == 3 else _args[1])


def _recorded_poster(state: GraphState, style, theme: str = DARK) -> _GeometryRecorder:
    painter = _GeometryRecorder()
    export_image_module._draw_poster(
        painter,
        state,
        (1920.0, 1080.0),
        theme=theme,
        style=style,
    )
    return painter


def test_export_canvas_scale_follows_the_width() -> None:
    assert export_canvas_scale((1920, 1080)) == pytest.approx(1.0)
    assert export_canvas_scale((3840, 2160)) == pytest.approx(2.0)
    assert export_canvas_scale((960, 540)) == pytest.approx(0.5)


def test_reference_size_maps_a_4k_canvas_onto_the_reference_poster() -> None:
    assert reference_size((3840, 2160)) == (pytest.approx(1920.0), pytest.approx(1080.0))
    # A canvas that is not 16:9 fills itself in reference units instead.
    assert reference_size((1920, 540)) == (pytest.approx(1920.0), pytest.approx(540.0))


def test_export_style_rejects_out_of_range_weights() -> None:
    with pytest.raises(ValueError):
        ExportStyle(trace_width=0.1)
    with pytest.raises(ValueError):
        ExportStyle(text_size=9.0)


def test_4k_export_is_the_reference_poster_with_twice_the_pixels(qapp, tmp_path: Path) -> None:
    state = variation_graph_state(show_layer_names=True)
    plain_path = tmp_path / "poster-1080.png"
    four_k_path = tmp_path / "poster-4k.png"

    export_graph_image(state, plain_path, size=(1920, 1080), theme=DARK)
    export_graph_image(state, four_k_path, size=(3840, 2160), theme=DARK)

    assert QImage(str(plain_path)).width() == 1920
    assert QImage(str(plain_path)).height() == 1080
    assert QImage(str(four_k_path)).width() == 3840
    assert QImage(str(four_k_path)).height() == 2160
    # The same layout: every feature sits at twice the pixel offset.
    rect_1080 = _poster_plot_rect(state, (1920, 1080))
    rect_4k = _poster_plot_rect(state, (3840, 2160))
    assert rect_4k.left() == pytest.approx(rect_1080.left() * 2.0)
    assert rect_4k.top() == pytest.approx(rect_1080.top() * 2.0)
    assert rect_4k.width() == pytest.approx(rect_1080.width() * 2.0)
    assert rect_4k.height() == pytest.approx(rect_1080.height() * 2.0)
    # The aspect lock is a property of the data, so it survives the scale.
    span_x = math.log10(20000.0) - math.log10(20.0)
    db_per_pixel = (state.y_max - state.y_min) / rect_4k.height()
    decades_per_pixel = span_x / rect_4k.width()
    assert db_per_pixel / decades_per_pixel == pytest.approx(25.0, rel=1e-6)


def test_larger_canvas_keeps_the_trace_proportion(qapp, tmp_path: Path) -> None:
    """A curve twice as many pixels tall means the poster was scaled, not redrawn."""
    state = GraphState(y_min=-10.0, y_max=10.0)
    state.show_layer_names = False
    state.layers.append(
        LayerState(
            curve=CurveData(
                kind="fr",
                freqs=np.array([1000.0, 2000.0]),
                mag_db=np.array([0.0, 0.0]),
            ),
            source_path=Path("flat.txt"),
            name="Flat",
            color="#ff0000",
        )
    )
    plain = tmp_path / "flat-1080.png"
    four_k = tmp_path / "flat-4k.png"
    export_graph_image(state, plain, size=(1920, 1080), theme=DARK)
    export_graph_image(state, four_k, size=(3840, 2160), theme=DARK)

    def lit_rows(image: QImage) -> int:
        rect = _poster_plot_rect(state, (int(image.width()), int(image.height())))
        x = int(rect.center().x())
        return sum(
            1
            for y in range(int(rect.top()), int(rect.bottom()))
            if image.pixelColor(x, y).red() > 150 and image.pixelColor(x, y).green() < 80
        )

    assert lit_rows(QImage(str(four_k))) == pytest.approx(
        lit_rows(QImage(str(plain))) * 2.0, rel=0.34
    )


def test_trace_width_thickens_the_curves_and_nothing_else(qapp) -> None:
    state = variation_graph_state(show_layer_names=True)

    default = _recorded_poster(state, ExportStyle())
    thick = _recorded_poster(state, ExportStyle(trace_width=3.0))

    # The three-point curve pen became nine; the hairline grid did not move.
    assert 3.0 in default.pens
    assert 9.0 in thick.pens
    assert thick.pens.count(1.0) == default.pens.count(1.0)


def test_text_size_enlarges_the_labels_without_moving_the_axis(qapp) -> None:
    from dms.graph_display import FREQUENCY_TICKS

    state = variation_graph_state(show_layer_names=True)

    default = _recorded_poster(state, ExportStyle())
    large = _recorded_poster(state, ExportStyle(text_size=2.0))

    def boxes_of(recorder: _GeometryRecorder) -> dict[str, QRectF]:
        return {text: box for text, box in zip(recorder.text, recorder.text_boxes)}

    small_boxes = boxes_of(default)
    big_boxes = boxes_of(large)

    # Only labels drawn in both renders can be compared. Which ones survive the
    # collision guard depends on the runner's font metrics, so the test states
    # the rule rather than assuming a fixed set: every label it does see keeps
    # its place on the axis and doubles.
    frequency_labels = [
        label for _freq, label in FREQUENCY_TICKS if label in small_boxes and label in big_boxes
    ]
    assert frequency_labels
    for label in frequency_labels:
        small, big = small_boxes[label], big_boxes[label]
        assert big.width() == pytest.approx(small.width() * 2.0)
        assert big.height() == pytest.approx(small.height() * 2.0)
        assert big.center().x() == pytest.approx(small.center().x())

    # Amplitude labels stay on their grid line and only grow.
    step = 5.0
    values = []
    value = math.ceil(state.y_min / step) * step
    while value <= state.y_max + 1e-9:
        values.append(f"{value:g}")
        value += step
    amplitude_labels = [label for label in values if label in small_boxes and label in big_boxes]
    assert amplitude_labels
    for label in amplitude_labels:
        small, big = small_boxes[label], big_boxes[label]
        assert big.width() == pytest.approx(small.width() * 2.0)
        assert big.height() == pytest.approx(small.height() * 2.0)
        assert big.center().y() == pytest.approx(small.center().y())

    # Every typeface on the poster is drawn twice as large.
    assert large.font_sizes
    assert sorted(large.font_sizes) == pytest.approx(
        sorted(size * 2.0 for size in default.font_sizes if size > 0)
    )


def test_default_style_is_the_default_weights(qapp) -> None:
    assert ExportStyle().trace_width == 1.0
    assert ExportStyle().text_size == 1.0
    assert ExportStyle().stroke(3.0) == pytest.approx(3.0)
    assert ExportStyle().font("Arial", 15).pointSizeF() == pytest.approx(15.0)


def test_tick_labels_thin_out_only_when_they_would_collide(qapp) -> None:
    """A very large text size drops a label rather than printing over it."""
    from dms.graph_display import FREQUENCY_TICKS

    state = variation_graph_state(show_layer_names=False)

    default = _recorded_poster(state, ExportStyle())
    huge = _recorded_poster(state, ExportStyle(text_size=4.0))

    default_labels = [
        text for text in default.text if text in {label for _f, label in FREQUENCY_TICKS}
    ]
    huge_labels = [text for text in huge.text if text in {label for _f, label in FREQUENCY_TICKS}]

    # Which labels survive the guard depends on the runner's font metrics, so
    # the test states the rule rather than a fixed set.
    assert default_labels
    assert huge_labels, "some labels are still drawn"
    assert len(huge_labels) < len(default_labels), "a colliding size drops one"
    # The thinned set is a subsequence: nothing is reordered or replaced.
    assert huge_labels == [label for label in default_labels if label in set(huge_labels)]


def test_amplitude_labels_thin_out_on_a_short_canvas(qapp) -> None:
    state = variation_graph_state(show_layer_names=False, y_min=-40.0, y_max=40.0)

    full = _recorded_poster(state, ExportStyle())
    huge = _recorded_poster(state, ExportStyle(text_size=4.0))

    # "20", "50", "100", "200" and "500" are also frequency ticks, so they are
    # not part of this comparison.
    amplitude_labels = {f"{value:g}" for value in range(-40, 41, 5)} - {
        "20",
        "50",
        "100",
        "200",
        "500",
    }
    drawn_full = [text for text in full.text if text in amplitude_labels]
    drawn_huge = [text for text in huge.text if text in amplitude_labels]

    assert drawn_full
    assert 0 < len(drawn_huge) < len(drawn_full), "a colliding size drops one"
    assert drawn_huge == [label for label in drawn_full if label in set(drawn_huge)]


def test_footer_steps_down_only_when_the_enlarged_text_needs_it(qapp) -> None:
    state = variation_graph_state(show_layer_names=False)
    state.export_text.hrtf_note = "Fixture note"
    state.export_text.notes = "and a very long note " * 12

    default = _recorded_poster(state, ExportStyle())
    large = _recorded_poster(state, ExportStyle(text_size=4.0))

    # At the default size a long footer keeps its size and wraps as it always
    # did; enlarged, it steps down towards the default instead of being cut off.
    assert 18.0 in default.font_sizes
    assert min(size for size in large.font_sizes if size >= 18.0) < 72.0
    assert 18.0 in large.font_sizes or min(large.font_sizes) >= 18.0
