"""Parse Markdown files into sections."""
import re


def _read_with_fallback(filepath: str) -> str:
    """Read file with encoding fallback: utf-8 -> gbk -> gb2312 -> latin-1."""
    for encoding in ("utf-8", "gbk", "gb2312", "latin-1"):
        try:
            with open(filepath, "r", encoding=encoding) as f:
                return f.read()
        except (UnicodeDecodeError, UnicodeError):
            continue
    # Final fallback: read with errors replaced
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def parse_md(filepath: str) -> dict:
    content = _read_with_fallback(filepath)

    sections = []
    current_section = {"title": "", "content": []}

    for line in content.split("\n"):
        heading_match = re.match(r'^(#{1,6})\s+(.*)', line)
        if heading_match:
            if current_section["content"] or current_section["title"]:
                sections.append(current_section)
            current_section = {"title": heading_match.group(2).strip(), "content": []}
        else:
            if line.strip():
                current_section["content"].append(line.strip())

    if current_section["content"] or current_section["title"]:
        sections.append(current_section)

    # Extract tables from markdown
    tables = []
    table_lines = []
    in_table = False
    for line in content.split("\n"):
        if "|" in line and line.strip().startswith("|"):
            in_table = True
            table_lines.append(line.strip())
        else:
            if in_table and table_lines:
                tables.append(_parse_md_table(table_lines))
                table_lines = []
                in_table = False
    if table_lines:
        tables.append(_parse_md_table(table_lines))

    return {
        "text": content,
        "tables": tables,
        "sections": sections,
        "metadata": {"type": "md", "section_count": len(sections)}
    }


def _parse_md_table(lines):
    """Parse a markdown table from lines."""
    headers = []
    rows = []
    for i, line in enumerate(lines):
        cells = [c.strip() for c in line.strip("|").split("|")]
        if i == 0:
            headers = cells
        elif re.match(r'^[\s\-|:]+$', line):
            continue  # separator line
        else:
            rows.append(cells)
    return {"headers": headers, "rows": rows}
