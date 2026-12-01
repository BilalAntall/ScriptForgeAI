import argparse
import hashlib
import sys

from PySide6.QtCore import QLockFile, QThreadPool, QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QFileDialog, QMainWindow, QTabWidget, QVBoxLayout, QWidget

from app import store as db
from app.maintenance import backup_workspace, restore_workspace
from app.provider_process import isolated_chat
from app.providers import Credentials, ProviderError, adapter
from app.types import ProviderConfig
from app.ui.library import DocumentLibrary
from app.ui.profile import ProfileDialog
from app.ui.provider_editor import ProviderEditor
from app.ui.research_editor import ResearchEditor
from app.ui.studio import Studio
from app.ui.widgets import Worker, button, confirm, label, row, scroll, setup_font, style, warning


class ManagedDialog(QDialog):
    def busy(self):
        return any(getattr(widget, "jobs", []) for widget in [self, *self.findChildren(QWidget)])

    def reject(self):
        if not self.busy():
            super().reject()

    def closeEvent(self, event):
        if self.busy():
            event.ignore()
        else:
            super().closeEvent(event)


class Window(QMainWindow):
    def __init__(self, store, credentials, *, onboarding=True):
        super().__init__()
        self.store, self.credentials = store, credentials
        self.setWindowTitle("ScriptForge AI")
        self.resize(1230, 820)
        self.setMinimumSize(820, 620)
        self.font_family = setup_font()
        self.apply_theme(self.store.data(db.settings, "appearance").get("light", False))
        last = store.data(db.settings, "last_project").get("id")
        self.open_studio(last if last and store.get(db.projects, last) else None)
        if onboarding and not store.data(db.settings, "onboarding").get("complete"):
            QTimer.singleShot(0, lambda: self.show_profile(startup=True))

    def apply_theme(self, light):
        appearance = self.store.data(db.settings, "appearance")
        if appearance.get("light") != light:
            self.store.save(db.settings, "appearance", {**appearance, "light": light})
        QApplication.instance().setStyleSheet(style(light, self.font_family))

    def open_studio(self, project=None, *, humanize=False, flush=True):
        previous = self.centralWidget()
        if previous and previous.jobs:
            return
        if previous and flush:
            previous.flush()
        self.store.save(db.settings, "last_project", {"id": project})
        self.setCentralWidget(Studio(self, project, humanize=humanize))

    def show_documents(self):
        if self.centralWidget().jobs:
            return
        dialog = ManagedDialog(self)
        dialog.setWindowTitle("Saved documents")
        dialog.resize(650, 480)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Document library", "heading"))
        layout.addWidget(DocumentLibrary(self.store, self.credentials))
        layout.addStretch()
        layout.addLayout(row(None, button("Done", dialog.reject)))
        dialog.exec()

    def show_profile(self, *, startup=False):
        studio = self.centralWidget()
        if studio.jobs:
            return
        ProfileDialog(self, self.store, self.credentials, startup=startup).exec()
        if studio.project:
            studio.refresh_profile_selection()

    def show_settings(self):
        if self.centralWidget().jobs:
            return
        self.centralWidget().flush()
        dialog = ManagedDialog(self)
        dialog.setWindowTitle("ScriptForge AI settings")
        dialog.resize(610, 630)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Settings", "heading"))
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        for name, editor in (("Provider", ProviderEditor(self.store, self.credentials)),
                             ("Optional research", ResearchEditor(self.store, self.credentials))):
            page = QWidget()
            body = QVBoxLayout(page)
            body.addWidget(editor)
            body.addStretch()
            tabs.addTab(scroll(page), name)
        page = QWidget()
        workspace = QVBoxLayout(page)
        light = QCheckBox("Use light theme")
        light.setChecked(self.store.data(db.settings, "appearance").get("light", False))
        light.toggled.connect(self.apply_theme)
        workspace.addWidget(light)
        workspace.addWidget(label(str(self.store.root), "muted", True))
        feedback = label("", "muted", True)
        restored = False

        def perform(work, done):
            tabs.setEnabled(False)
            feedback.setText("Working…")
            Worker.start(dialog, work, done, feedback.setText, finished=lambda: tabs.setEnabled(True))

        def backup():
            path, _ = QFileDialog.getSaveFileName(dialog, "Back up workspace", "scriptforge-backup.zip", "ZIP (*.zip)")
            if path:
                perform(lambda _: backup_workspace(self.store, path), lambda _: feedback.setText("Workspace backed up."))

        def restore():
            path, _ = QFileDialog.getOpenFileName(dialog, "Restore workspace", "", "ZIP (*.zip)")
            if not path or not confirm(dialog, "Replace the local workspace?",
                                       "The backup replaces local projects, profiles, and saved documents."):
                return

            def apply(_):
                restore_workspace(self.store, path, clear_credentials=lambda: [
                    self.credentials.clear(account) for account in ("A", "B", "V", "search", "tavily")
                ])

            def done(_):
                nonlocal restored
                restored = True
                dialog.accept()

            perform(apply, done)

        workspace.addLayout(row(button("Back up…", backup), button("Restore…", restore), None))
        workspace.addWidget(feedback)
        workspace.addStretch()
        tabs.addTab(page, "Workspace")
        layout.addLayout(row(None, button("Done", dialog.reject, "primary")))
        dialog.exec()
        if restored:
            self.open_studio(flush=False)

    def closeEvent(self, event):
        surface = self.centralWidget()
        if surface.jobs:
            surface.cancel()
            event.ignore()
            return
        surface.flush()
        event.accept()


