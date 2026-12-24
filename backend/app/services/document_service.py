"""Document storage and text extraction for PDF, DOCX, XLSX, CSV and TXT files."""
from __future__ import annotations

import csv
import io
import mimetypes
import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.constants import ALLOWED_DOCUMENT_EXTENSIONS
from app.database.models import Document, User

MAX_EXTRACTED_CHARS = 500_000
MAX_TABLE_ROWS = 500

# Leading bytes used to verify that the content matches the declared extension.
MAGIC_PREFIXES = {"pdf": (b"%PDF",), "docx": (b"PK\x03\x04",), "xlsx": (b"PK\x03\x04",)}


class DocumentError(ValueError):
    pass


@dataclass
class ExtractedContent:
    text: str
    page_count: int = 0
    tables: list[list[list[Any]]] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        return len(self.text.split())


def sanitize_filename(name: str) -> str:
    name = Path(name or "document").name
    name = re.sub(r"[^\w.\- ()]", "_", name).strip(" .")
    return name[:180] or "document"


def validate_upload(filename: str, content: bytes) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_DOCUMENT_EXTENSIONS:
        allowed = ", ".join(e.lstrip(".").upper() for e in ALLOWED_DOCUMENT_EXTENSIONS)
        raise DocumentError(f"Unsupported file type '{ext or 'unknown'}'. Allowed types: {allowed}")
    if not content:
        raise DocumentError("The uploaded file is empty")
    if len(content) > settings.max_upload_bytes:
        raise DocumentError(f"File exceeds the {settings.MAX_UPLOAD_MB} MB upload limit")
    file_type = ALLOWED_DOCUMENT_EXTENSIONS[ext]
    prefixes = MAGIC_PREFIXES.get(file_type)
    if prefixes and not content.startswith(prefixes):
        raise DocumentError(f"The file content does not look like a valid {file_type.upper()} file")
    if file_type in ("txt", "csv") and b"\x00" in content[:4096]:
        raise DocumentError(f"The file does not look like a valid {file_type.upper()} text file")
    return file_type


def store_document(db: Session, filename: str, content: bytes, *, uploaded_by: Optional[User] = None,
                   department_id: Optional[int] = None, source: str = "upload",
                   external_id: Optional[str] = None) -> Document:
    file_type = validate_upload(filename, content)
    safe_name = sanitize_filename(filename)
    stored_name = f"{uuid.uuid4().hex}{Path(safe_name).suffix.lower()}"
    path = settings.UPLOAD_DIR / stored_name
    path.write_bytes(content)
    doc = Document(
        filename=stored_name, original_name=safe_name, file_type=file_type,
        mime_type=mimetypes.guess_type(safe_name)[0] or "application/octet-stream",
        size_bytes=len(content), storage_path=str(path), source=source, external_id=external_id,
        uploaded_by_id=uploaded_by.id if uploaded_by else None,
        department_id=department_id if department_id is not None else (uploaded_by.department_id if uploaded_by else None),
        status="uploaded",
    )
    db.add(doc)
    db.flush()
    return doc


def delete_document_file(doc: Document) -> None:
    path = Path(doc.storage_path)
    try:
        if path.exists() and path.resolve().is_relative_to(settings.UPLOAD_DIR.resolve()):
            path.unlink()
    except OSError:
        pass


def resolve_path(doc: Document) -> Path:
    path = Path(doc.storage_path).resolve()
    if not path.is_relative_to(settings.UPLOAD_DIR.resolve()):
        raise DocumentError("Invalid document path")
    if not path.exists():
        raise DocumentError("The stored file is missing")
    return path


# --------------------------------------------------------------------------- extraction
def _decode_text(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = content.decode(encoding)
            if encoding == "utf-16" and "\x00" in text:
                continue
            return text
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def _table_to_text(rows: list[list[Any]]) -> str:
    return "\n".join(" | ".join("" if c is None else str(c) for c in row) for row in rows)


def extract_txt(content: bytes) -> ExtractedContent:
    return ExtractedContent(text=_decode_text(content))


def extract_csv(content: bytes) -> ExtractedContent:
    text = _decode_text(content)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [row for row in csv.reader(io.StringIO(text), dialect) if any(cell.strip() for cell in row)]
    rows = rows[:MAX_TABLE_ROWS + 1]
    return ExtractedContent(text=_table_to_text(rows), tables=[rows] if rows else [])


def extract_xlsx(content: bytes) -> ExtractedContent:
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several exception types for corrupt files
        raise DocumentError(f"Could not read the Excel workbook: {exc}") from exc
    tables, parts = [], []
    try:
        for sheet in workbook.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                if row and any(v not in (None, "") for v in row):
                    rows.append([v.strftime("%Y-%m-%d") if isinstance(v, date) else v for v in row])
                if len(rows) > MAX_TABLE_ROWS:
                    break
            if rows:
                tables.append(rows)
                parts.append(f"Sheet: {sheet.title}\n{_table_to_text(rows)}")
    finally:
        workbook.close()
    return ExtractedContent(text="\n\n".join(parts), page_count=len(tables), tables=tables)


def extract_docx(content: bytes) -> ExtractedContent:
    import docx

    try:
        document = docx.Document(io.BytesIO(content))
    except Exception as exc:
        raise DocumentError(f"Could not read the Word document: {exc}") from exc
    paragraphs = []
    for p in document.paragraphs:
        text = p.text.strip()
        if not text:
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        paragraphs.append(f"- {text}" if "list" in style else text)
    tables = []
    for table in document.tables:
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        rows = [r for r in rows if any(r)]
        if rows:
            tables.append(rows[:MAX_TABLE_ROWS + 1])
    text = "\n".join(paragraphs)
    if tables:
        text += "\n\n" + "\n\n".join(_table_to_text(t) for t in tables)
    return ExtractedContent(text=text, tables=tables)


def extract_pdf(content: bytes) -> ExtractedContent:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as exc:
                raise DocumentError("The PDF is password protected") from exc
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except PdfReadError as exc:
        raise DocumentError(f"Could not read the PDF: {exc}") from exc
    text = "\n\n".join(p for p in pages if p)
    return ExtractedContent(text=text, page_count=len(pages))


EXTRACTORS = {"txt": extract_txt, "csv": extract_csv, "xlsx": extract_xlsx, "docx": extract_docx, "pdf": extract_pdf}


def extract_content(doc: Document) -> ExtractedContent:
    content = resolve_path(doc).read_bytes()
    extractor = EXTRACTORS.get(doc.file_type)
    if extractor is None:
        raise DocumentError(f"No extractor for file type {doc.file_type}")
    result = extractor(content)
    result.text = re.sub(r"[ \t]+\n", "\n", result.text or "").strip()[:MAX_EXTRACTED_CHARS]
    if not result.text:
        raise DocumentError("No readable text could be extracted (the file may be scanned or empty)")
    return result
