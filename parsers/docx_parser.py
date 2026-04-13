"""Parse Word documents extracting paragraphs and tables."""
from docx import Document


def parse_docx(filepath: str) -> dict:
    doc = Document(filepath)
    sections = []
    current_section = {"title": "", "content": []}
    tables = []
    full_text_parts = []

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        # Detect headings
        if para.style and para.style.name and para.style.name.startswith("Heading"):
            if current_section["content"]:
                sections.append(current_section)
            current_section = {"title": text, "content": []}
        else:
            current_section["content"].append(text)
        full_text_parts.append(text)

    if current_section["content"] or current_section["title"]:
        sections.append(current_section)

    # Extract tables
    for table in doc.tables:
        headers = []
        rows_data = []
        for i, row in enumerate(table.rows):
            cells = [cell.text.strip() for cell in row.cells]
            if i == 0:
                headers = cells
            else:
                rows_data.append(cells)
        tables.append({"headers": headers, "rows": rows_data})

    full_text = "\n".join(full_text_parts)

    # Also add table content to full text
    for t in tables:
        header_line = " | ".join(t["headers"])
        full_text += f"\n\n表格: {header_line}\n"
        for row in t["rows"]:
            full_text += " | ".join(str(c) for c in row) + "\n"

    return {
        "text": full_text,
        "tables": tables,
        "sections": sections,
        "metadata": {"type": "docx", "paragraph_count": len(doc.paragraphs), "table_count": len(tables)}
    }
