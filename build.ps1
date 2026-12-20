# Build the portable PDF2MD package (Windows).
# Usage: .\build.ps1            (run from a SHORT path: onnxruntime fails with paths > 260 chars)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .venv)) { python -m venv .venv }
& .\.venv\Scripts\python -m pip install --upgrade pip
& .\.venv\Scripts\pip install -r requirements.txt

# Cache the tokenizer vocabulary inside assets/ so the app counts tokens offline.
New-Item -ItemType Directory -Force assets\tiktoken | Out-Null
$env:TIKTOKEN_CACHE_DIR = (Resolve-Path assets\tiktoken).Path
& .\.venv\Scripts\python -c "import tiktoken; tiktoken.get_encoding('o200k_base')"
Remove-Item Env:\TIKTOKEN_CACHE_DIR

if (-not (Test-Path assets\pdf2md.ico)) { & .\.venv\Scripts\python tests\make_icon.py }

& .\.venv\Scripts\pyinstaller pdf2md.spec --noconfirm

Copy-Item README.md dist\PDF2MD\LEEME.md -Force
# Tesseract language data (tessdata_fast). Download once if missing.
New-Item -ItemType Directory -Force tessdata | Out-Null
foreach ($lang in "spa", "eng") {
    if (-not (Test-Path "tessdata\$lang.traineddata")) {
        curl.exe -sSL --fail -o "tessdata\$lang.traineddata" "https://github.com/tesseract-ocr/tessdata_fast/raw/main/$lang.traineddata"
    }
}
New-Item -ItemType Directory -Force dist\PDF2MD\tessdata | Out-Null
Copy-Item tessdata\*.traineddata dist\PDF2MD\tessdata\ -Force
Set-Content dist\PDF2MD\tessdata\LEEME.txt -Encoding utf8 -Value "Datos de idioma de Tesseract (github.com/tesseract-ocr/tessdata_fast, licencia Apache-2.0). Para otro idioma, copia aqui su .traineddata (p. ej. por.traineddata, fra.traineddata) y escribe su codigo en 'Idioma OCR' (p. ej. spa+por)."

$zip = "dist\PDF2MD-portable-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path dist\PDF2MD -DestinationPath $zip -CompressionLevel Optimal
Write-Host "Listo: $zip"
