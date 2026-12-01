from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QFont, QFontDatabase, QTextDocument
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from app.providers import ProviderError


def setup_font():
    asset = Path(__file__).resolve().parents[1] / "assets" / "Inter.ttf"
    font = QFontDatabase.addApplicationFont(str(asset))
    families = QFontDatabase.applicationFontFamilies(font) if font != -1 else []
    if families:
        QApplication.instance().setFont(QFont(families[0], 10))
    return families[0] if families else "Segoe UI"


def style(light=False, family="Inter"):
    if light:
        bg, rail, panel, input_bg, edge, text, muted, accent, ink, selected, hot, alert = (
            "#f5f6fa", "#ebedf5", "#ffffff", "#f9faff", "#d5daea", "#1c2233", "#515d74",
            "#5148a7", "#ffffff", "#e0e3f6", "#423a91", "#a12d40",
        )
    else:
        bg, rail, panel, input_bg, edge, text, muted, accent, ink, selected, hot, alert = (
            "#0f1219", "#151a24", "#171d29", "#111620", "#2c3446", "#f0f2f8", "#adb7ca",
            "#aaa3ff", "#171331", "#282c45", "#c4bdff", "#f6a9b4",
        )
    progress = "#5750a6" if light else "#9b91ff"
    good = "#196644" if light else "#8be6b4"
    return f"""
        QWidget {{ color: {text}; background: {bg}; font-family: "{family}"; font-size: 14px; }}
        QDialog, QMainWindow {{ background: {bg}; }}
        QFrame#card, QFrame#card QLabel {{ background: {panel}; }}
        QFrame#card {{ border: 1px solid {edge}; border-radius: 9px; }}
        QFrame#divider {{ background: {edge}; max-height: 1px; }}
        QLabel#title {{ font-size: 32px; font-weight: 700; }}
        QLabel#heading {{ font-size: 23px; font-weight: 650; }}
        QLabel#brand {{ font-size: 20px; font-weight: 750; }}
        QLabel#eyebrow {{ color: {muted}; font-size: 12px; font-weight: 650; }}
        QLabel#muted {{ color: {muted}; }}
        QLabel#warning {{ color: {alert}; }}
        QLabel#success {{ color: {good}; }}
        QPlainTextEdit#manuscript, QTextBrowser#manuscript {{ background: {panel}; font-size: 15px;
                           padding: 16px; border: 1px solid {edge}; border-radius: 9px; }}
        QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget {{
            background: {input_bg}; border: 1px solid {edge}; border-radius: 8px; padding: 8px 10px;
            selection-background-color: {selected}; selection-color: {text};
        }}
        QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus,
        QDoubleSpinBox:focus, QListWidget:focus {{ border-color: {progress}; }}
        QListWidget::item {{ padding: 7px 6px; border-radius: 4px; }}
        QListWidget::item:selected {{ background: {selected}; color: {text}; }}
        QComboBox QAbstractItemView, QMenu {{ background: {panel}; color: {text}; selection-background-color: {selected}; }}
        QComboBox::drop-down {{ border: none; width: 22px; }}
        QPushButton {{ background: {panel}; border: 1px solid {edge}; border-radius: 8px;
                       padding: 8px 13px; min-height: 21px; text-align: center; }}
        QPushButton:hover {{ background: {selected}; border-color: {progress}; }}
        QPushButton:focus {{ border: 2px solid {progress}; padding: 7px 12px; }}
        QPushButton:disabled {{ color: {muted}; background: {bg}; border-color: {edge}; }}
        QPushButton#primary {{ background: {accent}; color: {ink}; font-weight: 720; border-color: {accent}; }}
        QPushButton#primary:hover {{ background: {hot}; }}
        QPushButton#primary:disabled {{ color: {muted}; background: {panel}; border-color: {edge}; }}
        QPushButton#ghost {{ background: transparent; border-color: transparent; color: {muted}; }}
        QPushButton#ghost:hover, QPushButton#ghost:focus {{ background: {selected}; color: {text}; }}
        QPushButton#choice {{ text-align: left; padding: 12px; min-height: 36px; font-weight: 600; }}
        QPushButton#choice QLabel {{ background: transparent; }}
        QLabel#choiceTitle {{ font-weight: 650; }}
        QLabel#choiceSubtitle {{ color: {muted}; font-size: 12px; font-weight: 400; }}
        QPushButton#choice:checked {{ background: {selected}; border: 1px solid {progress}; }}
        QScrollArea, QSplitter {{ border: 0; }}
        QScrollBar:vertical {{ background: transparent; width: 9px; }}
        QScrollBar::handle:vertical {{ background: {edge}; border-radius: 4px; min-height: 22px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
        QTabWidget::pane {{ border: 0; }}
        QTabBar::tab {{ background: transparent; color: {muted}; border-bottom: 2px solid transparent; padding: 6px 9px; }}
        QTabBar::tab:selected {{ color: {text}; border-bottom-color: {progress}; }}
        QProgressBar {{ border: none; border-radius: 3px; background: {edge}; max-height: 6px; }}
        QProgressBar::chunk {{ background: {progress}; border-radius: 3px; }}
        QToolTip {{ background: {panel}; color: {text}; border: 1px solid {edge}; }}
    """


