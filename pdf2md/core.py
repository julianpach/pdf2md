"""PDF -> Markdown conversion engine (wraps PyMuPDF4LLM + token-saving cleanup)."""
from __future__ import annotations

import contextlib
import datetime as _dt
import io
import os
import re
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

from . import cleanup, tokens


def app_dir() -> Path:
    """Folder of the .exe (portable mode) or of the project when run from source."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _setup_tessdata() -> None:
    """Use a portable ./tessdata folder (next to the exe) for Tesseract OCR if present."""
    if os.environ.get("TESSDATA_PREFIX"):
        return
    td = app_dir() / "tessdata"
    if td.is_dir() and any(td.glob("*.traineddata")):
        os.environ["TESSDATA_PREFIX"] = str(td)


_setup_tessdata()

import pymupdf  # noqa: E402
import pymupdf4llm  # noqa: E402

# Route MuPDF/PyMuPDF user messages into a buffer instead of stdout.
_MUPDF_MSGS = io.StringIO()
pymupdf.set_messages(stream=_MUPDF_MSGS)

try:  # parser diagnostics buffer (OCR engine choice, warnings)
    from pymupdf4llm.helpers import document_layout as _dl
except Exception:  # pragma: no cover
    _dl = None


OCR_MODES = {"auto": True, "off": False, "force": "force"}
IMAGE_MODES = ("omit", "files")
CLEANUP_LEVELS = ("none", "standard", "aggressive")


@dataclass
class Options:
    pages: str = ""               # "" = all, or "1-5,8,10-12" (1-based)
    keep_headers: bool = False    # keep running page headers/footers
    images: str = "omit"          # omit | files (extract to <name>_img/ and link)
    ocr: str = "auto"             # auto | off | force
    ocr_lang: str = "spa+eng"     # Tesseract languages (only used if tessdata present)
    page_markers: bool = False    # insert <!-- p.N --> before each page
    frontmatter: bool = True      # small YAML header with source/title/pages
    cleanup: str = "standard"     # none | standard | aggressive


@dataclass
class Result:
    source: Path
    markdown: str = ""
    pages: int = 0
    tokens_md: int = 0
    tokens_text: int = 0          # naive plain-text extraction
    tokens_pdf_est: int = 0       # estimate when attaching the PDF to Claude
    seconds: float = 0.0
    output: Path | None = None
    notes: list[str] = field(default_factory=list)
    error: str = ""

    @property
    def saving_vs_pdf(self) -> float:
        return 1 - self.tokens_md / self.tokens_pdf_est if self.tokens_pdf_est else 0.0


def parse_pages(spec: str, page_count: int) -> list[int] | None:
    spec = (spec or "").strip()
    if not spec:
        return None
    pages: set[int] = set()
    for part in re.split(r"[,;\s]+", spec):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start = int(a) if a else 1
            end = int(b) if b else page_count
            pages.update(range(start, end + 1))
        else:
            pages.add(int(part))
    valid = sorted(p - 1 for p in pages if 1 <= p <= page_count)
    if not valid:
        raise ValueError(f"Rango de páginas fuera del documento (1-{page_count}): {spec}")
    return valid


def _tessdata_dir() -> Path | None:
    try:
        td = pymupdf.get_tessdata()
    except Exception:
        return None
    return Path(td) if td and Path(td).is_dir() else None


def _rapidocr_available() -> bool:
    try:
        from pymupdf4llm.ocr.detect_rapidocr import detect_rapidocr_backend

        return bool(detect_rapidocr_backend())
    except Exception:
        return False


def tesseract_languages() -> list[str]:
    td = _tessdata_dir()
    return sorted(f.stem for f in td.glob("*.traineddata")) if td else []


def ocr_engine_info() -> str:
    langs = tesseract_languages()
    engines = [f"Tesseract ({'+'.join(langs)})"] if langs else []
    if _rapidocr_available():
        engines.append("RapidOCR" + (" de respaldo" if langs else ""))
    return " · ".join(engines) if engines else "ninguno"


def _pick_ocr(lang: str) -> tuple[object | None, str, str, list[str]]:
    """Return (ocr_function, engine_name, language, notes).

    Tesseract (MuPDF built-in engine + local traineddata) is preferred: much better
    with accents. We call it directly because the library's combined
    RapidOCR-detection + Tesseract mode fails with rapidocr_onnxruntime.
    """
    notes: list[str] = []
    available = set(tesseract_languages())
    if available:
        wanted = [l for l in (lang or "eng").split("+") if l]
        usable = [l for l in wanted if l in available]
        missing = [l for l in wanted if l not in available]
        if missing:
            notes.append(f"Idioma(s) OCR sin datos en tessdata: {'+'.join(missing)}.")
        if usable:
            from pymupdf4llm.ocr import tesseract_api

            return tesseract_api.exec_ocr, "Tesseract", "+".join(usable), notes
    return None, "RapidOCR", lang or "eng", notes  # library picks RapidOCR if installed


def _yaml_str(s: str) -> str:
    s = s.replace("\n", " ").strip()
    return '"' + s.replace('"', "'") + '"' if re.search(r"[:#\[\]{}&*!|>'\"%@`,]", s) else s


def _drain_parser_messages() -> list[str]:
    if _dl is None or not hasattr(_dl, "INFO_MESSAGES"):
        return []
    buf = _dl.INFO_MESSAGES
    msgs = [l.strip() for l in buf.getvalue().splitlines() if l.strip() and not l.startswith("===")]
    buf.seek(0)
    buf.truncate(0)
    return msgs


# Characters that break a Markdown link target, plus "%" so decoding is unambiguous.
# Accents are left alone: they work as they are and encoding them wastes tokens.
_LINK_UNSAFE_RE = re.compile(r"""[\s%()\[\]<>#?"'`*\\]""")
_MAX_IMAGE_PATH = 250  # Windows rejects paths of 260 characters or more


def _link_quote(name: str) -> str:
    return _LINK_UNSAFE_RE.sub(lambda m: urllib.parse.quote(m.group(0)), name)


class _ImageFiles:
    """Decides where the library saves each image and how the Markdown links to it.

    pymupdf4llm (utils.md_path) replaces spaces, parentheses, brackets and long dashes
    in the WHOLE path, not only in the link, so it writes to a folder that does not
    exist. While `redirect` is active, images go to the real folder and the text gets a
    placeholder, which `link` turns into the final link once the cleanup is done.
    Placeholders have no digits: the running-header detector ignores digits, so numbered
    image names look like a repeated line and their links would be deleted.
    """

    def __init__(self, folder: Path):
        self.folder = folder
        self.names: list[str] = []

    @staticmethod
    def _placeholder(n: int) -> str:
        letters = str(n).translate(str.maketrans("0123456789", "abcdefghij"))
        return f"pdfmdimage-{letters}-end"

    def _md_path(self, _folder: str, filename: str) -> tuple[str, str]:
        name = Path(filename).name
        path = self.folder / name
        if len(str(path.absolute())) > _MAX_IMAGE_PATH:
            # Drop the PDF name (the folder already has it): "0001-02.png"
            name = "-".join(name.rsplit("-", 2)[-2:])
            path = self.folder / name
        self.names.append(name)
        return self._placeholder(len(self.names) - 1), str(path)

    @contextlib.contextmanager
    def redirect(self):
        original = _dl.utils.md_path
        _dl.utils.md_path = self._md_path
        try:
            yield
        finally:
            _dl.utils.md_path = original

    def link(self, text: str) -> str:
        for n, name in enumerate(self.names):
            text = text.replace(self._placeholder(n), f"{_link_quote(self.folder.name)}/{_link_quote(name)}")
        return text

    def remove_if_empty(self) -> None:
        with contextlib.suppress(OSError):  # not empty, or in use
            self.folder.rmdir()


_PAINTED = pymupdf.mupdf.FZ_STEXT_FILLED | pymupdf.mupdf.FZ_STEXT_STROKED


def _stamped_scan(page: pymupdf.Page) -> str:
    """Detect a scan that also carries a little visible text, such as a download stamp.

    By default pymupdf4llm drops all invisible text from a page that has any visible
    text. The text of a scan is invisible (both the layer the PDF may bring and the one
    Tesseract adds), so a stamp was enough to lose the whole page.
    Returns "layer" (the PDF brings its own text layer), "image" (it does not), or "".
    """
    area = abs(page.rect)
    covered = sum(abs(pymupdf.Rect(i["bbox"]) & page.rect) for i in page.get_image_info())
    if not area or covered / area < 0.6:
        return ""
    visible = hidden = 0
    for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for line in block.get("lines", ()):
            for span in line["spans"]:
                n = len(span["text"].strip())
                if span["alpha"] and span["char_flags"] & _PAINTED:
                    visible += n
                else:
                    hidden += n
    if not visible:
        return ""  # the library already handles plain scans
    if hidden >= 100 and hidden > 3 * visible:
        return "layer"
    return "image" if visible < 300 else ""


def _to_chunks(doc: pymupdf.Document, page_list: list[int], opts: Options, kwargs: dict) -> tuple[list[dict], int]:
    """Run the library with the right text policy for each page.

    Returns the page chunks in order and the number of pages whose own layer was used.
    """
    groups: dict[str, list[int]] = {}
    for pno in page_list:
        kind = _stamped_scan(doc[pno])
        if kind == "layer" and opts.ocr == "force":
            kind = "image"  # the user asked to redo the OCR
        groups.setdefault(kind, []).append(pno)
    by_page: dict[int, dict] = {}
    for kind, pnos in groups.items():
        extra: dict = {}
        if kind:
            extra["invisible_text"] = "KEEP"
        if kind == "layer":
            extra.update(use_ocr=False, force_ocr=False)
        chunks = pymupdf4llm.to_markdown(doc, **{**kwargs, "pages": pnos, **extra})
        by_page.update(zip(pnos, chunks, strict=True))
    return [by_page[pno] for pno in page_list], len(groups.get("layer", ()))


def convert(pdf_path: str | os.PathLike, opts: Options, out_dir: Path | None = None) -> Result:
    """Convert one PDF. out_dir is only needed for images='files'."""
    src = Path(pdf_path)
    res = Result(source=src)
    t0 = time.perf_counter()
    try:
        doc = pymupdf.open(src)
    except Exception as e:
        res.error = f"No se pudo abrir: {e}"
        return res
    images: _ImageFiles | None = None
    try:
        if doc.needs_pass:
            res.error = "PDF protegido con contraseña"
            return res
        pages = parse_pages(opts.pages, doc.page_count)
        page_list = pages if pages is not None else list(range(doc.page_count))
        res.pages = len(page_list)

        # Baseline: naive text extraction + Claude's per-page image cost.
        raw_pages = [doc[i].get_text() for i in page_list]
        res.tokens_text = tokens.count("".join(raw_pages))
        res.tokens_pdf_est = res.tokens_text + res.pages * tokens.PDF_IMAGE_TOKENS_PER_PAGE

        kwargs = dict(
            page_chunks=True,
            header=opts.keep_headers,
            footer=opts.keep_headers,
            use_ocr=opts.ocr != "off",
            force_ocr=opts.ocr == "force",
            show_progress=False,
        )
        engine_name = "OCR"
        if opts.ocr != "off":
            ocr_fn, engine_name, ocr_lang, ocr_notes = _pick_ocr(opts.ocr_lang)
            res.notes += ocr_notes
            kwargs["ocr_language"] = ocr_lang
            if ocr_fn is not None:
                kwargs["ocr_function"] = ocr_fn
        if opts.images == "files":
            base = out_dir or src.parent
            img_dir = base / f"{src.stem}_img"
            img_dir.mkdir(parents=True, exist_ok=True)
            images = _ImageFiles(img_dir)
            kwargs.update(write_images=True, image_path=str(img_dir), image_format="png", dpi=150)

        _drain_parser_messages()
        _MUPDF_MSGS.seek(0)
        _MUPDF_MSGS.truncate(0)
        captured = io.StringIO()  # the library prints diagnostics to stdout
        with contextlib.redirect_stdout(captured), images.redirect() if images else contextlib.nullcontext():
            chunks, layer_pages = _to_chunks(doc, page_list, opts, kwargs)
        msgs = _drain_parser_messages() + captured.getvalue().splitlines() + _MUPDF_MSGS.getvalue().splitlines()
        _MUPDF_MSGS.seek(0)
        _MUPDF_MSGS.truncate(0)
        ocr_pages = len({m for m in msgs if m.startswith("OCR on page")})
        if ocr_pages:
            engine = next((m.split("Using ", 1)[1].split(" for")[0] for m in msgs if m.startswith("Using ")), engine_name)
            res.notes.append(f"OCR aplicado en {ocr_pages} página(s) con {engine}.")
        if layer_pages:
            res.notes.append(f"Texto tomado del OCR que ya traía el PDF en {layer_pages} página(s) escaneada(s).")
        if any("No OCR engine available" in m for m in msgs):
            res.notes.append("Páginas escaneadas sin motor OCR disponible: texto omitido.")

        page_texts = [c["text"] for c in chunks]
        lost = [
            str(pno + 1)
            for pno, raw, text in zip(page_list, raw_pages, page_texts)
            if len(raw) >= 500 and len(text) < 0.2 * len(raw)
        ]
        if lost:
            res.notes.append(f"Posible pérdida de texto en página(s) {', '.join(lost)}: compáralas con el PDF.")
        running = set()
        if not opts.keep_headers and opts.cleanup != "none":
            running = cleanup.find_running_lines(page_texts)
        parts = []
        for c, text in zip(chunks, page_texts):
            text = cleanup.clean_page(text, opts.cleanup, running)
            if opts.page_markers:
                pno = c.get("metadata", {}).get("page_number")
                text = f"<!-- p.{pno} -->\n{text}"
            parts.append(text)
        body = cleanup.finalize("\n\n".join(parts), opts.cleanup)

        if images:
            body = images.link(body)

        if not body.strip():
            res.notes.append("Sin texto extraído (¿PDF escaneado? Activa OCR).")

        if opts.frontmatter:
            meta = doc.metadata or {}
            title = (meta.get("title") or "").strip()
            if not title:
                m = re.search(r"^#{1,2}\s+(.+)$", body, re.MULTILINE)
                title = m.group(1).strip() if m else src.stem
            fm = ["---", f"source: {_yaml_str(src.name)}", f"title: {_yaml_str(title)}", f"pages: {res.pages}"]
            if pages is not None:
                fm.append(f"page_range: {_yaml_str(opts.pages)}")
            fm += [f"converted: {_dt.date.today().isoformat()}", "---", ""]
            body = "\n".join(fm) + body

        res.markdown = body
        res.tokens_md = tokens.count(body)
    except Exception as e:  # keep batch going
        res.error = f"{type(e).__name__}: {e}"
    finally:
        doc.close()
        if images:
            images.remove_if_empty()
        res.seconds = time.perf_counter() - t0
    return res


def output_path_for(src: Path, out_dir: Path | None) -> Path:
    return (out_dir or src.parent) / f"{src.stem}.md"


def save(res: Result, out_dir: Path | None = None) -> Path:
    path = output_path_for(res.source, out_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(res.markdown, encoding="utf-8", newline="\n")
    res.output = path
    return path


def collect_pdfs(inputs: list[str | os.PathLike], recursive: bool = False) -> list[Path]:
    found: list[Path] = []
    for item in inputs:
        p = Path(item)
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            found += sorted(f for f in it if f.is_file() and f.suffix.lower() == ".pdf")
        elif p.is_file() and p.suffix.lower() == ".pdf":
            found.append(p)
    seen, uniq = set(), []
    for f in found:
        k = str(f.resolve()).lower()
        if k not in seen:
            seen.add(k)
            uniq.append(f)
    return uniq
