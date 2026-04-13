"""Parse plain text files into sections."""
import re


def _read_with_fallback(filepath: str) -> str:
    """Read file with encoding fallback: utf-8 -> gbk -> gb2312 -> latin-1."""
    for encoding in ("utf-8", "gbk", "gb2312", "latin-1"):
        try:
            with open(filepath, "r", encoding=encoding) as f:
                return f.read()
        except (UnicodeDecodeError, UnicodeError):
            continue
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def parse_txt(filepath: str) -> dict:
    content = _read_with_fallback(filepath)

    # Split by numbered sections (Chinese and English patterns)
    sections = []
    # Chinese: "一、" "1." "1、" "(1)" "（1）"
    # English: "Section 1" "Chapter 1" "I." "A." "1)"
    parts = re.split(
        r'\n(?=(?:[一二三四五六七八九十]+、|\d+[\.、)]\s|（\d+）|\(\d+\)\s|(?:Section|Chapter|Part)\s+\d|[IVX]+\.\s|[A-Z]\.\s))',
        content,
        flags=re.IGNORECASE
    )

    for part in parts:
        lines = part.strip().split("\n")
        if not lines:
            continue
        title = lines[0].strip() if len(lines) > 1 else ""
        body = lines[1:] if len(lines) > 1 else lines
        sections.append({
            "title": title,
            "content": [l.strip() for l in body if l.strip()]
        })

    return {
        "text": content,
        "tables": [],
        "sections": sections,
        "metadata": {"type": "txt", "char_count": len(content)}
    }
