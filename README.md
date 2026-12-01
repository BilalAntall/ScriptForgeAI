# ScriptForge AI

ScriptForge AI is a Windows desktop workspace for drafting and revising academic and professional documents. It uses a saved writing profile, the supporting files you choose, and one configured model. Internet research is optional.

**Version 0.4.7 · Windows x64 · [Download from Releases](../../releases)**

[Install](#install-on-windows) · [First-run profile](#first-run-profile) · [Writing API](#connect-a-writing-api) · [Tavily and search](#optional-internet-research) · [Write and Humanize](#write-and-humanize) · [Build from source](#build-from-source)

![ScriptForge AI document chooser with nine writing formats and the option to humanize existing text](docs/screenshots/08-document-chooser.png)

## Install on Windows

1. Open [Releases](../../releases) and download **ScriptForgeAI-0.4.7-Windows-x64.zip** under the **v0.4.7** assets.
2. In File Explorer, right-click the ZIP and choose **Extract All**. Open **ScriptForgeAI.exe** from the extracted folder. The portable executable includes its Python runtime.
3. Complete the optional writing profile. Then open **Settings → Provider** and choose **Offline demo** to explore the interface or connect your own model for personalized drafts.

The Windows ZIP is an unsigned build. Compare its SHA-256 hash with the release's `SHA256SUMS.txt` when checking a downloaded copy. Use the Windows ZIP to run the app or the source archive to inspect and build it.

To update, close ScriptForge, extract the new release into its own folder, and launch it. The default workspace is stored under `%LOCALAPPDATA%\ScriptForgeAI`. You can see the active path under **Settings → Workspace**.

## First-run profile

The first launch opens **Set up your writing profile**. Use **Next** or the tabs to move between pages. Choose **Save profile** when ready, or **Skip for now** to start with an empty profile. Open **Profile** in the top bar to edit or add information later. The examples below show fictional entries.

### 1. About you

Enter your field, current stage, background, and goals. Specific, accurate details give the model material to work with. Name and location are optional and have separate controls under **Use saved material** for each project.

![About you page with fictional name, field, current stage, and graduate study goal](docs/screenshots/01-about-you.png)

### 2. Education

Use **Add degree** to record your university, degree, graduation year, and relevant coursework or academic projects. Use **Add achievement** for awards or qualifications you want available across drafts.

![Education page with an example degree and controls for adding degrees and achievements](docs/screenshots/02-education.png)

### 3. Experience

Use **Add experience** for jobs, internships, or volunteering. Use **Add research project** for academic or independent work. Describe your own contribution, your methods, and the results you can substantiate. You can also save languages, tools, and other skills.

![Experience page with an example project and fields for tools and skills](docs/screenshots/03-experience.png)

### 4. Documents

Pick a category, then choose **Add files**. Import a résumé, transcript, application instructions, or other supporting file. ScriptForge can read Word `.docx`, text-based PDF, plain text, and Markdown. Use **Read text** to inspect the extracted content. Scanned PDFs may need OCR before importing.

Importing a document saves it to your library. In a project, open **Use saved material** and check the documents you want the request to use. **Extract facts** is a separate model action. You can review extracted facts before relying on them.

![Documents page with an example CV, Add files, Read text, and fact review controls](docs/screenshots/04-documents.png)

### 5. Writing style

Set your language, spelling preference, and instructions such as “Use direct prose and short introductions.” Optionally enter an example of your own writing, record its authorship, and choose **Save sample**. Use **Save profile** when you finish.

![Writing style page with language, spelling, preferences, and optional writing sample](docs/screenshots/05-writing-style.png)

## Connect a writing API

Open **Settings → Provider**. The same configured model handles **Write** and **Humanize**.

![Provider settings with Groq selected, an empty API key field, Find models, and Test and save](docs/screenshots/06-writing-provider.png)

### Groq example

1. Create a key in your GroqCloud account. [GroqCloud API keys](https://console.groq.com/keys)
2. Choose **Groq** in ScriptForge and paste the key into **API key**. The default Groq endpoint is already configured.
3. Choose **Find models** or enter an exact model ID available to your account. Select a chat model capable of returning text.
4. Choose **Test and save**. The app sends a short test prompt to the selected model. A successful reply saves the configuration. [Groq API quickstart](https://console.groq.com/docs/quickstart)

### Other providers

| Choice in ScriptForge | Setup |
| --- | --- |
| OpenAI, Google Gemini, Anthropic, OpenRouter, or DeepSeek | Choose the matching provider, enter its API key and a model ID available to your account, then select **Test and save**. |
| OpenAI-compatible | Enable **Advanced connection settings** and enter the service's base URL, model ID, and key if required. Use the provider's API base, such as a URL ending in `/v1`, where applicable. ScriptForge accepts HTTPS URLs and HTTP loopback endpoints. |
| Ollama | Run Ollama locally, install a model, and use its exact local model name. ScriptForge's default base is `http://localhost:11434/v1`. |
| Offline demo | Select **Offline demo**, then **Test and save**. It uses sample output to demonstrate the interface without contacting a model provider. |

The provider sets model availability, account quotas, and charges. A website login or chat subscription may be separate from API access. **Keep the new key for this session only** keeps the new key in memory for the current session. Otherwise, ScriptForge uses the Windows credential manager.

## Optional internet research

**Tavily** is the independent search provider to start with for source excerpts. A writing model such as Groq generates the text. Tavily supplies public research. Set the two up separately.

![Optional research settings showing Tavily, Save key, Test connection, a search cap, and workspace usage](docs/screenshots/07-optional-research.png)

1. Create a key in the Tavily dashboard. [Tavily dashboard](https://app.tavily.com/) · [Tavily getting started](https://docs.tavily.com/)
2. Open **Settings → Optional research**. Enable **Internet research**, choose **Tavily**, paste its key, and select **Save key**.
3. Set **Maximum live searches per project**. The workspace usage display shows live searches, cache hits, and available usage counts. **Test connection** sends a public example query, which may count against your allowance.
4. In the project, choose **Use saved material**, check **Look up public sources for the audience or institution**, and choose **Done**. Give the brief a specific institution or organization so ScriptForge has a public target to search.
5. Generate or regenerate the draft. Open **Sources used** to review linked excerpts and URLs. A connection test confirms API access. Review the resulting sources for the specific claims you plan to use.

**Brave Search** is also available in settings. In 0.4.7 it can return search snippets, while the independent draft evidence path uses original page excerpts supplied by Tavily. If you have a specific primary source, you can import it as **Application instructions** and select it for the draft. [Brave Search API quickstart](https://api-dashboard.search.brave.com/documentation/quickstart)

**Provider-native grounding** uses the connected Google Gemini model's credentials when the model and plan support Google Search. Gemini controls its grounded queries and billing. [Google Search grounding documentation](https://aistudio.google.com/docs/google-search)

Leave research off for documents that only need your saved information or selected files. A valid writing model is enough to draft or revise.

## Write and Humanize

### Generate a draft

1. Choose a document type. There are formats for statements of purpose, research statements, personal statements, scholarship essays, motivation letters, research proposals, cover letters, academic or work emails, and custom documents.
2. Add the audience, purpose, required questions, and formatting rules in the **Writing brief**. Enter the target institution or organization and a **word limit** if applicable. The limit is a ceiling, and the length depends on the material supplied.
3. Review **Use my saved profile and writing style**. Open **Use saved material** to choose individual files and optional research.
4. Select **Generate draft**. Edit the result in place. Under **Sources used**, check the wording tied to evidence and any wording removed by the app. If the brief requires faculty fit, provide relevant material or enable research.
5. Use **Versions** to compare or restore an earlier draft. Use **Copy** or **Export** when ready. Export formats include DOCX, PDF, plain text, and Markdown.

### Revise existing text

1. In a project, choose **Humanize this draft**, or choose **Humanize existing text** from the document chooser.
2. Review the text in **Original**. You can paste or import a document. Under **Show writing preferences**, add optional voice instructions or a sample.
3. Choose **Humanize**. Review the editable revision next to the original. The app checks for changes to protected details such as dates, quantities, and identifiers, and may retain original wording where it detects a change.
4. Check names, figures, and the intended meaning before copying or exporting.

## Your data and common issues

- **Local storage.** ScriptForge stores the profile, uploaded files, drafts, versions, and search cache in its workspace. **Settings → Workspace** offers backup and restore. Workspace backups contain personal material.
- **Cloud requests.** When you generate with a hosted provider, ScriptForge sends the brief and the material selected for that request. Humanize sends the original, relevant formatting information, and any voice material you supply. Independent search queries use the public application target.
- **Evidence and conflicts.** **Sources used** helps you review claims. The checks can miss conflicts between sources or subtle changes in meaning. Confirm competing dates or figures in the underlying records and update your profile or project materials before using the draft.
- **A draft looks short.** Check whether your CV, transcript, and any required public sources were selected. ScriptForge can rebuild a heavily cut SOP using approved notes and flags drafts or faculty fit that still need review.
- **The API key or model is rejected.** Confirm the provider, account permissions, and exact model ID in **Settings → Provider**. Re-run **Test and save**.
- **A request times out or hits a limit.** Check the provider dashboard and try a smaller set of materials. **Advanced connection settings** includes a request deadline and maximum output tokens. **Stop** cancels the local request worker and retains saved edits.

See [Troubleshooting](docs/troubleshooting.md) and [Architecture](docs/architecture.md).

## Build from source

Install 64-bit Python 3.11 or newer on Windows. Open PowerShell in the repository root and run these commands.

```powershell
.\setup.bat
.\run.bat
```

Run the automated tests and build the portable executable.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m pytest -q
Remove-Item Env:QT_QPA_PLATFORM
.\build.bat
```

`build.bat` writes `dist\ScriptForgeAI.exe`. See [Release packaging](docs/releasing.md) to reproduce the ZIP files and publish them as assets alongside the source on GitHub. Live API tests are opt-in and use synthetic text.

## License

ScriptForge AI is distributed under the [GNU Affero General Public License v3.0 or later](LICENSE). The Inter font includes its [SIL Open Font License](app/assets/Inter-OFL.txt).
