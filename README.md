# PDF2MD — PDF a Markdown compacto para agentes LLM

Herramienta portable para Windows (sin instalación) que convierte PDFs en Markdown limpio y estructurado,
pensado para alimentar agentes LLM con **menos tokens** y mejor comprensión del documento.

- **PDF2MD.exe**: aplicación de escritorio (arrastrar y soltar, lote, vista previa, copiar al portapapeles).
- **pdf2md-cli.exe**: línea de comandos, para scripts, tareas programadas o para que un agente la invoque.
- Funciona **100 % offline**. Ningún documento sale del equipo.

> **Descarga:** el paquete portable listo para usar (`PDF2MD-portable-win64.zip`) está en
> [Releases](../../releases/latest). Descomprímelo y abre `PDF2MD.exe`. No necesita Python ni instalación.

## Por qué existe esta herramienta

Necesitábamos convertir PDFs a Markdown con frecuencia para trabajar con agentes de IA. Las opciones
disponibles eran apps y servicios web con **muros de pago**: suscripciones, límites de páginas por mes,
marcas de agua o la obligación de subir documentos a servidores de terceros. PDF2MD nace como una
**alternativa gratuita, local y sin límites** para:

- **Facilitar el trabajo diario**: convertir uno o cientos de PDFs con un clic o un comando.
- **Reducir el gasto de tokens**: los agentes leen un `.md` limpio en vez del PDF completo en cada consulta.
- **Mejorar la comprensión del documento**: el Markdown conserva títulos, listas y tablas, que son la
  estructura que el modelo necesita para orientarse.
- **Mantener la privacidad**: todo se procesa en tu equipo.

### Creada con Claude

Esta herramienta fue diseñada, programada, probada y empaquetada por medio de **Claude** (Anthropic),
usando **Claude Code**, a partir de una conversación en la que se definió la necesidad. Claude eligió el
motor de conversión, escribió el código (motor, limpieza, interfaz gráfica y CLI), generó PDFs de prueba
para medir el ahorro de tokens y la calidad del OCR, y preparó el ejecutable portable.

## Por qué ahorra tokens

Cuando un PDF se adjunta a Claude, cada página se envía como **texto extraído + una imagen de la página**
(hasta 1.568 tokens visuales por página, según la documentación oficial de Claude). Si conviertes el PDF a
Markdown una vez y reutilizas el `.md`, pagas solo el texto útil:

| Documento de prueba (5 págs., tablas, encabezados) | Tokens | vs. PDF adjunto |
|---|---:|---:|
| PDF adjunto a Claude (texto + imagen/página, estimado) | 11.419 | — |
| Texto plano extraído sin limpiar | 3.579 | −69 % |
| **Markdown PDF2MD (limpieza estándar)** | **3.183** | **−72 %** |

Además del ahorro, el Markdown conserva la estructura que el texto plano pierde: títulos (`#`, `##`),
listas y tablas, lo que ayuda al modelo a navegar el documento. Los encabezados/pies repetidos y los
números de página se eliminan.

> Los tokens se cuentan con `tiktoken o200k` como aproximación. Cada proveedor usa su propio tokenizador,
> pero el ahorro relativo es similar. El ahorro real depende del documento: PDFs con mucho "ruido"
> (encabezados largos, pies legales, numeración) ahorran más.

## Uso: aplicación de escritorio

1. Descomprime `PDF2MD-portable-win64.zip` en cualquier carpeta (o en un USB).
2. Abre `PDF2MD.exe`.
3. Arrastra PDFs o carpetas a la lista (o usa **+ Archivos** / **+ Carpeta**).
4. Ajusta las opciones y pulsa **Convertir**.
5. Doble clic en un archivo para ver el resultado y sus estadísticas, o usa **Copiar MD**.

También puedes arrastrar PDFs directamente sobre el icono de `PDF2MD.exe`.
La configuración se guarda en `pdf2md_settings.json` junto al ejecutable (modo portable).

## Uso: línea de comandos

```powershell
.\pdf2md-cli.exe informe.pdf
```

```powershell
.\pdf2md-cli.exe C:\Docs\contratos -r -o C:\Docs\md --page-markers
```

```powershell
.\pdf2md-cli.exe manual.pdf --pages 1-20 --stdout > manual.md
```

| Opción | Descripción |
|---|---|
| `-o, --out DIR` | Carpeta de salida (por defecto, junto a cada PDF) |
| `-r, --recursive` | Incluir subcarpetas |
| `-p, --pages "1-5,8"` | Solo esas páginas |
| `--ocr auto\|off\|force` | OCR de páginas escaneadas (por defecto `auto`) |
| `--ocr-lang spa+eng` | Idiomas para Tesseract (ver OCR abajo) |
| `--images omit\|files` | `omit`: descarta imágenes; `files`: las extrae a `<nombre>_img/` y las enlaza |
| `--cleanup none\|standard\|aggressive` | Nivel de limpieza (ver tabla) |
| `--keep-headers` | Conservar encabezados y pies de página |
| `--page-markers` | Inserta `<!-- p.N -->` antes de cada página, para que el agente pueda citar páginas |
| `--no-frontmatter` | Sin cabecera YAML |
| `--stdout` | Escribe el Markdown en la salida estándar (un solo PDF) |
| `--skip-existing` | Omite PDFs que ya tienen su `.md` |

