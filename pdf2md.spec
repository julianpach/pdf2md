# PyInstaller spec: one portable folder with two executables sharing the same libraries.
#   PDF2MD.exe      -> desktop app (no console)
#   pdf2md-cli.exe  -> command line (console)
# Build:  pyinstaller pdf2md.spec --noconfirm
from PyInstaller.utils.hooks import collect_all

datas, binaries, hiddenimports = [("assets", "assets")], [], ["tiktoken_ext.openai_public", "tiktoken_ext"]
for pkg in ("pymupdf4llm", "pymupdf_layout", "pymupdf", "rapidocr_onnxruntime", "tkinterdnd2", "onnxruntime"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

EXCLUDES = ["matplotlib", "scipy", "pandas", "IPython", "jupyter", "notebook", "pytest", "torch"]

common = dict(pathex=["."], binaries=binaries, datas=datas, hiddenimports=hiddenimports, excludes=EXCLUDES)
a_gui = Analysis(["run_gui.py"], **common)
a_cli = Analysis(["run_cli.py"], **common)

# Drop files not needed at runtime (video codecs, C/C++ dev headers and import libs).
_DROP = ("opencv_videoio_ffmpeg", "mupdf-devel", ".lib", ".h")


def _slim(toc):
    return [e for e in toc if not any(k in e[0].replace("\\", "/") for k in _DROP[:2]) and not e[0].endswith(_DROP[2:])]


for a in (a_gui, a_cli):
    a.binaries = _slim(a.binaries)
    a.datas = _slim(a.datas)

pyz_gui = PYZ(a_gui.pure)
pyz_cli = PYZ(a_cli.pure)

exe_gui = EXE(pyz_gui, a_gui.scripts, [], exclude_binaries=True, name="PDF2MD",
              console=False, icon="assets/pdf2md.ico", upx=False)
exe_cli = EXE(pyz_cli, a_cli.scripts, [], exclude_binaries=True, name="pdf2md-cli",
              console=True, icon="assets/pdf2md.ico", upx=False)

coll = COLLECT(exe_gui, a_gui.binaries, a_gui.datas,
               exe_cli, a_cli.binaries, a_cli.datas,
               name="PDF2MD", upx=False)
