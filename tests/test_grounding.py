import json
from threading import Event
from time import monotonic, sleep

import pytest
from PySide6.QtWidgets import QDialog, QPlainTextEdit

from app import store as db
from app.content import context_package
from app.grounding import sources_from_context, verify_draft
from app.main import Window
from app.providers import ProviderError, adapter
from app.types import ProviderConfig, Reply, Source
from app.writing import write_document


def response(document, *, passage=None, source=None, quote=None):
    claims = [{"passage": passage or document, "source": source, "quote": quote}] if source else []
    return json.dumps({"document": document, "claims": claims})


def test_draft_uses_current_sqlite_material_and_stores_source_evidence(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Statement of purpose", "Synthetic", {"word_limit": "750"})
    store.save(db.profiles, "main", {"name": "Private Name", "goals": "I plan to study camera calibration."})
    store.save(db.profiles, "main", {"name": "Private Name", "goals": "I plan to study visual odometry."})
    store.add(db.degrees, profile="main", data={"degree": "BS Engineering", "school": "Example University"})
    store.add(db.samples, text="I won an award in 2040.")
    approved = json.loads(context_package(db.Store(tmp_path), project, {"profile": True}))
    client = adapter(ProviderConfig(provider="Groq", model="synthetic"), "synthetic-key")
    calls = []

    def send(_client, system, payload, **kwargs):
        calls.append(payload)
        inputs = json.loads(payload)
        assert "evidence_sources" in inputs and kwargs["attempts"] == 1
        assert "Private Name" not in payload and "2040" not in payload and "camera calibration" not in payload
        assert "visual odometry" in payload and "exact source excerpt" in system
        record = next(key for key, item in inputs["evidence_sources"].items() if "BS Engineering" in item["text"])
        return Reply(text=response("I earned a BS Engineering degree from Example University.", source=record,
                                   quote="degree: BS Engineering\nschool: Example University"))

    result = write_document(store, project, client, approved, Event(), request=send)
    assert len(calls) == 1 and len(result.evidence) == 1
    assert result.evidence[0]["source"] == "Saved profile · Education"
    version = store.add_version(project, result.text, "draft", draft_evidence=result.evidence)
    row = store.rows(db.evaluations, version=version)[0]
    assert row["data"]["claims"][0]["quote"] == "degree: BS Engineering\nschool: Example University"


@pytest.mark.parametrize(("claim", "quote"), [
    ("I completed a six-month internship in visual calibration.", "I completed a summer internship in visual calibration."),
    ("I achieved a weighted F1 score of 0.84.", "I achieved an accuracy score of 0.84."),
    ("I improved average precision from 0.31 to 0.48.", "I improved average precision from 0.48 to 0.31."),
    ("I led the camera calibration team.", "I supported the camera calibration team."),
    ("I earned a doctoral degree in camera calibration.", "I earned a bachelor's degree in camera calibration."),
    ("I published a study on camera calibration.", "I developed a study on camera calibration."),
    ("The programme offers access to clinical datasets.", "The programme offers access to clinical datasets."),
])
def test_reusing_a_real_excerpt_cannot_validate_a_changed_claim(claim, quote):
    evidence = {"E1": {"kind": "personal", "label": "Saved profile", "text": quote}}
    with pytest.raises(ProviderError, match="factual claims could not be supported"):
        verify_draft(response(claim, source="E1", quote=quote), evidence)


def test_unsupported_or_rejected_facts_block_saving_an_empty_draft(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Statement of purpose", "Example", {})
    client = adapter(ProviderConfig(provider="Groq", model="synthetic"), "synthetic-key")
    context = {"verified_profile": {"background": "I received an award in 2023."}}
    text = "I received an award in 2023."
    with pytest.raises(ProviderError, match="No new draft was saved"):
        write_document(store, project, client, {}, Event(),
                       request=lambda *_a, **_kw: Reply(text=response(text)))
    assert not store.rows(db.versions, project=project)
    facts = sources_from_context(context)
    checked = response(text, source="E1", quote=text)
    with pytest.raises(ProviderError, match="No new draft was saved"):
        verify_draft(checked, facts, [{"action": "reject", "claim": text}])


def test_sop_keeps_supported_profile_details_and_omits_the_unsupported_sentence(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Statement of purpose", "Example", {})
    study = "I studied Data Science."
    store.save(db.profiles, "main", {"role": "Recent graduate", "background": study,
                                      "goals": "I plan to study machine learning."})
    approved = json.loads(context_package(store, project, {"profile": True}))
    client = adapter(ProviderConfig(provider="Groq", model="synthetic"), "synthetic-key")
    current_role = "I am a recent graduate."
    overclaim = ("My undergraduate training in Data Science gave me a solid grounding in machine "
                 "learning, statistics, and software engineering.")
    goal = "I plan to study machine learning."
    request_count = 0

    def send(_client, _system, payload, **kwargs):
        nonlocal request_count
        request_count += 1
        assert kwargs["attempts"] == 1
        sources = json.loads(payload)["evidence_sources"]
        record = next(key for key, entry in sources.items() if entry["text"] == study)
        claims = [{"passage": overclaim, "source": record, "quote": study},
                  {"passage": current_role, "source": ["malformed-reference"], "quote": "absent"},
                  {"passage": "The university has a robotics lab.", "source": "unrelated"}]
        return Reply(text=json.dumps({"document": f"{current_role} {overclaim} {study}\n\n{goal}", "claims": claims}))

    result = write_document(store, project, client, approved, Event(), request=send)
    assert request_count == 1
    assert result.text == f"{current_role} {study}\n\n{goal}"
    assert result.omitted == (overclaim,)
    assert any(item["passage"] == current_role and item["quote"] == "Recent graduate" for item in result.evidence)
    assert any(item["passage"] == study for item in result.evidence)
    assert any(item["passage"] == goal for item in result.evidence)


def test_style_samples_and_unselected_documents_cannot_supply_personal_facts(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Custom document", "Example", {})
    store.add(db.uploads, name="Unselected transcript.txt", file="unused.txt", kind="Transcript",
              text="I earned a degree in 2050.")
    prior = store.add(db.uploads, name="Unverified older draft.txt", file="prior.txt", kind="Prior statement",
                      text="I earned a degree in 2040.")
    approved = json.loads(context_package(store, project, {"profile": True, "documents": [prior]}))
    approved["writing_samples"] = ["I won an award in 2055."]
    assert [entry["file"] for entry in approved["document_excerpts"]] == ["Unverified older draft.txt"]
    assert not sources_from_context(approved)


def test_native_research_requires_a_provider_citation_and_cannot_support_personal_facts(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Statement of purpose", "Example", {})
    client = adapter(ProviderConfig(provider="Google Gemini", model="synthetic"), "synthetic-key")
    public = "The department offers a graduate course in visual computing."
    personal = "I received an award in 2023."
    citations = [Source(title="Example", url="https://university.example", excerpt=text,
                        status="provider-grounded", retrieved_at=db.timestamp()) for text in (public, personal)]

    def reply(document, sources):
        def send(_client, system, _payload, **kwargs):
            assert kwargs["attempts"] == 1 and kwargs["grounding"] is True
            assert 'source "native"' in system
            return Reply(text=response(document, source="native", quote=document), sources=sources)

        return send

    result = write_document(store, project, client, {}, Event(), grounding=True, request=reply(public, citations))
    assert result.evidence[0]["source"] == "Provider grounding · Example · https://university.example"
    with pytest.raises(ProviderError, match="No new draft was saved"):
        write_document(store, project, client, {}, Event(), grounding=True, request=reply(public, []))
    with pytest.raises(ProviderError, match="No new draft was saved"):
        write_document(store, project, client, {}, Event(), grounding=True, request=reply(personal, citations))


def test_humanize_restores_altered_numbers(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Cover letter", "Example", {})
    client = adapter(ProviderConfig(provider="Groq", model="synthetic"), "synthetic-key")
    result = write_document(store, project, client, {}, Event(), original="I verified 75 images.",
                            request=lambda *_a, **_kw: Reply(text="I verified 95 images."))
    assert result.text == "I verified 75 images." and "Original wording is shown" in result.notes[0]
    assert not store.rows(db.versions, project=project)


def test_sop_recovers_structure_after_removing_the_reported_claims(tmp_path):
    client = adapter(ProviderConfig(provider="Groq", model="synthetic"), "synthetic-key")
    store = db.Store(tmp_path)
    project = store.create_project("Statement of purpose", "Example", {})
    supported = "I experimented with vehicle-cabin cropping."
    result = write_document(
        store, project, client, {
            "document_type": "Statement of purpose",
            "project_requirements": {"organization": "Example University", "programme": "MS in Computer Science"},
            "academic_records": [{"degree": "BS Data Science", "school": "Example College"}],
            "verified_profile": {"background": supported},
        }, Event(), request=lambda *_a, **_kw: Reply(text=response(
            "## Academic Background\n\nI earned a doctoral degree in physics.\n\n"
            "## Research Experience\n\n"
            f"{supported} I measured 99% accuracy.\n\n"
            "This observation reinforced my interest in failure modes.\n\n"
            "## Research Interests and Objectives\n\nMy research agenda centers on three intertwined themes:\n\n"
            "1. I published a study in 2028.\n\n"
            "## Fit with UNL Faculty\n\n"
            "Among the faculty, the work of Juan Cui and Ashok Samal aligns closely with my goals.\n\n"
            "Opportunities for teaching assistantships and interdisciplinary collaborations with the College of Medicine "
            "will further prepare me.\n\n"
            "## Future Direction\n\nI look forward to developing this work through graduate study."
        )))
    assert result.text.startswith("I am applying for admission to the MS in Computer Science at Example University.")
    assert "BS Data Science" in result.text and supported in result.text
    assert "## Future Direction" in result.text
    for leftover in ("Academic Background", "This observation", "three intertwined", "Fit with UNL Faculty",
                     "Juan Cui", "Ashok Samal", "assistantships", "College of Medicine", "99%", "1."):
        assert leftover not in result.text
    assert any("Juan Cui" in line for line in result.omitted)
    assert any(item["source"] == "Saved profile · Education" for item in result.evidence)


def test_markdown_cleanup_preserves_live_lists_and_nested_sections():
    draft = ("# Proposal\n\n## Empty heading\n\n## Methods\n\nThe work has two phases:\n\n"
             "1. Establish the baseline.\n2. Compare the approaches.\n\n### Evaluation\n\n"
             "The results will be reviewed.")
    actual, _, _ = verify_draft(response(draft), {})
    assert actual == draft.replace("## Empty heading\n\n", "")


def test_short_sop_uses_full_approved_profile_notes_without_an_extra_request(tmp_path):
    store = db.Store(tmp_path)
    project = store.create_project("Statement of purpose", "Example",
                                   {"word_limit": "750", "programme": "MS in Computing",
                                    "organization": "Example University", "intake": "Fall 2027"})
    background = ("I studied camera calibration through the visual computing lab. " * 11
                  + "I also built a cardiac ultrasound restoration project to explore segmentation reliability.")
    goal = "I want to understand how restoration affects downstream segmentation."
    store.save(db.profiles, "main", {"background": background, "goals": goal})
    context = json.loads(context_package(store, project, {"profile": True}))
    assert context["verified_profile"]["background"] == background
    assert "background" not in json.loads(context_package(store, project, {})).get("verified_profile", {})
    client = adapter(ProviderConfig(provider="Groq", model="synthetic"), "synthetic-key")
    requests = []

    def send(_client, system, payload, **kwargs):
        requests.append(payload)
        assert kwargs["attempts"] == 1 and "ultrasound restoration" in payload and "around 600 words" in system
        return Reply(text=response("I am applying to the MS in Computing at Example University for Fall 2027. "
                                   "I won a national award in 2050. I led a 90-person company. "
                                   "I published 13 papers last year."))

    result = write_document(store, project, client, context, Event(), request=send)
    assert len(requests) == 1 and result.rebuilt
    assert "ultrasound restoration project" in result.text and "downstream segmentation" in result.text
    assert all(term not in result.text for term in ("2050", "90-person", "13 papers"))
    assert any(item["source"] == "Saved profile · background" for item in result.evidence)


def test_unsupported_draft_leaves_current_version_and_source_receipt_visible(tmp_path, qt, monkeypatch):
    class Credentials:
        def get(self, _slot):
            return "synthetic-grounding-test-key"

    def idle(studio):
        until = monotonic() + 5
        while studio.jobs and monotonic() < until:
            qt.processEvents()
            sleep(.01)
        assert not studio.jobs

    store = db.Store(tmp_path)
    store.save(db.profiles, "main", {"background": "I completed a summer internship."})
    store.save(db.providers, "A", ProviderConfig(provider="Groq", model="synthetic").model_dump())
    project = store.create_project("Statement of purpose", "Example", {})
    window = Window(store, Credentials(), onboarding=False)
    window.open_studio(project)
    studio = window.centralWidget()
    sent = []

    def reply(_client, _system, payload, **_kwargs):
        inputs = json.loads(payload)
        source, info = next(iter(inputs["evidence_sources"].items()))
        text = ("I completed a summer internship." if not sent else "I completed a six-month internship.")
        if len(sent) == 2:
            text += " I look forward to developing my work through graduate study."
            sent.append(text)
            return Reply(text=response(text, passage="I completed a six-month internship.", source=source,
                                       quote=info["text"]))
        sent.append(text)
        return Reply(text=response(text, source=source, quote=info["text"]))

    monkeypatch.setattr("app.ui.studio.write_document", lambda *args, **kwargs: write_document(*args, **kwargs, request=reply))
    studio.generate.click()
    idle(studio)
    assert studio.draft.toPlainText() == sent[0] and "source link available" in studio.status.text()

    checked = []

    def inspect(dialog):
        checked.append(dialog.findChild(QPlainTextEdit).toPlainText())
        return 0

    monkeypatch.setattr(QDialog, "exec", inspect)
    studio.draft_sources.click()
    assert "Saved profile · background" in checked[0] and sent[0] in checked[0]
    studio.generate.click()
    idle(studio)
    assert "No new draft was saved" in studio.status.text()
    assert studio.draft.toPlainText() == sent[0]
    assert len(store.rows(db.versions, project=project)) == 1

    studio.generate.click()
    idle(studio)
    assert studio.draft.toPlainText() == "I look forward to developing my work through graduate study."
    assert "Removed 1 unsupported sentence" in studio.status.text()
    studio.draft_sources.click()
    assert "I completed a six-month internship." in checked[-1]
    assert len(store.rows(db.versions, project=project)) == 2
    window.close()
