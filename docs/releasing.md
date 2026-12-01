# Prepare a GitHub release

The repository holds the source, tests, setup and build scripts, README, and screenshots. GitHub Releases holds the portable Windows ZIP and its checksums.

## Build and package

Run these commands from the repository on 64-bit Windows with the local Python environment set up.

```powershell
.\build.bat
.\.venv\Scripts\python.exe .\scripts\package_release.py --exe .\dist\ScriptForgeAI.exe --output .\dist\0.4.7
```

To package the verified versioned executable that already ships with this release kit, use `--exe .\dist\0.4.7\ScriptForgeAI.exe`. The script reads the version from `pyproject.toml` and stages these artifacts.

- **ScriptForgeAI-0.4.7-Windows-x64.zip** holds the portable executable, quick start, project license, and bundled component notices.
- **ScriptForgeAI-0.4.7-Source.zip** holds the same project sources, tests and illustrated documentation that belong in the repository.
- **SHA256SUMS.txt** records both ZIP hashes.

For a local executable check, run `ScriptForgeAI.exe --data-dir <empty-test-folder> --smoke-test` with a separate test folder. This exercises a loopback provider with synthetic text and uses no real API credentials. An automated smoke test can set `QT_QPA_PLATFORM=offscreen`. Verify from a fresh Windows account or machine if you are testing setup for new users.

## Publish in the same repository

1. Create or open the destination GitHub repository and clone it locally. Extract **ScriptForgeAI-0.4.7-Source.zip** and put the contents of its top-level folder in the clone root. The root should contain `README.md`, `app/`, `docs/`, `tests/`, `scripts/`, and the build files.
2. Commit and push that source tree. Keep the archive itself, build intermediates, environment, credentials, and workspace data out of the source commit.
3. Go to **Releases → Draft a new release**. Create tag **v0.4.7** at the commit containing that version.
4. Use [the prepared release notes](release-v0.4.7.md). Attach the Windows ZIP, the matching source ZIP, and `SHA256SUMS.txt`. GitHub also supplies an automatic archive of the tagged source.
5. Preview the README and verify that all screenshot paths load and both archives can be downloaded. Publish when the source and assets are ready. [GitHub's release guide](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

To compare the Windows download against the release hash on Windows, run `Get-FileHash -Algorithm SHA256 .\ScriptForgeAI-0.4.7-Windows-x64.zip` in PowerShell.
