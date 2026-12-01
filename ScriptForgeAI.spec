import ssl
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

datas = [("LICENSE", "."), ("app/assets", "app/assets")]
# This Python distribution loads an additional distrust list from beside ssl.py.
runtime_distrust_list = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
if runtime_distrust_list.is_file():
    datas.append((str(runtime_distrust_list), "."))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=collect_submodules("keyring.backends"),
    excludes=["tkinter", "pytest", "PyQt5", "PyQt6", "__main__"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="ScriptForgeAI",
    console=False,
    debug=False,
    strip=False,
    upx=False,
)
