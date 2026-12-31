"""Read and create PDF, Word, Excel and PowerPoint files."""

from __future__ import annotations

from typing import Any

from .common import ToolError, safe_path, unique_path


def register(mcp) -> None:
    @mcp.tool()
    def pdf_read(path: str, pages: str | None = None, max_chars: int = 100_000) -> dict[str, Any]:
        """Extract text from a PDF. pages: e.g. '1-3,5' (1-based); default all."""
        from pypdf import PdfReader

        p = safe_path(path, must_exist=True)
        reader = PdfReader(str(p))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                raise ToolError("The PDF is password-protected.")
        n = len(reader.pages)
        wanted: list[int] = []
        if pages:
            for part in pages.split(","):
                a, _, b = part.strip().partition("-")
                wanted += list(range(int(a), int(b or a) + 1))
        else:
            wanted = list(range(1, n + 1))
        chunks = []
        for i in wanted:
            if 1 <= i <= n:
                chunks.append(f"--- page {i} ---\n{reader.pages[i - 1].extract_text() or ''}")
        text = "\n".join(chunks)
        return {"path": str(p), "pages": n, "text": text[:max_chars], "truncated": len(text) > max_chars,
                "note": "Little or no text means the PDF is a scan without a text layer." if len(text.strip()) < 20 * len(chunks) else None}

    @mcp.tool()
    def word_read(path: str, max_chars: int = 100_000) -> dict[str, Any]:
        """Read the text (paragraphs and tables) of a .docx file."""
        import docx

        p = safe_path(path, must_exist=True)
        d = docx.Document(str(p))
        parts = [para.text for para in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        text = "\n".join(parts)
        return {"path": str(p), "text": text[:max_chars], "truncated": len(text) > max_chars}

    @mcp.tool()
    def word_create(path: str, title: str | None, paragraphs: list[str]) -> dict[str, Any]:
        """Create a .docx with an optional title and paragraphs ('# ' / '## ' prefixes make headings)."""
        import docx

        p = unique_path(safe_path(path, write=True))
        d = docx.Document()
        if title:
            d.add_heading(title, 0)
        for para in paragraphs:
            if para.startswith("## "):
                d.add_heading(para[3:], 2)
            elif para.startswith("# "):
                d.add_heading(para[2:], 1)
            else:
                d.add_paragraph(para)
        p.parent.mkdir(parents=True, exist_ok=True)
        d.save(str(p))
        return {"created": str(p)}

    @mcp.tool()
    def excel_read(path: str, sheet: str | None = None, max_rows: int = 500) -> dict[str, Any]:
        """Read cell values from an .xlsx sheet (first sheet by default)."""
        import openpyxl

        p = safe_path(path, must_exist=True)
        wb = openpyxl.load_workbook(str(p), read_only=True, data_only=True)
        ws = wb[sheet] if sheet else wb.worksheets[0]
        rows = []
        for i, row in enumerate(ws.iter_rows(values_only=True)):
            if i >= max_rows:
                break
            rows.append([None if v is None else (v.isoformat() if hasattr(v, "isoformat") else v) for v in row])
        return {"path": str(p), "sheets": wb.sheetnames, "sheet": ws.title, "rows": rows}

    @mcp.tool()
    def excel_create(path: str, rows: list[list[Any]], sheet_name: str = "Sheet1") -> dict[str, Any]:
        """Create an .xlsx from rows (first row is usually the header)."""
        import openpyxl

        p = unique_path(safe_path(path, write=True))
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = sheet_name
        for r in rows:
            ws.append(r)
        p.parent.mkdir(parents=True, exist_ok=True)
        wb.save(str(p))
        return {"created": str(p), "rows": len(rows)}

    @mcp.tool()
    def ppt_read(path: str) -> dict[str, Any]:
        """Read the text of each slide (and its notes) from a .pptx."""
        from pptx import Presentation

        p = safe_path(path, must_exist=True)
        prs = Presentation(str(p))
        slides = []
        for i, s in enumerate(prs.slides, 1):
            texts = [sh.text_frame.text for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
            notes = s.notes_slide.notes_text_frame.text if s.has_notes_slide else ""
            slides.append({"slide": i, "text": "\n".join(texts), "notes": notes or None})
        return {"path": str(p), "slides": slides}
