"""Main application window with Always-on-Top support, dockable dashboard, and MAVLink Inspector."""

from __future__ import annotations

import base64
import ctypes
import sys
from typing import Any

from PySide6.QtCore import QByteArray, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
    QKeySequence,
    QScreen,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDockWidget,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSlider,
    QStatusBar,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mavlink_display import __app_name__, __version__
from mavlink_display.config import (
    AppSettings,
    ConnectionConfig,
    load_settings,
    save_settings,
)
from mavlink_display.mavlink.dialect import DialectCatalog
from mavlink_display.mavlink.receiver import MavlinkReceiver
from mavlink_display.mavlink.simulator import MavlinkSimulator
from mavlink_display.mavlink.store import SERIES_PALETTE, ChannelSpec, TelemetryStore
from mavlink_display.presets import PresetManager
from mavlink_display.ui.dialogs import (
    ConnectionDialog,
    PassthroughGuideDialog,
    PresetManagerDialog,
    WidgetConfigDialog,
)
from mavlink_display.ui.inspector import MavlinkInspectorWidget
from mavlink_display.ui.window_geometry import (
    ScreenBoundsGuard,
    apply_window_rect,
    capture_window_rect,
    clamp_widget_to_screen,
    fit_initial_window_geometry,
    is_left_mouse_down,
)
from mavlink_display.widgets import (
    WIDGET_REGISTRY,
    BaseTelemetryWidget,
    LinearGaugeWidget,
    TelemetryDockWidget,
    TelemetryTableWidget,
    TimeSeriesPlotWidget,
    ValueCardWidget,
    create_widget,
)
from mavlink_display.widgets.base import decode_field_mime

_AREA_MAP = {
    "left": Qt.DockWidgetArea.LeftDockWidgetArea,
    "right": Qt.DockWidgetArea.RightDockWidgetArea,
    "top": Qt.DockWidgetArea.TopDockWidgetArea,
    "bottom": Qt.DockWidgetArea.BottomDockWidgetArea,
}

_AREA_TO_NAME = {area: name for name, area in _AREA_MAP.items()}


def _area_to_name(area: Qt.DockWidgetArea, default: str = "right") -> str:
    return _AREA_TO_NAME.get(area, default)


class _EmptyDropOverlay(QWidget):
    """Shown only when the dashboard has zero widgets; accepts drag-and-drop."""

    field_dropped = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl = QLabel(
            "Dashboard is empty\n\n"
            "• Drag any field from the MAVLink Inspector and drop it here\n"
            "• Click '+ Add Widget' in the toolbar\n"
            "• Or select a Preset from the top dropdown"
        )
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet(
            "color: #64748B; font-size: 11pt; padding: 28px; "
            "border: 2px dashed #1E293B; border-radius: 10px;"
        )
        layout.addWidget(lbl)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if decode_field_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        data = decode_field_mime(event.mimeData())
        if data is not None:
            self.field_dropped.emit(str(data["field"]), str(data.get("unit", "")))
            event.acceptProposedAction()


class DashboardWorkspace(QMainWindow):
    """Inner QMainWindow hosting freely nestable, tabbable, splittable telemetry docks."""

    field_dropped_on_canvas = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Widget)
        self.setDockNestingEnabled(True)
        self.setDockOptions(
            QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.AnimatedDocks
        )
        self.setAcceptDrops(True)

        self._empty_overlay = _EmptyDropOverlay(self)
        self._empty_overlay.field_dropped.connect(self.field_dropped_on_canvas.emit)
        self.setCentralWidget(self._empty_overlay)

    def minimumSizeHint(self) -> QSize:
        # Cap propagated minimum size so multiple side-by-side docks never force MainWindow
        # wider or taller than the user's monitor.
        return QSize(260, 180)

    def set_empty_state(self, is_empty: bool) -> None:
        if is_empty:
            if self.centralWidget() is None:
                self._empty_overlay = _EmptyDropOverlay(self)
                self._empty_overlay.field_dropped.connect(self.field_dropped_on_canvas.emit)
                self.setCentralWidget(self._empty_overlay)
            self._empty_overlay.show()
        else:
            # Removing central widget lets dock widgets occupy 100% of the dashboard cleanly!
            cw = self.takeCentralWidget()
            if cw is not None:
                cw.hide()
                cw.setParent(None)
                cw.deleteLater()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if decode_field_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        data = decode_field_mime(event.mimeData())
        if data is not None:
            self.field_dropped_on_canvas.emit(str(data["field"]), str(data.get("unit", "")))
            event.acceptProposedAction()


