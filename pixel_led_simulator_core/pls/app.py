import sys
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QTabWidget
from .manual import ManualWS
from .modules import ModuleWS
from .nesting import NestWS
from .ui import Window

STYLE = """QWidget{background:#171c24;color:#e4e8ee}
QToolBar{spacing:4px;border-bottom:1px solid #2c3542}
QToolButton{padding:5px 9px} QToolButton:hover,QToolButton:checked{background:#2b4a66}
QComboBox,QDoubleSpinBox{background:#222a35;padding:3px}
QTabBar::tab{padding:8px 16px} QTabBar::tab:selected{background:#2b4a66}"""

def build():
    tabs = QTabWidget(); tabs.setWindowTitle("Pixel LED Module Simulator - by Aditya Arora")
    modules = ModuleWS()
    for w, t in ((Window(), "1. Pixel LED Layout"), (modules, "2. Module Placement && Count"),
                 (NestWS(modules), "3. Laser Sheet Nesting"), (ManualWS(), "4. Manual Pixel Mapping")):
        tabs.addTab(w, t)
    for s in tabs.findChildren(QAbstractSpinBox):
        s.setKeyboardTracking(False)  # recalculate after Enter, not on every key
    tabs.resize(1360, 820)
    return tabs

def run():
    app = QApplication(sys.argv); app.setStyle("Fusion"); app.setStyleSheet(STYLE)
    w = build(); w.show(); sys.exit(app.exec())
