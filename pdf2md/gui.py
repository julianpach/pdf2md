"""Desktop GUI (Tkinter). Drag & drop PDFs, convert in a background thread."""
from __future__ import annotations

import io
import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

# Windowed executables have no console: libraries that print must not crash.
if sys.stdout is None:
    sys.stdout = io.StringIO()
if sys.stderr is None:
    sys.stderr = io.StringIO()

from . import __version__  # noqa: E402

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except Exception:  # drag & drop is optional
    TkinterDnD = None
    DND_FILES = None

CLEANUP_LABELS = {"Ninguna": "none", "Estándar": "standard", "Agresiva": "aggressive"}
OCR_LABELS = {"Automático": "auto", "Desactivado": "off", "Forzar (todo)": "force"}
IMAGE_LABELS = {"Omitir (menos tokens)": "omit", "Extraer a carpeta": "files"}


def _inv(d: dict, v):
    return next((k for k, x in d.items() if x == v), next(iter(d)))


def _open_path(path: Path):
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    else:
        subprocess.Popen(["xdg-open" if sys.platform != "darwin" else "open", str(path)])


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.core = None  # imported lazily (heavy)
        self.items: dict[str, dict] = {}  # tree iid -> {"path": Path, "result": Result|None}
        self.events: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.stop_flag = threading.Event()

        root.title(f"PDF2MD {__version__} — PDF a Markdown para agentes LLM")
        root.geometry("1100x660")
        root.minsize(900, 520)
        self._build_ui()
        self._load_settings()
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.after(100, self._poll_events)
        root.after(50, self._warmup)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Treeview", rowheight=24)
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"))

        top = ttk.Frame(self.root, padding=(10, 8, 10, 0))
        top.pack(fill="x")
        ttk.Button(top, text="+ Archivos", command=self.add_files).pack(side="left")
        ttk.Button(top, text="+ Carpeta", command=self.add_folder).pack(side="left", padx=4)
        ttk.Button(top, text="Quitar", command=self.remove_selected).pack(side="left")
        ttk.Button(top, text="Limpiar lista", command=self.clear_list).pack(side="left", padx=4)
        self.info_var = tk.StringVar(value="Cargando motor…")
        ttk.Label(top, textvariable=self.info_var, foreground="#666").pack(side="right")

        main = ttk.Frame(self.root, padding=10)
        main.pack(fill="both", expand=True)

        # ---- file list
        left = ttk.Frame(main)
        left.pack(side="left", fill="both", expand=True)
        cols = ("pages", "status", "pdf", "md", "saving", "secs")
        self.tree = ttk.Treeview(left, columns=cols, show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="Archivo")
        self.tree.column("#0", width=300, stretch=True)
        for c, txt, w in (("pages", "Págs", 50), ("status", "Estado", 110), ("pdf", "Tokens PDF≈", 95),
                          ("md", "Tokens MD", 85), ("saving", "Ahorro", 65), ("secs", "Seg.", 50)):
            self.tree.heading(c, text=txt)
            self.tree.column(c, width=w, anchor="e" if c != "status" else "w", stretch=False)
        vsb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="left", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.preview())
        self.tree.bind("<Delete>", lambda e: self.remove_selected())
        self.tree.tag_configure("err", foreground="#b00020")
        self.tree.tag_configure("ok", foreground="#1b5e20")

        hint = "Arrastra aquí PDFs o carpetas" if TkinterDnD else "Usa «+ Archivos» o «+ Carpeta»"
        self.hint = tk.Label(self.tree, text=hint, fg="#999", bg="white", font=("Segoe UI", 13))
        self.hint.place(relx=0.5, rely=0.5, anchor="center")
        if TkinterDnD is not None:
            for w in (self.tree, self.hint):
                w.drop_target_register(DND_FILES)
                w.dnd_bind("<<Drop>>", self._on_drop)

        # ---- options
        opt = ttk.LabelFrame(main, text="Opciones", padding=10)
        opt.pack(side="left", fill="y", padx=(10, 0))
        r = 0

        def row(label, widget):
            nonlocal r
            ttk.Label(opt, text=label).grid(row=r, column=0, sticky="w", pady=3)
            widget.grid(row=r, column=1, sticky="ew", pady=3)
            r += 1

        self.out_mode = tk.StringVar(value="same")
        ttk.Label(opt, text="Salida").grid(row=r, column=0, sticky="nw", pady=3)
        outf = ttk.Frame(opt)
        outf.grid(row=r, column=1, sticky="ew")
        ttk.Radiobutton(outf, text="Junto a cada PDF", variable=self.out_mode, value="same").pack(anchor="w")
        f2 = ttk.Frame(outf)
        f2.pack(fill="x")
        ttk.Radiobutton(f2, text="Carpeta:", variable=self.out_mode, value="dir").pack(side="left")
        ttk.Button(f2, text="…", width=3, command=self.pick_out_dir).pack(side="right")
        self.out_dir = tk.StringVar()
        ttk.Entry(outf, textvariable=self.out_dir, width=30).pack(fill="x", pady=(2, 0))
        r += 1

        self.cleanup = tk.StringVar(value="Estándar")
        row("Limpieza", ttk.Combobox(opt, textvariable=self.cleanup, values=list(CLEANUP_LABELS), state="readonly", width=22))
        self.ocr = tk.StringVar(value="Automático")
        row("OCR", ttk.Combobox(opt, textvariable=self.ocr, values=list(OCR_LABELS), state="readonly", width=22))
        self.ocr_lang = tk.StringVar(value="spa+eng")
        row("Idioma OCR", ttk.Entry(opt, textvariable=self.ocr_lang, width=24))
        self.images = tk.StringVar(value="Omitir (menos tokens)")
        row("Imágenes", ttk.Combobox(opt, textvariable=self.images, values=list(IMAGE_LABELS), state="readonly", width=22))
        self.pages = tk.StringVar()
        row("Páginas", ttk.Entry(opt, textvariable=self.pages, width=24))
        ttk.Label(opt, text='vacío = todas · ej. "1-5,8"', foreground="#777").grid(row=r, column=1, sticky="w")
        r += 1

        self.keep_headers = tk.BooleanVar(value=False)
        self.page_markers = tk.BooleanVar(value=False)
        self.frontmatter = tk.BooleanVar(value=True)
        self.skip_existing = tk.BooleanVar(value=False)
        for var, txt in ((self.keep_headers, "Conservar encabezados/pies"),
                         (self.page_markers, "Marcadores de página <!-- p.N -->"),
                         (self.frontmatter, "Cabecera YAML (fuente, título, págs.)"),
                         (self.skip_existing, "Omitir si el .md ya existe")):
            ttk.Checkbutton(opt, text=txt, variable=var).grid(row=r, column=0, columnspan=2, sticky="w", pady=1)
            r += 1
        opt.columnconfigure(1, weight=1)

        # ---- bottom bar
        bottom = ttk.Frame(self.root, padding=(10, 0, 10, 10))
        bottom.pack(fill="x")
        self.progress = ttk.Progressbar(bottom, mode="determinate")
        self.progress.pack(fill="x")
        bar = ttk.Frame(bottom)
        bar.pack(fill="x", pady=(6, 0))
        self.status = tk.StringVar(value="Listo.")
        ttk.Label(bar, textvariable=self.status).pack(side="left")
        self.btn_convert = ttk.Button(bar, text="Convertir", style="Accent.TButton", command=self.start)
        self.btn_convert.pack(side="right")
        self.btn_stop = ttk.Button(bar, text="Detener", command=self.stop, state="disabled")
        self.btn_stop.pack(side="right", padx=4)
        ttk.Button(bar, text="Abrir carpeta", command=self.open_folder).pack(side="right")
        ttk.Button(bar, text="Copiar MD", command=self.copy_md).pack(side="right", padx=4)
        ttk.Button(bar, text="Vista previa", command=self.preview).pack(side="right")

    # ------------------------------------------------------------------ helpers
    def _warmup(self):
        def load():
            from . import core, tokens
            self.core = core
            info = f"Tokenizador: {tokens.mode()}  ·  OCR: {core.ocr_engine_info()}"
            self.events.put(("info", info))
        threading.Thread(target=load, daemon=True).start()

    def _settings_path(self) -> Path:
        base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
        p = base / "pdf2md_settings.json"
        try:
            if p.exists() or os.access(base, os.W_OK):
                return p
        except Exception:
            pass
        return Path(os.environ.get("APPDATA", Path.home())) / "PDF2MD" / "settings.json"

    def _vars(self):
        return {"out_mode": self.out_mode, "out_dir": self.out_dir, "cleanup": self.cleanup, "ocr": self.ocr,
                "ocr_lang": self.ocr_lang, "images": self.images, "pages": self.pages,
                "keep_headers": self.keep_headers, "page_markers": self.page_markers,
                "frontmatter": self.frontmatter, "skip_existing": self.skip_existing}

    def _load_settings(self):
        try:
            data = json.loads(self._settings_path().read_text(encoding="utf-8"))
            for k, v in self._vars().items():
                if k in data and k != "pages":
                    v.set(data[k])
        except Exception:
            pass

    def _save_settings(self):
        try:
            p = self._settings_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({k: v.get() for k, v in self._vars().items()}, indent=1), encoding="utf-8")
        except Exception:
            pass

    def _on_close(self):
        self._save_settings()
        self.stop_flag.set()
        self.root.destroy()

    def _update_hint(self):
        if self.items:
            self.hint.place_forget()
        else:
            self.hint.place(relx=0.5, rely=0.5, anchor="center")

    def _add_paths(self, paths):
        from pathlib import Path as P
        files: list[P] = []
        for p in map(P, paths):
            if p.is_dir():
                files += sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() == ".pdf")
            elif p.suffix.lower() == ".pdf" and p.is_file():
                files.append(p)
        known = {str(i["path"]).lower() for i in self.items.values()}
        added = 0
        for f in files:
            if str(f).lower() in known:
                continue
            iid = self.tree.insert("", "end", text=f.name, values=("", "Pendiente", "", "", "", ""))
            self.items[iid] = {"path": f, "result": None}
            known.add(str(f).lower())
            added += 1
        self._update_hint()
        self.status.set(f"{len(self.items)} archivo(s) en la lista." if added else "No se agregaron PDFs nuevos.")

    def _on_drop(self, event):
        self._add_paths(self.root.tk.splitlist(event.data))

    def _selected_or_first_done(self):
        sel = self.tree.selection()
        for iid in sel or self.tree.get_children():
            res = self.items.get(iid, {}).get("result")
            if res and not res.error and res.output:
                return iid, res
        return None, None

    # ------------------------------------------------------------------ actions
    def add_files(self):
        paths = filedialog.askopenfilenames(title="Seleccionar PDFs", filetypes=[("PDF", "*.pdf")])
        if paths:
            self._add_paths(paths)

    def add_folder(self):
        d = filedialog.askdirectory(title="Carpeta con PDFs (incluye subcarpetas)")
        if d:
            self._add_paths([d])

    def remove_selected(self):
        if self.worker and self.worker.is_alive():
            return
        for iid in self.tree.selection():
            self.tree.delete(iid)
            self.items.pop(iid, None)
        self._update_hint()

    def clear_list(self):
        if self.worker and self.worker.is_alive():
            return
        self.tree.delete(*self.tree.get_children())
        self.items.clear()
        self._update_hint()

    def pick_out_dir(self):
        d = filedialog.askdirectory(title="Carpeta de salida")
        if d:
            self.out_dir.set(d)
            self.out_mode.set("dir")

    def _options(self):
        c = self.core
        return c.Options(
            pages=self.pages.get().strip(), keep_headers=self.keep_headers.get(),
            images=IMAGE_LABELS[self.images.get()], ocr=OCR_LABELS[self.ocr.get()],
            ocr_lang=self.ocr_lang.get().strip() or "eng", page_markers=self.page_markers.get(),
            frontmatter=self.frontmatter.get(), cleanup=CLEANUP_LABELS[self.cleanup.get()],
        )

    def start(self):
        if self.core is None:
            self.status.set("El motor aún se está cargando, espera un momento…")
            return
        if not self.items:
            messagebox.showinfo("PDF2MD", "Agrega al menos un PDF.")
            return
        out_dir = None
        if self.out_mode.get() == "dir":
            if not self.out_dir.get().strip():
                messagebox.showwarning("PDF2MD", "Elige una carpeta de salida.")
                return
            out_dir = Path(self.out_dir.get().strip())
        try:
            opts = self._options()
        except Exception as e:
            messagebox.showerror("PDF2MD", str(e))
            return
        self._save_settings()
        todo = list(self.tree.get_children())
        self.progress.configure(maximum=len(todo), value=0)
        self.btn_convert.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.stop_flag.clear()
        skip = self.skip_existing.get()
        self.worker = threading.Thread(target=self._run, args=(todo, opts, out_dir, skip), daemon=True)
        self.worker.start()

    def stop(self):
        self.stop_flag.set()
        self.status.set("Deteniendo tras el archivo actual…")

    def _run(self, todo, opts, out_dir, skip):
        core = self.core
        tot_pdf = tot_md = 0
        for n, iid in enumerate(todo, 1):
            if self.stop_flag.is_set():
                break
            path = self.items[iid]["path"]
            if skip and core.output_path_for(path, out_dir).exists():
                self.events.put(("row", iid, None, "Omitido (existe)"))
                self.events.put(("progress", n, len(todo), path.name))
                continue
            self.events.put(("row", iid, None, "Convirtiendo…"))
            self.events.put(("status", f"[{n}/{len(todo)}] {path.name}"))
            res = core.convert(path, opts, out_dir)
            if not res.error:
                try:
                    core.save(res, out_dir)
                except Exception as e:
                    res.error = f"No se pudo guardar: {e}"
            if not res.error:
                tot_pdf += res.tokens_pdf_est
                tot_md += res.tokens_md
            res.markdown = ""  # free memory; preview reads the file
            self.events.put(("row", iid, res, None))
            self.events.put(("progress", n, len(todo), path.name))
        self.events.put(("done", tot_pdf, tot_md))

    def _poll_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "info":
                    self.info_var.set(ev[1])
                elif kind == "status":
                    self.status.set(ev[1])
                elif kind == "progress":
                    self.progress.configure(value=ev[1])
                elif kind == "row":
                    _, iid, res, status = ev
                    if not self.tree.exists(iid):
                        continue
                    if res is None:
                        self.tree.set(iid, "status", status)
                        continue
                    self.items[iid]["result"] = res
                    if res.error:
                        self.tree.item(iid, tags=("err",))
                        self.tree.set(iid, "status", "Error")
                        self.tree.set(iid, "secs", f"{res.seconds:.1f}")
                    else:
                        self.tree.item(iid, tags=("ok",))
                        vals = (res.pages, "OK" + (" ⚠" if res.notes else ""), f"{res.tokens_pdf_est:,}",
                                f"{res.tokens_md:,}", f"{res.saving_vs_pdf:.0%}", f"{res.seconds:.1f}")
                        self.tree.item(iid, values=vals)
                elif kind == "done":
                    _, tp, tm = ev
                    self.btn_convert.configure(state="normal")
                    self.btn_stop.configure(state="disabled")
                    errs = sum(1 for i in self.items.values() if i["result"] and i["result"].error)
                    msg = "Terminado."
                    if tp:
                        msg += f"  Tokens: {tp:,} (PDF≈) → {tm:,} (MD)  ·  ahorro {1 - tm / tp:.0%}"
                    if errs:
                        msg += f"  ·  {errs} con error (doble clic para ver)"
                    self.status.set(msg)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_events)

    def preview(self):
        sel = self.tree.selection()
        if sel:
            res = self.items[sel[0]]["result"]
            if res and res.error:
                messagebox.showerror(res.source.name, res.error)
                return
        iid, res = self._selected_or_first_done()
        if not res:
            messagebox.showinfo("PDF2MD", "Convierte primero un archivo y selecciónalo.")
            return
        text = Path(res.output).read_text(encoding="utf-8")
        win = tk.Toplevel(self.root)
        win.title(f"Vista previa — {res.output.name}")
        win.geometry("860x640")
        info = (f"{res.pages} págs · {res.tokens_md:,} tokens MD · PDF≈ {res.tokens_pdf_est:,} · "
                f"texto plano {res.tokens_text:,} · ahorro vs PDF {res.saving_vs_pdf:.0%}")
        ttk.Label(win, text=info, padding=6).pack(fill="x")
        for n in res.notes:
            ttk.Label(win, text="⚠ " + n, foreground="#a15c00", padding=(6, 0)).pack(fill="x")
        frm = ttk.Frame(win)
        frm.pack(fill="both", expand=True, padx=6)
        txt = tk.Text(frm, wrap="word", font=("Consolas", 10), undo=False)
        sb = ttk.Scrollbar(frm, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        txt.insert("1.0", text)
        txt.configure(state="disabled")
        btns = ttk.Frame(win, padding=6)
        btns.pack(fill="x")
        ttk.Button(btns, text="Copiar todo", command=lambda: self._clip(text)).pack(side="right")
        ttk.Button(btns, text="Abrir .md", command=lambda: _open_path(res.output)).pack(side="right", padx=4)

    def _clip(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.status.set(f"Copiado al portapapeles ({len(text):,} caracteres).")

    def copy_md(self):
        _, res = self._selected_or_first_done()
        if res:
            self._clip(Path(res.output).read_text(encoding="utf-8"))

    def open_folder(self):
        _, res = self._selected_or_first_done()
        if res:
            target = res.output.parent
        elif self.out_mode.get() == "dir" and self.out_dir.get():
            target = Path(self.out_dir.get())
        else:
            return
        if target.exists():
            _open_path(target)


def main(argv=None):
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = TkinterDnD.Tk() if TkinterDnD is not None else tk.Tk()
    icon = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "assets" / "pdf2md.ico"
    if icon.exists():
        try:
            root.iconbitmap(default=str(icon))
        except Exception:
            pass
    app = App(root)
    if argv:
        app._add_paths(argv)
    root.mainloop()


if __name__ == "__main__":
    main(sys.argv[1:])
