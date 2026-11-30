"""Dark aviation/GCS styling and pyqtgraph theme configuration."""

from __future__ import annotations

import pyqtgraph as pg
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0B1120;
    color: #E2E8F0;
}

QWidget {
    color: #E2E8F0;
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 9.5pt;
}

QMenuBar {
    background-color: #0F172A;
    color: #CBD5E1;
    border-bottom: 1px solid #1E293B;
    padding: 2px 4px;
}

QMenuBar::item {
    background: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}

QMenuBar::item:selected {
    background-color: #1E293B;
    color: #F8FAFC;
}

QMenu {
    background-color: #111C31;
    border: 1px solid #334155;
    padding: 4px;
    border-radius: 6px;
}

QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: 4px;
}

QMenu::item:selected {
    background-color: #1D4ED8;
    color: #FFFFFF;
}

QMenu::separator {
    height: 1px;
    background: #1E293B;
    margin: 4px 8px;
}

QToolBar {
    background-color: #0F172A;
    border-bottom: 1px solid #1E293B;
    spacing: 6px;
    padding: 4px 6px;
}

QToolButton, QPushButton {
    background-color: #1E293B;
    color: #E2E8F0;
    border: 1px solid #334155;
    border-radius: 5px;
    padding: 4px 10px;
    font-weight: 500;
}

QToolButton:hover, QPushButton:hover {
    background-color: #293548;
    border-color: #475569;
}

QToolButton:pressed, QPushButton:pressed {
    background-color: #0F172A;
}

QToolButton:checked, QPushButton:checked {
    background-color: #0284C7;
    border-color: #38BDF8;
    color: #FFFFFF;
}

QPushButton#primaryBtn {
    background-color: #0284C7;
    border-color: #38BDF8;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#primaryBtn:hover {
    background-color: #0369A1;
}

QPushButton#dangerBtn {
    background-color: #991B1B;
    border-color: #EF4444;
    color: #FFFFFF;
}

QPushButton#dangerBtn:hover {
    background-color: #B91C1C;
}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
    background-color: #111C31;
    color: #F1F5F9;
    border: 1px solid #334155;
    border-radius: 5px;
    padding: 4px 8px;
    selection-background-color: #0284C7;
}

QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #38BDF8;
}

QComboBox::drop-down {
    border: none;
    width: 20px;
}

QComboBox QAbstractItemView {
    background-color: #111C31;
    border: 1px solid #334155;
    selection-background-color: #0284C7;
    color: #F1F5F9;
}

QDockWidget {
    titlebar-close-icon: none;
    titlebar-normal-icon: none;
    border: 1px solid #1E293B;
}

QMainWindow::separator {
    background: #1E293B;
    width: 4px;
    height: 4px;
}

QMainWindow::separator:hover {
    background: #38BDF8;
}

QTabBar::tab {
    background-color: #0F172A;
    color: #94A3B8;
    border: 1px solid #1E293B;
    padding: 5px 12px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    margin-right: 2px;
}

QTabBar::tab:selected {
    background-color: #1E293B;
    color: #F8FAFC;
    border-bottom: 2px solid #38BDF8;
}

QTreeWidget, QTableWidget, QListWidget, QPlainTextEdit {
    background-color: #0D1526;
    alternate-background-color: #111C31;
    color: #E2E8F0;
    border: 1px solid #1E293B;
    border-radius: 4px;
    gridline-color: #1E293B;
    selection-background-color: #1D4ED8;
    selection-color: #FFFFFF;
}

QHeaderView::section {
    background-color: #131E33;
    color: #94A3B8;
    border: none;
    border-right: 1px solid #1E293B;
    border-bottom: 1px solid #1E293B;
    padding: 4px 8px;
    font-weight: 600;
    font-size: 8.5pt;
}

QScrollBar:vertical {
    background: #0B1120;
    width: 10px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #334155;
    min-height: 24px;
    border-radius: 5px;
}

QScrollBar::handle:vertical:hover {
    background: #475569;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QScrollBar:horizontal {
    background: #0B1120;
    height: 10px;
    margin: 0px;
}

QScrollBar::handle:horizontal {
    background: #334155;
    min-width: 24px;
    border-radius: 5px;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

QSlider::groove:horizontal {
    height: 4px;
    background: #334155;
    border-radius: 2px;
}

QSlider::handle:horizontal {
    background: #38BDF8;
    width: 12px;
    height: 12px;
    margin: -4px 0;
    border-radius: 6px;
}

QStatusBar {
    background-color: #0F172A;
    color: #94A3B8;
    border-top: 1px solid #1E293B;
    font-size: 8.5pt;
}

QGroupBox {
    border: 1px solid #1E293B;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 8px;
    font-weight: 600;
    color: #94A3B8;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}

QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1px solid #475569;
    background: #111C31;
}

QCheckBox::indicator:checked {
    background: #0284C7;
    border-color: #38BDF8;
}

#dockTitleBar {
    background-color: #131E33;
    border-bottom: 1px solid #1E293B;
}

#dockTitleLabel {
    color: #CBD5E1;
    font-weight: 600;
    font-size: 9pt;
}

QToolButton#dockActionBtn {
    background: transparent;
    border: none;
    color: #94A3B8;
    padding: 2px 5px;
    border-radius: 3px;
    font-size: 9.5pt;
}

QToolButton#dockActionBtn:hover {
    background-color: #293548;
    color: #F8FAFC;
}

QToolButton#dockCloseBtn {
    background: transparent;
    border: none;
    color: #94A3B8;
    padding: 2px 5px;
    border-radius: 3px;
    font-size: 9.5pt;
}

QToolButton#dockCloseBtn:hover {
    background-color: #991B1B;
    color: #FFFFFF;
}
"""


def apply_theme(app: QApplication) -> None:
    """Apply dark GCS palette, stylesheet, and pyqtgraph defaults."""
    app.setStyle("Fusion")

    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#0B1120"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#E2E8F0"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#0D1526"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#111C31"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#1E293B"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#F8FAFC"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#E2E8F0"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#1E293B"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#E2E8F0"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#0284C7"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    app.setPalette(palette)

    app.setFont(QFont("Segoe UI", 9))
    app.setStyleSheet(DARK_STYLESHEET)

    pg.setConfigOptions(
        antialias=True,
        background="#0D1526",
        foreground="#94A3B8",
    )
