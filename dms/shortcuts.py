from __future__ import annotations

from typing import Any

SHORTCUT_ACTIONS: tuple[tuple[str, str, str], ...] = (
    ("start_measurement", "Start Measurement", "Enter"),
    ("fail_review", "Fail / Redo Review", "F"),
    ("toggle_list", "Toggle Measurements List", "L"),
    ("tab_measure", "Tab: Frequency Response", "Shift+1"),
    ("tab_polar", "Tab: Polar", "Shift+2"),
    ("tab_rta", "Tab: RTA", "Shift+3"),
    ("tab_curator", "Tab: Curator", "Shift+4"),
    ("tab_automation", "Tab: Automation", "Shift+5"),
    ("tab_settings", "Tab: Settings", "Shift+6"),
)

DEFAULT_SHORTCUT_BINDINGS: dict[str, str] = {
    action: default for action, _label, default in SHORTCUT_ACTIONS
}


def shortcut_bindings_from_settings(value: Any) -> dict[str, str]:
    bindings = dict(DEFAULT_SHORTCUT_BINDINGS)
    if isinstance(value, dict):
        for action, sequence in value.items():
            if action in bindings and isinstance(sequence, str):
                bindings[action] = sequence.strip()
    return bindings
