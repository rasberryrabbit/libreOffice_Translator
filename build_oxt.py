from pathlib import Path
import shutil
import zipfile

ROOT = Path(__file__).resolve().parent
EXT = ROOT / "extension"
PYDIR = EXT / "Scripts" / "python"
PKG = PYDIR / "translator"
PKG.mkdir(parents=True, exist_ok=True)
for src in sorted((ROOT / "translator").glob("*.py")):
    # Copy every provider/helper module so new files are bundled automatically.
    shutil.copyfile(src, PKG / src.name)
OUTPUT = ROOT / "CalcTranslator.oxt"
with zipfile.ZipFile(OUTPUT, "w", zipfile.ZIP_DEFLATED) as zf:
    for path in sorted(EXT.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            zf.write(path, path.relative_to(EXT).as_posix())
print(OUTPUT)
