"""Scans with a visible stamp must keep their text.  Run: python -m unittest discover tests"""
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf  # noqa: E402

from pdf2md import core  # noqa: E402

PARAGRAPH = (
    "Fault scarps in unconsolidated alluvium degrade with time. The free face disappears "
    "after some hundred years, and the debris slope is then replaced by a wash slope. "
) * 8
STAMP = "Downloaded from example.org on October 21, 2014"


def make_scan(path: Path, layer: bool, stamp: bool) -> None:
    source = pymupdf.open()
    page = source.new_page()
    page.insert_textbox((72, 72, 520, 700), PARAGRAPH, fontsize=12)
    pix = page.get_pixmap(dpi=150)
    doc = pymupdf.open()
    for _ in range(2):
        page = doc.new_page()
        page.insert_image(page.rect, pixmap=pix)
        if layer:
            page.insert_textbox((72, 72, 520, 700), PARAGRAPH, fontsize=12, render_mode=3)
        if stamp:
            page.insert_text((72, 30), STAMP, fontsize=8)
    doc.save(path)
    doc.close()


class StampedScans(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def convert(self, layer, stamp, **options):
        src = self.tmp / "escaneo.pdf"
        make_scan(src, layer, stamp)
        res = core.convert(src, core.Options(frontmatter=False, **options))
        self.assertEqual(res.error, "")
        return res

    def assertComplete(self, res):
        words = re.findall(r"[a-z]{4,}", res.markdown.lower())
        expected = re.findall(r"[a-z]{4,}", (PARAGRAPH * 2).lower())
        self.assertGreater(len(words), 0.8 * len(expected))
        self.assertLess(len(words), 1.2 * len(expected), "texto duplicado")
        self.assertFalse([n for n in res.notes if "pérdida" in n], res.notes)

    def test_own_layer_is_reused(self):
        for ocr in ("auto", "off"):
            with self.subTest(ocr=ocr):
                res = self.convert(layer=True, stamp=True, ocr=ocr)
                self.assertComplete(res)
                self.assertTrue([n for n in res.notes if "ya traía el PDF en 2 " in n], res.notes)

    def test_own_layer_without_stamp(self):
        self.assertComplete(self.convert(layer=True, stamp=False, ocr="off"))

    @unittest.skipUnless(core.tesseract_languages(), "sin datos de Tesseract")
    def test_ocr_text_is_kept(self):
        for layer, ocr in ((False, "auto"), (True, "force")):
            with self.subTest(layer=layer, ocr=ocr):
                res = self.convert(layer=layer, stamp=True, ocr=ocr, ocr_lang="eng")
                self.assertComplete(res)
                self.assertTrue([n for n in res.notes if n.startswith("OCR aplicado en 2 ")], res.notes)


if __name__ == "__main__":
    unittest.main()