Código de salida: `0` OK, `1` algún archivo falló, `2` sin entradas válidas.

### Niveles de limpieza

| Nivel | Qué hace | Cuándo usarlo |
|---|---|---|
| `none` | Salida del extractor tal cual | Depuración |
| `standard` | Normaliza espacios y Unicode (ligaduras, guiones blandos, espacios duros), une palabras cortadas con guion, quita la negrita redundante en títulos y celdas, compacta tablas, elimina números de página y líneas repetidas en el borde de muchas páginas, junta los elementos de listas | **Por defecto** |
| `aggressive` | `standard` + quita toda negrita/cursiva, líneas horizontales, filas de tabla vacías y líneas duplicadas consecutivas | Máximo ahorro cuando el énfasis no importa |

### Cabecera YAML (frontmatter)

```yaml
---
source: informe_anual.pdf
title: Informe Anual de Mantenimiento 2025
pages: 5
converted: 2026-12-20
---
```

Cuesta unos 30 tokens y le dice al agente de dónde viene el texto. Desactívala con `--no-frontmatter`.

## OCR (PDFs escaneados)

Con `--ocr auto` (por defecto), solo se aplica OCR a las páginas que lo necesitan. Las páginas con texto
digital no se tocan.

| Motor | Uso | Calidad en español (prueba de 2 págs. escaneadas a 150 ppp) | Velocidad (CPU) |
|---|---|---|---|
| **Tesseract** (`spa+eng`, incluido en `tessdata/`) | **Principal** | 98,4 % de palabras correctas, con tildes y ñ | ~3 s/página |
| RapidOCR (incluido) | Respaldo si falta `tessdata` | Pierde las tildes y la ñ | ~20 s/página |

No hace falta instalar Tesseract: PDF2MD usa el motor integrado en PyMuPDF con los datos de idioma de la
carpeta `tessdata` que está junto a `PDF2MD.exe`. **Para otros idiomas**, copia ahí su `.traineddata`
(repositorio oficial `tesseract-ocr/tessdata_fast` en GitHub) y escribe su código en *Idioma OCR*, por
ejemplo `spa+por`. Si ya tienes Tesseract instalado y la variable `TESSDATA_PREFIX` definida, se usa esa.

Si un escaneo trae su propia capa de texto y además un sello digital visible (por ejemplo, «Downloaded
from…»), se aprovecha esa capa en vez de repetir el OCR. Con `--ocr force` se repite siempre.

En los escaneos, cada página es una sola imagen, así que `--images files` puede recortar mal las figuras u
omitir algunas. Las tablas de documentos escaneados pueden perder celdas. Revisa las tablas importantes contra el original.

## Integración con agentes

- **Convierte una vez y reutiliza**: guarda los `.md` en la carpeta del proyecto o de la base de
  conocimiento del agente, en lugar de adjuntar el PDF en cada conversación.
- **Claude Code u otros agentes con terminal** pueden invocar la CLI directamente:
  `pdf2md-cli.exe doc.pdf --stdout`.
- Usa `--page-markers` si necesitas que el agente cite páginas.
- Para documentos enormes, convierte por rangos (`--pages 1-50`, `51-100`…) y da al agente solo la parte
  relevante.

## Limitaciones

- Los gráficos e imágenes se descartan por defecto (texto únicamente). Usa `--images files` si el agente
  tiene visión y las necesita.
- Las fórmulas matemáticas complejas y las tablas muy irregulares pueden salir imperfectas.
- No abre PDFs protegidos con contraseña.
- El primer arranque tarda unos segundos (carga del modelo de detección de diseño).

## Compilar desde el código fuente

Requiere Python 3.11+ en Windows. Usa una ruta corta (por ejemplo `C:\src\pdf2md`): onnxruntime falla con
rutas de más de 260 caracteres.

```powershell
.\build.ps1
```

Pruebas: `.\.venv\Scripts\python -m unittest discover tests`.

El script crea un entorno virtual, instala `requirements.txt`, compila con PyInstaller y genera
`dist\PDF2MD-portable-win64.zip`.

Estructura:

```
pdf2md/core.py      motor de conversión (PyMuPDF4LLM + análisis de diseño)
pdf2md/cleanup.py   limpieza para ahorrar tokens
pdf2md/tokens.py    conteo de tokens (tiktoken, offline)
pdf2md/gui.py       aplicación de escritorio (Tkinter + arrastrar y soltar)
pdf2md/cli.py       línea de comandos
pdf2md.spec         empaquetado PyInstaller (2 ejecutables, 1 carpeta)
```

## Licencia

PDF2MD se publica bajo la licencia **AGPL-3.0** (ver [LICENSE](LICENSE)): puedes usarlo, modificarlo y
compartirlo gratis, siempre que las versiones que distribuyas también publiquen su código.

El proyecto adopta esa licencia porque su motor, **PyMuPDF / PyMuPDF4LLM**, es AGPL-3.0: quien
distribuya la herramienta, o la ofrezca como servicio, debe publicar el código fuente (o comprar una
licencia comercial de Artifex). Los demás componentes (RapidOCR, tiktoken,
tkinterdnd2, onnxruntime y los datos de idioma de Tesseract) usan licencias permisivas (Apache/MIT).
