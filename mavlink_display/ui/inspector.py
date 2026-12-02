"""QGC-style Live MAVLink Inspector with Full Dialect Browser and Drag-and-Drop."""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QDrag, QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mavlink_display.mavlink.store import MessageRecord, TelemetryStore
from mavlink_display.widgets.base import encode_field_mime

ROLE_NODE_KIND = Qt.ItemDataRole.UserRole + 1  # "vehicle" | "message" | "field"
ROLE_FIELD_PATH = Qt.ItemDataRole.UserRole + 2
ROLE_FIELD_UNIT = Qt.ItemDataRole.UserRole + 3
ROLE_SYSID = Qt.ItemDataRole.UserRole + 4
ROLE_COMPID = Qt.ItemDataRole.UserRole + 5


class _DraggableInspectorTree(QTreeWidget):
    """TreeWidget that starts a MAVLink field drag when dragging a field row."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setDragDropMode(QTreeWidget.DragDropMode.DragOnly)

    def startDrag(self, supportedActions: Qt.DropAction) -> None:
        item = self.currentItem()
        if item is None or item.data(0, ROLE_NODE_KIND) != "field":
            return
        field_path = item.data(0, ROLE_FIELD_PATH)
        unit = item.data(0, ROLE_FIELD_UNIT) or ""
        sysid = item.data(0, ROLE_SYSID)
        compid = item.data(0, ROLE_COMPID)
        if not field_path:
            return

        drag = QDrag(self)
        drag.setMimeData(encode_field_mime(str(field_path), str(unit), sysid, compid))
        drag.exec(Qt.DropAction.CopyAction)


class MavlinkInspectorWidget(QWidget):
    """Interactive QGC-parity MAVLink Inspector + full dialect message browser."""

    add_plot_requested = Signal(str, str)  # (field_path, unit)
    add_to_plot_requested = Signal(str, str, str)  # (plot_widget_id, field_path, unit)
    add_card_requested = Signal(str, str)  # (field_path, unit)
    add_gauge_requested = Signal(str, str)  # (field_path, unit)
    add_table_requested = Signal(str, str)  # (field_path, unit)
    add_to_table_requested = Signal(str, str, str)  # (table_widget_id, field_path, unit)

    def __init__(
        self,
        store: TelemetryStore,
        existing_plots_provider: Callable[[], list[tuple[str, str]]] | None = None,
        existing_tables_provider: Callable[[], list[tuple[str, str]]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self._plots_provider = existing_plots_provider or (lambda: [])
        self._tables_provider = existing_tables_provider or (lambda: [])

        # Cached tree nodes to update in-place without losing scroll/selection/expansion
        self._vehicle_nodes: dict[tuple[int, int], QTreeWidgetItem] = {}
        self._msg_nodes: dict[tuple[int, int, str], QTreeWidgetItem] = {}
        self._field_nodes: dict[tuple[int, int, str, str], QTreeWidgetItem] = {}
        self._dialect_root: QTreeWidgetItem | None = None
        self._dialect_msg_nodes: dict[str, QTreeWidgetItem] = {}
        self._dialect_built_for: str = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Search + Mode Controls
        search_row = QHBoxLayout()
        search_row.setSpacing(4)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter MAVLink messages or fields...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self._apply_filter)
        search_row.addWidget(self.search_edit, 1)
        layout.addLayout(search_row)

        opts_row = QHBoxLayout()
        opts_row.setSpacing(8)
        self.show_all_cb = QCheckBox("All Dialect Messages")
        self.show_all_cb.setToolTip(
            "Show an overview of every MAVLink message defined in the selected dialect,\n"
            "including messages not currently being received."
        )
        self.show_all_cb.toggled.connect(self._on_show_all_toggled)
        opts_row.addWidget(self.show_all_cb)

        self.summary_lbl = QLabel("0 active msgs")
        self.summary_lbl.setStyleSheet("color: #64748B; font-size: 8.5pt;")
        opts_row.addStretch(1)
        opts_row.addWidget(self.summary_lbl)
        layout.addLayout(opts_row)

        # Tree
        self.tree = _DraggableInspectorTree(self)
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Message / Field", "Value", "Rate / Unit"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.tree.itemDoubleClicked.connect(self._on_double_clicked)

        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.tree, 1)

        # Quick-add footer bar
        hint = QLabel("Drag any field onto a plot/workspace or select & click:")
        hint.setMinimumWidth(0)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hint.setStyleSheet("color: #64748B; font-size: 8pt;")
        layout.addWidget(hint)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self.btn_plot = QPushButton("+ Plot")
        self.btn_card = QPushButton("+ Card")
        self.btn_gauge = QPushButton("+ Gauge")
        self.btn_table = QPushButton("+ Table")

        self.btn_plot.clicked.connect(lambda: self._emit_selected("plot"))
        self.btn_card.clicked.connect(lambda: self._emit_selected("card"))
        self.btn_gauge.clicked.connect(lambda: self._emit_selected("gauge"))
        self.btn_table.clicked.connect(lambda: self._emit_selected("table"))

        for b in (self.btn_plot, self.btn_card, self.btn_gauge, self.btn_table):
            btn_row.addWidget(b)
        layout.addLayout(btn_row)

        self._mono_font = QFont("Consolas", 8.5)
        self._bold_font = QFont("Segoe UI", 9)
        self._bold_font.setBold(True)

    def _selected_field(self) -> tuple[str, str] | None:
        item = self.tree.currentItem()
        if item is None or item.data(0, ROLE_NODE_KIND) != "field":
            return None
        fp = item.data(0, ROLE_FIELD_PATH)
        unit = item.data(0, ROLE_FIELD_UNIT) or ""
        return (str(fp), str(unit)) if fp else None

    def _emit_selected(self, target: str) -> None:
        sel = self._selected_field()
        if sel is None:
            return
        fp, unit = sel
        if target == "plot":
            self.add_plot_requested.emit(fp, unit)
        elif target == "card":
            self.add_card_requested.emit(fp, unit)
        elif target == "gauge":
            self.add_gauge_requested.emit(fp, unit)
        elif target == "table":
            self.add_table_requested.emit(fp, unit)

    def _on_double_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        if item.data(0, ROLE_NODE_KIND) == "field":
            fp = str(item.data(0, ROLE_FIELD_PATH) or "")
            unit = str(item.data(0, ROLE_FIELD_UNIT) or "")
            if fp:
                self.add_plot_requested.emit(fp, unit)

    def _show_context_menu(self, pos: QPoint) -> None:
        item = self.tree.itemAt(pos)
        if item is None or item.data(0, ROLE_NODE_KIND) != "field":
            return
        fp = str(item.data(0, ROLE_FIELD_PATH) or "")
        unit = str(item.data(0, ROLE_FIELD_UNIT) or "")
        if not fp:
            return

        menu = QMenu(self)
        act_new_plot = QAction("Plot in New Time-Series Graph", self)
        act_new_plot.triggered.connect(lambda: self.add_plot_requested.emit(fp, unit))
        menu.addAction(act_new_plot)

        existing_plots = self._plots_provider()
        if existing_plots:
            sub_plots = menu.addMenu("Add to Existing Plot")
            for pid, ptitle in existing_plots:
                act = QAction(ptitle, self)
                act.triggered.connect(lambda _=False, w_id=pid: self.add_to_plot_requested.emit(w_id, fp, unit))
                sub_plots.addAction(act)

        menu.addSeparator()

        act_card = QAction("Add as Numeric Value Card", self)
        act_card.triggered.connect(lambda: self.add_card_requested.emit(fp, unit))
        menu.addAction(act_card)

        act_gauge = QAction("Add as Linear Gauge", self)
        act_gauge.triggered.connect(lambda: self.add_gauge_requested.emit(fp, unit))
        menu.addAction(act_gauge)

        act_table = QAction("Add to New Multi-Value Table", self)
        act_table.triggered.connect(lambda: self.add_table_requested.emit(fp, unit))
        menu.addAction(act_table)

        existing_tables = self._tables_provider()
        if existing_tables:
            sub_tables = menu.addMenu("Add to Existing Table")
            for tid, ttitle in existing_tables:
                act = QAction(ttitle, self)
                act.triggered.connect(lambda _=False, w_id=tid: self.add_to_table_requested.emit(w_id, fp, unit))
                sub_tables.addAction(act)

        menu.addSeparator()
        act_copy = QAction(f"Copy Field Path ({fp})", self)
        act_copy.triggered.connect(lambda: QApplication.clipboard().setText(fp))
        menu.addAction(act_copy)

        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _on_show_all_toggled(self, checked: bool) -> None:
        if checked:
            self._ensure_dialect_branch()
        elif self._dialect_root is not None:
            idx = self.tree.indexOfTopLevelItem(self._dialect_root)
            if idx >= 0:
                self.tree.takeTopLevelItem(idx)
            self._dialect_root = None
            self._dialect_msg_nodes.clear()
            self._dialect_built_for = ""
        self._apply_filter()

    def _ensure_dialect_branch(self) -> None:
        catalog = self.store.catalog
        if self._dialect_root is not None and self._dialect_built_for == catalog.dialect_name:
            return
        if self._dialect_root is not None:
            idx = self.tree.indexOfTopLevelItem(self._dialect_root)
            if idx >= 0:
                self.tree.takeTopLevelItem(idx)
        self._dialect_msg_nodes.clear()

        root = QTreeWidgetItem(
            [f"All Dialect Messages ({catalog.dialect_name})", "", f"{len(catalog.messages)} defined"]
        )
        root.setFont(0, self._bold_font)
        root.setForeground(0, QBrush(QColor("#94A3B8")))
        root.setData(0, ROLE_NODE_KIND, "vehicle")
        self.tree.addTopLevelItem(root)
        self._dialect_root = root
        self._dialect_built_for = catalog.dialect_name

        dim_brush = QBrush(QColor("#94A3B8"))
        type_brush = QBrush(QColor("#64748B"))

        for mname in sorted(catalog.messages.keys()):
            meta = catalog.messages[mname]
            m_item = QTreeWidgetItem([meta.name, f"ID {meta.msg_id}", f"{len(meta.fields)} fields"])
            m_item.setForeground(0, dim_brush)
            m_item.setForeground(1, type_brush)
            m_item.setForeground(2, type_brush)
            m_item.setData(0, ROLE_NODE_KIND, "message")
            root.addChild(m_item)
            self._dialect_msg_nodes[meta.name] = m_item

            for fmeta in meta.fields:
                fname = f"{fmeta.name}[0]" if (fmeta.array_length > 0 and fmeta.field_type != "char") else fmeta.name
                fp = f"{meta.name}.{fname}"
                f_item = QTreeWidgetItem([fname, fmeta.field_type, fmeta.unit])
                f_item.setForeground(0, dim_brush)
                f_item.setForeground(1, type_brush)
                f_item.setForeground(2, type_brush)
                f_item.setFont(1, self._mono_font)
                f_item.setData(0, ROLE_NODE_KIND, "field")
                f_item.setData(0, ROLE_FIELD_PATH, fp)
                f_item.setData(0, ROLE_FIELD_UNIT, fmeta.unit)
                m_item.addChild(f_item)

        root.setExpanded(True)

    def clear_live(self) -> None:
        for v_item in list(self._vehicle_nodes.values()):
            idx = self.tree.indexOfTopLevelItem(v_item)
            if idx >= 0:
                self.tree.takeTopLevelItem(idx)
        self._vehicle_nodes.clear()
        self._msg_nodes.clear()
        self._field_nodes.clear()
        self.summary_lbl.setText("0 active msgs")

    def refresh(self, vehicle_filter: tuple[int, int] | None = None) -> None:
        snapshot = self.store.get_snapshot(vehicle_filter=vehicle_filter)
        catalog = self.store.catalog

        # Remove vehicle nodes no longer in filter
        stale_v = [vk for vk in self._vehicle_nodes if vk not in snapshot]
        for vk in stale_v:
            v_item = self._vehicle_nodes.pop(vk)
            idx = self.tree.indexOfTopLevelItem(v_item)
            if idx >= 0:
                self.tree.takeTopLevelItem(idx)
            for mk in [k for k in self._msg_nodes if k[:2] == vk]:
                self._msg_nodes.pop(mk, None)
            for fk in [k for k in self._field_nodes if k[:2] == vk]:
                self._field_nodes.pop(fk, None)

        total_active_msgs = 0
        active_names: set[str] = set()
        needs_filter = False

        for vkey in sorted(snapshot.keys()):
            sysid, compid = vkey
            msgs = snapshot[vkey]
            total_active_msgs += len(msgs)

            v_item = self._vehicle_nodes.get(vkey)
            if v_item is None:
                v_item = QTreeWidgetItem([f"Vehicle {sysid}:{compid}", "", f"{len(msgs)} msgs"])
                v_item.setFont(0, self._bold_font)
                v_item.setForeground(0, QBrush(QColor("#38BDF8")))
                v_item.setData(0, ROLE_NODE_KIND, "vehicle")
                insert_idx = 0 if self._dialect_root is not None else self.tree.topLevelItemCount()
                self.tree.insertTopLevelItem(insert_idx, v_item)
                v_item.setExpanded(True)
                self._vehicle_nodes[vkey] = v_item
                needs_filter = True
            else:
                v_item.setText(2, f"{len(msgs)} msgs")

            for mname in sorted(msgs.keys()):
                rec: MessageRecord = msgs[mname]
                active_names.add(mname)
                mkey = (sysid, compid, mname)
                m_item = self._msg_nodes.get(mkey)
                rate_str = f"{rec.rate_hz:.1f} Hz" if rec.rate_hz >= 0.05 else "—"

                if m_item is None:
                    m_item = QTreeWidgetItem([mname, f"#{rec.count}", rate_str])
                    m_item.setFont(0, self._bold_font)
                    m_item.setForeground(0, QBrush(QColor("#F1F5F9")))
                    m_item.setForeground(2, QBrush(QColor("#22C55E")))
                    m_item.setData(0, ROLE_NODE_KIND, "message")
                    m_item.setToolTip(0, f"{mname} (ID {rec.msg_id})")
                    v_item.addChild(m_item)
                    self._msg_nodes[mkey] = m_item
                    needs_filter = True
                else:
                    m_item.setText(1, f"#{rec.count}")
                    m_item.setText(2, rate_str)
                    m_item.setForeground(
                        2,
                        QBrush(QColor("#22C55E") if rec.rate_hz >= 0.05 else QColor("#64748B")),
                    )

                for fname, fval in rec.fields.items():
                    fkey = (sysid, compid, mname, fname)
                    f_item = self._field_nodes.get(fkey)
                    val_str = self._format_value(mname, fname, fval)
                    unit = catalog.get_unit(f"{mname}.{fname}")

                    if f_item is None:
                        f_item = QTreeWidgetItem([fname, val_str, unit])
                        f_item.setFont(1, self._mono_font)
                        f_item.setForeground(0, QBrush(QColor("#CBD5E1")))
                        f_item.setForeground(1, QBrush(QColor("#F8FAFC")))
                        f_item.setForeground(2, QBrush(QColor("#64748B")))
                        f_item.setData(0, ROLE_NODE_KIND, "field")
                        f_item.setData(0, ROLE_FIELD_PATH, f"{mname}.{fname}")
                        f_item.setData(0, ROLE_FIELD_UNIT, unit)
                        f_item.setData(0, ROLE_SYSID, sysid)
                        f_item.setData(0, ROLE_COMPID, compid)
                        m_item.addChild(f_item)
                        self._field_nodes[fkey] = f_item
                        needs_filter = True
                    else:
                        f_item.setText(1, val_str)

        # Highlight active messages inside the full dialect browser if visible
        if self.show_all_cb.isChecked():
            self._ensure_dialect_branch()
            for mname, d_item in self._dialect_msg_nodes.items():
                if mname in active_names:
                    d_item.setForeground(0, QBrush(QColor("#22C55E")))
                else:
                    d_item.setForeground(0, QBrush(QColor("#94A3B8")))

        self.summary_lbl.setText(f"{total_active_msgs} active / {len(catalog.messages)} dialect")

        if needs_filter and self.search_edit.text().strip():
            self._apply_filter()

    def _format_value(self, msg_name: str, field_name: str, val: Any) -> str:
        if isinstance(val, float):
            if abs(val) >= 1000 or abs(val) < 0.001 and val != 0:
                return f"{val:.4g}"
            return f"{val:.4f}"
        if isinstance(val, int):
            decoded = self.store.catalog.format_enum_value(msg_name, field_name, val)
            return decoded if decoded else str(val)
        return str(val)

    def _apply_filter(self) -> None:
        query = self.search_edit.text().strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            if top is None:
                continue
            any_msg_visible = False
            for j in range(top.childCount()):
                m_item = top.child(j)
                if m_item is None:
                    continue
                m_text = m_item.text(0).lower()
                msg_match = (not query) or (query in m_text)
                any_field_visible = False
                for k in range(m_item.childCount()):
                    f_item = m_item.child(k)
                    if f_item is None:
                        continue
                    f_match = msg_match or (query in f_item.text(0).lower())
                    f_item.setHidden(not f_match)
                    if f_match:
                        any_field_visible = True
                show_msg = msg_match or any_field_visible
                m_item.setHidden(not show_msg)
                if show_msg:
                    any_msg_visible = True
                    if query and not msg_match:
                        m_item.setExpanded(True)
            top.setHidden(bool(query) and not any_msg_visible)
