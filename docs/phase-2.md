# Phase 2 implementation audit

Historical audit of the pre-0.4 workflow. Current behavior is described in [Architecture](architecture.md).

The Phase 2 preview was tested from source with [run.bat](../run.bat). See [Release packaging](releasing.md) for current builds.

## Implemented and checked locally

| Area | Behaviour checked |
| --- | --- |
| Shell and onboarding | Three resizable panes, dark and light themes, saved onboarding, source launch against a fresh workspace |
| Workflow | Writer and critic checkpoints, bounded rounds, local research fallback, separate validation, cancellation and interruption recovery |
| Human review | Required verification survives reopening and records an answer, reject decision or optional skip with provenance |
| Paragraphs | Stable version-linked IDs, exact-passage replacements, invalid or locked patch rejection and explicit approval of a validated version |
| Storage and export | Existing SQLite projects survive migration, documents and version history persist, and interrupted file replacement protects an existing export |
| Providers | Shared credentials, credential separation, mocked authentication and inference, shared quota reservations, bounded retry behaviour |
| Research | Tavily and Gemini response parsing, cache reuse, request caps and research-disabled drafting |
| Local tools | Searchable fact cards, writing style preferences, deterministic brief checks and offline experiment comparisons |

## Limits to consider during testing

- Live provider and Tavily checks require opt-in credentials and explicit budgets. This preview’s verification uses the offline demo and mocked services.
- The lab exercises four orchestration paths with synthetic data and offline models. Samples are blinded and reproducibly ordered. Live experimental orchestration and scientific evaluation are future work.
- The brief checker enforces word and character limits and explicitly confirmed Markdown headings. Open-ended questions, institutional name consistency, formatting and institution AI policies remain human review items. Extraction handles explicit limits, headings and policy cues.
- Model capabilities are only shown when supported by the adapter or supplied in configuration. JSON and Gemini grounding use separate checks. Other native grounding adapters and vendor-wide capability discovery are future work.
- Knowledge search uses FTS5 where available and a local text fallback. Conflict hints are limited to differently stated values for the same labelled subject. Semantic retrieval, automated source conflict resolution and full citation verification are future work.
- Paragraph patches preserve untouched text. Multi-paragraph or structural rewrites require a documented reason and unlocked paragraphs. Inline comments are anchored to paragraph IDs and saved separately from the manuscript.
- Usage counters are local estimates unless reported by a provider. Local quota groups use logical requests and an explicitly configured provider organisation or shared endpoint. Provider-side retry accounting, exact tokenizer behaviour and billing can differ. Daily local limits reset on UTC days.
- The source smoke test reached the first window in about 2.6 seconds on this Windows environment. The sampled working set was 141 MiB on first launch and 145 MiB after opening the three-pane workspace. Clean-machine installation tests, broader display scaling tests and sustained memory profiling are pending.

## Security findings and corrections

| Finding | Local correction |
| --- | --- |
| Exports wrote directly over the destination | Document exports, history ZIPs and backups write a temporary sibling file and replace the destination after success |
| A failed restore could leave replaced data after an error | Restore snapshots the previous SQLite database and restores it with the prior documents on failure |
| An interrupted inference could lose spending reservations | Workflow checkpoints persist the reserved budget before inference and account for an interrupted request conservatively |
| Project notes could be sent outside the preview if loaded directly | Paragraph comments appear in the editable context preview before an external run |
| Pasted credentials could be repeated in prompts or activity output | Previews and visible activity mask known active credentials in addition to common key formats |
| Generated Markdown may contain links or images | The document viewer disables automatic resource loading and external navigation |

SQLite and document files contain private workspace information. API credentials use OS credential storage or opt-in session memory. External providers receive the approved context, generated draft and feedback necessary for the run. Provider retention policies apply to external requests. Local-only runs enforce loopback endpoints or the offline demo and disable internet research.

## Main implementation files

- Desktop shell and tools in [studio.py](../app/ui/studio.py), [dashboard.py](../app/ui/dashboard.py), [review_tools.py](../app/ui/review_tools.py) and [workspaces.py](../app/ui/workspaces.py)
- Orchestration and validation in [workflow.py](../app/workflow.py), [reviews.py](../app/reviews.py), [manuscript.py](../app/manuscript.py) and [compliance.py](../app/compliance.py)
- Persistence, privacy and quotas in [store.py](../app/store.py), [knowledge.py](../app/knowledge.py), [content.py](../app/content.py), [maintenance.py](../app/maintenance.py) and [quotas.py](../app/quotas.py)
- Tests in [test_phase2.py](../tests/test_phase2.py) and [test_live.py](../tests/test_live.py)