def label(text, role="", wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(wrap)
    if role:
        widget.setObjectName(role)
    return widget


def button(text, callback=None, role=""):
    widget = QPushButton(text.replace("&", "&&"))
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if role:
        widget.setObjectName(role)
    if callback:
        widget.clicked.connect(callback)
    return widget


def line(value="", placeholder=""):
    widget = QLineEdit(str(value or ""))
    widget.setPlaceholderText(placeholder)
    return widget


def field(layout, title, widget):
    caption = label(title, "eyebrow")
    caption.setBuddy(widget)
    widget.setAccessibleName(title)
    layout.addWidget(caption)
    layout.addWidget(widget)
    return widget


def row(*widgets):
    layout = QHBoxLayout()
    layout.setSpacing(9)
    for widget in widgets:
        if widget is None:
            layout.addStretch()
        else:
            layout.addWidget(widget)
    return layout


def scroll(widget):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


def card():
    widget = QFrame()
    widget.setObjectName("card")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(17, 15, 17, 15)
    layout.setSpacing(8)
    return widget, layout


def warning(parent, message):
    dialog = QMessageBox(QMessageBox.Icon.Warning, "ScriptForge AI", str(message), parent=parent)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.exec()


def confirm(parent, heading, message):
    dialog = QMessageBox(QMessageBox.Icon.Question, heading, message,
                         QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, parent)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setDefaultButton(QMessageBox.StandardButton.Cancel)
    return dialog.exec() == QMessageBox.StandardButton.Yes


class SafeDocument(QTextDocument):
    def loadResource(self, resource_type, name):
        return None


class WorkerSignals(QObject):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(object)
    finished = Signal()


class Worker(QRunnable):
    def __init__(self, work):
        super().__init__()
        self.setAutoDelete(False)
        self.work = work
        self.cancel = Event()
        self.signals = WorkerSignals()

    def run(self):
        try:
            self.signals.result.emit(self.work(self))
        except (ProviderError, ValueError, OSError) as error:
            self.signals.error.emit(str(error))
        except Exception:
            self.signals.error.emit("The operation could not be completed. Your saved workspace is available.")
        finally:
            self.signals.finished.emit()

    @classmethod
    def start(cls, owner, work, done, failed, *, progress=None, finished=None):
        worker = cls(work)
        owner.jobs = getattr(owner, "jobs", [])
        owner.jobs.append(worker)
        queued = Qt.ConnectionType.QueuedConnection
        worker.signals.result.connect(done, queued)
        worker.signals.error.connect(failed, queued)
        if progress:
            worker.signals.progress.connect(progress, queued)

        def cleanup():
            owner.jobs.remove(worker)
            if finished:
                finished()

        worker.signals.finished.connect(cleanup, queued)
        QThreadPool.globalInstance().start(worker)
        return worker