class MainWindow(QMainWindow):
    """Top-level Always-on-Top MAVLink Telemetry Display application window."""

    def __init__(self, settings: AppSettings | None = None, preset_manager: PresetManager | None = None) -> None:
        super().__init__()
        self.settings = settings or load_settings()
        self.preset_manager = preset_manager or PresetManager()

        self.catalog = DialectCatalog(self.settings.connection.dialect)
        self.store = TelemetryStore(
            catalog=self.catalog,
            max_history_points=self.settings.max_history_points,
        )
        self.receiver = MavlinkReceiver(self.store, self)
        self.simulator = MavlinkSimulator(self.store, self)

        self.receiver.connection_changed.connect(self._on_connection_changed)
        self.receiver.error_occurred.connect(self._on_receiver_error)
        self.simulator.connection_changed.connect(self._on_connection_changed)

        self._docks: dict[str, TelemetryDockWidget] = {}
        self._active_vehicle: tuple[int, int] | None = None
        self._current_preset_name: str = self.settings.last_preset
        self._compact_mode: bool = False
        self._is_connected: bool = False
        self._known_vehicles: set[tuple[int, int]] = set()
        self._restoring_layout: bool = False
        self._pending_layout_restore: tuple[dict[str, Any], list[tuple[dict[str, Any], str]]] | None = None
        self._pending_maximize: bool = False
        self._connected_screens: set[int] = set()

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        if isinstance(self.settings.window_rect, dict):
            self._pending_maximize = bool(self.settings.window_rect.get("maximized", False))
            if not apply_window_rect(self, self.settings.window_rect, allow_maximize=False):
                fit_initial_window_geometry(self, 1280, 780)
        else:
            fit_initial_window_geometry(self, 1280, 780)

        # Build UI
        self._build_central_dashboard()
        self._build_inspector_dock()
        self._build_menus()
        self._build_toolbar()
        self._build_statusbar()

        # Guard main window & floating inspector against disappearing behind screen edges
        self._window_bounds_guard = ScreenBoundsGuard(
            self,
            live_drag_clamp=False,
            suppress_check=lambda: self._restoring_layout,
        )
        self._inspector_bounds_guard = ScreenBoundsGuard(
            self.inspector_dock,
            live_drag_clamp=True,
            preferred_point_provider=self._window_center_point,
            suppress_check=lambda: self._restoring_layout,
        )
        self.inspector_dock.topLevelChanged.connect(self._on_inspector_top_level_changed)
        self._connect_screen_signals()

        # Apply Always-on-Top and Opacity immediately
        self.set_always_on_top(self.settings.always_on_top, initial=True)
        self.set_opacity(self.settings.opacity)

        # Load last preset (or first available)
        self._refresh_preset_combo()
        presets = self.preset_manager.list_presets()
        if self.settings.last_preset in presets:
            self.load_preset(self.settings.last_preset)
        elif presets:
            self.load_preset(presets[0])

        # Decoupled UI update timers (keeps UI silky smooth even at 300+ Hz MAVLink streams)
        self._widget_timer = QTimer(self)
        self._widget_timer.timeout.connect(self._tick_widgets)
        self._widget_timer.start(max(16, int(1000 / max(1, self.settings.ui_refresh_hz))))

        self._inspector_timer = QTimer(self)
        self._inspector_timer.timeout.connect(self._tick_inspector)
        self._inspector_timer.start(max(50, int(1000 / max(1, self.settings.inspector_refresh_hz))))

    # ------------------------------------------------------------------
    # Window Construction
    # ------------------------------------------------------------------
    def _build_central_dashboard(self) -> None:
        self.dashboard = DashboardWorkspace(self)
        self.dashboard.field_dropped_on_canvas.connect(self._on_field_dropped_on_canvas)
        self.setCentralWidget(self.dashboard)

    def _build_inspector_dock(self) -> None:
        self.inspector = MavlinkInspectorWidget(
            self.store,
            existing_plots_provider=self._list_existing_plots,
            existing_tables_provider=self._list_existing_tables,
            parent=self,
        )
        self.inspector.add_plot_requested.connect(self._quick_add_plot)
        self.inspector.add_to_plot_requested.connect(self._append_to_existing_plot)
        self.inspector.add_card_requested.connect(self._quick_add_card)
        self.inspector.add_gauge_requested.connect(self._quick_add_gauge)
        self.inspector.add_table_requested.connect(self._quick_add_table)
        self.inspector.add_to_table_requested.connect(self._append_to_existing_table)

        self.inspector_dock = QDockWidget("MAVLink Inspector", self)
        self.inspector_dock.setObjectName("MavlinkInspectorDock")
        self.inspector_dock.setWidget(self.inspector)
        self.inspector_dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.inspector_dock.setMinimumWidth(240)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.inspector_dock)
        self.inspector_dock.setVisible(self.settings.inspector_visible)

    def _build_menus(self) -> None:
        mb = self.menuBar()

        # File
        m_file = mb.addMenu("&File")
        act_save = QAction("Save Preset", self)
        act_save.setShortcut(QKeySequence.StandardKey.Save)
        act_save.triggered.connect(self.save_current_preset)
        m_file.addAction(act_save)

        act_save_as = QAction("Save Preset As...", self)
        act_save_as.triggered.connect(self.save_preset_as)
        m_file.addAction(act_save_as)

        act_manage = QAction("Manage Presets...", self)
        act_manage.triggered.connect(self.open_preset_manager)
        m_file.addAction(act_manage)

        m_file.addSeparator()
        act_clear_data = QAction("Reset Telemetry Buffers", self)
        act_clear_data.triggered.connect(self._reset_telemetry_data)
        m_file.addAction(act_clear_data)

        m_file.addSeparator()
        act_exit = QAction("Exit", self)
        act_exit.triggered.connect(self.close)
        m_file.addAction(act_exit)

        # Connection
        m_conn = mb.addMenu("&Connection")
        act_cfg = QAction("Connection Settings...", self)
        act_cfg.triggered.connect(self.open_connection_dialog)
        m_conn.addAction(act_cfg)

        act_toggle = QAction("Connect / Disconnect", self)
        act_toggle.triggered.connect(self.toggle_connection)
        m_conn.addAction(act_toggle)

        act_sim = QAction("Start Built-in Simulator (Demo)", self)
        act_sim.triggered.connect(self.start_simulator_quick)
        m_conn.addAction(act_sim)

        # Widgets
        m_widgets = mb.addMenu("&Widgets")
        for wtype, cls in WIDGET_REGISTRY.items():
            act = QAction(f"Add {cls.display_type_name}", self)
            act.triggered.connect(lambda _=False, wt=wtype: self.add_new_widget_interactive(wt))
            m_widgets.addAction(act)
        m_widgets.addSeparator()
        act_clear_dash = QAction("Clear All Dashboard Widgets", self)
        act_clear_dash.triggered.connect(self.clear_dashboard_confirm)
        m_widgets.addAction(act_clear_dash)

        # View
        m_view = mb.addMenu("&View")
        self.act_pin = QAction("Always on Top (Stay Over QGC / MP)", self)
        self.act_pin.setCheckable(True)
        self.act_pin.setChecked(self.settings.always_on_top)
        self.act_pin.triggered.connect(lambda checked: self.set_always_on_top(checked))
        m_view.addAction(self.act_pin)

        self.act_inspector = self.inspector_dock.toggleViewAction()
        self.act_inspector.setText("MAVLink Inspector")
        self.act_inspector.setShortcut("Ctrl+I")
        m_view.addAction(self.act_inspector)

        self.act_compact = QAction("Compact HUD Mode", self)
        self.act_compact.setCheckable(True)
        self.act_compact.setShortcut("F11")
        self.act_compact.triggered.connect(self.set_compact_mode)
        m_view.addAction(self.act_compact)

        m_view.addSeparator()
        act_fit_screen = QAction("Bring All Windows On-Screen", self)
        act_fit_screen.triggered.connect(self.ensure_all_windows_on_screen)
        m_view.addAction(act_fit_screen)

        act_dock_all = QAction("Dock All Floating Panels", self)
        act_dock_all.triggered.connect(self.dock_all_floating_panels)
        m_view.addAction(act_dock_all)

        # Help
        m_help = mb.addMenu("&Help")
        act_guide = QAction("QGC & Mission Planner Passthrough Guide...", self)
        act_guide.triggered.connect(self.open_passthrough_guide)
        m_help.addAction(act_guide)

    def _build_toolbar(self) -> None:
        tb = QToolBar("Main Controls", self)
        tb.setObjectName("MainToolBar")
        tb.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
        self.main_toolbar = tb

        # Connection controls
        self.conn_btn = QToolButton()
        self.conn_btn.setText("Connect")
        self.conn_btn.setToolTip("Connect / Disconnect MAVLink stream")
        self.conn_btn.clicked.connect(self.toggle_connection)
        tb.addWidget(self.conn_btn)

        self.conn_cfg_btn = QToolButton()
        self.conn_cfg_btn.setText(self.settings.connection.display_label())
        self.conn_cfg_btn.setToolTip("Configure UDP / TCP / Serial / Simulator connection")
        self.conn_cfg_btn.clicked.connect(self.open_connection_dialog)
        tb.addWidget(self.conn_cfg_btn)

        self.sim_btn = QToolButton()
        self.sim_btn.setText("Sim")
        self.sim_btn.setToolTip("Start built-in MAVLink drone simulator for testing & layout customization")
        self.sim_btn.clicked.connect(self.start_simulator_quick)
        tb.addWidget(self.sim_btn)

        tb.addSeparator()

        # Vehicle filter
        self.vehicle_combo = QComboBox()
        self.vehicle_combo.setMinimumWidth(78)
        self.vehicle_combo.setToolTip("Filter by Vehicle (SysID:CompID)")
        self.vehicle_combo.addItem("All Veh", None)
        self.vehicle_combo.currentIndexChanged.connect(self._on_vehicle_filter_changed)
        tb.addWidget(self.vehicle_combo)

        tb.addSeparator()

        # Presets
        self.preset_combo = QComboBox()
        self.preset_combo.setMinimumWidth(140)
        self.preset_combo.setToolTip("Switch Dashboard Preset")
        self.preset_combo.activated.connect(self._on_preset_selected)
        tb.addWidget(self.preset_combo)

        btn_save = QToolButton()
        btn_save.setText("Save")
        btn_save.setToolTip("Save current layout & widgets to active preset (Ctrl+S)")
        btn_save.clicked.connect(self.save_current_preset)
        tb.addWidget(btn_save)

        btn_save_as = QToolButton()
        btn_save_as.setText("Save As")
        btn_save_as.setToolTip("Save layout as a new preset")
        btn_save_as.clicked.connect(self.save_preset_as)
        tb.addWidget(btn_save_as)

        tb.addSeparator()

        # Add Widget dropdown button
        self.add_widget_btn = QToolButton()
        self.add_widget_btn.setText("+ Widget")
        self.add_widget_btn.setToolTip("Add a new telemetry widget to the dashboard")
        self.add_widget_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        add_menu = QMenu(self)
        for wtype, cls in WIDGET_REGISTRY.items():
            act = QAction(cls.display_type_name, self)
            act.triggered.connect(lambda _=False, wt=wtype: self.add_new_widget_interactive(wt))
            add_menu.addAction(act)
        self.add_widget_btn.setMenu(add_menu)
        tb.addWidget(self.add_widget_btn)

        # Inspector toggle
        self.inspector_btn = QToolButton()
        self.inspector_btn.setText("Inspector")
        self.inspector_btn.setCheckable(True)
        self.inspector_btn.setChecked(self.settings.inspector_visible)
        self.inspector_btn.setToolTip("Toggle MAVLink Inspector panel (Ctrl+I)")
        self.inspector_btn.toggled.connect(self.inspector_dock.setVisible)
        self.inspector_dock.visibilityChanged.connect(self._sync_inspector_btn)
        tb.addWidget(self.inspector_btn)

        tb.addSeparator()

        # Always-on-Top Pin button
        self.pin_btn = QToolButton()
        self.pin_btn.setText("On Top")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(self.settings.always_on_top)
        self.pin_btn.setToolTip(
            "Always on Top: keeps MavLinkDisplay visible above QGroundControl / Mission Planner\n"
            "until minimized, so you can change flight modes without losing telemetry."
        )
        self.pin_btn.toggled.connect(lambda checked: self.set_always_on_top(checked))
        tb.addWidget(self.pin_btn)

        # Opacity slider
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(45, 100)
        self.opacity_slider.setValue(int(self.settings.opacity * 100))
        self.opacity_slider.setFixedWidth(58)
        self.opacity_slider.setToolTip("Window opacity (45%–100%)")
        self.opacity_slider.valueChanged.connect(lambda v: self.set_opacity(v / 100.0))
        tb.addWidget(self.opacity_slider)

        # Compact mode button
        self.compact_btn = QToolButton()
        self.compact_btn.setText("HUD")
        self.compact_btn.setCheckable(True)
        self.compact_btn.setToolTip("Toggle Compact HUD Mode (F11)")
        self.compact_btn.toggled.connect(self.set_compact_mode)
        tb.addWidget(self.compact_btn)

        # Passthrough Setup Guide button
        guide_btn = QToolButton()
        guide_btn.setText("?")
        guide_btn.setToolTip("Setup Guide: Configure MAVLink Passthrough in QGC / Mission Planner")
        guide_btn.clicked.connect(self.open_passthrough_guide)
        tb.addWidget(guide_btn)

    def _build_statusbar(self) -> None:
        sb = QStatusBar(self)
        self.setStatusBar(sb)

        self.sb_link = QLabel("● Disconnected")
        self.sb_link.setStyleSheet("color: #94A3B8; font-weight: 600; padding-right: 12px;")
        sb.addWidget(self.sb_link)

        self.sb_rate = QLabel("0.0 msg/s  |  0 pkts")
        self.sb_rate.setStyleSheet("color: #94A3B8; font-family: Consolas, monospace; padding-right: 12px;")
        sb.addWidget(self.sb_rate)

        self.sb_mode = QLabel("")
        self.sb_mode.setStyleSheet("color: #38BDF8; font-weight: 600;")
        sb.addWidget(self.sb_mode)

        self.sb_pin = QLabel("PINNED ON TOP")
        self.sb_pin.setStyleSheet("color: #22C55E; font-weight: 600; padding-right: 6px;")
        sb.addPermanentWidget(self.sb_pin)

    # ------------------------------------------------------------------
    # Always-on-Top & Companion Window Behavior
    # ------------------------------------------------------------------
    def set_always_on_top(self, enabled: bool, initial: bool = False) -> None:
        self.settings.always_on_top = bool(enabled)

        self.pin_btn.blockSignals(True)
        self.pin_btn.setChecked(enabled)
        self.pin_btn.blockSignals(False)

        self.act_pin.blockSignals(True)
        self.act_pin.setChecked(enabled)
        self.act_pin.blockSignals(False)

        self.sb_pin.setText("PINNED ON TOP" if enabled else "Normal Window")
        self.sb_pin.setStyleSheet(
            "color: #22C55E; font-weight: 600; padding-right: 6px;"
            if enabled
            else "color: #64748B; padding-right: 6px;"
        )

        # Keep Qt flag synchronized
        if initial:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
            return

        # On Windows, use SetWindowPos so toggling topmost never flickers or destroys window state
        if sys.platform == "win32" and self.isVisible():
            try:
                HWND_TOPMOST = -1
                HWND_NOTOPMOST = -2
                SWP_NOMOVE = 0x0002
                SWP_NOSIZE = 0x0001
                SWP_NOACTIVATE = 0x0010
                target_z = HWND_TOPMOST if enabled else HWND_NOTOPMOST
                targets: list[QWidget] = [self]
                for dock in [*self._docks.values(), self.inspector_dock]:
                    if dock.isFloating() and dock.isVisible():
                        targets.append(dock)
                for w in targets:
                    ctypes.windll.user32.SetWindowPos(
                        int(w.winId()),
                        target_z,
                        0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                    )
            except Exception:
                self._apply_qt_topmost_fallback(enabled)
        else:
            self._apply_qt_topmost_fallback(enabled)

    def _apply_qt_topmost_fallback(self, enabled: bool) -> None:
        was_visible = self.isVisible()
        was_maximized = self.isMaximized()
        frame_pos = self.frameGeometry().topLeft()
        client_size = self.size()

        floating_snapshots: list[tuple[QDockWidget, QPoint, Any]] = []
        for dock in [*self._docks.values(), self.inspector_dock]:
            if dock.isFloating() and dock.isVisible():
                floating_snapshots.append((dock, dock.frameGeometry().topLeft(), dock.size()))

        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        if was_visible:
            if was_maximized:
                self.showMaximized()
            else:
                self.resize(client_size)
                self.move(frame_pos)
                self.show()
            for dock, dpos, dsize in floating_snapshots:
                if dock.isFloating():
                    dock.resize(dsize)
                    dock.move(dpos)
                    dock.show()
                    dock.raise_()
            QTimer.singleShot(0, self.ensure_all_windows_on_screen)

    def _window_center_point(self) -> QPoint | None:
        if self.isVisible():
            return self.frameGeometry().center()
        return None

    def _connect_screen_signals(self) -> None:
        gui_app = QGuiApplication.instance()
        if gui_app is None:
            return
        for scr in gui_app.screens():
            self._watch_screen(scr)
        gui_app.screenAdded.connect(self._on_screen_added)
        gui_app.screenRemoved.connect(self._on_screen_removed)
        gui_app.primaryScreenChanged.connect(self._on_primary_screen_changed)

    def _watch_screen(self, screen: QScreen | None) -> None:
        if screen is None:
            return
        sid = id(screen)
        if sid in self._connected_screens:
            return
        self._connected_screens.add(sid)
        screen.availableGeometryChanged.connect(lambda _rect: QTimer.singleShot(0, self.ensure_all_windows_on_screen))

    def _on_screen_added(self, screen: QScreen) -> None:
        self._watch_screen(screen)

    def _on_screen_removed(self, screen: QScreen) -> None:
        self._connected_screens.discard(id(screen))
        QTimer.singleShot(0, self.ensure_all_windows_on_screen)

    def _on_primary_screen_changed(self, screen: QScreen | None) -> None:
        self._watch_screen(screen)
        QTimer.singleShot(0, self.ensure_all_windows_on_screen)

    def _on_inspector_top_level_changed(self, floating: bool) -> None:
        if floating and not self._restoring_layout:
            QTimer.singleShot(0, self._ensure_inspector_on_screen)

    def _ensure_inspector_on_screen(self) -> None:
        if not self.inspector_dock.isFloating() or not self.inspector_dock.isVisible():
            return
        if self._restoring_layout or is_left_mouse_down() or QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return
        if self.inspector_dock.width() < 240 or self.inspector_dock.height() < 200:
            self.inspector_dock.resize(max(self.inspector_dock.width(), 320), max(self.inspector_dock.height(), 420))
        clamp_widget_to_screen(self.inspector_dock, preferred_point=self._window_center_point())

    def ensure_all_windows_on_screen(self) -> None:
        """Ensure MainWindow, floating Inspector, and all floating telemetry docks stay on-screen."""
        if self.isVisible():
            clamp_widget_to_screen(self)
        pref = self._window_center_point()
        if self.inspector_dock.isFloating() and self.inspector_dock.isVisible():
            clamp_widget_to_screen(self.inspector_dock, preferred_point=pref)
        for dock in self._docks.values():
            if dock.isFloating() and dock.isVisible():
                clamp_widget_to_screen(dock, preferred_point=pref)

    def dock_all_floating_panels(self) -> None:
        """Re-dock all floating telemetry panels and the Inspector back into the main window."""
        if self.inspector_dock.isFloating():
            self.inspector_dock.setFloating(False)
        for dock in self._docks.values():
            if dock.isFloating():
                dock.setFloating(False)
            if dock.isHidden():
                dock.show()
        QTimer.singleShot(0, self.ensure_all_windows_on_screen)

    def set_opacity(self, opacity: float) -> None:
        clamped = max(0.45, min(1.0, float(opacity)))
        self.settings.opacity = clamped
        self.setWindowOpacity(clamped)
        self.opacity_slider.blockSignals(True)
        self.opacity_slider.setValue(int(round(clamped * 100)))
        self.opacity_slider.blockSignals(False)

    def set_compact_mode(self, compact: bool) -> None:
        self._compact_mode = bool(compact)
        self.menuBar().setVisible(not compact)
        self.statusBar().setVisible(not compact)
        if compact:
            self.inspector_dock.hide()
        for dock in self._docks.values():
            dock.set_compact_header(compact)

        self.compact_btn.blockSignals(True)
        self.compact_btn.setChecked(compact)
        self.compact_btn.blockSignals(False)
        self.act_compact.blockSignals(True)
        self.act_compact.setChecked(compact)
        self.act_compact.blockSignals(False)

    def _sync_inspector_btn(self, visible: bool) -> None:
        self.settings.inspector_visible = visible
        self.inspector_btn.blockSignals(True)
        self.inspector_btn.setChecked(visible)
        self.inspector_btn.blockSignals(False)

    # ------------------------------------------------------------------
    # MAVLink Connection & Simulator Lifecycle
    # ------------------------------------------------------------------
    def open_connection_dialog(self) -> None:
        dlg = ConnectionDialog(self.settings.connection, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_cfg = dlg.get_config()
            dialect_changed = new_cfg.dialect != self.settings.connection.dialect
            self.settings.connection = new_cfg
            self.conn_cfg_btn.setText(new_cfg.display_label())
            if dialect_changed:
                self.catalog = DialectCatalog(new_cfg.dialect)
                self.store.set_catalog(self.catalog)
                self.inspector.clear_live()
            save_settings(self.settings)
            self.connect_active_source()

    def toggle_connection(self) -> None:
        if self._is_connected or self.receiver.is_running or self.simulator.is_running:
            self.disconnect_all()
        else:
            self.connect_active_source()

    def connect_active_source(self) -> None:
        self.disconnect_all()
        cfg = self.settings.connection
        self.conn_cfg_btn.setText(cfg.display_label())
        if cfg.mode == "simulator":
            self.simulator.start()
        else:
            self.receiver.start(cfg)

    def start_simulator_quick(self) -> None:
        self.disconnect_all()
        self.settings.connection.mode = "simulator"
        self.conn_cfg_btn.setText(self.settings.connection.display_label())
        self.simulator.start()

    def disconnect_all(self) -> None:
        self.receiver.stop()
        self.simulator.stop()

    def _on_connection_changed(self, connected: bool, status_msg: str) -> None:
        self._is_connected = connected
        self.conn_btn.setText("Disconnect" if connected else "Connect")
        if connected:
            self.sb_link.setText(f"● {status_msg}")
            self.sb_link.setStyleSheet("color: #22C55E; font-weight: 600; padding-right: 12px;")
        else:
            self.sb_link.setText(f"● {status_msg}")
            self.sb_link.setStyleSheet("color: #94A3B8; font-weight: 600; padding-right: 12px;")

    def _on_receiver_error(self, err: str) -> None:
        self.sb_link.setText(f"● Error")
        self.sb_link.setStyleSheet("color: #EF4444; font-weight: 600; padding-right: 12px;")
        QMessageBox.warning(self, "MAVLink Connection Error", err)

    def _reset_telemetry_data(self) -> None:
        self.store.reset()
        self.inspector.clear_live()
        self._known_vehicles.clear()
        self.vehicle_combo.clear()
        self.vehicle_combo.addItem("All Veh", None)
        self._active_vehicle = None

    def _on_vehicle_filter_changed(self) -> None:
        self._active_vehicle = self.vehicle_combo.currentData()

    def open_passthrough_guide(self) -> None:
        dlg = PassthroughGuideDialog(port=self.settings.connection.port, parent=self)
        dlg.exec()

    # ------------------------------------------------------------------
    # Dashboard Widget Management
    # ------------------------------------------------------------------
    def _list_existing_plots(self) -> list[tuple[str, str]]:
        return [
            (wid, dock.telemetry_widget.title)
            for wid, dock in self._docks.items()
            if isinstance(dock.telemetry_widget, TimeSeriesPlotWidget)
        ]

    def _list_existing_tables(self) -> list[tuple[str, str]]:
        return [
            (wid, dock.telemetry_widget.title)
            for wid, dock in self._docks.items()
            if isinstance(dock.telemetry_widget, TelemetryTableWidget)
        ]

    def add_telemetry_widget(
        self,
        widget: BaseTelemetryWidget,
        dock_area: Qt.DockWidgetArea = Qt.DockWidgetArea.RightDockWidgetArea,
        split_with: str | None = None,
        split_orientation: str = "horizontal",
        tab_with: str | None = None,
        show_immediately: bool = True,
    ) -> TelemetryDockWidget:
        if not self._docks:
            self.dashboard.set_empty_state(False)

        dock = TelemetryDockWidget(
            widget,
            self.dashboard,
            suppress_bounds_check=lambda: self._restoring_layout,
        )
        dock.set_compact_header(self._compact_mode)
        dock.configure_requested.connect(self._configure_dock)
        dock.remove_requested.connect(self._remove_dock)

        self._docks[widget.widget_id] = dock

        if tab_with and tab_with in self._docks:
            self.dashboard.tabifyDockWidget(self._docks[tab_with], dock)
        elif split_with and split_with in self._docks:
            orient = (
                Qt.Orientation.Vertical
                if split_orientation.lower() == "vertical"
                else Qt.Orientation.Horizontal
            )
            self.dashboard.splitDockWidget(self._docks[split_with], dock, orient)
        else:
            self.dashboard.addDockWidget(dock_area, dock)

        if show_immediately:
            dock.show()
            if not self._restoring_layout:
                QTimer.singleShot(0, self.ensure_all_windows_on_screen)
        return dock

    def add_new_widget_interactive(self, widget_type: str) -> None:
        widget = create_widget(widget_type)
        dlg = WidgetConfigDialog(widget, self.store, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            widget.apply_config(dlg.get_updated_config())
            self.add_telemetry_widget(widget)

    def _configure_dock(self, dock: TelemetryDockWidget) -> None:
        dlg = WidgetConfigDialog(dock.telemetry_widget, self.store, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dock.telemetry_widget.apply_config(dlg.get_updated_config())

    def _dispose_dock(self, dock: TelemetryDockWidget) -> None:
        """Immediately detach a dock so Qt's restoreState never collides with pending-delete objectNames."""
        dock.hide()
        self.dashboard.removeDockWidget(dock)
        dock.setObjectName("")
        dock.setParent(None)
        dock.deleteLater()

    def _remove_dock(self, dock: TelemetryDockWidget) -> None:
        wid = dock.telemetry_widget.widget_id
        self._docks.pop(wid, None)
        self._dispose_dock(dock)
        if not self._docks:
            self.dashboard.set_empty_state(True)

    def clear_dashboard(self) -> None:
        self._pending_layout_restore = None
        for dock in list(self._docks.values()):
            self._dispose_dock(dock)
        self._docks.clear()
        self.dashboard.set_empty_state(True)

    def clear_dashboard_confirm(self) -> None:
        if not self._docks:
            return
        reply = QMessageBox.question(
            self,
            "Clear Dashboard",
            "Remove all widgets from the current dashboard?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.clear_dashboard()

    # Quick-add handlers from Inspector & Canvas Drag-and-Drop
    def _on_field_dropped_on_canvas(self, field_path: str, unit: str) -> None:
        self._quick_add_plot(field_path, unit)

    def _quick_add_plot(self, field_path: str, unit: str) -> None:
        short = field_path.split(".", 1)[-1] if "." in field_path else field_path
        w = TimeSeriesPlotWidget(title=f"Plot: {short}")
        w.add_dropped_field(field_path, unit)
        self.add_telemetry_widget(w, Qt.DockWidgetArea.RightDockWidgetArea)

    def _append_to_existing_plot(self, plot_id: str, field_path: str, unit: str) -> None:
        dock = self._docks.get(plot_id)
        if dock and isinstance(dock.telemetry_widget, TimeSeriesPlotWidget):
            dock.telemetry_widget.add_dropped_field(field_path, unit)

    def _quick_add_card(self, field_path: str, unit: str) -> None:
        short = field_path.split(".", 1)[-1] if "." in field_path else field_path
        w = ValueCardWidget(title=short)
        w.add_dropped_field(field_path, unit)
        self.add_telemetry_widget(w, Qt.DockWidgetArea.TopDockWidgetArea)

    def _quick_add_gauge(self, field_path: str, unit: str) -> None:
        short = field_path.split(".", 1)[-1] if "." in field_path else field_path
        w = LinearGaugeWidget(title=short)
        w.add_dropped_field(field_path, unit)
        self.add_telemetry_widget(w, Qt.DockWidgetArea.BottomDockWidgetArea)

    def _quick_add_table(self, field_path: str, unit: str) -> None:
        w = TelemetryTableWidget(title="Custom Telemetry")
        w.add_dropped_field(field_path, unit)
        self.add_telemetry_widget(w, Qt.DockWidgetArea.RightDockWidgetArea)

    def _append_to_existing_table(self, table_id: str, field_path: str, unit: str) -> None:
        dock = self._docks.get(table_id)
        if dock and isinstance(dock.telemetry_widget, TelemetryTableWidget):
            dock.telemetry_widget.add_dropped_field(field_path, unit)

    # ------------------------------------------------------------------
    # Presets Save / Load / Quick-Switch
    # ------------------------------------------------------------------
    def _refresh_preset_combo(self) -> None:
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        for name in self.preset_manager.list_presets():
            self.preset_combo.addItem(name)
        idx = self.preset_combo.findText(self._current_preset_name)
        if idx >= 0:
            self.preset_combo.setCurrentIndex(idx)
        self.preset_combo.blockSignals(False)

    def _on_preset_selected(self, index: int) -> None:
        name = self.preset_combo.itemText(index)
        if name:
            self.load_preset(name)

    def serialize_current_preset(self, name: str) -> dict[str, Any]:
        widgets_cfg: list[dict[str, Any]] = []
        for dock in self._docks.values():
            cfg = dock.telemetry_widget.get_config()
            area = self.dashboard.dockWidgetArea(dock)
            cfg["dock_area"] = _area_to_name(area, default="right")
            is_floating = bool(dock.isFloating())
            cfg["floating"] = is_floating
            cfg["visible"] = bool(not dock.isHidden())
            if is_floating:
                fg = dock.frameGeometry()
                pos = fg.topLeft() if fg.isValid() else dock.pos()
                cfg["floating_geometry"] = [
                    int(pos.x()),
                    int(pos.y()),
                    int(max(1, dock.width())),
                    int(max(1, dock.height())),
                ]
            else:
                cfg["dock_size"] = [
                    int(max(1, dock.width())),
                    int(max(1, dock.height())),
                ]
                tab_peers = [
                    peer.objectName()
                    for peer in self.dashboard.tabifiedDockWidgets(dock)
                    if peer is not dock and peer.objectName()
                ]
                if tab_peers:
                    cfg["tab_peers"] = tab_peers
            widgets_cfg.append(cfg)

        insp_area = _area_to_name(self.dockWidgetArea(self.inspector_dock), default="left")
        insp_floating = bool(self.inspector_dock.isFloating())
        inspector_cfg: dict[str, Any] = {
            "visible": bool(not self.inspector_dock.isHidden()),
            "area": insp_area,
            "floating": insp_floating,
        }
        if insp_floating:
            ifg = self.inspector_dock.frameGeometry()
            ipos = ifg.topLeft() if ifg.isValid() else self.inspector_dock.pos()
            inspector_cfg["floating_geometry"] = [
                int(ipos.x()),
                int(ipos.y()),
                int(max(1, self.inspector_dock.width())),
                int(max(1, self.inspector_dock.height())),
            ]
        else:
            inspector_cfg["width"] = int(max(1, self.inspector_dock.width()))

        dash_state = base64.b64encode(bytes(self.dashboard.saveState())).decode("ascii")
        win_geom = base64.b64encode(bytes(self.saveGeometry())).decode("ascii")
        main_state = base64.b64encode(bytes(self.saveState())).decode("ascii")

        return {
            "version": 2,
            "name": name,
            "always_on_top": bool(self.settings.always_on_top),
            "opacity": float(self.settings.opacity),
            "compact_mode": bool(self._compact_mode),
            "window": capture_window_rect(self),
            "window_geometry": win_geom,
            "main_window_state": main_state,
            "inspector": inspector_cfg,
            "widgets": widgets_cfg,
            "dashboard_qt_state": dash_state,
        }

    def _apply_window_and_inspector_state(
        self,
        data: dict[str, Any],
        *,
        allow_maximize: bool,
    ) -> None:
        # 1. Outer MainWindow state (toolbar + Inspector dock) FIRST so hiding Inspector
        #    cannot block shrinking MainWindow to the preset's saved geometry.
        main_state_b64 = data.get("main_window_state")
        if isinstance(main_state_b64, str) and main_state_b64:
            try:
                self.restoreState(QByteArray(base64.b64decode(main_state_b64)))
            except Exception:
                pass

        insp_cfg = data.get("inspector")
        if isinstance(insp_cfg, dict):
            want_floating = bool(insp_cfg.get("floating", False))
            want_visible = bool(insp_cfg.get("visible", True))
            area = _AREA_MAP.get(str(insp_cfg.get("area", "left")).lower(), Qt.DockWidgetArea.LeftDockWidgetArea)
            if want_floating:
                if not self.inspector_dock.isFloating():
                    self.inspector_dock.setFloating(True)
                fgeom = insp_cfg.get("floating_geometry")
                if isinstance(fgeom, (list, tuple)) and len(fgeom) == 4:
                    apply_window_rect(
                        self.inspector_dock,
                        {
                            "x": int(fgeom[0]),
                            "y": int(fgeom[1]),
                            "width": int(fgeom[2]),
                            "height": int(fgeom[3]),
                            "maximized": False,
                        },
                        allow_maximize=False,
                    )
            else:
                if self.inspector_dock.isFloating():
                    self.inspector_dock.setFloating(False)
                if self.dockWidgetArea(self.inspector_dock) != area:
                    self.addDockWidget(area, self.inspector_dock)
                width = insp_cfg.get("width")
                if isinstance(width, (int, float)) and width >= 180:
                    self.resizeDocks([self.inspector_dock], [int(width)], Qt.Orientation.Horizontal)

            self.inspector_dock.setVisible(want_visible)
            self._sync_inspector_btn(want_visible)
            if want_floating and want_visible:
                fgeom = insp_cfg.get("floating_geometry")
                if isinstance(fgeom, (list, tuple)) and len(fgeom) == 4:
                    apply_window_rect(
                        self.inspector_dock,
                        {
                            "x": int(fgeom[0]),
                            "y": int(fgeom[1]),
                            "width": int(fgeom[2]),
                            "height": int(fgeom[3]),
                            "maximized": False,
                        },
                        allow_maximize=False,
                    )
                else:
                    clamp_widget_to_screen(self.inspector_dock, preferred_point=self._window_center_point())
        elif self.inspector_dock.isFloating() and self.inspector_dock.isVisible():
            clamp_widget_to_screen(self.inspector_dock, preferred_point=self._window_center_point())

        if "compact_mode" in data:
            self.set_compact_mode(bool(data["compact_mode"]))

        if self.layout() is not None:
            self.layout().activate()

        # 2. MainWindow geometry (prefer explicit portable rect; fallback to Qt saveGeometry)
        win_rect = data.get("window")
        restored_win = False
        if isinstance(win_rect, dict):
            if not allow_maximize and win_rect.get("maximized"):
                self._pending_maximize = True
            else:
                self._pending_maximize = False
            restored_win = apply_window_rect(self, win_rect, allow_maximize=allow_maximize)
        if not restored_win:
            win_geom_b64 = data.get("window_geometry")
            if isinstance(win_geom_b64, str) and win_geom_b64:
                try:
                    self.restoreGeometry(QByteArray(base64.b64decode(win_geom_b64)))
                    clamp_widget_to_screen(self)
                except Exception:
                    pass

    def _apply_dashboard_layout(
        self,
        data: dict[str, Any],
        dock_entries: list[tuple[dict[str, Any], TelemetryDockWidget]],
    ) -> None:
        self.dashboard.setUpdatesEnabled(False)
        try:
            restored_qt_state = False
            dash_state_b64 = data.get("dashboard_qt_state")
            if isinstance(dash_state_b64, str) and dash_state_b64:
                try:
                    restored_qt_state = bool(
                        self.dashboard.restoreState(QByteArray(base64.b64decode(dash_state_b64)))
                    )
                except Exception:
                    restored_qt_state = False

            # Fallback tabification and sizing when dashboard_qt_state is absent or incompatible
            if not restored_qt_state:
                tabified_pairs: set[tuple[str, str]] = set()
                horiz_docks: list[QDockWidget] = []
                horiz_sizes: list[int] = []
                vert_docks: list[QDockWidget] = []
                vert_sizes: list[int] = []

                for wcfg, dock in dock_entries:
                    wid = dock.telemetry_widget.widget_id
                    peers = wcfg.get("tab_peers")
                    if isinstance(peers, list):
                        for peer_id in peers:
                            peer_dock = self._docks.get(str(peer_id))
                            if peer_dock is not None and peer_dock is not dock:
                                pair = (min(wid, str(peer_id)), max(wid, str(peer_id)))
                                if pair not in tabified_pairs:
                                    tabified_pairs.add(pair)
                                    self.dashboard.tabifyDockWidget(peer_dock, dock)
                    dsize = wcfg.get("dock_size")
                    if isinstance(dsize, (list, tuple)) and len(dsize) == 2 and not wcfg.get("floating", False):
                        dw, dh = int(dsize[0]), int(dsize[1])
                        if dw > 0:
                            horiz_docks.append(dock)
                            horiz_sizes.append(dw)
                        if dh > 0:
                            vert_docks.append(dock)
                            vert_sizes.append(dh)

                if horiz_docks:
                    self.dashboard.resizeDocks(horiz_docks, horiz_sizes, Qt.Orientation.Horizontal)
                if vert_docks:
                    self.dashboard.resizeDocks(vert_docks, vert_sizes, Qt.Orientation.Vertical)

            # Explicitly enforce floating state, screen-clamped floating geometry, and visibility
            for wcfg, dock in dock_entries:
                want_floating = bool(wcfg["floating"]) if "floating" in wcfg else bool(dock.isFloating())
                want_visible = bool(wcfg.get("visible", True))
                fgeom = wcfg.get("floating_geometry")

                if want_floating:
                    if not dock.isFloating():
                        dock.setFloating(True)
                    if isinstance(fgeom, (list, tuple)) and len(fgeom) == 4:
                        apply_window_rect(
                            dock,
                            {
                                "x": int(fgeom[0]),
                                "y": int(fgeom[1]),
                                "width": int(fgeom[2]),
                                "height": int(fgeom[3]),
                                "maximized": False,
                            },
                            allow_maximize=False,
                        )
                    else:
                        dock.ensure_on_screen()
                else:
                    if dock.isFloating():
                        dock.setFloating(False)

                if bool(not dock.isHidden()) != want_visible:
                    dock.setVisible(want_visible)

                # Re-apply clamped floating geometry after show() so OS window placement cannot drift
                if want_floating and want_visible:
                    if isinstance(fgeom, (list, tuple)) and len(fgeom) == 4:
                        apply_window_rect(
                            dock,
                            {
                                "x": int(fgeom[0]),
                                "y": int(fgeom[1]),
                                "width": int(fgeom[2]),
                                "height": int(fgeom[3]),
                                "maximized": False,
                            },
                            allow_maximize=False,
                        )
                    else:
                        dock.ensure_on_screen()
        finally:
            self.dashboard.setUpdatesEnabled(True)

    def _finalize_layout_after_show(
        self,
        data: dict[str, Any],
        entry_specs: list[tuple[dict[str, Any], str]],
    ) -> None:
        self._restoring_layout = True
        try:
            self._apply_window_and_inspector_state(data, allow_maximize=True)
            if self.layout() is not None:
                self.layout().activate()
            dock_entries = [
                (wcfg, self._docks[wid])
                for wcfg, wid in entry_specs
                if wid in self._docks
            ]
            if dock_entries:
                self._apply_dashboard_layout(data, dock_entries)
        finally:
            self._restoring_layout = False
        self.ensure_all_windows_on_screen()

    def load_preset(self, name: str) -> None:
        try:
            data = self.preset_manager.load_preset(name)
        except Exception as exc:
            QMessageBox.warning(self, "Load Preset Failed", str(exc))
            return

        self._restoring_layout = True
        created_entries: list[tuple[dict[str, Any], TelemetryDockWidget]] = []
        try:
            # Clear old docks FIRST so their minimum sizes cannot block restoring MainWindow geometry
            self.clear_dashboard()

            if "always_on_top" in data:
                self.set_always_on_top(bool(data["always_on_top"]), initial=not self.isVisible())
            if "opacity" in data:
                self.set_opacity(float(data["opacity"]))

            # Restore outer window & inspector geometry BEFORE building new docks so dashboard has its target size
            self._apply_window_and_inspector_state(data, allow_maximize=self.isVisible())
            if self.isVisible() and self.layout() is not None:
                self.layout().activate()

            raw_widgets = data.get("widgets", [])
            for wcfg in raw_widgets:
                if not isinstance(wcfg, dict) or "type" not in wcfg:
                    continue
                try:
                    widget = create_widget(
                        wcfg["type"],
                        widget_id=wcfg.get("id"),
                        title=wcfg.get("title"),
                    )
                    widget.apply_config(wcfg)
                    area = _AREA_MAP.get(
                        str(wcfg.get("dock_area", "right")).lower(),
                        Qt.DockWidgetArea.RightDockWidgetArea,
                    )
                    dock = self.add_telemetry_widget(
                        widget,
                        dock_area=area,
                        split_with=wcfg.get("split_with"),
                        split_orientation=str(wcfg.get("split_orientation", "horizontal")),
                        tab_with=wcfg.get("tab_with"),
                        show_immediately=False,
                    )
                    created_entries.append((wcfg, dock))
                except Exception:
                    continue

            if created_entries:
                self._apply_dashboard_layout(data, created_entries)

            if not self.isVisible():
                self._pending_layout_restore = (
                    data,
                    [(wcfg, dock.telemetry_widget.widget_id) for wcfg, dock in created_entries],
                )
            else:
                self._pending_layout_restore = None
        finally:
            self._restoring_layout = False

        self._current_preset_name = name
        self.settings.last_preset = name
        self._refresh_preset_combo()
        save_settings(self.settings)

        if self.isVisible():
            QTimer.singleShot(0, self.ensure_all_windows_on_screen)

    def save_current_preset(self) -> None:
        name = self._current_preset_name.strip()
        if not name:
            self.save_preset_as()
            return
        payload = self.serialize_current_preset(name)
        self.preset_manager.save_preset(name, payload)
        self._refresh_preset_combo()
        self.statusBar().showMessage(f"Saved preset '{name}'", 3000)

    def save_preset_as(self) -> None:
        name, ok = QInputDialog.getText(
            self,
            "Save Preset As",
            "Preset name:",
            text=self._current_preset_name or "My Custom Preset",
        )
        if not ok or not name.strip():
            return
        clean = name.strip()
        payload = self.serialize_current_preset(clean)
        self.preset_manager.save_preset(clean, payload)
        self._current_preset_name = clean
        self.settings.last_preset = clean
        self._refresh_preset_combo()
        save_settings(self.settings)
        self.statusBar().showMessage(f"Saved preset '{clean}'", 3000)

    def open_preset_manager(self) -> None:
        dlg = PresetManagerDialog(self.preset_manager, self)
        dlg.exec()
        self._refresh_preset_combo()
        if dlg.selected_to_load:
            self.load_preset(dlg.selected_to_load)

    # ------------------------------------------------------------------
    # Periodic UI Refresh Loops
    # ------------------------------------------------------------------
    def _tick_widgets(self) -> None:
        for dock in self._docks.values():
            if dock.isVisible():
                dock.telemetry_widget.update_data(self.store, self._active_vehicle)

    def _tick_inspector(self) -> None:
        # Update vehicle selector if new SysID:CompID discovered
        vehicles = self.store.get_vehicles()
        for v in vehicles:
            vkey = (v.sysid, v.compid)
            if vkey not in self._known_vehicles:
                self._known_vehicles.add(vkey)
                self.vehicle_combo.addItem(f"Sys {v.sysid}:{v.compid}", vkey)

        if self.inspector_dock.isVisible():
            self.inspector.refresh(vehicle_filter=self._active_vehicle)

        # Update status bar metrics
        hz = self.store.get_link_rate_hz()
        self.sb_rate.setText(f"{hz:5.1f} msg/s  |  {self.store.total_packets:,} pkts")
        vstate = self.store.get_active_vehicle_state(self._active_vehicle)
        if vstate is not None:
            arm_txt = "ARMED" if vstate.armed else "DISARMED"
            self.sb_mode.setText(f"Sys {vstate.sysid}:{vstate.compid}  •  {vstate.flight_mode}  •  {arm_txt}")
        else:
            self.sb_mode.setText("")

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._pending_layout_restore is not None:
            pending = self._pending_layout_restore
            self._pending_layout_restore = None
            QTimer.singleShot(0, lambda p=pending: self._finalize_layout_after_show(p[0], p[1]))
        elif self._pending_maximize:
            self._pending_maximize = False
            QTimer.singleShot(0, self.showMaximized)
        else:
            QTimer.singleShot(0, self.ensure_all_windows_on_screen)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._widget_timer.stop()
        self._inspector_timer.stop()
        self.disconnect_all()
        self.settings.window_rect = capture_window_rect(self)
        save_settings(self.settings)
        super().closeEvent(event)
