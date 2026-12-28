"""Run the installed desktop or CLI with the explicit bundle layout."""
import os
import runpy
import sys
from pathlib import Path
resources = Path(__file__).resolve().parent
entry = Path(sys.argv.pop(1))
source = resources / "product"
sys.path.insert(0, str(source))
sys.path.insert(1, str(source / "prism"))
sys.frozen = True
sys._MEIPASS = str(source)
sys.executable = str(entry)
sys.argv[0] = str(entry)
# Keep optional downloads outside the signed application bundle.
shared = Path.home() / "Library" / "Application Support" / "QQ Daddy"
if (resources / "edition-lite").exists():
    import product_edition
    product_edition.current = product_edition.LITE
    os.environ.setdefault("QQ_DADDY_SETTINGS_DIR", str(shared / "Lite Settings"))
    runpy.run_module("qq_ai_daddy", run_name="__main__")
    sys.exit(0)
# A legacy or pre-split build still needs the per-user model links.
if not (resources / "external-stems.list").exists():
    models = shared / "Models" / "Song"
    models.mkdir(parents=True, exist_ok=True)
    for base in (resources / "Models" / "Song").iterdir():
        link = models / base.name
        if not os.path.lexists(link):
            try: link.symlink_to(base)
            except FileExistsError: pass
    os.environ.setdefault("QQ_DADDY_SONG_MODELS", str(models))
cache = shared / "Cache"
cache.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("NUMBA_CACHE_DIR",str(cache / "numba"))
os.environ.setdefault("PYTHONDONTWRITEBYTECODE","1")
runpy.run_module("qq_ai_daddy",run_name="__main__")

