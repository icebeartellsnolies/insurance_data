"""PDF bytes -> list of pages of clean text. Scanned pages go through OCR."""
import re
import unicodedata
from dataclasses import dataclass

import pymupdf

from common.config import env_int, env_str

MIN_TEXT_CHARS = 50  # fewer characters than this means "this page is a picture"
OCR_DPI = env_int("OCR_DPI", 300)


@dataclass
class Page:
    number: int
    text: str
    used_ocr: bool


def needs_ocr(text: str) -> bool:
    return len(text.strip()) < MIN_TEXT_CHARS


def ocr_page(page: pymupdf.Page) -> str:
    """PyMuPDF has Tesseract built in; it only needs the language data folder."""
    textpage = page.get_textpage_ocr(
        language="eng",
        dpi=OCR_DPI,
        full=True,
        tessdata=env_str("TESSDATA_PREFIX") or None,
    )
    return page.get_text(textpage=textpage)


def clean_text(text: str) -> str:
    """Normalise characters, drop icon bullets, squeeze spaces and blank lines."""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[-�]", " ", text)
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def read_page(page: pymupdf.Page, number: int) -> Page:
    text = page.get_text()
    used_ocr = needs_ocr(text)
    if used_ocr:
        text = ocr_page(page)
    return Page(number=number, text=clean_text(text), used_ocr=used_ocr)


def parse_pdf(data: bytes) -> list[Page]:
    """Raises an exception if the bytes are not a readable PDF."""
    with pymupdf.open(stream=data, filetype="pdf") as document:
        if not document.is_pdf:  # PyMuPDF also opens HTML, images and more
            raise ValueError("not a PDF")
        return [read_page(page, number) for number, page in enumerate(document, start=1)]
