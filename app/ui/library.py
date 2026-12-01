from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QListWidget, QListWidgetItem,
    QPlainTextEdit, QVBoxLayout, QWidget,
)

from app import store as db
from app.content import collect_facts, ingest, redact, refresh_style
from app.providers import adapter
from app.types import ProviderConfig
from app.ui.widgets import Worker, button, confirm, field, label, row, warning


DOCUMENT_KINDS = ["CV or résumé", "Transcript", "Prior statement", "Project report",
                  "Certificate", "Publication", "Application instructions", "Other", "Writing sample"]
FILE_FILTER = "Supported documents (*.pdf *.docx *.txt *.md *.markdown)"


def list_item(widget, text, payload, *, checked=None):
    item = QListWidgetItem(text)
    item.setData(Qt.ItemDataRole.UserRole, payload)
    if checked is not None:
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
    widget.addItem(item)
    return item


def current(widget):
    item = widget.currentItem()
    return item.data(Qt.ItemDataRole.UserRole) if item else None


def text_area(value="", placeholder="", height=115, read_only=False):
    editor = QPlainTextEdit()
    editor.setPlainText(value)
    editor.setPlaceholderText(placeholder)
    editor.setMinimumHeight(height)
    editor.setReadOnly(read_only)
    return editor


class DocumentLibrary(QWidget):
    def __init__(self, store, credentials, *, quick=False, writing_only=False):
        super().__init__()
        self.store, self.credentials = store, credentials
        self.writing_only = writing_only
        self.jobs = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setMinimumHeight(110)
        self.list.setMaximumHeight(170 if quick else 270)
        self.kind = QComboBox()
        self.kind.addItems(["Writing sample"] if writing_only else DOCUMENT_KINDS)
        self.add = button("Add files", self.choose, "primary")
        self.preview = button("Read text", self.read)
        self.remove = button("Remove", self.delete)
        layout.addLayout(row(self.kind, self.add, None, self.preview, self.remove))
        layout.addWidget(self.list)
        self.status = label("", "muted", True)
        layout.addWidget(self.status)
        if not quick:
            layout.addLayout(row(button("Extract facts…", self.extract_facts), button("Review extracted facts…", self.review), None))
        self.list.currentItemChanged.connect(self.selection)
        self.refresh()

    def refresh(self):
        selected = current(self.list)
        self.list.clear()
        for document in self.store.rows(db.uploads):
            if self.writing_only and document["kind"] != "Writing sample":
                continue
            item = list_item(self.list, f"{document['name']}  ·  {document['kind']}", document)
            if selected and selected["id"] == document["id"]:
                self.list.setCurrentItem(item)
        if self.list.count() and not self.list.currentItem():
            self.list.setCurrentRow(0)
        self.selection()
        if not self.list.count():
            self.status.setText("No files added yet.")

    def selection(self, *_):
        enabled = bool(current(self.list)) and not self.jobs
        self.preview.setEnabled(enabled)
        self.remove.setEnabled(enabled)

    def choose(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add documents", "", FILE_FILTER)
        if not paths:
            return
        kind = self.kind.currentText()
        self.add.setEnabled(False)
        self.remove.setEnabled(False)
        self.status.setText("Reading the selected files…")

        def work(_job):
            successes = 0
            errors = []
            for path in paths:
                try:
                    ingest(self.store, path, kind)
                    successes += 1
                except Exception as error:
                    detail = str(error) if isinstance(error, ValueError) else "The file could not be read."
                    errors.append(f"{Path(path).name} · {detail}")
            return successes, errors

        def finished(result):
            success, errors = result
            self.refresh()
            self.status.setText("\n".join([f"{success} file(s) added.", *errors]))

        def ready():
            self.add.setEnabled(True)
            self.selection()

        Worker.start(self, work, finished, self.status.setText, finished=ready)

    def read(self):
        document = current(self.list)
        if document:
            show_text(self, document["name"], document["text"])

    def delete(self):
        document = current(self.list)
        if document and confirm(self, "Remove document?", "The file, extracted text and linked facts will be removed."):
            try:
                (self.store.root / "documents" / document["file"]).unlink(missing_ok=True)
                self.store.remove(db.uploads, document["id"])
                refresh_style(self.store)
                self.refresh()
                self.status.setText("Document removed.")
            except OSError as error:
                warning(self, error)

    def extract_facts(self):
        selected = current(self.list)
        config = self.store.data(db.providers, "A")
        if not selected or not config:
            self.status.setText("Select a document and configure agent A first.")
            return
        if config.get("provider") == "Offline demo":
            self.status.setText("Configure a live agent A to extract facts from documents.")
            return
        preview = text_area(redact(selected["text"])[:15000], height=300)
        dialog = QDialog(self)
        dialog.setWindowTitle("Approve document processing")
        dialog.resize(650, 500)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(f"Send these excerpts to {config['provider']} · {config['model']}", "heading", True))
        layout.addWidget(label("Review and remove any sensitive information before proceeding. Extracted facts will require your approval.",
                               "muted", True))
        layout.addWidget(preview)
        layout.addLayout(row(button("Cancel", dialog.reject, "ghost"), None,
                             button("Send for extraction", dialog.accept, "primary")))
        if not dialog.exec() or not preview.toPlainText().strip():
            return
        approved_text = redact(preview.toPlainText())
        key = self.credentials.get("A")
        self.setEnabled(False)
        self.status.setText("Extracting evidence-backed facts…")

        def done(count):
            self.status.setText(f"{count} fact(s) ready for review.")

        Worker.start(self, lambda job: collect_facts(self.store, selected["id"],
                     adapter(ProviderConfig.model_validate(config), key), approved_text, job.cancel),
                     done, self.status.setText, finished=lambda: self.setEnabled(True))

    def review(self):
        document = current(self.list)
        if not document:
            return
        facts = self.store.rows(db.facts, upload=document["id"])
        if not facts:
            self.status.setText("There are no extracted facts for this file.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Verify facts")
        dialog.resize(680, 500)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Which facts are accurate?", "heading"))
        choices = QListWidget()
        for fact in facts:
            list_item(choices, f"{fact['data']['category']} · {fact['data']['text']}", fact, checked=fact["verified"])
        choices.setWordWrap(True)
        evidence = text_area(height=130, read_only=True)

        def show_evidence(*_):
            selected = current(choices)
            evidence.setPlainText(selected["data"]["excerpt"] if selected else "")

        choices.currentItemChanged.connect(show_evidence)
        choices.setCurrentRow(0)
        layout.addWidget(choices)
        field(layout, "Evidence excerpt", evidence)
        layout.addLayout(row(button("Cancel", dialog.reject, "ghost"), None, button("Save verification", dialog.accept, "primary")))
        if dialog.exec():
            for index in range(choices.count()):
                item = choices.item(index)
                self.store.update(db.facts, item.data(Qt.ItemDataRole.UserRole)["id"],
                                  verified=item.checkState() == Qt.CheckState.Checked)
            self.status.setText("Fact verification saved.")


def show_text(parent, heading, text):
    dialog = QDialog(parent)
    dialog.setWindowTitle(heading)
    dialog.resize(680, 500)
    layout = QVBoxLayout(dialog)
    layout.addWidget(label(heading, "heading", True))
    layout.addWidget(text_area(text, read_only=True), 1)
    layout.addLayout(row(None, button("Close", dialog.accept)))
    dialog.exec()


