from time import monotonic, sleep

from PySide6.QtWidgets import QDialog, QLineEdit, QPushButton

from app import store as db
from app.main import Window
from app.types import ProviderConfig
from app.ui.profile import ProfileDialog
from app.writing import WritingResult


class Credentials:
    def get(self, _slot):
        return "synthetic-profile-test-key"


def wait_for(qt, predicate):
    until = monotonic() + 6
    while not predicate() and monotonic() < until:
        qt.processEvents()
        sleep(.01)
    assert predicate()


def test_new_workspace_offers_questions_and_profile_can_be_reopened(tmp_path, qt, monkeypatch):
    store = db.Store(tmp_path)
    opened = []

    def complete(dialog):
        opened.append(dialog.startup)
        assert [dialog.tabs.tabText(index) for index in range(dialog.tabs.count())] == [
            "About you", "Education", "Experience", "Documents", "Writing style"]
        dialog.fields["name"].setText("Synthetic Applicant")
        dialog.fields["discipline"].setText("Computer science")
        dialog.fields["goals"].setPlainText("Research reliable camera calibration.")
        dialog.finish()
        return dialog.result()

    monkeypatch.setattr(ProfileDialog, "exec", complete)
    window = Window(store, Credentials())
    window.show()
    wait_for(qt, lambda: len(opened) == 1)
    assert opened == [True]
    assert store.data(db.settings, "onboarding")["complete"]
    assert store.data(db.profiles, "main")["discipline"] == "Computer science"
    profile = next(button for button in window.findChildren(QPushButton) if button.text() == "Profile")
    profile.click()
    assert opened == [True, False]
    window.close()
    reopened = Window(db.Store(tmp_path), Credentials())
    reopened.show()
    qt.processEvents()
    assert opened == [True, False]
    reopened.close()


def test_profile_updates_original_education_and_uses_it_for_drafting(tmp_path, qt, monkeypatch):
    store = db.Store(tmp_path)
    profile = {"name": "Synthetic Applicant", "discipline": "Engineering", "legacy": "Preserve this field"}
    store.save(db.profiles, "main", profile)
    degree = store.add(db.degrees, profile="main", data={"degree": "BS Engineering", "school": "Example University"})
    store.save(db.providers, "A", ProviderConfig(provider="OpenAI", model="sample").model_dump())
    project = store.create_project("Statement of purpose", "Synthetic application", {})
    window = Window(store, Credentials(), onboarding=False)

    def add_details(dialog):
        assert dialog.windowTitle() == "Edit degree"
        graduation = next(widget for widget in dialog.findChildren(QLineEdit)
                          if widget.accessibleName() == "Graduation year")
        graduation.setText("2025")
        save = next(button for button in dialog.findChildren(QPushButton) if button.text() == "Save entry")
        save.click()
        return dialog.result()

    def edit_profile(dialog):
        dialog.fields["goals"].setPlainText("Study robust calibration methods.")
        dialog.fields["language"].setText("English")
        dialog.fields["dialect"].setCurrentText("British English")
        dialog.skill_fields["languages"].setText("Python and R")
        dialog.sample.setPlainText("I started by testing the simplest explanation.")
        education = dialog.tabs.widget(1)
        edit = next(button for button in education.findChildren(QPushButton) if button.text() == "Edit")
        edit.click()
        dialog.finish()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", add_details)
    monkeypatch.setattr(ProfileDialog, "exec", edit_profile)
    window.show_profile()
    assert store.get(db.degrees, degree)["data"]["graduation"] == "2025"
    assert store.data(db.profiles, "main")["legacy"] == "Preserve this field"
    window.open_studio(project)
    studio = window.centralWidget()
    assert studio.profile_choice.isChecked()
    contexts = []

    def capture(_store, _project, _client, context, _cancel, **_):
        contexts.append(context)
        return WritingResult("A synthetic draft.")

    monkeypatch.setattr("app.ui.studio.write_document", capture)
    studio.instructions.setPlainText("Write about the applicant's engineering education and research goals.")
    studio.generate.click()
    wait_for(qt, lambda: not studio.jobs)
    context = contexts[-1]
    assert context["verified_profile"]["goals"] == "Study robust calibration methods."
    assert context["verified_profile"]["dialect"] == "British English"
    assert "name" not in context["verified_profile"]
    assert context[db.degrees.name][0]["graduation"] == "2025"
    assert context[db.skills.name][0]["skills"] == "Python and R"
    assert context["writing_samples"] == ["I started by testing the simplest explanation."]
    studio.profile_choice.setChecked(False)
    studio.generate.click()
    wait_for(qt, lambda: not studio.jobs)
    assert "verified_profile" not in contexts[-1] and contexts[-1]["writing_samples"] == []
    studio.original.setPlainText("In order to test the prototype, I ran a controlled experiment.")
    studio.profile_choice.setChecked(True)
    studio.humanize_button.click()
    wait_for(qt, lambda: not studio.jobs)
    assert "verified_profile" not in contexts[-1]
    window.close()
