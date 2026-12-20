"""Generate sample PDFs for testing (running headers/footers, tables, lists, hyphenation)."""
import sys
from pathlib import Path

import pymupdf

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "samples")
OUT.mkdir(parents=True, exist_ok=True)

LOREM = (
    "La gestión de activos industriales requiere una planificación cuidadosa del manteni"
    "miento preventivo, la evaluación de riesgos operacionales y la optimización de los "
    "costos del ciclo de vida. Este documento resume los resultados obtenidos durante el "
    "periodo evaluado y propone acciones concretas para el siguiente ejercicio fiscal. "
)

CSS = "body{font-family:sans-serif;font-size:10pt;} h1{font-size:20pt;} h2{font-size:14pt;} td,th{border:1px solid #888;padding:2px;}"


def section(i):
    rows = "".join(
        f"<tr><td>Equipo {i}-{r}</td><td>{r * 37 % 100} %</td><td>{1000 + r * 123:,} USD</td></tr>"
        for r in range(1, 6)
    )
    return f"""
<h2>{i}. Sección de análisis número {i}</h2>
<p>{LOREM * 3}</p>
<ul><li>Primer hallazgo relevante de la sección {i}.</li><li>Segundo hallazgo con impacto en costos.</li><li>Tercer hallazgo operativo.</li></ul>
<p>{LOREM * 2}</p>
<table><tr><th>Activo</th><th>Disponibilidad</th><th>Costo anual</th></tr>{rows}</table>
<p>{LOREM * 2}</p>
"""


def build_report(path: Path, n_sections=6):
    html = "<h1>Informe Anual de Mantenimiento 2025</h1>" + "".join(section(i) for i in range(1, n_sections + 1))
    story = pymupdf.Story(html=html, user_css=CSS)
    writer = pymupdf.DocumentWriter(str(path))
    mediabox = pymupdf.paper_rect("a4")
    where = mediabox + (60, 70, -60, -70)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()

    # Add running header/footer + page numbers (what real reports have).
    doc = pymupdf.open(str(path))
    n = doc.page_count
    for pno, page in enumerate(doc, 1):
        page.insert_text((60, 40), "ACME Industrial S.A. — Informe Confidencial", fontsize=8, color=(0.4, 0.4, 0.4))
        page.insert_text((60, page.rect.height - 35), f"Página {pno} de {n}", fontsize=8, color=(0.4, 0.4, 0.4))
    doc.saveIncr()
    doc.close()


def build_scanned(src: Path, path: Path):
    """Image-only PDF (simulates a scan) from the first 2 pages of src."""
    srcdoc = pymupdf.open(str(src))
    out = pymupdf.open()
    for page in list(srcdoc)[:2]:
        pix = page.get_pixmap(dpi=150)
        p = out.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, pixmap=pix)
    out.save(str(path))


if __name__ == "__main__":
    report = OUT / "informe_anual.pdf"
    build_report(report)
    build_scanned(report, OUT / "escaneado.pdf")
    print("Samples in", OUT)
