"""Check a compiled package.  Run: python tests/smoke_exe.py dist/PDF2MD"""
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_images import IMAGES_PER_PAGE, PAGES, make_pdf  # noqa: E402
from test_scans import make_scan  # noqa: E402

package = Path(sys.argv[1]).resolve()

with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / "Topal 2016 (geomorfología) de una falla.pdf"
    out = Path(tmp) / "Juan Pérez"
    make_pdf(src)
    subprocess.run([package / "pdf2md-cli.exe", src, "-o", out, "--images", "files"], check=True, timeout=600)
    links = re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", (out / f"{src.stem}.md").read_text(encoding="utf-8"))
    linked = {(out / unquote(link)).resolve() for link in links}
    assert len(linked) == PAGES * IMAGES_PER_PAGE, links
    assert linked == {p.resolve() for p in (out / f"{src.stem}_img").iterdir()}, linked
    print(f"pdf2md-cli.exe: {len(linked)} imágenes extraídas y enlazadas")

    for name, layer in (("con capa", True), ("sin capa", False)):
        src = Path(tmp) / f"escaneo {name}.pdf"
        make_scan(src, layer=layer, stamp=True)
        subprocess.run([package / "pdf2md-cli.exe", src, "-o", out], check=True, timeout=600)
        count = (out / f"{src.stem}.md").read_text(encoding="utf-8").count("alluvium")
        assert count >= 12, f"{src.name}: {count} de 16 párrafos"
        print(f"pdf2md-cli.exe: {src.name}, {count} de 16 párrafos")

app = subprocess.Popen([package / "PDF2MD.exe"])
try:
    time.sleep(30)
    assert app.poll() is None, f"PDF2MD.exe se cerró con código {app.returncode}"
    print("PDF2MD.exe: abre y sigue en marcha")
finally:
    app.kill()
(package / "pdf2md_settings.json").unlink(missing_ok=True)
