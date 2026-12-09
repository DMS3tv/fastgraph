"""Shared pytest configuration for the Fastgraph test suite.

Responsibilities:

- Force the offscreen Qt platform before any Qt import so no test opens a
  native window regardless of collection order.
- Provide one session-scoped ``qapp``.
- Redirect every on-disk store (settings, calibration, console log, R&D
  recovery) into the test's ``tmp_path`` so the suite can never touch the
  developer's real application data or saved credentials.
- Flush Qt's deferred deletes after every test. Qt 6 does not deliver
  ``DeferredDelete`` events from ``processEvents()``; without a running event
  loop every closed window's C++ widgets stay alive, and each new
  ``ThemeController`` re-applies the application stylesheet to all of them.
  That was the cause of the suite's quadratic slowdown.
- Warn (not fail) when a test leaves a large number of new widgets alive.
- Offer ``make_main_window`` and ``make_curator`` so window tests share one
  construction path.
- Offer ``fake_brand``: a neutral stand-in brand plugin for the brand-mode
  paths (the public app ships no brand).
"""

from __future__ import annotations

import gc
import logging
import os
import warnings
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import contextlib
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtWidgets import QApplication

import dms.calibration as calibration_module
import dms.settings_manager as settings_module

_LEAK_WARN_THRESHOLD = 50


def flush_deferred_deletes() -> None:
    """Deliver pending posted events and ``deleteLater()`` requests, then collect.

    Two rounds are needed. Collecting a dead wrapper makes PyQt
    ``deleteLater()`` its slot proxies, and a proxy holds its lambda (which
    may capture a window) until that DeferredDelete is delivered; only the
    next collection can then free the window.
    """
    gc.collect()
    if QCoreApplication.instance() is None:
        return
    for _ in range(2):
        QCoreApplication.sendPostedEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        gc.collect()


def _live_widget_count() -> int:
    app = QApplication.instance()
    if app is None:
        return 0
    return len(app.allWidgets())


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def _isolated_app_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point every on-disk store at ``tmp_path``.

    ``dms.calibration`` imports ``_config_dir`` by name, so it is patched
    separately. ``config_dir()`` in ``dms.settings_manager`` looks the private
    function up at call time, so the console log and R&D recovery paths follow
    the settings patch automatically.
    """
    config_dir = tmp_path / "config"
    monkeypatch.setattr(settings_module, "_config_dir", lambda: config_dir)
    monkeypatch.setattr(calibration_module, "_config_dir", lambda: config_dir)
    return config_dir


def _real_confirm_measure_close():
    from dms.ui.measure_io import MeasureIO

    return MeasureIO.__dict__["confirm_close"]


#: The unpatched close-time discard prompt, for the one test that exercises it.
REAL_CONFIRM_MEASURE_CLOSE = _real_confirm_measure_close()


@pytest.fixture(autouse=True)
def _no_modal_close_prompts(monkeypatch: pytest.MonkeyPatch):
    """Windows built outside the factory would block on the discard prompt."""
    from dms.ui.measure_io import MeasureIO

    monkeypatch.setattr(MeasureIO, "confirm_close", lambda self: True)


@pytest.fixture(autouse=True)
def _flush_qt_deletes(request: pytest.FixtureRequest):
    before = _live_widget_count()
    yield
    flush_deferred_deletes()
    after = _live_widget_count()
    grown = after - before
    if grown > _LEAK_WARN_THRESHOLD:
        warnings.warn(
            f"{request.node.nodeid} left {grown} new Qt widgets alive "
            f"({before} -> {after}); close and deleteLater() every top-level widget.",
            pytest.PytestWarning,
            stacklevel=1,
        )


@pytest.fixture
def console_events(qapp):
    """A ``ConsoleEventStore`` fed by the ``dms`` loggers for one test."""
    from dms.console import ConsoleEventStore, install_console_handler

    store = ConsoleEventStore()
    handler = install_console_handler(store)
    yield store
    logging.getLogger("dms").removeHandler(handler)


@pytest.fixture
def make_curator(qapp):
    """Build ``CuratorWidget``s and delete every one of them after the test."""
    from dms.ui.curator_widget import CuratorWidget

    created = []

    def _make(*args, **kwargs):
        widget = CuratorWidget(*args, **kwargs)
        created.append(widget)
        return widget

    yield _make

    for widget in created:
        widget.close()
        widget.deleteLater()


@pytest.fixture
def make_main_window(qapp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Factory for a ``MainWindow`` with hardware and network paths stubbed.

    Usage::

        window = make_main_window(theme="dark", settings={"queue_count": 3})

    Every window created here is closed and flushed at teardown, even when the
    test fails part-way through.
    """
    from dms.session import SessionData
    from dms.settings_manager import SettingsManager
    from dms.theme import ThemeController
    from dms.ui.device_controller import DeviceController
    from dms.ui.main_window import MainWindow
    from dms.ui.update_check import UpdateCheck

    created: list[Any] = []

    def _make(
        *,
        theme: str | None = None,
        settings: dict[str, Any] | None = None,
        session: SessionData | None = None,
        stub_devices: bool = True,
        stub_level_monitor: bool = True,
        stub_update_check: bool = True,
        confirm_rnd_close: bool = True,
        settings_manager: SettingsManager | None = None,
        theme_controller: ThemeController | None = None,
    ) -> Any:
        if stub_devices:
            monkeypatch.setattr(DeviceController, "refresh_devices", lambda self: None)
        if stub_level_monitor:
            monkeypatch.setattr(DeviceController, "start_level_monitor", lambda self: None)
        if stub_update_check:
            monkeypatch.setattr(UpdateCheck, "start", lambda self: None)
        manager = settings_manager or SettingsManager()
        if theme is not None:
            manager.set("theme", theme)
        for key, value in (settings or {}).items():
            manager.set(key, value)
        controller = theme_controller or ThemeController(qapp, manager)
        window = MainWindow(
            session or SessionData(rig="Rig", brand="DMS", model="Demo"),
            manager,
            controller,
        )
        if confirm_rnd_close:
            # Both close-time prompts are modal dialogs; in a headless test
            # they would block forever.
            window.rnd.confirm_close = lambda: True
            window.measure_io.confirm_close = lambda: True
        created.append(window)
        return window

    yield _make

    # Release the Python reference instead of calling deleteLater(): the window
    # owns parentless top-level widgets and menus only through its __dict__,
    # and deleting the C++ object first strands about 180 of them per window.
    # Dropping the last reference lets sip destroy the whole tree together.
    while created:
        window = created.pop()
        with contextlib.suppress(Exception):
            window.close()
        del window
    flush_deferred_deletes()


