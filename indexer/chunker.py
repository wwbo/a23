"""Text chunking strategies for document indexing."""
from config import CHUNK_MAX_CHARS, CHUNK_OVERLAP_CHARS


def chunk_by_sections(sections: list, source: str = "") -> list:
    """Split document sections into chunks.
    Returns list of {"text": str, "source": str, "section_title": str}
    """
    chunks = []
    for section in sections:
        title = section.get("title", "")
        content_lines = section.get("content", [])
        content = "\n".join(content_lines)

        if title:
            content = f"{title}\n{content}"

        if len(content) <= CHUNK_MAX_CHARS:
            if content.strip():
                chunks.append({
                    "text": content.strip(),
                    "source": source,
                    "section_title": title
                })
        else:
            # Split large sections by paragraphs with overlap
            sub_chunks = _split_with_overlap(content, CHUNK_MAX_CHARS, CHUNK_OVERLAP_CHARS)
            for i, sc in enumerate(sub_chunks):
                chunks.append({
                    "text": sc.strip(),
                    "source": source,
                    "section_title": f"{title} (part {i+1})"
                })
    return chunks


def chunk_text(text: str, source: str = "") -> list:
    """Chunk raw text by double newlines or size."""
    paragraphs = text.split("\n\n")
    sections = []
    for p in paragraphs:
        p = p.strip()
        if p:
            sections.append({"title": "", "content": [p]})
    return chunk_by_sections(sections, source)


def chunk_table_summary(tables: list, source: str = "") -> list:
    """Create summary chunks for table data (for FAISS indexing)."""
    chunks = []
    for table in tables:
        headers = table.get("headers", [])
        sheet_name = table.get("sheet_name", "")
        rows = table.get("rows", [])

        # Create a summary chunk with headers and sample rows
        header_text = " | ".join(str(h) for h in headers if h)
        summary = f"表格: {sheet_name}\n列: {header_text}\n"
        summary += f"共{len(rows)}行数据\n"

        # Add first few rows as sample
        for row in rows[:5]:
            row_text = " | ".join(str(c) for c in row if c)
            summary += row_text + "\n"

        if summary.strip():
            chunks.append({
                "text": summary.strip(),
                "source": source,
                "section_title": f"表格-{sheet_name}" if sheet_name else "表格"
            })

        # Also chunk larger tables by row groups for better retrieval
        if len(rows) > 10:
            # Use larger row groups (50 rows) to reduce total chunk count
            group_size = 50
            max_table_chunks = 20  # Cap table chunks to limit embedding time
            table_chunk_count = 0
            for start in range(0, len(rows), group_size):
                if table_chunk_count >= max_table_chunks:
                    break
                batch = rows[start:start+group_size]
                batch_text = f"表格: {sheet_name}\n列: {header_text}\n"
                for row in batch:
                    pairs = []
                    for h_idx, h in enumerate(headers):
                        if h and h_idx < len(row) and row[h_idx]:
                            pairs.append(f"{h}: {row[h_idx]}")
                    batch_text += "; ".join(pairs) + "\n"
                chunks.append({
                    "text": batch_text.strip(),
                    "source": source,
                    "section_title": f"表格-{sheet_name}-rows{start}-{start+len(batch)}"
                })
                table_chunk_count += 1

    return chunks


def _split_with_overlap(text: str, max_chars: int, overlap: int) -> list:
    """Split text into chunks with overlap."""
    if len(text) <= max_chars:
        return [text]

    chunks = []
    start = 0
    while start < len(text):
        end = start + max_chars
        # Try to break at a newline or sentence boundary
        if end < len(text):
            # Look for newline near the end
            nl_pos = text.rfind("\n", start + max_chars // 2, end)
            if nl_pos > start:
                end = nl_pos
            else:
                # Look for period/Chinese period
                for sep in ["。", ".", "\n", "；", ";", "，"]:
                    sep_pos = text.rfind(sep, start + max_chars // 2, end)
                    if sep_pos > start:
                        end = sep_pos + 1
                        break

        chunks.append(text[start:end])
        start = end - overlap

    return chunks
