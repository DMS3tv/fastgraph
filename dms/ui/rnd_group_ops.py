"""R&D group and tree-structure operations on the session model.

Pure functions over ``RnDSession`` and, where a rule is about what the user
sees, over the tree widget's shape — no widget state, no signals. The
widget keeps the dialogs and the redraw; the rules live here.
"""

from __future__ import annotations

import logging
from uuid import uuid4

from PyQt6.QtWidgets import QTreeWidget, QTreeWidgetItem

from dms.rnd.models import RnDSession
from dms.ui.rnd_tree_items import KIND_GROUP, KIND_MEASUREMENT, ROLE_ID, ROLE_KIND

logger = logging.getLogger(__name__)


def new_id(existing: set[str]) -> str:
    value = uuid4().hex
    while value in existing:
        value = uuid4().hex
    return value


def unique_name(base: str, existing: set[str]) -> str:
    if base not in existing:
        return base
    index = 2
    while f"{base} ({index})" in existing:
        index += 1
    return f"{base} ({index})"


def remove_ids_from_orders(session: RnDSession, measurement_ids: list[str]) -> None:
    selected = set(measurement_ids)
    session.ungrouped_order = [
        item_id for item_id in session.ungrouped_order if item_id not in selected
    ]
    for group in session.groups:
        group.measurement_ids = [
            item_id for item_id in group.measurement_ids if item_id not in selected
        ]


def apply_removal(session: RnDSession, measurement_ids: list[str], group_ids: list[str]) -> None:
    """Remove the chosen rows; a removed group releases what it held.

    A group's measurements return to the ungrouped order unless they were
    selected for removal too.
    """
    doomed = set(measurement_ids)
    for group_id in group_ids:
        group = session.group_by_id(group_id)
        if group is not None:
            session.ungrouped_order.extend(
                item_id for item_id in group.measurement_ids if item_id not in doomed
            )
    if group_ids:
        removed_groups = set(group_ids)
        session.groups = [group for group in session.groups if group.id not in removed_groups]
    if doomed:
        session.measurements = [item for item in session.measurements if item.id not in doomed]
        session.ungrouped_order = [
            item_id for item_id in session.ungrouped_order if item_id not in doomed
        ]
        for group in session.groups:
            group.measurement_ids = [
                item_id for item_id in group.measurement_ids if item_id not in doomed
            ]
    session.selected_id = None


def visual_measurement_order(tree: QTreeWidget) -> list[str]:
    """Measurement ids in the order the tree shows them, groups flattened."""
    ordered: list[str] = []
    for i in range(tree.topLevelItemCount()):
        item = tree.topLevelItem(i)
        if item.data(0, ROLE_KIND) == KIND_MEASUREMENT:
            ordered.append(item.data(0, ROLE_ID))
        elif item.data(0, ROLE_KIND) == KIND_GROUP:
            for child_index in range(item.childCount()):
                child = item.child(child_index)
                if child.data(0, ROLE_KIND) == KIND_MEASUREMENT:
                    ordered.append(child.data(0, ROLE_ID))
    return ordered


def selected_measurement_ids(tree: QTreeWidget) -> list[str]:
    selected = {
        item.data(0, ROLE_ID)
        for item in tree.selectedItems()
        if item.data(0, ROLE_KIND) == KIND_MEASUREMENT
    }
    if not selected:
        return []
    return [item_id for item_id in visual_measurement_order(tree) if item_id in selected]


def collect_child_measurement_ids(item: QTreeWidgetItem) -> list[str]:
    """Every measurement under ``item``, flattened.

    The model has no nested groups. If a drop ever produced one anyway, its
    measurements are pulled up to the parent group instead of being dropped
    on the floor, and the event is logged.
    """
    collected: list[str] = []
    for index in range(item.childCount()):
        child = item.child(index)
        kind = child.data(0, ROLE_KIND)
        if kind == KIND_MEASUREMENT:
            collected.append(child.data(0, ROLE_ID))
        elif kind == KIND_GROUP:
            rescued = collect_child_measurement_ids(child)
            logger.warning(
                "R&D tree contained a nested group (%s); moved %d measurement(s) "
                "back to the parent level.",
                child.data(0, ROLE_ID),
                len(rescued),
            )
            collected.extend(rescued)
    return collected


def apply_structure_from_tree(session: RnDSession, tree: QTreeWidget) -> None:
    """Rebuild the session's order and membership from what the tree shows."""
    session.ungrouped_order.clear()
    for group in session.groups:
        group.measurement_ids.clear()
    groups_by_id = {group.id: group for group in session.groups}
    for i in range(tree.topLevelItemCount()):
        item = tree.topLevelItem(i)
        kind = item.data(0, ROLE_KIND)
        item_id = item.data(0, ROLE_ID)
        if kind == KIND_MEASUREMENT:
            session.ungrouped_order.append(item_id)
        elif kind == KIND_GROUP:
            group = groups_by_id.get(item_id)
            if group is None:
                continue
            group.expanded = item.isExpanded()
            group.measurement_ids.extend(collect_child_measurement_ids(item))
    session.repair_ordering()
