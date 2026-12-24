"""Image extraction must work with any file or folder name.  Run: python -m unittest discover tests"""
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf  # noqa: E402

from pdf2md import core  # noqa: E402

PAGES, IMAGES_PER_PAGE = 4, 2


def make_pdf(path: Path) -> None:
    """Every page starts and ends with a picture, like a paper full of figures."""
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 100), 0)
    for x in range(200):
        for y in range(100):
            pix.set_pixel(x, y, (x * 3 % 256, y * 2, x * y // 40 % 256))
    for n in range(PAGES):
        page = doc.new_page()
        page.insert_image((100, 60, 500, 260), pixmap=pix)
        page.insert_textbox((60, 300, 540, 520), f"Tramo {n}: el escarpe de falla muestra retroceso. " * 12, fontsize=10)
        page.insert_image((100, 540, 500, 740), pixmap=pix)
    doc.save(path)
    doc.close()


class ImageExtraction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.pdf = cls.tmp / "base.pdf"
        make_pdf(cls.pdf)

    def check(self, stem, folder, **options):
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        src = root / f"{stem}.pdf"
        shutil.copy(self.pdf, src)
        out = root / folder
        out.mkdir()
        res = core.convert(src, core.Options(images="files", ocr="off", **options), out)
        self.assertEqual(res.error, "")
        core.save(res, out)
        links = re.findall(r"!\[[^\]]*\]\(([^)\s]+)\)", res.output.read_text(encoding="utf-8"))
        self.assertEqual(len(set(links)), PAGES * IMAGES_PER_PAGE)
        linked = {(out / unquote(link)).resolve() for link in links}
        self.assertEqual(linked, {p.resolve() for p in (out / f"{stem}_img").iterdir()})
        # Nothing may be written outside the folders we asked for.
        self.assertEqual({p.name for p in root.iterdir()}, {src.name, folder})
        self.assertEqual({p.name for p in out.iterdir()}, {f"{stem}.md", f"{stem}_img"})
        return links

    def test_names(self):
        for stem, folder in [
            ("simple", "salida"),
            ("Topal_etal2016_Tectonic geomorphology of a large normal fault", "markdown"),
            ("simple", "Juan Pérez (copia)"),
            ("Guía metodológica (2) [final] – ñ", "Año 2026"),
            ("100% #1 it's 50%20", "a_b_c"),
            ("punto·medio _x_ y", "salida"),
        ]:
            for cleanup in core.CLEANUP_LEVELS:
                with self.subTest(stem=stem, folder=folder, cleanup=cleanup):
                    self.check(stem, folder, cleanup=cleanup)

    def test_output_inside_current_directory(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        self.check("con espacios", "salida")

    def test_long_name(self):
        links = self.check("Perfil " + "x" * 90, "salida " + "y" * 30)
        self.assertRegex(links[0], r"/0001-\d\d\.png$")

    def test_no_images_leaves_no_folder(self):
        src = self.tmp / "solo texto.pdf"
        doc = pymupdf.open()
        doc.new_page().insert_text((60, 60), "Sin figuras")
        doc.save(src)
        doc.close()
        res = core.convert(src, core.Options(images="files", ocr="off"))
        self.assertEqual(res.error, "")
        self.assertFalse((self.tmp / "solo texto_img").exists())


if __name__ == "__main__":
    unittest.main()
