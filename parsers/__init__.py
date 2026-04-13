from .docx_parser import parse_docx
from .xlsx_parser import parse_xlsx
from .md_parser import parse_md
from .txt_parser import parse_txt

PARSER_MAP = {
    ".docx": parse_docx,
    ".xlsx": parse_xlsx,
    ".md": parse_md,
    ".txt": parse_txt,
}


def parse_file(filepath: str) -> dict:
    """Parse a file and return structured content.
    Returns: {"text": str, "tables": list, "sections": list, "metadata": dict}
    """
    import os
    ext = os.path.splitext(filepath)[1].lower()
    parser = PARSER_MAP.get(ext)
    if parser is None:
        raise ValueError(f"Unsupported file type: {ext}")
    return parser(filepath)
