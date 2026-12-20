"""Entry point for the desktop app (PDF2MD.exe). Extra args = PDFs to preload."""
import sys

from pdf2md.gui import main

if __name__ == "__main__":
    main(sys.argv[1:])
