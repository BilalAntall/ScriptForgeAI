# Changelog

## 0.4.7 · Recover short statements from saved notes

- Include longer approved background and goals in draft requests.
- Recover exact application target statements and rebuild heavily cut SOPs from approved first-person notes.
- Flag missing faculty sources and heavily cut drafts that still need review.

## 0.4.6 · Coherent drafts after evidence checks

- Remove sections and list introductions left empty by evidence checks.
- Restore missing SOP context from the approved application target and saved education.
- Require public evidence for faculty, assistantships, collaborations, resources, and institutional claims.

## 0.4.5 · Document formats and safer rewrites

- Give each document type its own structure and orient SOP openings using the saved application target.
- Show Humanize edits while restoring original wording around changed protected details.

## 0.4.4 · Save supported draft text

- Recover missing evidence links for exact saved profile details and preserve the draft when individual sentences lack support.
- Show removed sentences in Sources used so users can review them without generating again.

## 0.4.3 · Windows provider connection

- Include the Python build runtime's certificate distrust list in the Windows executable when required.
- Exercise the packaged request worker through an HTTP round trip during the startup smoke test.

## 0.4.2 · Grounded drafts

- Use current SQLite profile details and selected documents as explicit evidence for drafting.
- Check common factual claims against exact source excerpts before saving. View them using **Sources used**.
- Stop a humanization result from replacing a saved revision when the output changes a number, date, or institution.

## 0.4.1 · Writing profile and startup questions

- Restore the optional startup questionnaire and add a permanent Profile button.
- Edit saved education, experience, goals, skills, supporting documents and writing samples.
- Use the saved profile for personalised drafts, with controls for which details to share per project.

## 0.4.0 · Simplified writing and humanizing

- Keep all document formats in a quick chooser and use one configured model to draft or humanize.
- Edit original and humanized text side by side, with optional preferences, writing samples, and word counts.
- Preserve earlier projects, version history, documents, profiles, and credential storage.
- Save edits locally and export to Word, PDF, text, or Markdown.

## 0.3.5 · Request deadlines

- Isolate model requests so the desktop can stop a stalled connection at the configured deadline or on cancellation.
- Show the remaining time for an active model request and retry once with a smaller request after an ambiguous interruption.
- Mark unfinished runs as interrupted when reopening a workspace, with their checkpoints available.

## 0.3.4 · Fresh drafts and a simpler War Room

- Start a new draft from approved evidence when the user asks to write the whole document again. Keep the earlier version in the timeline.
- Use a smaller request for the first retry after an interrupted provider response and surface repeated interruptions directly.
- Give the War Room one view selector and keep the saved draft available when review is interrupted.

## 0.3.3 · Review recovery and length limits

- Route overlength drafts through a shortening pass before spending model tokens on a full critique.
- Recover from provider-side schema validation errors using a smaller JSON request and the same local evidence checks.
- Keep relevant original evidence excerpts in shorter requests and report the specific limit that stops a run.

## 0.3.2 · Evidence-grounded review

- Added independent claim audits, severity-based issue tracking, admissions assessment, and a weighted review rubric.
- Tavily research now caches original page text alongside search findings. The reviewer checks exact evidence for claims.
- Bound approval and human handoff to a specific draft and brief. Failed validation can trigger further revision within the run budget.
- Added issue and evidence inspection, version-specific acceptance of major issues, and writing-sample authorship in the workspace.

## 0.3.1 · Autonomous run recovery

- Added native JSON responses for supported providers, with reasoning kept separate from the final answer.
- Added saved checkpoints, automatic correction of malformed and truncated responses, cooldowns and network retry.
- Kept writer and critic approval tied to the same version in Fast, Balanced and Deep workflows.
- Added sanitized run diagnostics, Pause, Stop and Cancel controls, and remembered project sharing choices.

## 0.3.0 · Local test preview

- Introduced the three-pane workspace, project dashboard and Agent War Room in new dark and light themes.
- Added resumable human verification, evidence-backed answers, independent final validation and explicit version approval.
- Added protected paragraphs, targeted patches, editor autosave, compliance checks and atomic document export.
- Added Writing DNA preferences, searchable knowledge cards, a research workspace and an offline experiment lab.
- Added provider quota groups, refinement modes, local-only runs and opt-in live tests.

## 0.2.0

- Linked Agent B’s authentication to Agent A while retaining independent model selection.
- Added research configuration, Tavily basic search, native Gemini grounding on either agent, and workspace search usage.
- Added shared SQLite caching, project search limits, and independent research requests from the writer and critic.
- Honored provider retry intervals and compressed optional context locally to conserve tokens.

## 0.1.0

- Added guided first-run and project setup with saved progress and optional questions.
- Added independent writer and critic roles, offline demonstration mode, and resumable revisions.
- Added document import, fact verification, local style calibration, version history, and academic document export.
- Added optional grounded research, local workspace backups, and Windows packaging.
