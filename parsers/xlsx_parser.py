"""Parse Excel files extracting all sheets as structured data."""
from openpyxl import load_workbook


def parse_xlsx(filepath: str) -> dict:
    wb = load_workbook(filepath, data_only=True)
    tables = []
    full_text_parts = []
    all_sheets_data = []  # For structured storage

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue

        # Find first non-empty row as header
        header_idx = 0
        headers = None
        for i, row in enumerate(rows):
            if any(cell is not None for cell in row):
                headers = [str(cell) if cell is not None else "" for cell in row]
                header_idx = i
                break

        if headers is None:
            continue

        # Collect ALL data rows for structured DB storage (no limit)
        all_data_rows = []
        for row in rows[header_idx + 1:]:
            cells = [cell for cell in row]
            if any(c is not None for c in cells):
                all_data_rows.append(cells)

        # tables: used for FAISS chunking — cap at 2000 rows to limit embedding time
        MAX_CHUNK_ROWS = 2000
        chunk_rows = all_data_rows[:MAX_CHUNK_ROWS]
        tables.append({
            "sheet_name": sheet_name,
            "headers": headers,
            "rows": [[str(c) if c is not None else "" for c in r] for r in chunk_rows]
        })

        # sheets_data: used for SQLite structured storage — store ALL rows
        all_sheets_data.append({
            "sheet_name": sheet_name,
            "headers": headers,
            "rows": [[c if c is not None else "" for c in r] for r in all_data_rows]
        })

        # Build text representation (for FAISS text chunks, limited)
        full_text_parts.append(f"\n=== Sheet: {sheet_name} ===")
        full_text_parts.append(" | ".join(headers))
        for row in chunk_rows[:200]:
            row_text = " | ".join(str(c) if c is not None else "" for c in row)
            full_text_parts.append(row_text)
        if len(all_data_rows) > 200:
            full_text_parts.append(f"... ({len(all_data_rows)} rows total)")

    return {
        "text": "\n".join(full_text_parts),
        "tables": tables,
        "sections": [],
        "sheets_data": all_sheets_data,
        "metadata": {"type": "xlsx", "sheet_count": len(wb.sheetnames), "sheets": wb.sheetnames}
    }
