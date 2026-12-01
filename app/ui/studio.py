import json
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QListWidget, QProgressBar, QSpinBox,
    QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from app import store as db
from app.content import context_package, export_document, extract, words
from app.providers import Cancelled, ProviderError, adapter
from app.research import KEY_ACCOUNTS, NATIVE, ResearchConfig
from app.types import ProviderConfig
from app.ui.library import FILE_FILTER, current, list_item, text_area
from app.ui.profile import profile_available, use_profile_by_default
from app.ui.widgets import Worker, button, card, field, label, line, row, scroll, warning
from app.writing import KINDS, add_research, requirements_from_brief, write_document


def editor_panel(title, placeholder, actions):
    frame, layout = card()
    layout.addLayout(row(label(title, "heading"), None, *actions))
    editor = text_area(placeholder=placeholder, height=160)
    editor.setObjectName("manuscript")
    editor.setAccessibleName(title)
    count = label("0 words", "muted")
    editor.textChanged.connect(lambda: count.setText(f"{len(words(editor.toPlainText())):,} words"))
    layout.addWidget(editor, 1)
    layout.addLayout(row(count, None))
    return frame, editor, count


class Studio(QWidget):
    def __init__(self, window, project=None, *, humanize=False):
        super().__init__()
        self.window, self.store, self.credentials = window, window.store, window.credentials
        self.project = project
        self.jobs = []
        self.busy = False
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(26, 17, 26, 19)
        self.layout.setSpacing(12)
        self.layout.addLayout(row(label("ScriptForge AI", "brand"), None,
                                  button("Profile", window.show_profile, "ghost"),
                                  button("Library", window.show_documents, "ghost"),
                                  button("Settings", window.show_settings, "ghost")))
        divider = QFrame()
        divider.setObjectName("divider")
        self.layout.addWidget(divider)
        if project:
            self.open_project(humanize)
        else:
            self.show_chooser()

    def show_chooser(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 18, 14, 14)
        layout.setSpacing(14)
        layout.addWidget(label("What would you like to create?", "title", True))
        grid = QGridLayout()
        grid.setSpacing(10)
        for number, (kind, details) in enumerate(KINDS.items()):
            option = button("", lambda _checked=False, kind=kind: self.create(kind), "choice")
            option.setAccessibleName(kind)
            option.setAccessibleDescription(details)
            caption = QVBoxLayout(option)
            caption.setContentsMargins(12, 10, 12, 10)
            caption.setSpacing(2)
            for text, role in ((kind, "choiceTitle"), (details, "choiceSubtitle")):
                item = label(text, role, True)
                item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                caption.addWidget(item)
            grid.addWidget(option, number // 3, number % 3)
        layout.addLayout(grid)
        layout.addLayout(row(button("Humanize existing text", lambda: self.create("Custom document", humanize=True),
                                    "primary"), None))
        history = self.store.rows(db.projects)
        if history:
            layout.addWidget(label("Your documents", "heading"))
            self.projects = QListWidget()
            self.projects.setMinimumHeight(145)
            for item in reversed(history):
                conversation = self.store.get(db.conversations, item["conversation"])
                if conversation:
                    suffix = " · Archived" if conversation["archived"] else ""
                    list_item(self.projects, f"{conversation['title']}\n{item['kind']}{suffix}", item["id"])
            self.projects.setCurrentRow(0)
            self.projects.itemActivated.connect(lambda _: self.open_selected())
            layout.addWidget(self.projects)
            layout.addLayout(row(None, button("Open document", self.open_selected)))
        layout.addStretch()
        self.layout.addWidget(scroll(page), 1)

    def create(self, kind, *, humanize=False):
        title = "Untitled document" if humanize else kind
        project = self.store.create_project(kind, title, {})
        self.window.open_studio(project, humanize=humanize)

    def open_selected(self):
        if project := current(self.projects):
            self.window.open_studio(project)

    def open_project(self, humanize):
        info = self.store.get(db.projects, self.project)
        self.kind = info["kind"]
        self.conversation = info["conversation"]
        title = self.store.get(db.conversations, self.conversation)["title"]
        self.requirement = self.store.rows(db.requirements, project=self.project)[0]
        self.brief = self.requirement["data"]
        self.project_layout = QWidget()
        page = QVBoxLayout(self.project_layout)
        page.setContentsMargins(0, 4, 0, 0)
        history = self.store.rows(db.versions, project=self.project)
        editor_state = self.store.data(db.editor_state, self.project)
        self.state = editor_state.get("writing_workspace", {})
        legacy = next((item for item in reversed(history) if item["id"] == editor_state.get("buffer_base")), None)
        latest = legacy or (history[-1] if history else {})
        revised = next((item for item in reversed(history) if item["origin"] == "humanized"), {})
        self.draft_version = self.state.get("draft_version", latest.get("id"))
        self.output_version = self.state.get("output_version", revised.get("id"))
        self.selection = self.state.get("context", {})

        heading = QVBoxLayout()
        heading.setSpacing(3)
        heading.addWidget(label(self.kind.upper(), "eyebrow"))
        self.title = line(title, "Document title")
        self.title.setStyleSheet("font-size: 22px; font-weight: 650; padding: 5px 8px;")
        self.title.setAccessibleName("Document title")
        heading.addWidget(self.title)
        header = row(None, button("Versions", self.versions), button("All documents", self.back))
        header.insertLayout(0, heading, 1)
        page.addLayout(header)

        self.tabs = QTabWidget()
        page.addWidget(self.tabs, 1)
        self.make_write()
        self.make_humanize()
        self.make_preferences(page)
        self.draft.setPlainText(self.state.get("draft", editor_state.get("buffer") or latest.get("text", "")))
        self.original.setPlainText(self.state.get("original", ""))
        self.output.setPlainText(self.state.get("output", revised.get("text", "")))
        self.preferences.setText(self.state.get("preferences", ""))
        self.sample.setPlainText(self.state.get("sample", ""))
        self.status = label("", "muted", True)
        self.spinner = QProgressBar()
        self.spinner.setRange(0, 0)
        self.spinner.hide()
        self.stop = button("Stop", self.cancel, "ghost")
        self.stop.hide()
        page.addWidget(self.spinner)
        self.form_footer = row(self.status, None, self.stop)
        page.addLayout(self.form_footer)
        self.layout.addWidget(self.project_layout, 1)
        self.tabs.setCurrentIndex(1 if humanize else min(1, self.state.get("tab", 0)))
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(480)
        self.timer.timeout.connect(self.flush)
        for widget in (self.draft, self.original, self.output, self.instructions, self.preferences, self.sample,
                       self.title, self.target):
            widget.textChanged.connect(self.changed)
        self.limit.valueChanged.connect(self.changed)
        self.tabs.currentChanged.connect(self.changed)
        QShortcut(QKeySequence.StandardKey.Save, self, activated=self.save_version)
        self.update_actions()

    def make_write(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        self.instructions = text_area(self.brief.get("instructions", ""),
                                      "Describe the audience, purpose, and what the draft should cover.", 62)
        self.instructions.setMaximumHeight(105)
        field(layout, "Writing brief", self.instructions)
        self.target = line(self.brief.get("organization", ""), "Institution, employer or recipient")
        self.target.setAccessibleName("Audience")
        self.limit = QSpinBox()
        self.limit.setRange(0, 99999)
        self.limit.setSpecialValueText("No word limit")
        word_limit = str(self.brief.get("word_limit", ""))
        self.limit.setValue(int(word_limit) if word_limit.isascii() and word_limit.isdigit() and len(word_limit) < 7 else 0)
        self.limit.setAccessibleName("Word limit")
        layout.addLayout(row(self.target, self.limit, None, button("Use saved material…", self.choose_context)))
        self.profile_choice = QCheckBox("Use my saved profile and writing style")
        self.profile_choice.setToolTip("Send relevant saved education, experience, goals and style to your configured model "
                                        "when you generate this draft.")
        layout.addWidget(self.profile_choice)
        self.refresh_profile_selection()
        self.profile_choice.toggled.connect(self.include_profile)
        self.copy_draft = button("Copy", lambda: self.copy(self.draft), "ghost")
        self.draft_sources = button("Sources used", self.show_draft_sources, "ghost")
        self.export_draft = button("Export…", lambda: self.export(self.draft))
        panel, self.draft, self.draft_count = editor_panel("Draft", "Your editable draft appears here.",
                                                          [self.draft_sources, self.copy_draft, self.export_draft])
        layout.addWidget(panel, 1)
        self.handoff = button("Humanize this draft", self.use_draft)
        self.generate = button("Generate draft", lambda: self.run_generation(False), "primary")
        layout.addLayout(row(self.handoff, None, self.generate))
        self.tabs.addTab(page, "Write")

    def make_humanize(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        self.import_button = button("Import…", self.import_original, "ghost")
        self.copy_output = button("Copy", lambda: self.copy(self.output), "ghost")
        left, self.original, self.original_count = editor_panel(
            "Original", "Paste a document here, or import a Word, PDF or text file.", [self.import_button]
        )
        right, self.output, self.output_count = editor_panel(
            "Humanized", "The revised version appears here. You can edit it directly.", [self.copy_output]
        )
        panes = QSplitter(Qt.Orientation.Horizontal)
        panes.addWidget(left)
        panes.addWidget(right)
        panes.setChildrenCollapsible(False)
        panes.setSizes([520, 520])
        layout.addWidget(panes, 1)
        self.humanize_button = button("Humanize", lambda: self.run_generation(True), "primary")
        self.export_output = button("Export…", lambda: self.export(self.output))
        layout.addLayout(row(None, self.export_output, self.humanize_button))
        self.tabs.addTab(page, "Humanize")

    def make_preferences(self, layout):
        self.reveal_preferences = button("Show writing preferences", role="ghost")
        self.reveal_preferences.setCheckable(True)
        layout.addWidget(self.reveal_preferences)
        options = QWidget()
        form = QVBoxLayout(options)
        form.setContentsMargins(0, 0, 0, 0)
        self.preferences = field(form, "Preferences", line(placeholder="For example, use British English and a direct tone."))
        self.sample = field(form, "Writing sample", text_area(placeholder="Optional excerpt of your own writing", height=60))
        self.sample.setMaximumHeight(90)
        form.addLayout(row(button("Choose saved sample…", self.choose_sample, "ghost"), None))
        options.hide()
        def toggle(shown):
            options.setVisible(shown)
            self.reveal_preferences.setText("Hide writing preferences" if shown else "Show writing preferences")

        self.reveal_preferences.toggled.connect(toggle)
        layout.addWidget(options)

    def choose_sample(self):
        saved = self.store.rows(db.samples)
        if not saved:
            self.status.setText("Add a sample in Profile → Writing style, or paste one here.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Choose a writing sample")
        layout = QVBoxLayout(dialog)
        samples = QListWidget()
        for item in saved:
            list_item(samples, " ".join(item["text"].split())[:105], item["text"])
        samples.setCurrentRow(0)
        layout.addWidget(samples)

        def choose():
            if selected := current(samples):
                self.sample.setPlainText(selected)
                dialog.accept()

        layout.addLayout(row(None, button("Use sample", choose, "primary")))
        dialog.exec()

    def choose_context(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Material for this draft")
        dialog.resize(540, 400)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Use saved material", "heading"))
        layout.addWidget(label("Selected material is sent to the configured model when you generate a draft.",
                               "muted", True))
        profile = QCheckBox("Include my saved profile and verified facts")
        profile.setChecked(self.profile_choice.isChecked())
        profile.setEnabled(self.profile_choice.isEnabled())
        layout.addWidget(profile)
        name = QCheckBox("Include my name")
        location = QCheckBox("Include my location")
        name.setChecked(self.selection.get("name", False))
        location.setChecked(self.selection.get("location", False))
        for option in (name, location):
            option.setEnabled(profile.isChecked())
            profile.toggled.connect(option.setEnabled)
        layout.addLayout(row(name, location, None))
        documents = QListWidget()
        selected = set(self.selection.get("documents", []))
        for doc in self.store.rows(db.uploads):
            list_item(documents, f"{doc['name']} · {doc['kind']}", doc["id"], checked=doc["id"] in selected)
        layout.addWidget(documents, 1)
        research = QCheckBox("Look up public sources for the audience or institution")
        research_config = ResearchConfig.load(self.store)
        research.setEnabled(research_config.enabled)
        research.setChecked(research_config.enabled and self.selection.get("research", False))
        layout.addWidget(research)

        def choose():
            ids = [documents.item(index).data(Qt.ItemDataRole.UserRole) for index in range(documents.count())
                   if documents.item(index).checkState() == Qt.CheckState.Checked]
            if len(ids) > 8:
                warning(dialog, "Select up to eight documents.")
                return
            self.selection = {"profile": profile.isChecked(), "name": name.isChecked(),
                              "location": location.isChecked(), "documents": ids, "research": research.isChecked()}
            self.refresh_profile_selection()
            self.changed()
            dialog.accept()

        layout.addLayout(row(None, button("Done", choose, "primary")))
        dialog.exec()

    def refresh_profile_selection(self):
        available = profile_available(self.store)
        with QSignalBlocker(self.profile_choice):
            self.profile_choice.setEnabled(available)
            self.profile_choice.setChecked(available and self.selection.get("profile", use_profile_by_default(self.store)))

    def include_profile(self, enabled):
        self.selection["profile"] = enabled
        self.changed()

    def approved_draft_material(self):
        approved = {**self.selection, "profile": self.profile_choice.isChecked()}
        if approved["profile"]:
            approved["style"] = True
            if not self.sample.toPlainText().strip():
                samples = self.store.rows(db.samples)
                approved["samples"] = [item["id"] for item in reversed(samples)
                                       if self.store.data(db.settings, f"sample-origin-{item['id']}").get("origin") == "user"][:1]
        return approved

    def update_actions(self):
        enabled = not self.busy
        draft, output = (bool(widget.toPlainText().strip()) for widget in (self.draft, self.output))
        for control in (self.handoff, self.copy_draft, self.export_draft, self.draft_sources):
            control.setEnabled(enabled and draft)
        for control in (self.copy_output, self.export_output):
            control.setEnabled(enabled and output)
        self.humanize_button.setEnabled(enabled and bool(self.original.toPlainText().strip()))
        self.generate.setEnabled(enabled)
        self.import_button.setEnabled(enabled)

    def changed(self, *_):
        self.update_actions()
        self.timer.start()

    def flush(self):
        if not self.project:
            return
        self.timer.stop()
        self.state = {
            "draft": self.draft.toPlainText(), "original": self.original.toPlainText(), "output": self.output.toPlainText(),
            "draft_version": self.draft_version, "output_version": self.output_version, "tab": self.tabs.currentIndex(),
            "preferences": self.preferences.text(), "sample": self.sample.toPlainText(), "context": self.selection,
        }
        self.store.save_editor(self.project, {"writing_workspace": self.state})
        title = self.title.text().strip()
        if title and title != self.store.get(db.conversations, self.conversation)["title"]:
            self.store.update(db.conversations, self.conversation, title=title)
        self.brief = requirements_from_brief(self.brief, self.instructions.toPlainText(), self.limit.value())
        self.brief["organization"] = self.target.text().strip()
        if self.brief != self.requirement["data"]:
            self.store.update(db.requirements, self.requirement["id"], data=self.brief)
            self.requirement = {**self.requirement, "data": self.brief}

    def back(self):
        if not self.busy:
            self.window.open_studio()

    def use_draft(self):
        self.replace_original(self.draft.toPlainText())
        self.tabs.setCurrentIndex(1)
        self.status.setText("Draft copied to Original.")

    def import_original(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import an original document", "", FILE_FILTER)
        if path:
            self.set_busy(True, "Reading the document…")
            Worker.start(self, lambda _: extract(path), self.replace_original, self.status.setText,
                         finished=lambda: self.set_busy(False))

    def replace_original(self, text):
        previous = self.original.toPlainText()
        if previous.strip() and previous != text:
            self.store.add_version(self.project, previous, "original", self.draft_version)
        self.replace_text(self.original, text)
        self.flush()

    @staticmethod
    def replace_text(editor, text):
        cursor = editor.textCursor()
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(text)
        cursor.endEditBlock()
        editor.moveCursor(QTextCursor.MoveOperation.Start)

    def set_busy(self, busy, message=""):
        self.busy = busy
        for widget in (self.draft, self.original, self.output):
            widget.setReadOnly(busy)
        self.spinner.setVisible(busy)
        self.stop.setVisible(busy)
        if message:
            self.status.setText(message)
        self.update_actions()

    def cancel(self):
        for job in self.jobs:
            job.cancel.set()
        if self.jobs:
            self.status.setText("Stopping…")

    def run_generation(self, editing):
        if self.busy:
            return
        saved = self.store.data(db.providers, "A")
        if not saved:
            self.status.setText("Connect a model in Settings to continue.")
            self.window.show_settings()
            return
        try:
            config = ProviderConfig.model_validate(saved)
            client = adapter(config, "" if config.provider == "Offline demo" else self.credentials.get("A"))
        except (ProviderError, ValueError) as error:
            self.status.setText(str(error))
            return
        self.flush()
        original = self.original.toPlainText() if editing else None
        if editing:
            format_keys = ("word_limit", "character_limit", "required_headings", "formatting", "programme", "organization")
            context = {"document_type": self.kind, "project_requirements":
                       {key: self.brief[key] for key in format_keys if self.brief.get(key)}}
        else:
            approved = {} if getattr(client, "simulated", False) else self.approved_draft_material()
            context = json.loads(context_package(self.store, self.project, approved))
            if style := context.pop("style_fingerprint", None):
                if preferences := style.get("explicit_preferences"):
                    context["saved_writing_preferences"] = preferences
            for key in ("current_draft", "selected_passage", "user_request"):
                context.pop(key, None)
        if preferences := self.preferences.text().strip():
            context["voice_preferences"] = preferences
        if sample := self.sample.toPlainText().strip():
            context["voice_sample"] = sample[:6500]
        research = ResearchConfig.load(self.store)
        look_up = not editing and research.enabled and self.selection.get("research") and not getattr(client, "simulated", False)
        grounding = bool(look_up and research.provider == NATIVE and client.supports_grounding)
        account = KEY_ACCOUNTS.get(research.provider) if look_up else None
        search_key = self.credentials.get(account) if account else ""
        self.set_busy(True, "Humanizing your document…" if editing else "Writing your draft…")

        def work(job):
            try:
                if account:
                    add_research(self.store, self.project, context, research, search_key, job.cancel)
                return write_document(self.store, self.project, client, context, job.cancel,
                                      original=original, grounding=grounding, on_wait=job.signals.progress.emit)
            except Cancelled:
                return None

        def done(result):
            if result is None:
                self.status.setText("Stopped. Your saved edits are available.")
                return
            editor = self.output if editing else self.draft
            if editing and result.text.strip() == original.strip() and editor.toPlainText().strip():
                self.status.setText("No changes applied. Your previous revision is still shown.")
                return
            self.snapshot(editor)
            old_version = self.output_version if editing else self.draft_version
            checked = not editing and not getattr(client, "simulated", False)
            version = self.store.add_version(self.project, result.text, "humanized" if editing else "draft", old_version,
                                             draft_evidence=result.evidence if checked else None,
                                             draft_omissions=result.omitted)
            if editing:
                self.output_version = version
            else:
                self.draft_version = version
            self.replace_text(editor, result.text)
            self.flush()
            message = "Draft saved."
            if editing:
                message = "Revision saved." if result.text.strip() != original.strip() else "No changes applied."
            if result.rebuilt:
                message = "Draft rebuilt using your saved notes. See Sources used."
            elif len(result.omitted) >= 3:
                message = f"Draft needs review. {len(result.omitted)} sentences were excluded. See Sources used."
            elif result.omitted:
                count = len(result.omitted)
                message += f" Removed {count} unsupported {'sentence' if count == 1 else 'sentences'}. See Sources used."
            elif checked and result.evidence:
                count = len(result.evidence)
                message += f" {count} source {'link' if count == 1 else 'links'} available."
            self.status.setText(" ".join((message, *result.notes)))

        def waiting(seconds):
            self.status.setText(f"Waiting for {config.provider} · {seconds}s left")

        Worker.start(self, work, done, self.status.setText, progress=waiting, finished=lambda: self.set_busy(False))

    def shown_editor(self):
        return self.output if self.tabs.currentIndex() == 1 else self.draft

    def show_draft_sources(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Sources used in this draft")
        dialog.resize(690, 495)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Sources used", "heading"))
        rows = self.store.rows(db.evaluations, version=self.draft_version) if self.draft_version else []
        audit = next((item["data"] for item in rows if item["data"].get("type") == "draft_evidence"), None)
        version = self.store.get(db.versions, self.draft_version) if self.draft_version else None
        if version and self.draft.toPlainText() != version["text"]:
            layout.addWidget(label("These sources apply to the saved draft before your latest edits.", "muted", True))
        if audit is None:
            layout.addWidget(label("This version has no saved source record.", "muted", True))
        else:
            entries = [f"{item['passage']}\n{item['source']}\n“{item['quote']}”" for item in audit["claims"]]
            if not entries:
                layout.addWidget(label("This draft has no linked source excerpts.", "muted", True))
            if omitted := audit.get("omitted", []):
                entries.append("Removed because the selected material did not support the wording\n\n" + "\n\n".join(omitted))
            if entries:
                layout.addWidget(text_area("\n\n".join(entries), read_only=True), 1)
        layout.addLayout(row(None, button("Done", dialog.reject, "primary")))
        dialog.exec()

    def save_version(self):
        if not self.busy:
            self.snapshot(self.shown_editor())
            self.flush()
            self.status.setText("Edits saved.")

    def snapshot(self, editor):
        editing = editor is self.output
        current_id = self.output_version if editing else self.draft_version
        version = self.store.get(db.versions, current_id) if current_id else None
        text = editor.toPlainText()
        if text.strip() and (not version or text != version["text"]):
            saved = self.store.add_version(self.project, text, "humanized" if editing else "manual", current_id)
            if editing:
                self.output_version = saved
            else:
                self.draft_version = saved

    def versions(self):
        if self.busy:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Document versions")
        dialog.resize(650, 490)
        layout = QVBoxLayout(dialog)
        versions = QListWidget()
        for record in reversed(self.store.rows(db.versions, project=self.project)):
            list_item(versions, f"Version {record['number']} · {record['origin'].title()} · "
                      f"{len(words(record['text'])):,} words", record)
        preview = text_area(placeholder="Saved drafts and revisions appear here.", read_only=True)
        versions.currentItemChanged.connect(lambda *_: preview.setPlainText((current(versions) or {}).get("text", "")))
        versions.setCurrentRow(0)
        layout.addWidget(versions)
        layout.addWidget(preview, 1)

        def restore():
            if selected := current(versions):
                editor = self.shown_editor()
                self.snapshot(editor)
                self.replace_text(editor, selected["text"])
                if editor is self.output:
                    self.output_version = selected["id"]
                else:
                    self.draft_version = selected["id"]
                self.flush()
                dialog.accept()

        layout.addLayout(row(None, button("Restore in current editor", restore, "primary")))
        dialog.exec()

    def copy(self, editor):
        QApplication.clipboard().setText(editor.toPlainText())
        self.status.setText("Copied to clipboard.")

    def export(self, editor):
        formats = {"Word (*.docx)": ".docx", "PDF (*.pdf)": ".pdf", "Text (*.txt)": ".txt",
                   "Markdown (*.md)": ".md"}
        title = "".join(char if char.isalnum() or char in " .-_" else "_" for char in self.title.text()).strip()
        path, chosen = QFileDialog.getSaveFileName(self, "Export document", (title or "Document") + ".docx",
                                                   ";;".join(formats))
        if path:
            suffix = formats.get(chosen, ".docx")
            target = Path(path)
            if target.suffix.lower() != suffix:
                target = target.with_suffix(suffix)
            try:
                export_document(target, editor.toPlainText())
                self.status.setText("Document exported.")
            except (OSError, ValueError) as error:
                warning(self, error)
