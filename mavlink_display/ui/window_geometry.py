"""Screen-bounds clamping, safe window positioning, and geometry helpers.

Ensures MainWindow, floating TelemetryDockWidgets, and floating Inspector docks
never disappear behind screen edges (including macOS menu bar/Dock and Windows taskbar)
and reliably capture/restore window rectangles across sessions and presets.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Any, Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QDockWidget, QWidget


def is_left_mouse_down() -> bool:
    """Return True if the primary mouse button is currently pressed (including native OS drags)."""
    if bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
        return True
    if sys.platform == "win32":
        try:
            return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
        except Exception:
            return False
    return False


def get_screen_available_geometries() -> list[QRect]:
    """Return available geometries (excluding menu bars/taskbars/docks) for all active screens."""
    screens = QGuiApplication.screens()
    result: list[QRect] = []
    for scr in screens:
        avail = scr.availableGeometry()
        if avail.isValid() and avail.width() > 0 and avail.height() > 0:
            result.append(QRect(avail))
    if not result:
        primary = QGuiApplication.primaryScreen()
        if primary is not None:
            avail = primary.availableGeometry()
            if avail.isValid() and avail.width() > 0 and avail.height() > 0:
                result.append(QRect(avail))
    return result


def _distance_sq_point_to_rect(pt: QPoint, rect: QRect) -> int:
    dx = 0
    if pt.x() < rect.left():
        dx = rect.left() - pt.x()
    elif pt.x() > rect.right():
        dx = pt.x() - rect.right()

    dy = 0
    if pt.y() < rect.top():
        dy = rect.top() - pt.y()
    elif pt.y() > rect.bottom():
        dy = pt.y() - rect.bottom()

    return dx * dx + dy * dy


def pick_target_screen_bounds(
    rect: QRect,
    screen_bounds: list[QRect],
    preferred_point: QPoint | None = None,
) -> QRect:
    """Choose the best screen available-geometry rect for a window frame rect.

    Selection order:
    1. Screen with the largest positive intersection area with ``rect``.
    2. Screen containing ``preferred_point`` (if provided and valid).
    3. Nearest screen to ``rect.center()`` (recovers windows from disconnected monitors).
    """
    if not screen_bounds:
        return QRect(rect)

    best_overlap_rect: QRect | None = None
    best_overlap_area = 0
    for bounds in screen_bounds:
        inter = rect.intersected(bounds)
        if inter.isValid() and inter.width() > 0 and inter.height() > 0:
            area = inter.width() * inter.height()
            if area > best_overlap_area:
                best_overlap_area = area
                best_overlap_rect = bounds

    if best_overlap_rect is not None:
        return QRect(best_overlap_rect)

    if preferred_point is not None:
        for bounds in screen_bounds:
            if bounds.contains(preferred_point):
                return QRect(bounds)

    center = rect.center()
    nearest = min(screen_bounds, key=lambda b: _distance_sq_point_to_rect(center, b))
    return QRect(nearest)


def clamp_rect_to_bounds(
    rect: QRect,
    bounds: QRect,
    min_size: QSize | None = None,
) -> QRect:
    """Clamp ``rect`` so that it fits completely inside ``bounds``.

    If ``rect`` is larger than ``bounds``, its width/height are shrunk to fit.
    Then its top-left corner is clamped so no edge protrudes outside ``bounds``.
    """
    if not bounds.isValid() or bounds.width() <= 0 or bounds.height() <= 0:
        return QRect(rect)

    w = max(1, rect.width())
    h = max(1, rect.height())

    if min_size is not None and min_size.isValid():
        min_w = min(max(1, min_size.width()), bounds.width())
        min_h = min(max(1, min_size.height()), bounds.height())
        w = max(w, min_w)
        h = max(h, min_h)

    w = min(w, bounds.width())
    h = min(h, bounds.height())

    max_x = bounds.right() - w + 1
    max_y = bounds.bottom() - h + 1

    x = max(bounds.left(), min(rect.x(), max_x))
    y = max(bounds.top(), min(rect.y(), max_y))
    return QRect(x, y, w, h)


def clamp_live_drag_rect(
    rect: QRect,
    screen_bounds: list[QRect],
    cursor_pos: QPoint | None = None,
    title_bar_height: int = 28,
) -> QRect:
    """Clamp a floating window's frame rect during an active drag gesture.

    - On a single monitor: clamps the entire frame inside the monitor's available geometry
      so the window smoothly stops at all four edges and never hides behind menu bar/taskbar.
    - On multi-monitor setups: keeps the title bar below the active monitor's top edge and
      within the combined virtual desktop bounds so dragging across monitor seams stays fluid;
      full per-screen snapping runs as soon as the mouse button is released.
    """
    if not screen_bounds:
        return QRect(rect)

    if len(screen_bounds) == 1:
        return clamp_rect_to_bounds(rect, screen_bounds[0])

    # Multi-monitor live drag: identify cursor screen (or overlapping screen)
    active_screen: QRect | None = None
    if cursor_pos is not None:
        for b in screen_bounds:
            if b.contains(cursor_pos):
                active_screen = b
                break
    if active_screen is None:
        active_screen = pick_target_screen_bounds(rect, screen_bounds, preferred_point=cursor_pos)

    union = QRect(screen_bounds[0])
    for b in screen_bounds[1:]:
        union = union.united(b)

    w = max(1, rect.width())
    h = max(1, rect.height())
    x = rect.x()
    y = rect.y()

    # Never allow the window top above the active screen's top edge (e.g. macOS menu bar)
    min_y = active_screen.top()
    # Never allow the title bar below the active screen's bottom edge
    max_y = max(min_y, active_screen.bottom() - max(20, title_bar_height) + 1)
    y = max(min_y, min(y, max_y))

    # Keep horizontally within the union of all monitors so it can't vanish off outer edges
    max_x = max(union.left(), union.right() - min(w, union.width()) + 1)
    x = max(union.left(), min(x, max_x))

    return QRect(x, y, w, h)


def _frame_margins(widget: QWidget) -> tuple[int, int]:
    """Return (extra_width, extra_height) contributed by native window decorations."""
    frame = widget.frameGeometry()
    geom = widget.geometry()
    extra_w = max(0, frame.width() - geom.width())
    extra_h = max(0, frame.height() - geom.height())
    return extra_w, extra_h


def _apply_frame_rect(widget: QWidget, target_frame: QRect) -> None:
    """Move and (if needed) resize a top-level widget so its frameGeometry matches target_frame."""
    extra_w, extra_h = _frame_margins(widget)
    target_client_w = max(1, target_frame.width() - extra_w)
    target_client_h = max(1, target_frame.height() - extra_h)

    if widget.width() != target_client_w or widget.height() != target_client_h:
        widget.resize(target_client_w, target_client_h)

    cur_frame_pos = widget.frameGeometry().topLeft()
    if cur_frame_pos != target_frame.topLeft():
        widget.move(target_frame.topLeft())


def clamp_widget_to_screen(
    widget: QWidget,
    preferred_point: QPoint | None = None,
) -> bool:
    """Clamp a top-level widget or floating QDockWidget completely inside its target screen.

    Returns True if the widget's geometry was adjusted.
    """
    if isinstance(widget, QDockWidget) and not widget.isFloating():
        return False
    if widget.isMinimized() or widget.isMaximized() or widget.isFullScreen():
        return False

    screen_bounds = get_screen_available_geometries()
    if not screen_bounds:
        return False

    frame = widget.frameGeometry()
    # Before a widget is shown, frameGeometry size may be uninitialized; use size()
    if not frame.isValid() or frame.width() <= 0 or frame.height() <= 0:
        frame = QRect(widget.pos(), widget.size())

    target_bounds = pick_target_screen_bounds(frame, screen_bounds, preferred_point=preferred_point)
    clamped = clamp_rect_to_bounds(frame, target_bounds)

    if clamped == frame:
        return False

    _apply_frame_rect(widget, clamped)
    return True


def fit_initial_window_geometry(
    widget: QWidget,
    default_width: int = 1280,
    default_height: int = 780,
) -> None:
    """Size and center a top-level window so it fits comfortably inside the primary screen."""
    screen_bounds = get_screen_available_geometries()
    if not screen_bounds:
        widget.resize(default_width, default_height)
        return

    primary = QGuiApplication.primaryScreen()
    avail = primary.availableGeometry() if primary is not None else screen_bounds[0]
    if not avail.isValid() or avail.width() <= 0 or avail.height() <= 0:
        avail = screen_bounds[0]

    margin_w = 40 if avail.width() > 600 else 0
    margin_h = 40 if avail.height() > 500 else 0
    w = min(default_width, max(320, avail.width() - margin_w))
    h = min(default_height, max(240, avail.height() - margin_h))
    x = avail.left() + max(0, (avail.width() - w) // 2)
    y = avail.top() + max(0, (avail.height() - h) // 2)

    widget.resize(w, h)
    widget.move(x, y)


def capture_window_rect(widget: QWidget) -> dict[str, Any]:
    """Capture portable frame position, client size, and maximized state of a top-level window."""
    maximized = bool(widget.isMaximized())
    if maximized:
        norm = widget.normalGeometry()
        if norm.isValid() and norm.width() > 0 and norm.height() > 0:
            extra_w, extra_h = _frame_margins(widget)
            return {
                "x": int(norm.x()),
                "y": int(norm.y()),
                "width": int(max(1, norm.width() - extra_w)),
                "height": int(max(1, norm.height() - extra_h)),
                "maximized": True,
            }

    frame = widget.frameGeometry()
    pos = frame.topLeft() if frame.isValid() else widget.pos()
    return {
        "x": int(pos.x()),
        "y": int(pos.y()),
        "width": int(max(1, widget.width())),
        "height": int(max(1, widget.height())),
        "maximized": maximized,
    }


def apply_window_rect(
    widget: QWidget,
    rect_data: dict[str, Any],
    allow_maximize: bool = True,
) -> bool:
    """Apply a previously captured window rect dict, safely clamped to visible screen bounds."""
    if not isinstance(rect_data, dict):
        return False
    try:
        x = int(rect_data["x"])
        y = int(rect_data["y"])
        w = int(rect_data["width"])
        h = int(rect_data["height"])
    except (KeyError, TypeError, ValueError):
        return False

    if w <= 0 or h <= 0:
        return False

    maximized = bool(rect_data.get("maximized", False))
    if widget.isMaximized() and not maximized:
        widget.showNormal()

    extra_w, extra_h = _frame_margins(widget)
    desired_frame = QRect(x, y, w + extra_w, h + extra_h)
    screen_bounds = get_screen_available_geometries()
    if screen_bounds:
        target_bounds = pick_target_screen_bounds(desired_frame, screen_bounds)
        clamped_frame = clamp_rect_to_bounds(desired_frame, target_bounds)
    else:
        clamped_frame = desired_frame

    _apply_frame_rect(widget, clamped_frame)

    if allow_maximize and maximized and widget.isVisible():
        widget.showMaximized()
    return True


class ScreenBoundsGuard(QObject):
    """Event filter keeping a top-level window or floating QDockWidget inside screen bounds.

    - For floating QDockWidgets (``live_drag_clamp=True``), enforces live bounds during
      drags and full snap-to-screen once the drag finishes.
    - For native OS-dragged top-level windows like MainWindow (``live_drag_clamp=False``),
      waits until mouse release (via a lightweight settle timer) so it never fights the OS
      window manager mid-drag, then smoothly snaps back inside screen bounds.
    """

    def __init__(
        self,
        target: QWidget,
        *,
        live_drag_clamp: bool = False,
        preferred_point_provider: Callable[[], QPoint | None] | None = None,
        suppress_check: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(target)
        self._target = target
        self._live_drag_clamp = live_drag_clamp
        self._preferred_point_provider = preferred_point_provider
        self._suppress_check = suppress_check
        self._clamping = False

        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.timeout.connect(self._on_settle_timeout)

        target.installEventFilter(self)

    def _is_suppressed(self) -> bool:
        return bool(self._suppress_check and self._suppress_check())

    def _is_guardable(self) -> bool:
        w = self._target
        if not w.isVisible():
            return False
        if isinstance(w, QDockWidget) and not w.isFloating():
            return False
        if w.isMinimized() or w.isMaximized() or w.isFullScreen():
            return False
        return True

    def _preferred_point(self) -> QPoint | None:
        if self._preferred_point_provider is not None:
            return self._preferred_point_provider()
        return None

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is not self._target or self._clamping or self._is_suppressed():
            return super().eventFilter(watched, event)

        etype = event.type()
        if etype == QEvent.Type.Show:
            if self._is_guardable():
                self._settle_timer.start(0)
        elif etype in (QEvent.Type.Move, QEvent.Type.Resize):
            if self._is_guardable():
                dragging = is_left_mouse_down()
                if dragging:
                    if self._live_drag_clamp and etype == QEvent.Type.Move:
                        self._clamp_live_drag()
                    self._settle_timer.start(100)
                else:
                    # Use a gentle debounce for native-dragged windows (e.g. MainWindow on macOS
                    # where mouseButtons() can be empty during OS titlebar drags) so we never fight
                    # active dragging, yet snap smoothly as soon as movement settles.
                    delay_ms = 25 if self._live_drag_clamp else 200
                    self._settle_timer.start(delay_ms)
        elif etype in (
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.NonClientAreaMouseButtonRelease,
        ):
            if self._is_guardable():
                self._settle_timer.start(10)

        return super().eventFilter(watched, event)

    def _clamp_live_drag(self) -> None:
        if self._clamping or not self._is_guardable():
            return
        screen_bounds = get_screen_available_geometries()
        if not screen_bounds:
            return

        frame = self._target.frameGeometry()
        if not frame.isValid() or frame.width() <= 0 or frame.height() <= 0:
            return

        cursor_pos = QCursor.pos()
        clamped = clamp_live_drag_rect(frame, screen_bounds, cursor_pos=cursor_pos)
        if clamped != frame:
            self._clamping = True
            try:
                _apply_frame_rect(self._target, clamped)
            finally:
                self._clamping = False

    def _on_settle_timeout(self) -> None:
        if self._is_suppressed() or not self._is_guardable():
            return
        if is_left_mouse_down() or QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            self._settle_timer.start(100)
            return
        self.clamp_now()

    def clamp_now(self) -> bool:
        """Immediately clamp the guarded widget into its target screen bounds."""
        if self._clamping or not self._is_guardable():
            return False
        self._clamping = True
        try:
            return clamp_widget_to_screen(self._target, preferred_point=self._preferred_point())
        finally:
            self._clamping = False
