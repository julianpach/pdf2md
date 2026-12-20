"""Command-line interface: pdf2md-cli archivo.pdf carpeta/ -o salida/"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pdf2md-cli",
        description="Convierte PDFs a Markdown compacto para agentes LLM.",
    )
    p.add_argument("inputs", nargs="+", help="Archivos PDF y/o carpetas")
    p.add_argument("-o", "--out", help="Carpeta de salida (por defecto: junto a cada PDF)")
    p.add_argument("-r", "--recursive", action="store_true", help="Buscar PDFs en subcarpetas")
    p.add_argument("-p", "--pages", default="", help='Páginas, p.ej. "1-5,8" (1-based)')
    p.add_argument("--ocr", choices=["auto", "off", "force"], default="auto", help="OCR para páginas escaneadas")
    p.add_argument("--ocr-lang", default="spa+eng", help="Idiomas Tesseract (requiere carpeta tessdata)")
    p.add_argument("--images", choices=["omit", "files"], default="omit", help="omit: descartar imágenes; files: extraer y enlazar")
    p.add_argument("--cleanup", choices=["none", "standard", "aggressive"], default="standard")
    p.add_argument("--keep-headers", action="store_true", help="Conservar encabezados/pies de página")
    p.add_argument("--page-markers", action="store_true", help="Insertar <!-- p.N --> por página (útil para citar)")
    p.add_argument("--no-frontmatter", action="store_true", help="Sin cabecera YAML")
    p.add_argument("--stdout", action="store_true", help="Imprimir el Markdown en vez de guardar (1 archivo)")
    p.add_argument("--skip-existing", action="store_true", help="Omitir PDFs cuyo .md ya existe")
    p.add_argument("-q", "--quiet", action="store_true")
    p.add_argument("--version", action="version", version=f"pdf2md {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from . import core, tokens  # heavy import after arg parsing (fast --help)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

    pdfs = core.collect_pdfs(args.inputs, args.recursive)
    if not pdfs:
        print("No se encontraron PDFs.", file=sys.stderr)
        return 2
    if args.stdout and len(pdfs) > 1:
        print("--stdout solo admite un PDF.", file=sys.stderr)
        return 2

    opts = core.Options(
        pages=args.pages, keep_headers=args.keep_headers, images=args.images, ocr=args.ocr,
        ocr_lang=args.ocr_lang, page_markers=args.page_markers,
        frontmatter=not args.no_frontmatter, cleanup=args.cleanup,
    )
    out_dir = Path(args.out) if args.out else None
    log = (lambda *a, **k: None) if (args.quiet or args.stdout) else (lambda *a, **k: print(*a, **k, file=sys.stderr))

    log(f"pdf2md {__version__} | tokens: {tokens.mode()} | OCR: {core.ocr_engine_info()}")
    log(f"{'Archivo':40} {'Pág':>4} {'Tok PDF≈':>9} {'Tok MD':>8} {'Ahorro':>7} {'s':>5}")
    total_pdf = total_md = errors = 0
    for pdf in pdfs:
        if args.skip_existing and not args.stdout and core.output_path_for(pdf, out_dir).exists():
            log(f"{pdf.name[:40]:40} (omitido, ya existe)")
            continue
        res = core.convert(pdf, opts, out_dir)
        if res.error:
            errors += 1
            log(f"{pdf.name[:40]:40} ERROR: {res.error}")
            continue
        if args.stdout:
            sys.stdout.write(res.markdown)
        else:
            core.save(res, out_dir)
        total_pdf += res.tokens_pdf_est
        total_md += res.tokens_md
        log(f"{pdf.name[:40]:40} {res.pages:>4} {res.tokens_pdf_est:>9,} {res.tokens_md:>8,} "
            f"{res.saving_vs_pdf:>7.0%} {res.seconds:>5.1f}")
        for n in res.notes:
            log(f"    · {n}")
    if len(pdfs) > 1 and total_pdf:
        log(f"{'TOTAL':40} {'':>4} {total_pdf:>9,} {total_md:>8,} {1 - total_md / total_pdf:>7.0%}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