@pytest.fixture
def fake_brand(qapp, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Install a neutral brand, as a brand plugin would, for one test."""
    from PyQt6.QtCore import QPointF
    from PyQt6.QtGui import QColor, QImage

    from dms import branding
    from dms.style_tokens import DARK_TOKENS
    from dms.theme_colors import _color_dict

    tokens = replace(
        DARK_TOKENS,
        name="brand",
        panel="#262626",
        accent="#3366CC",
        focus="#3366CC",
        plot_bg="#202020",
    )
    palette = ["#3366CC", "#CC6633", "#33CC99", "#9966CC", "#CCCC33"]
    logo = QImage(8, 8, QImage.Format.Format_ARGB32)
    logo.fill(QColor("#FFFFFF"))
    logo_path = tmp_path / "logo.png"
    logo.save(str(logo_path))

    def draw_poster(painter, state, size):
        painter.fillRect(0, 0, size[0], size[1], QColor(tokens.plot_bg))
        painter.drawImage(QPointF(size[0] - 16.0, size[1] - 16.0), QImage(str(logo_path)))
        return []

    def menu_colors(current: str) -> list[str]:
        rest = [color for color in palette if color.lower() != current.lower()]
        return ([current] if current else []) + rest

    brand = branding.Brand(
        label="Test Brand",
        short_label="Brand",
        tokens=tokens,
        theme_colors=_color_dict(
            tokens, meter_bg="#141414", meter_mark="#555555", meter_peak="#FFFFFF"
        ),
        stylesheet_extra="QGroupBox#posterBox { border: 1px solid #3366CC; }",
        trace_palette=palette,
        menu_colors=menu_colors,
        poster_size=(1280, 720),
        poster_defaults={
            "footer1": "Footer one",
            "footer2": "Footer two",
            "legend_bounds": "Bounds",
            "legend_variation": "Variation",
        },
        draw_poster=draw_poster,
        export_warnings=lambda state, size: [],
        font_status=lambda: SimpleNamespace(
            heading_family="Heading", mono_family="Mono", missing_families=()
        ),
        export_all_replaces_upload=True,
    )
    monkeypatch.setattr(branding, "_brand", brand)
    return brand