def smoke_provider():
    """Exercise the packaged worker with a real, local HTTP request and no credentials."""
    import json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    from app.grounding import sources_from_context, verify_draft
    from app.writing import orient_statement, preserve_rewrite, rebuild_short_statement

    text = "Synthetic document.\n" * 1050
    supported = "I am a recent graduate."
    unsupported = "I completed a six-month internship."
    draft = json.dumps({"document": f"## Unsupported section\n\n{unsupported}\n\n## Background\n\n"
                                    f"{supported}\n\nMy interests fall into three themes:", "claims": []})

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path != "/v1/chat/completions" or request["messages"][-1]["content"] != text:
                self.send_error(400)
                return
            reply = {"choices": [{"message": {"content": draft}, "finish_reason": "stop"}]}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode("utf-8"))

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}/v1"
            probe = adapter(ProviderConfig(provider="Ollama", model="smoke", base_url=base, timeout=20), "")
            reply = isolated_chat(probe, "", text, check_control=lambda: None, on_wait=None, attempts=1)
            sources = sources_from_context({"verified_profile": {"role": "Recent graduate"}})
            checked, evidence, omitted = verify_draft(reply.text, sources)
            formatted, opening = orient_statement("The program gave me a foundation for research.",
                                                   {"programme": "MS in Computing", "organization": "Example University"})
            humanized, notes = preserve_rewrite("I trained on 75 images. At this point in time, more work remains.",
                                                "I trained on 90 images. More work remains.")
            expanded, _, rebuilt = rebuild_short_statement(
                "I am applying for admission.", (), ("Unverified results.", "Unverified role.", "Unverified award."),
                {"verified_profile": {"background": "I studied visual computing through a camera calibration project.",
                                      "goals": "I want to investigate how camera models behave in unusual lighting."},
                 "project_requirements": {"organization": "Example University"}})
            return (checked == f"## Background\n\n{supported}" and bool(evidence) and omitted == (unsupported,)
                    and opening is not None and formatted.startswith("I am applying for admission")
                    and humanized == "I trained on 75 images. More work remains." and bool(notes)
                    and rebuilt and "camera calibration project" in expanded)
        finally:
            server.shutdown()
            thread.join()


def main(argv=None):
    parser = argparse.ArgumentParser(description="ScriptForge AI desktop writing studio")
    parser.add_argument("--data-dir", help="Use a separate local workspace directory")
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    arguments = parser.parse_args(argv)
    if arguments.smoke_test and not arguments.data_dir:
        parser.error("--smoke-test requires an isolated --data-dir")
    application = QApplication(sys.argv[:1])
    application.setApplicationName("ScriptForge AI")
    application.setStyle("Fusion")
    QThreadPool.globalInstance().setMaxThreadCount(3)
    try:
        store = db.Store(arguments.data_dir)
        lock = QLockFile(str(store.root / ".desktop.lock"))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            warning(None, "This workspace is open in another ScriptForge window.")
            return 1
        if arguments.smoke_test:
            try:
                passed = smoke_provider()
            except ProviderError as error:
                if sys.stderr:
                    print(str(error), file=sys.stderr)
                passed = False
            if not passed:
                lock.unlock()
                return 2
        namespace = hashlib.sha256(str(store.root.resolve()).encode()).hexdigest()[:16]
        window = Window(store, Credentials(namespace), onboarding=not arguments.smoke_test)
    except (OSError, RuntimeError) as error:
        warning(None, error)
        return 1
    window.show()
    if arguments.smoke_test:
        QTimer.singleShot(250, application.quit)
    try:
        return application.exec()
    finally:
        lock.unlock()
