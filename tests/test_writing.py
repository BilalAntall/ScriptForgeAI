import json
from multiprocessing import active_children
from threading import Event
from time import monotonic, sleep

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFileDialog, QListWidget, QPushButton

from app import store as db
from app.content import export_document, extract, ingest
from app.main import Window
from app.maintenance import backup_workspace, restore_workspace
from app.provider_process import RequestDeadline, isolated_chat
from app.providers import Cancelled, ProviderError, adapter, check_cancel
from app.types import ProviderConfig, Reply, Usage
from app.writing import DOCUMENT_FORMATS, KINDS, preservation_notes, requirements_from_brief, write_document
from writing_fixtures import mock_provider_worker


ORIGINAL = "In order to test the model at the University of Nebraska, I used 75 images in 2024."
REVISED = "To test the model at the University of Nebraska, I used 75 images in 2024."


class MemoryCredentials:
    def __init__(self):
        self.keys = {"A": "synthetic-original-key", "B": "legacy-unused-key"}

    def get(self, slot):
        return self.keys.get(slot, "")

    def save(self, slot, key, _session_only):
        self.keys[slot] = key

    def clear(self, slot):
        self.keys.pop(slot, None)


def provider(store, name="Offline demo"):
    store.save(db.providers, "A", ProviderConfig(provider=name, model="scriptforge-demo").model_dump())


def wait_for(qt, predicate, seconds=6):
    end = monotonic() + seconds
    while not predicate() and monotonic() < end:
        qt.processEvents()
        sleep(.01)
    assert predicate()


