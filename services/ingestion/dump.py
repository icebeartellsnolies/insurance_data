"""Write the parsed text of every PDF to .txt files so you can proofread the OCR.

Usage: python -m services.ingestion.dump <pdf_folder> <output_folder>
"""
import sys
from pathlib import Path

from services.ingestion.parsing import Page, parse_pdf


def format_page(page: Page) -> str:
    source = "OCR" if page.used_ocr else "text layer"
    return f"===== page {page.number} ({source}) =====\n{page.text}\n"


def dump_file(pdf: Path, output: Path) -> None:
    pages = parse_pdf(pdf.read_bytes())
    target = output / f"{pdf.stem}.txt"
    target.write_text("\n".join(map(format_page, pages)), encoding="utf-8")
    print(f"{pdf.name}: {len(pages)} pages -> {target}")


def main(source: str, destination: str) -> None:
    output = Path(destination)
    output.mkdir(parents=True, exist_ok=True)
    for pdf in sorted(Path(source).glob("*.pdf")):
        dump_file(pdf, output)


if __name__ == "__main__":
    main(*sys.argv[1:3])
