# Architecture

The PySide6 desktop has a document chooser and two editors. Write builds a draft from the brief and any saved material the user selects. Humanize edits supplied text with the user's optional preferences and writing sample. Both use the same saved model configuration and one model request per action.

The model request runs in a stoppable child process with a wall-clock deadline. The worker and desktop exchange bounded frames through local pipes. Provider replies, quota responses, worker failures, and deadline expiry have separate errors. No API credentials are passed on the process command line.

SQLite stores projects, briefs, version history, original text and autosaved editor buffers. Existing tables remain readable so project and backup data survive the transition. The active model reuses the original writer credential entry. Earlier provider records remain archived in the workspace and are unused by the writing workflow.

Public research is optional and applies to drafting. The existing search cache and project limits are shared across requests. When an independent search provider supplies original page text, the draft receives bounded excerpts. The Humanize tab uses the original text and explicitly supplied voice material.

The editor can flag detectable changes to numbers and protected terms. Rewrites remain editable and the original text is saved separately.
