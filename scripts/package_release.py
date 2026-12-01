"""Package an already built Windows executable and its repository source."""

import argparse
import hashlib
import platform
import re
import struct
import sys
import tempfile
import tomllib
from importlib import metadata
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PyInstaller.archive.readers import CArchiveReader


ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = (".gitignore", "README.md", "CHANGELOG.md", "LICENSE", "main.py", "pyproject.toml",
              "requirements.txt", "setup.bat", "run.bat", "build.bat", "ScriptForgeAI.spec")
SOURCE_DIRECTORIES = {
    "app": {".py", ".ttf", ".txt"},
    "docs": {".md", ".png", ".txt"},
    "scripts": {".py"},
    "tests": {".py"},
}


def source_files():
    for name in ROOT_FILES:
        yield ROOT / name
    for directory, extensions in SOURCE_DIRECTORIES.items():
        for entry in sorted((ROOT / directory).rglob("*")):
            relative = entry.relative_to(ROOT)
            if (entry.is_file() and not entry.is_symlink() and entry.suffix in extensions
                    and not any(part.startswith(".") or part == "__pycache__" for part in relative.parts)):
                yield entry


def checked_executable(path):
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("Expected a Windows executable.")
        stream.seek(0x3C)
        offset, = struct.unpack("<I", stream.read(4))
        stream.seek(offset)
        if stream.read(6) != b"PE\0\0\x64\x86":
            raise ValueError("Expected an x64 Windows executable.")
    return CArchiveReader(str(path))


def dependency_notices(bundle, archive):
    embedded = next(name for name in archive.toc if name.endswith(".pyz"))
    modules = {entry.split(".")[0] for entry in archive.open_embedded_archive(embedded).toc}
    providers = metadata.packages_distributions()
    names = {name for module in modules for name in providers.get(module, ())}
    names.add("PyInstaller")
    inventory = [f"Python {platform.python_version()}", ""]
    for name in sorted(names, key=str.casefold):
        distribution = metadata.distribution(name)
        inventory.append(f"{distribution.metadata['Name']}=={distribution.version}")
        for entry in distribution.files or ():
            if not re.match(r"(?i)^(license|copying|notice|copyright)(?:$|[-_.])", entry.name):
                continue
            relative = Path(entry)
            if relative.is_absolute() or any(part in {"..", "test", "tests"} for part in relative.parts):
                continue
            path = distribution.locate_file(entry)
            if path.is_file():
                destination = Path("licenses") / name / relative
                bundle.write(path, destination.as_posix())
    python_notice = Path(sys.base_prefix) / "LICENSE.txt"
    if python_notice.is_file():
        bundle.write(python_notice, "licenses/Python-LICENSE.txt")
    bundle.writestr("build-components.txt", "\n".join(inventory) + "\n")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package(executable, output):
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    prefix = f"ScriptForgeAI-{version}"
    archive = checked_executable(executable)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as staging:
        staging = Path(staging)
        windows_zip = staging / f"{prefix}-Windows-x64.zip"
        source_zip = staging / f"{prefix}-Source.zip"
        with ZipFile(windows_zip, "w", ZIP_DEFLATED, compresslevel=6) as bundle:
            bundle.write(executable, "ScriptForgeAI.exe")
            bundle.write(ROOT / "LICENSE", "LICENSE")
            bundle.write(ROOT / "app/assets/Inter-OFL.txt", "licenses/Inter-OFL.txt")
            bundle.write(ROOT / "docs/windows-quick-start.md", "START-HERE.md")
            bundle.write(ROOT / "docs/third-party.md", "THIRD-PARTY.md")
            for notice in sorted((ROOT / "docs/licenses/qt").glob("*.txt")):
                bundle.write(notice, f"licenses/Qt/{notice.name}")
            dependency_notices(bundle, archive)
        with ZipFile(source_zip, "w", ZIP_DEFLATED, compresslevel=6) as bundle:
            for path in source_files():
                bundle.write(path, f"{prefix}/{path.relative_to(ROOT).as_posix()}")
        sums = staging / "SHA256SUMS.txt"
        sums.write_text("".join(f"{sha256(path)}  {path.name}\n" for path in (windows_zip, source_zip)), encoding="ascii")
        for path in (windows_zip, source_zip, sums):
            destination = output / path.name
            path.replace(destination)
            print(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=ROOT / "dist/ScriptForgeAI.exe")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    package(args.exe.resolve(), args.output.resolve())