def test_humanization_is_one_plain_request_with_selected_voice_context(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Cover letter", "Sample letter", {})
    config = ProviderConfig(provider="Groq", model="sample")
    client = adapter(config, "synthetic-key")
    calls = []

    def request(_client, system, payload, **kwargs):
        calls.append((system, json.loads(payload), kwargs))
        return Reply(text=REVISED, usage=Usage(input=45, output=20))

    result = write_document(store, project, client,
                            {"document_type": "Cover letter", "voice_sample": "I start with a concrete detail.",
                             "voice_preferences": "Plain language."}, Event(), original=ORIGINAL, request=request)
    assert result.text == REVISED and not result.notes and result.tokens == 65
    assert len(calls) == 1
    system, payload, kwargs = calls[0]
    assert kwargs["attempts"] == 1 and "schema" not in kwargs and kwargs["grounding"] is False
    assert payload["original"] == ORIGINAL and payload["voice_sample"].startswith("I start")
    assert "Never add facts" in system
    assert store.rows(db.provider_usage)[0]["data"]["tokens"] == 65


@pytest.mark.parametrize("kind", KINDS)
def test_document_generation_for_multiple_formats_and_word_limit(kind, tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project(kind, "Example", {})
    client = adapter(ProviderConfig(provider="Groq", model="sample"), "synthetic-key")
    brief = requirements_from_brief({}, "Discuss the main idea in up to 750 words.", 0)
    calls = []

    def request(_client, system, user, **_):
        assert "maximum is 750 words" in system
        assert DOCUMENT_FORMATS[kind] in system
        assert json.loads(user)["document_type"] == kind
        assert "original" not in json.loads(user)
        calls.append(user)
        return Reply(text=json.dumps({"document": "A synthetic example built from the selected brief.", "claims": []}))

    result = write_document(store, project, client, {"document_type": kind, "project_requirements": brief},
                            Event(), request=request)
    assert result.text and not result.notes and len(calls) == 1


def test_sop_repairs_an_unintroduced_programme_using_the_application_target(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Statement of purpose", "Example", {})
    client = adapter(ProviderConfig(provider="Groq", model="sample"), "synthetic-key")
    fragment = "The program gave me a stronger foundation for research."
    context = {"document_type": "Statement of purpose", "project_requirements":
               {"programme": "MS in Computer Science", "organization": "Example University"}}
    reply = Reply(text=json.dumps({"document": fragment, "claims": []}))
    result = write_document(store, project, client, context, Event(), request=lambda *_a, **_kw: reply)
    assert result.text == ("I am applying for admission to the MS in Computer Science at Example University.\n\n"
                           "My prior training gave me a stronger foundation for research.")
    assert result.evidence[0]["source"] == "Application target from the brief"


def test_humanize_shows_safe_edits_and_keeps_protected_details_in_the_editor(tmp_path, qt, monkeypatch):
    store = db.Store(tmp_path)
    provider(store, "Groq")
    project = store.create_project("Statement of purpose", "Example", {})
    window = Window(store, MemoryCredentials(), onboarding=False)
    window.open_studio(project, humanize=True)
    studio = window.centralWidget()
    original = ("The program gave me practical experience. In order to validate YOLOv8, I used 75 images over six months.\n\n"
                "At this point in time, further work remains.")
    proposal = ("The program gave me practical experience. I validated YOLOv9 using 90 images over five months.\n\n"
                "Further work remains.")
    studio.original.setPlainText(original)
    monkeypatch.setattr("app.ui.studio.write_document", lambda *args, **kwargs: write_document(
        *args, **kwargs, request=lambda *_a, **_k: Reply(text=proposal)))
    studio.humanize_button.click()
    wait_for(qt, lambda: not studio.jobs)
    assert studio.original.toPlainText() == original
    assert studio.output.toPlainText() == (
        "My prior training gave me practical experience. In order to validate YOLOv8, I used 75 images over six months.\n\n"
        "Further work remains.")
    assert "Kept original wording" in studio.status.text()
    assert store.rows(db.versions, project=project)[-1]["origin"] == "humanized"
    window.close()


def test_preservation_checks_and_incomplete_output(tmp_path):
    changed = preservation_notes(ORIGINAL, "To test the model, I used 90 images in 2024.")
    assert len(changed) == 2 and "University of Nebraska" in changed[1]
    client = adapter(ProviderConfig(provider="Groq", model="sample"), "synthetic-key")
    store = db.Store(tmp_path)
    project = store.create_project("Custom document", "Saved", {})
    with pytest.raises(ProviderError, match="complete document"):
        write_document(store, project, client, {}, Event(), original=ORIGINAL,
                       request=lambda *_a, **_k: Reply(text="An unfinished answer", finish_reason="length"))
    assert not store.rows(db.versions, project=project)


@pytest.mark.parametrize("kind", ["Statement of purpose", "Cover letter"])
def test_chooser_and_editor_support_generation_and_humanize(tmp_path, qt, kind):
    store = db.Store(tmp_path)
    provider(store)
    window = Window(store, MemoryCredentials(), onboarding=False)
    window.show()
    qt.processEvents()
    buttons = {widget.accessibleName(): widget for widget in window.findChildren(QPushButton)}
    assert set(KINDS) <= set(buttons)
    QTest.mouseClick(buttons[kind], Qt.MouseButton.LeftButton)
    studio = window.centralWidget()
    assert studio.kind == kind and studio.tabs.tabText(1) == "Humanize"
    studio.instructions.setPlainText("Apply for an internship.")
    studio.generate.click()
    wait_for(qt, lambda: not studio.jobs)
    assert kind in studio.draft.toPlainText()
    studio.handoff.click()
    assert studio.original.toPlainText() == studio.draft.toPlainText()
    studio.original.setPlainText(ORIGINAL)
    studio.humanize_button.click()
    wait_for(qt, lambda: not studio.jobs)
    assert not studio.output.isReadOnly()
    assert studio.original.toPlainText() == ORIGINAL and studio.output.toPlainText() == REVISED
    assert studio.original_count.text().endswith(" words") and studio.output_count.text().endswith(" words")
    studio.copy_output.click()
    assert qt.clipboard().text() == REVISED
    studio.output.insertPlainText("Testing ")
    studio.output.undo()
    assert studio.output.toPlainText() == REVISED
    studio.output.appendPlainText("A local edit.")
    ident = studio.project
    window.close()
    reopened = Window(db.Store(tmp_path), MemoryCredentials(), onboarding=False)
    surface = reopened.centralWidget()
    assert surface.project == ident and surface.original.toPlainText() == ORIGINAL
    assert surface.output.toPlainText().endswith("A local edit.")
    history = store.rows(db.versions, project=ident)
    assert {version["origin"] for version in history} == {"draft", "humanized"}
    reopened.close()


def test_legacy_saved_draft_credentials_and_backup(tmp_path, qt):
    store = db.Store(tmp_path / "existing")
    credentials = MemoryCredentials()
    provider(store, "Groq")
    store.save(db.providers, "B", {"slot": "B", "provider": "Groq", "model": "legacy"})
    store.save(db.profiles, "main", {"name": "Synthetic researcher"})
    project = store.create_project("Statement of purpose", "Earlier SOP", {"word_limit": "750"})
    version = store.add_version(project, ORIGINAL, "agent")
    store.save_editor(project, {"buffer": "Saved editable text", "buffer_base": version})
    store.save(db.settings, "last_project", {"id": project})
    source = tmp_path / "sample.txt"
    source.write_text("An authored writing sample.", encoding="utf-8")
    ingest(store, source, "Writing sample")
    window = Window(store, credentials, onboarding=False)
    assert window.centralWidget().draft.toPlainText() == "Saved editable text"
    assert window.centralWidget().limit.value() == 750
    assert store.data(db.providers, "A")["provider"] == "Groq"
    assert credentials.get("A") == "synthetic-original-key"
    assert store.data(db.providers, "B")["model"] == "legacy"
    window.close()
    archive = tmp_path / "workspace.zip"
    backup_workspace(store, archive)
    recovered = db.Store(tmp_path / "restored")
    restore_workspace(recovered, archive)
    assert recovered.get(db.versions, version)["text"] == ORIGINAL
    assert recovered.rows(db.samples)[0]["text"] == "An authored writing sample."
    file = tmp_path / "humanized.docx"
    export_document(file, REVISED)
    assert REVISED in extract(file)


def test_import_and_restore_humanized_version_keeps_original(tmp_path, qt, monkeypatch):
    store = db.Store(tmp_path)
    provider(store)
    window = Window(store, MemoryCredentials(), onboarding=False)
    ident = store.create_project("Statement of purpose", "Imported statement", {})
    earlier = store.add_version(ident, REVISED, "humanized")
    window.open_studio(ident, humanize=True)
    studio = window.centralWidget()
    file = tmp_path / "existing.txt"
    file.write_text(ORIGINAL, encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(file), ""))
    studio.import_button.click()
    wait_for(qt, lambda: not studio.jobs)
    studio.output.appendPlainText("Keep this previous edit in history.")

    def restore(dialog):
        dialog.findChild(QListWidget).setCurrentRow(0)
        action = next(widget for widget in dialog.findChildren(QPushButton)
                      if widget.text() == "Restore in current editor")
        action.click()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", restore)
    studio.versions()
    assert studio.original.toPlainText() == ORIGINAL
    assert studio.output.toPlainText() == REVISED and studio.output_version == earlier
    assert store.rows(db.versions, project=ident)[-1]["text"].endswith("Keep this previous edit in history.")
    window.close()


def test_large_ipc_reply_deadline_and_stop(monkeypatch):
    monkeypatch.setattr("app.provider_process.provider_worker", mock_provider_worker)
    client = adapter(ProviderConfig(provider="Ollama", model="synthetic", timeout=15), "")
    content = ORIGINAL * 240
    kwargs = {"check_control": lambda: None, "on_wait": None}
    assert isolated_chat(client, "echo", content, **kwargs).text == content
    children = {child.pid for child in active_children()}
    client.config.timeout = 5
    started = monotonic()
    with pytest.raises(RequestDeadline):
        isolated_chat(client, "stall", content, **kwargs)
    assert 4.8 <= monotonic() - started < 12
    assert {child.pid for child in active_children()} <= children
    cancel = Event()
    client.config.timeout = 20

    def stop(seconds):
        if seconds <= 19:
            cancel.set()

    started = monotonic()
    with pytest.raises(Cancelled):
        isolated_chat(client, "stall", content, check_control=lambda: check_cancel(cancel), on_wait=stop)
    assert monotonic() - started < 8
