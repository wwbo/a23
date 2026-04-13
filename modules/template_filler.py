"""Module 3: Intelligent template filling - the core evaluation module.

Strategy:
1. Parse template to identify empty cells that need filling
2. Use LLM to understand template structure and what data each cell needs
3. Dual-channel retrieval: SQLite for structured data, FAISS for semantic search
4. Fill template and return with confidence scores
"""
import json
import logging
import os
import time
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, date

logger = logging.getLogger(__name__)
from openpyxl import load_workbook
from openpyxl.styles import PatternFill
from docx import Document
from llm.client import chat, extract_json, simple_query, is_llm_configured
from database import (
    search_spreadsheet_sql,
    search_raw_text,
    get_all_documents,
    get_document_by_id,
    get_connection,
)
from indexer.vector_store import get_vector_store
from config import OUTPUT_DIR


# Confidence color fills
GREEN_FILL = PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid")
YELLOW_FILL = PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid")
RED_FILL = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")


def fill_template(template_path: str, user_requirement: str = "", doc_ids: list = None) -> dict:
    """Main entry: fill a template file with data from indexed documents.
    Args:
        doc_ids: optional list of document IDs to use as data sources.
                 When None, all indexed documents are used.
    Returns: {"output_path": str, "filled_count": int, "total_fields": int,
              "confidence_stats": dict, "time_seconds": float}
    """
    if not is_llm_configured():
        return {"error": "未配置 DEEPSEEK_API_KEY，智能填表功能需要可用的 DeepSeek API Key。"}

    start_time = time.time()
    ext = os.path.splitext(template_path)[1].lower()

    if ext == ".xlsx":
        result = _fill_xlsx_template(template_path, user_requirement, doc_ids=doc_ids)
    elif ext == ".docx":
        result = _fill_docx_template(template_path, user_requirement, doc_ids=doc_ids)
    else:
        return {"error": f"Unsupported template type: {ext}"}

    result["time_seconds"] = round(time.time() - start_time, 2)
    return result


def _fill_xlsx_template(template_path: str, user_requirement: str, doc_ids: list = None) -> dict:
    """Fill an Excel template."""
    wb = load_workbook(template_path)
    filename = os.path.basename(template_path)
    filled_count = 0
    total_fields = 0
    confidence_stats = {"high": 0, "medium": 0, "low": 0}

    for ws in wb.worksheets:
        # Analyze template structure: find headers and empty cells
        template_info = _analyze_xlsx_sheet(ws)

        # Mode 1: append tabular rows when the template only contains headers.
        if template_info.get("append_mode"):
            append_result = _append_rows_to_sheet(ws, template_info, user_requirement, filename, doc_ids=doc_ids)
            if append_result.get("total_fields", 0) > 0:
                total_fields += append_result["total_fields"]
                filled_count += append_result["filled_count"]
                for key in confidence_stats:
                    confidence_stats[key] += append_result["confidence_stats"].get(key, 0)
            continue

        if not template_info["empty_cells"]:
            continue

        total_fields += len(template_info["empty_cells"])

        # Get the full context description for this sheet
        sheet_context = _build_sheet_context(ws, template_info)

        # Batch retrieve data for all empty cells
        fill_results = _retrieve_and_fill_batch(
            template_info, sheet_context, user_requirement, filename, doc_ids=doc_ids
        )

        # Write results to cells
        for cell_ref, fill_data in fill_results.items():
            value = fill_data.get("value")
            confidence = fill_data.get("confidence", 0.0)
            if value is not None and str(value).strip():
                row, col = cell_ref
                cell = ws.cell(row=row, column=col)
                # Try to convert numeric values
                cell.value = _try_convert_value(value)
                filled_count += 1

                # Apply confidence coloring
                if confidence >= 0.9:
                    cell.fill = GREEN_FILL
                    confidence_stats["high"] += 1
                elif confidence >= 0.7:
                    cell.fill = YELLOW_FILL
                    confidence_stats["medium"] += 1
                else:
                    cell.fill = RED_FILL
                    confidence_stats["low"] += 1

    # Save output
    output_name = f"filled_{filename}"
    output_path = os.path.join(OUTPUT_DIR, output_name)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    wb.save(output_path)

    return {
        "output_path": output_path,
        "filled_count": filled_count,
        "total_fields": total_fields,
        "confidence_stats": confidence_stats,
    }


def _fill_docx_template(template_path: str, user_requirement: str, doc_ids: list = None) -> dict:
    """Fill a Word template."""
    # Pre-warm singletons to avoid lock contention in parallel phases
    get_vector_store()
    get_connection()

    doc = Document(template_path)
    filename = os.path.basename(template_path)
    filled_count = 0
    total_fields = 0
    confidence_stats = {"high": 0, "medium": 0, "low": 0}

    # --- Phase 1: Analyze all tables and scan placeholders (fast, read-only) ---
    table_tasks = []  # (table_idx, template_info, table_context, mode)
    for table_idx, table in enumerate(doc.tables):
        template_info = _analyze_docx_table(table, table_idx)
        table_context = _get_docx_table_context(doc, table_idx)
        if template_info.get("append_mode"):
            table_tasks.append((table_idx, template_info, table_context, "append"))
        elif template_info["empty_cells"]:
            table_tasks.append((table_idx, template_info, table_context, "fill"))

    # Scan paragraph placeholders upfront
    placeholder_paras = []
    for para_idx, para in enumerate(doc.paragraphs):
        placeholders = re.findall(r'\{\{(.+?)\}\}|_{3,}|（\s*）|【\s*】', para.text)
        if placeholders:
            total_fields += len(placeholders)
            placeholder_paras.append((para_idx, para, placeholders))

    # --- Phase 2: Parallel computation (LLM + retrieval, no doc mutation) ---
    def _compute_table_fill(task):
        """Compute fill data for one table without mutating the document."""
        table_idx, template_info, table_context, mode = task
        if mode == "append":
            return (table_idx, mode, _extract_records_for_docx_table(
                template_info, table_context, user_requirement, table_idx=table_idx, doc_ids=doc_ids
            ), template_info)
        else:
            sheet_context = f"Word文档模板：{filename}\n表格上下文：{table_context}\n"
            sheet_context += f"表格结构：{json.dumps(template_info['structure'], ensure_ascii=False)}"
            return (table_idx, mode, _retrieve_and_fill_batch(
                template_info, sheet_context, user_requirement, filename, doc_ids=doc_ids
            ), template_info)

    from concurrent.futures import as_completed as _as_completed

    # Submit all table computations + placeholder fill in parallel
    table_results = {}
    placeholder_future = None
    parallel_workers = max(1, len(table_tasks) + (1 if placeholder_paras else 0))
    with ThreadPoolExecutor(max_workers=min(parallel_workers, 4)) as pool:
        table_futures = {
            pool.submit(_compute_table_fill, task): task[0]
            for task in table_tasks
        }
        # Submit paragraph placeholder fill concurrently
        if placeholder_paras:
            combined_text = "\n".join(
                f"[段落{i+1}] {para.text}" for i, (_, para, _) in enumerate(placeholder_paras)
            )
            placeholder_future = pool.submit(_fill_paragraph_placeholders, combined_text, user_requirement, filename)

        for future in _as_completed(table_futures):
            try:
                result = future.result(timeout=120)
                table_results[result[0]] = result
            except Exception as e:
                logger.warning(f"Table {table_futures[future]} fill failed: {e}")

        # Collect placeholder result
        filled_combined = None
        if placeholder_future:
            try:
                filled_combined = placeholder_future.result(timeout=60)
            except Exception:
                filled_combined = None

    # --- Phase 3: Apply results to document (serial, safe for python-docx) ---
    for table_idx, table in enumerate(doc.tables):
        if table_idx not in table_results:
            continue
        _, mode, data, template_info = table_results[table_idx]

        if mode == "append":
            records = data
            headers = template_info.get("headers", {})
            ordered_headers = [headers[idx] for idx in sorted(headers)]
            if not ordered_headers or not records:
                continue
            data_rows = list(table.rows[1:])
            while len(data_rows) < len(records):
                table.add_row()
                data_rows = list(table.rows[1:])
            total_fields += len(records) * len(ordered_headers)
            for record, row in zip(records, data_rows):
                row_confidence = float(record.get("_confidence", 0.85))
                for col_idx, header in enumerate(ordered_headers):
                    value = record.get(header)
                    if value is None or str(value).strip() == "":
                        continue
                    cell = row.cells[col_idx]
                    if cell.paragraphs:
                        for paragraph in cell.paragraphs:
                            for run in paragraph.runs:
                                run.text = ""
                            if paragraph.runs:
                                paragraph.runs[0].text = str(value)
                            else:
                                paragraph.text = str(value)
                    else:
                        cell.text = str(value)
                    filled_count += 1
                    if row_confidence >= 0.9:
                        confidence_stats["high"] += 1
                    elif row_confidence >= 0.7:
                        confidence_stats["medium"] += 1
                    else:
                        confidence_stats["low"] += 1
        else:
            # fill mode
            fill_results = data
            total_fields += len(template_info["empty_cells"])
            for cell_ref, fill_data in fill_results.items():
                value = fill_data.get("value")
                confidence = fill_data.get("confidence", 0.0)
                if value is not None and str(value).strip():
                    row_idx, col_idx = cell_ref
                    try:
                        cell = table.rows[row_idx].cells[col_idx]
                        if cell.paragraphs:
                            for paragraph in cell.paragraphs:
                                for run in paragraph.runs:
                                    run.text = ""
                                if paragraph.runs:
                                    paragraph.runs[0].text = str(value)
                                else:
                                    paragraph.text = str(value)
                        else:
                            cell.text = str(value)
                        filled_count += 1
                        if confidence >= 0.9:
                            confidence_stats["high"] += 1
                        elif confidence >= 0.7:
                            confidence_stats["medium"] += 1
                        else:
                            confidence_stats["low"] += 1
                    except (IndexError, Exception):
                        pass

    # Apply paragraph placeholder results
    if placeholder_paras and filled_combined:
        filled_lines = {}
        for line in filled_combined.split("\n"):
            m = re.match(r'\[段落(\d+)\]\s*(.*)', line)
            if m:
                filled_lines[int(m.group(1))] = m.group(2)
        for i, (para_idx, para, placeholders) in enumerate(placeholder_paras):
            filled_text = filled_lines.get(i + 1, para.text)
            if filled_text != para.text:
                para.text = filled_text
                remaining = re.findall(r'\{\{(.+?)\}\}|_{3,}|（\s*）|【\s*】', filled_text)
                actually_filled = len(placeholders) - len(remaining)
                filled_count += actually_filled
                confidence_stats["medium"] += actually_filled

    output_name = f"filled_{filename}"
    output_path = os.path.join(OUTPUT_DIR, output_name)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    doc.save(output_path)

    return {
        "output_path": output_path,
        "filled_count": filled_count,
        "total_fields": total_fields,
        "confidence_stats": confidence_stats,
    }


def _analyze_xlsx_sheet(ws) -> dict:
    """Analyze an Excel sheet to find headers and empty cells that need filling."""
    rows = list(ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=ws.max_column, values_only=False))
    if not rows:
        return {"empty_cells": [], "headers": [], "structure": {}, "append_mode": False}

    # Find header row(s) and data structure
    headers = {}  # col_index -> header text
    row_headers = {}  # row_index -> row header text
    empty_cells = []
    structure = {"col_headers": {}, "row_headers": {}, "sheet_name": ws.title}

    # Detect headers: first row(s) with content
    header_rows = set()
    header_cols = set()

    for row_idx, row in enumerate(rows):
        row_values = [cell.value for cell in row]
        non_empty = [(i, v) for i, v in enumerate(row_values) if v is not None and str(v).strip()]

        # If most cells in a row are filled and later rows have empty cells -> header row
        if non_empty and row_idx < 5:
            fill_ratio = len(non_empty) / max(len(row_values), 1)
            if fill_ratio > 0.5:
                header_rows.add(row_idx)
                for col_i, val in non_empty:
                    headers[col_i] = str(val).strip()
                    structure["col_headers"][col_i] = str(val).strip()

    # Detect row headers (first column often contains row labels)
    for row_idx, row in enumerate(rows):
        if row_idx in header_rows:
            continue
        if row and row[0].value is not None and str(row[0].value).strip():
            row_headers[row_idx] = str(row[0].value).strip()
            structure["row_headers"][row_idx] = str(row[0].value).strip()
            header_cols.add(0)
        # Also check second column as row header
        if len(row) > 1 and row[1] and row[1].value is not None and str(row[1].value).strip():
            if 1 not in headers or row_idx not in header_rows:
                if row_idx not in row_headers:
                    row_headers[row_idx] = str(row[1].value).strip()

    # Find empty cells that need filling (not in header rows/cols)
    for row_idx, row in enumerate(rows):
        if row_idx in header_rows:
            continue
        for col_idx, cell in enumerate(row):
            if col_idx in header_cols and col_idx == 0:
                continue
            if cell.value is None or str(cell.value).strip() == "":
                # Check if this cell should have data (has corresponding header)
                col_header = headers.get(col_idx, "")
                row_header = row_headers.get(row_idx, "")
                if col_header or row_header:
                    empty_cells.append({
                        "row": row_idx + 1,  # 1-indexed for openpyxl
                        "col": col_idx + 1,
                        "col_header": col_header,
                        "row_header": row_header,
                        "cell_ref": (row_idx + 1, col_idx + 1)
                    })

    non_empty_data_rows = []
    for row_idx, row in enumerate(rows):
        if row_idx in header_rows:
            continue
        if any(cell.value is not None and str(cell.value).strip() for cell in row):
            non_empty_data_rows.append(row_idx)

    append_mode = bool(headers) and not empty_cells and not non_empty_data_rows and len(header_rows) == 1

    return {
        "empty_cells": empty_cells,
        "headers": headers,
        "row_headers": row_headers,
        "structure": structure,
        "append_mode": append_mode,
        "header_row": min(header_rows) + 1 if header_rows else 1,
    }


def _append_rows_to_sheet(ws, template_info, user_requirement, template_filename, doc_ids=None) -> dict:
    """Append structured rows when a sheet only contains headers."""
    records = _extract_records_for_sheet(template_info, user_requirement, template_filename, doc_ids=doc_ids)
    confidence_stats = {"high": 0, "medium": 0, "low": 0}

    if not records:
        return {"filled_count": 0, "total_fields": 0, "confidence_stats": confidence_stats}

    headers = template_info.get("headers", {})
    ordered_headers = [headers[idx] for idx in sorted(headers)]
    start_row = max(ws.max_row, template_info.get("header_row", 1)) + 1

    filled_count = 0
    total_fields = len(records) * len(ordered_headers)

    for row_offset, record in enumerate(records):
        row_num = start_row + row_offset
        row_confidence = float(record.get("_confidence", 0.75))
        for col_idx, header in enumerate(ordered_headers, start=1):
            value = record.get(header)
            if value is None or str(value).strip() == "":
                continue

            cell = ws.cell(row=row_num, column=col_idx)
            cell.value = _try_convert_value(value)
            filled_count += 1

            if row_confidence >= 0.9:
                cell.fill = GREEN_FILL
                confidence_stats["high"] += 1
            elif row_confidence >= 0.7:
                cell.fill = YELLOW_FILL
                confidence_stats["medium"] += 1
            else:
                cell.fill = RED_FILL
                confidence_stats["low"] += 1

    return {
        "filled_count": filled_count,
        "total_fields": total_fields,
        "confidence_stats": confidence_stats,
    }


def _extract_records_for_sheet(template_info, user_requirement, template_filename, doc_ids=None) -> list:
    """Extract row records for a header-only template sheet.
    Combines structured data (from spreadsheet_data) with LLM-extracted data
    from text-only documents (docx/md without tables) to ensure all sources
    are covered.
    """
    headers = template_info.get("headers", {})
    ordered_headers = [headers[idx] for idx in sorted(headers)]
    if not ordered_headers:
        return []

    documents = get_all_documents()
    if doc_ids is not None:
        documents = [d for d in documents if d["id"] in doc_ids]
    if not documents:
        return []

    structured_records = _extract_records_from_spreadsheet_data(
        ordered_headers,
        user_requirement=user_requirement,
        filters=_extract_requirement_filters(user_requirement),
        doc_ids=doc_ids,
    )

    # Find documents that have no spreadsheet_data (text-only docs like docx narratives)
    conn = get_connection()
    docs_with_spreadsheet = set(
        r[0] for r in conn.execute("SELECT DISTINCT doc_id FROM spreadsheet_data").fetchall()
    )
    text_only_docs = [d for d in documents if d["id"] not in docs_with_spreadsheet]

    # If there are text-only documents, use LLM to extract additional records from them
    if text_only_docs:
        llm_records = _extract_records_with_llm(
            text_only_docs, ordered_headers, user_requirement, template_filename
        )
        if llm_records:
            structured_records = structured_records + llm_records

    if structured_records:
        return structured_records

    # No structured match — fallback to LLM extraction from all documents
    return _extract_records_with_llm(documents, ordered_headers, user_requirement, template_filename)



def _extract_records_with_llm(documents, ordered_headers, user_requirement, template_filename) -> list:
    """Fallback: ask the LLM to convert indexed text into row records.

    For large documents, splits text into chunks and makes multiple LLM calls
    to avoid timeout and output-length limits.
    """
    # Collect all text segments from documents
    text_segments = []
    for doc in documents[:5]:
        full_doc = get_document_by_id(doc["id"])
        raw_text = (full_doc or {}).get("raw_text", "")
        if raw_text:
            text_segments.append((doc['filename'], raw_text))

    if not text_segments:
        return []

    # Split into chunks of ~5000 chars to stay within LLM context/output limits.
    # Use paragraph boundaries to avoid cutting mid-record.
    _CHUNK_SIZE = 5000
    chunks = []  # list of (filename, chunk_text)
    for filename, text in text_segments:
        if len(text) <= _CHUNK_SIZE:
            chunks.append((filename, text))
        else:
            # Split at paragraph boundaries (double newline or single newline)
            start = 0
            while start < len(text):
                end = min(start + _CHUNK_SIZE, len(text))
                if end < len(text):
                    # Try to break at a paragraph boundary
                    break_pos = text.rfind('\n', start + _CHUNK_SIZE // 2, end)
                    if break_pos > start:
                        end = break_pos + 1
                chunks.append((filename, text[start:end]))
                start = end

    headers_str = json.dumps(ordered_headers, ensure_ascii=False)
    example_row = ", ".join(f'"{h}":"值"' for h in ordered_headers[:3])

    def _process_chunk(chunk_idx, filename, chunk_text):
        """Process a single chunk: build prompt, call LLM, normalize rows."""
        prompt = f"""你是数据提取专家。请从以下文档中提取所有可以填入模板表格的结构化数据记录。

模板列标题: {headers_str}
{f'用户要求: {user_requirement}' if user_requirement else ''}

关键规则：
1. 仔细分析模板列标题的含义，从文档中找出与每一列对应的数据。
2. 文档中提到的每一个独立实体（如每个省份、每个城市、每个国家）都应生成一条单独的记录。
3. 从文本中提取与列标题语义匹配的数值，尽量转换为纯数字。
4. 键名必须与列标题完全一致。
5. 如果某列在文档中找不到对应值，省略该键。
6. 不要编造数据，只提取文档中明确提到的信息。
7. 尽可能多地提取记录，不要遗漏。
8. 对于"国家/地区"等地理位置字段，使用文档中提供的最详细的地理信息。如果文档提到了具体省份/地区名称，则应使用"国家+省份"的格式（如"中国湖南省"、"中国湖北省"），而不是笼统地写"中国"或"中国-亚洲"。只有在文档未提供更详细地址时才使用国家名称。
9. 注意数值单位的统一转换。如果文档中数值使用"万"为单位（如"人均GDP约7.3万元"），必须转换为基本单位后填入（7.3万元→73000）。同理，"万人"转为人数（5775万→57750000），"万份"转为份数（12.6万份→126000）。确保所有数值都是基本单位的纯数字。

请返回JSON格式：
{{"rows":[{{{example_row}}}]}}

仅返回JSON，不要添加其他文字。

文档内容：
文档: {filename}（第{chunk_idx + 1}部分）
{chunk_text}
"""
        response = extract_json(prompt, timeout=180)
        data = json.loads(response) if isinstance(response, str) else response
        rows = data.get("rows", []) if isinstance(data, dict) else []
        normalized = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            normalized_row = {}
            for header in ordered_headers:
                val = row.get(header)
                if val is not None and str(val).strip() not in ("", "null", "None"):
                    normalized_row[header] = val
            if len(normalized_row) >= 1:
                normalized_row["_confidence"] = float(row.get("_confidence", 0.75))
                normalized.append(normalized_row)
        return normalized

    # Process chunks in parallel for speed
    all_normalized = []
    failed_chunks = 0
    max_workers = min(len(chunks), 5)

    if max_workers <= 1:
        # Single chunk: no need for thread pool overhead
        try:
            all_normalized = _process_chunk(0, chunks[0][0], chunks[0][1])
        except Exception as e:
            failed_chunks = 1
            logger.warning(f"LLM record extraction failed for chunk 1/1: {e}")
    else:
        from concurrent.futures import as_completed as _as_completed
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(_process_chunk, idx, fn, txt): idx
                for idx, (fn, txt) in enumerate(chunks)
            }
            for future in _as_completed(futures):
                chunk_idx = futures[future]
                try:
                    all_normalized.extend(future.result(timeout=180))
                except Exception as e:
                    failed_chunks += 1
                    logger.warning(f"LLM record extraction failed for chunk {chunk_idx + 1}/{len(chunks)}: {e}")

    if failed_chunks:
        logger.warning(f"LLM extraction: {failed_chunks}/{len(chunks)} chunks failed")
    logger.info(f"LLM extracted {len(all_normalized)} records from {len(documents)} text-only docs ({len(chunks)} chunks, {failed_chunks} failed)")
    return all_normalized


def _normalize_header(header: str) -> str:
    """Normalize a header string for comparison: lowercase, strip whitespace/punctuation."""
    return re.sub(r"[\s（）()\-_/\\·.,，。、]", "", str(header or "")).lower().strip()


def _headers_match(template_header: str, source_header: str) -> bool:
    """Check if a template header and source data header refer to the same field.

    Domain-agnostic: uses string containment and overlap instead of a fixed taxonomy.
    Handles cases like '城市名称' matching '城市', 'PM2.5监测值' matching 'PM2.5' etc.
    """
    t = _normalize_header(template_header)
    s = _normalize_header(source_header)
    if not t or not s:
        return False
    # Exact match after normalization
    if t == s:
        return True
    # One contains the other (handles '城市名称' ↔ '城市', 'GDP总量' ↔ 'GDP')
    if t in s or s in t:
        return True
    return False


def _analyze_docx_table(table, table_idx) -> dict:
    """Analyze a Word document table for empty cells."""
    headers = {}
    row_headers = {}
    empty_cells = []
    structure = {"col_headers": {}, "row_headers": {}, "table_index": table_idx}

    rows = table.rows
    if not rows:
        return {"empty_cells": [], "headers": {}, "structure": structure}

    # First row as headers
    for col_idx, cell in enumerate(rows[0].cells):
        text = cell.text.strip()
        if text:
            headers[col_idx] = text
            structure["col_headers"][col_idx] = text

    # Find empty cells
    for row_idx in range(1, len(rows)):
        row = rows[row_idx]
        # First cell as row header
        if row.cells[0].text.strip():
            row_headers[row_idx] = row.cells[0].text.strip()
            structure["row_headers"][row_idx] = row.cells[0].text.strip()

        for col_idx, cell in enumerate(row.cells):
            if col_idx == 0 and cell.text.strip():
                continue  # Skip row header cells
            if not cell.text.strip():
                col_header = headers.get(col_idx, "")
                row_header = row_headers.get(row_idx, "")
                if col_header or row_header:
                    empty_cells.append({
                        "row": row_idx,
                        "col": col_idx,
                        "col_header": col_header,
                        "row_header": row_header,
                        "cell_ref": (row_idx, col_idx)
                    })

    non_empty_data_rows = []
    for row_idx in range(1, len(rows)):
        if any(cell.text.strip() for cell in rows[row_idx].cells):
            non_empty_data_rows.append(row_idx)

    append_mode = bool(headers) and not non_empty_data_rows and len(rows) >= 1

    return {
        "empty_cells": empty_cells,
        "headers": headers,
        "row_headers": row_headers,
        "structure": structure,
        "append_mode": append_mode,
    }


def _get_docx_table_context(doc, table_idx) -> str:
    """Get the paragraph context most likely describing a table."""
    paragraph_segments = []
    current_paragraphs = []

    for element in doc.element.body:
        if element.tag.endswith("}p"):
            text = "".join(element.itertext()).strip()
            if text:
                current_paragraphs.append(text)
        elif element.tag.endswith("}tbl"):
            paragraph_segments.append(current_paragraphs[:])
            current_paragraphs = []

    table_count = len(getattr(doc, "tables", []))
    if not paragraph_segments or table_idx >= len(paragraph_segments):
        return ""

    # Some templates list all table descriptions together before the first table.
    if (
        table_count > 1
        and len(paragraph_segments) >= table_count
        and not any(paragraph_segments[1:])
        and len(paragraph_segments[0]) >= table_count
    ):
        mapped_paragraphs = paragraph_segments[0][-table_count:]
        if table_idx < len(mapped_paragraphs):
            return mapped_paragraphs[table_idx]

    direct_context = paragraph_segments[table_idx]
    if direct_context:
        return "\n".join(direct_context[-3:])

    for previous_idx in range(table_idx - 1, -1, -1):
        if paragraph_segments[previous_idx]:
            return "\n".join(paragraph_segments[previous_idx][-3:])
    return ""


def _fill_docx_table_by_records(table, template_info, table_context, user_requirement, template_filename, table_idx=None, doc_ids=None) -> dict:
    """Fill a Word table row by row when it only contains a header row."""
    records = _extract_records_for_docx_table(
        template_info,
        table_context,
        user_requirement,
        table_idx=table_idx,
        doc_ids=doc_ids,
    )
    confidence_stats = {"high": 0, "medium": 0, "low": 0}
    headers = template_info.get("headers", {})
    ordered_headers = [headers[idx] for idx in sorted(headers)]
    data_rows = list(table.rows[1:])

    if not ordered_headers:
        return {"filled_count": 0, "total_fields": 0, "confidence_stats": confidence_stats}
    if not records:
        return {"filled_count": 0, "total_fields": 0, "confidence_stats": confidence_stats}

    while len(data_rows) < len(records):
        table.add_row()
        data_rows = list(table.rows[1:])

    total_fields = len(records) * len(ordered_headers)
    filled_count = 0

    for record, row in zip(records, data_rows):
        row_confidence = float(record.get("_confidence", 0.85))
        for col_idx, header in enumerate(ordered_headers):
            value = record.get(header)
            if value is None or str(value).strip() == "":
                continue

            cell = row.cells[col_idx]
            if cell.paragraphs:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.text = ""
                    if paragraph.runs:
                        paragraph.runs[0].text = str(value)
                    else:
                        paragraph.text = str(value)
            else:
                cell.text = str(value)

            filled_count += 1
            if row_confidence >= 0.9:
                confidence_stats["high"] += 1
            elif row_confidence >= 0.7:
                confidence_stats["medium"] += 1
            else:
                confidence_stats["low"] += 1

    return {
        "filled_count": filled_count,
        "total_fields": total_fields,
        "confidence_stats": confidence_stats,
    }


def _extract_records_for_docx_table(template_info, table_context, user_requirement, table_idx=None, doc_ids=None) -> list:
    """Extract records for a blank Word table using table context as filters."""
    headers = template_info.get("headers", {})
    ordered_headers = [headers[idx] for idx in sorted(headers)]
    if not ordered_headers:
        return []
    filters = _merge_filters(
        _extract_context_filters(table_context),
        _extract_requirement_filters(user_requirement, table_idx=table_idx),
    )
    structured_records = _extract_records_from_spreadsheet_data(
        ordered_headers,
        user_requirement=user_requirement,
        filters=filters,
        doc_ids=doc_ids,
    )

    # Also extract from text-only docs (e.g. docx without tables)
    documents = get_all_documents()
    if doc_ids is not None:
        documents = [d for d in documents if d["id"] in doc_ids]
    if documents:
        conn = get_connection()
        docs_with_spreadsheet = set(
            r[0] for r in conn.execute("SELECT DISTINCT doc_id FROM spreadsheet_data").fetchall()
        )
        text_only_docs = [d for d in documents if d["id"] not in docs_with_spreadsheet]
        if text_only_docs:
            llm_records = _extract_records_with_llm(
                text_only_docs, ordered_headers, user_requirement, "template"
            )
            if llm_records:
                structured_records = structured_records + llm_records

    return structured_records


def _extract_records_from_spreadsheet_data(ordered_headers, user_requirement="", filters=None, doc_ids=None) -> list:
    """Build records directly from indexed spreadsheet rows.

    Domain-agnostic: matches template headers to source data headers by
    string similarity (containment), not a fixed canonical key taxonomy.
    Works with any document type: air quality, financial, medical, etc.
    """
    if not ordered_headers:
        return []

    rows = _get_candidate_spreadsheet_rows(doc_ids=doc_ids)
    if not rows:
        return []

    start_date, end_date = _parse_date_range_from_text(user_requirement)
    filters = {key: value for key, value in (filters or {}).items() if value not in (None, "")}
    records = []

    # Build header mapping once per unique source-header set (cache for speed)
    _mapping_cache = {}

    for row in rows:
        source_headers = row["headers"]
        source_data = row["data"]
        cache_key = tuple(str(h) for h in source_headers)

        # Build mapping: template_header → source column index
        if cache_key not in _mapping_cache:
            mapping = {}  # template_header → source_index
            for t_header in ordered_headers:
                for s_idx, s_header in enumerate(source_headers):
                    if s_header is not None and _headers_match(t_header, str(s_header)):
                        mapping[t_header] = s_idx
                        break
            _mapping_cache[cache_key] = mapping

        mapping = _mapping_cache[cache_key]
        if not mapping:
            continue

        # Require at least half the template headers to match
        min_required = max(1, len(ordered_headers) // 2)
        if len(mapping) < min_required:
            continue

        # Extract values for matched headers
        record = {}
        for t_header, s_idx in mapping.items():
            if s_idx < len(source_data):
                value = source_data[s_idx]
                if value is not None and str(value).strip() != "":
                    record[t_header] = value

        if not record:
            continue

        # Apply filters against full source row (not just mapped fields),
        # so filters on columns not in the template (e.g. 监测时间) still work.
        if filters:
            full_row_values = " ".join(str(v) for v in source_data if v is not None)
            if not all(str(fv) in full_row_values for fv in filters.values()):
                continue

        # Apply date range filter if applicable — search ALL source columns,
        # not just mapped ones, so date columns outside the template are found.
        if start_date and end_date:
            date_val = None
            for s_idx, s_header in enumerate(source_headers):
                if s_header and any(kw in _normalize_header(str(s_header)) for kw in ("日期", "时间", "date", "time")):
                    if s_idx < len(source_data):
                        date_val = _coerce_to_datetime(source_data[s_idx])
                        break
            if date_val is not None and not (start_date <= date_val.date() <= end_date):
                continue

        match_ratio = len(record) / len(ordered_headers) if ordered_headers else 1
        record["_confidence"] = 0.98 if match_ratio >= 1.0 else round(0.7 + 0.28 * match_ratio, 2)
        records.append(record)

    return records


def _get_candidate_spreadsheet_rows(doc_ids=None) -> list:
    """Load spreadsheet rows plus decoded headers/data from SQLite."""
    conn = get_connection()
    try:
        if doc_ids:
            placeholders = ",".join("?" * len(doc_ids))
            rows = conn.execute(
                f"SELECT sheet_name, row_index, col_headers, data_json FROM spreadsheet_data WHERE doc_id IN ({placeholders}) ORDER BY doc_id, sheet_name, row_index",
                doc_ids,
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT sheet_name, row_index, col_headers, data_json FROM spreadsheet_data ORDER BY doc_id, sheet_name, row_index"
            ).fetchall()
    finally:
        conn.close()

    decoded = []
    for row in rows:
        try:
            decoded.append({
                "sheet_name": row["sheet_name"],
                "row_index": row["row_index"],
                "headers": json.loads(row["col_headers"]),
                "data": json.loads(row["data_json"]),
            })
        except Exception:
            continue
    return decoded


def _extract_context_filters(text: str) -> dict:
    """Extract filter hints from context text (domain-agnostic).

    Extracts date/time patterns and place names as filter values.
    Filter keys are descriptive but not used for column matching —
    only the values matter for row content matching.
    """
    filters = {}
    # Extract place names (generic pattern: 2-10 Chinese chars + admin suffix)
    place_matches = re.findall(r"([\u4e00-\u9fa5]{2,10}(?:省|市|区|县|镇))", text or "")
    if place_matches:
        filters["place"] = place_matches[-1].strip()

    exact_datetime = _extract_exact_datetime_from_text(text)
    if exact_datetime:
        filters["date"] = exact_datetime

    return filters


def _extract_requirement_filters(user_requirement: str, table_idx=None) -> dict:
    """Extract exact-match filters from user requirements."""
    if not user_requirement:
        return {}

    table_filters = _parse_table_specific_requirement_filters(user_requirement)
    if table_filters:
        if table_idx is None:
            return {}
        return table_filters.get(table_idx, {})

    return _extract_context_filters(user_requirement)


def _parse_table_specific_requirement_filters(text: str) -> dict:
    """Parse requirements like '表一/表二/表三' into per-table filters."""
    blocks = {}
    normalized = (text or "").replace("\r\n", "\n")
    pattern = re.compile(
        r"(表[一二三四五六七八九十\d]+)\s*[：:]\s*(.*?)(?=(?:\n\s*表[一二三四五六七八九十\d]+\s*[：:])|\Z)",
        re.S,
    )

    for label, block in pattern.findall(normalized):
        table_idx = _table_label_to_index(label)
        if table_idx is None:
            continue
        filters = _extract_context_filters(block)
        if filters:
            blocks[table_idx] = filters
    return blocks


def _table_label_to_index(label: str):
    """Convert labels like 表一 or 表3 to a zero-based table index."""
    token = re.sub(r"[\s表]", "", label or "")
    if not token:
        return None
    if token.isdigit():
        return int(token) - 1

    mapping = {
        "一": 0,
        "二": 1,
        "三": 2,
        "四": 3,
        "五": 4,
        "六": 5,
        "七": 6,
        "八": 7,
        "九": 8,
        "十": 9,
    }
    return mapping.get(token)



def _extract_exact_datetime_from_text(text: str) -> str:
    """Extract an exact datetime mention and normalize it for row matching."""
    text = text or ""

    direct_match = re.search(
        r"(\d{4}[/-]\d{1,2}[/-]\d{1,2}[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)",
        text,
    )
    if direct_match:
        dt = _coerce_to_datetime(direct_match.group(1))
        if dt:
            return dt.strftime("%Y-%m-%d %H:%M:%S")
        return direct_match.group(1)

    chinese_match = re.search(
        r"(\d{4})年(\d{1,2})月(\d{1,2})日(?:\s*|)(\d{1,2}:\d{2}(?::\d{2})?)",
        text,
    )
    if not chinese_match:
        return ""

    return (
        f"{chinese_match.group(1)}-"
        f"{int(chinese_match.group(2)):02d}-"
        f"{int(chinese_match.group(3)):02d} "
        f"{chinese_match.group(4)}"
    )


def _merge_filters(base_filters: dict, override_filters: dict) -> dict:
    """Merge filters, letting explicit user requirements override context hints."""
    merged = {key: value for key, value in (base_filters or {}).items() if value not in (None, "")}
    for key, value in (override_filters or {}).items():
        if value not in (None, ""):
            merged[key] = value
    return merged


def _parse_date_range_from_text(text: str):
    """Parse a date range like 2020/7/1到2020/8/31 from user requirement text."""
    match = re.search(
        r"(\d{4}[/-]\d{1,2}[/-]\d{1,2})\s*(?:到|至|-|—|~)\s*(\d{4}[/-]\d{1,2}[/-]\d{1,2})",
        text or "",
    )
    if not match:
        return None, None

    start = _coerce_to_datetime(match.group(1))
    end = _coerce_to_datetime(match.group(2))
    if not start or not end:
        return None, None
    return start.date(), end.date()



def _coerce_to_datetime(value):
    """Convert spreadsheet/date-like values into datetime when possible."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    if value is None:
        return None

    text = str(value).strip()
    if not text:
        return None

    text = text.replace("T", " ").replace("Z", "")
    text = text.replace("年", "-").replace("月", "-").replace("日", " ")
    text = text.replace("/", "-")
    text = re.sub(r"\s+", " ", text).strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _build_sheet_context(ws, template_info) -> str:
    """Build a text description of the sheet structure."""
    parts = [f"Excel模板Sheet: {ws.title}"]
    headers = template_info.get("headers", {})
    if headers:
        parts.append(f"列标题: {json.dumps(headers, ensure_ascii=False)}")
    row_headers = template_info.get("row_headers", {})
    if row_headers:
        # Only include first 30 row headers
        limited = dict(list(row_headers.items())[:30])
        parts.append(f"行标题: {json.dumps(limited, ensure_ascii=False)}")

    # Include existing filled cells for context
    filled_sample = []
    for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 10), values_only=True):
        row_text = " | ".join(str(c) if c is not None else "" for c in row)
        if row_text.strip():
            filled_sample.append(row_text)
    if filled_sample:
        parts.append(f"已有数据示例:\n" + "\n".join(filled_sample[:5]))

    return "\n".join(parts)


def _retrieve_and_fill_batch(template_info, sheet_context, user_requirement, template_filename, doc_ids=None) -> dict:
    """Retrieve data and fill all empty cells using dual-channel approach.
    Returns: {(row, col): {"value": ..., "confidence": ...}}
    """
    empty_cells = template_info["empty_cells"]
    if not empty_cells:
        return {}

    # Resolve selected doc_ids to filenames for FAISS source filtering
    _selected_filenames = None
    if doc_ids:
        _selected_filenames = set()
        for did in doc_ids:
            doc = get_document_by_id(did)
            if doc:
                _selected_filenames.add(doc["filename"])

    results = {}
    store = get_vector_store()

    # Group cells by row header for batch processing
    row_groups = {}
    for cell in empty_cells:
        rh = cell["row_header"]
        if rh not in row_groups:
            row_groups[rh] = []
        row_groups[rh].append(cell)

    # Process row groups with parallel retrieval and parallel LLM calls
    retrieval_pool = ThreadPoolExecutor(max_workers=4)
    try:
        # Phase 1: Fire off all retrieval tasks in parallel
        group_retrieval = {}  # row_header -> (sql_future, semantic_future, cells)
        for row_header, cells in row_groups.items():
            col_headers = [c["col_header"] for c in cells]
            query_desc = f"{row_header} {' '.join(col_headers)}"
            sql_future = retrieval_pool.submit(_structured_search, row_header, col_headers, user_requirement, doc_ids=doc_ids)
            semantic_future = retrieval_pool.submit(store.search, query_desc, 20)
            group_retrieval[row_header] = (sql_future, semantic_future, cells)

        # Phase 2: Build prompts and fire LLM calls in parallel
        llm_pool = ThreadPoolExecutor(max_workers=5)
        try:
            llm_futures = {}  # row_header -> (future, cells)

            for row_header, (sql_future, semantic_future, cells) in group_retrieval.items():
                sql_results = sql_future.result()
                semantic_results = semantic_future.result()
                if _selected_filenames:
                    semantic_results = [(chunk, score) for chunk, score in semantic_results if chunk.get("source") in _selected_filenames]
                semantic_text = "\n".join([chunk["text"] for chunk, score in semantic_results])

                cell_descriptions = []
                for c in cells:
                    cell_descriptions.append(f"- 行「{c['row_header']}」列「{c['col_header']}」")

                sql_context = ""
                if sql_results:
                    sql_context = "结构化数据查询结果:\n"
                    for r in sql_results[:15]:
                        sql_context += json.dumps(r["data"], ensure_ascii=False) + "\n"

                prompt = f"""你需要为模板表格填写数据。

模板信息:
{sheet_context[:1500]}

{f'用户要求: {user_requirement}' if user_requirement else ''}

需要填写的单元格:
{chr(10).join(cell_descriptions)}

{sql_context}

语义检索到的相关文档内容:
{semantic_text[:6000]}

请为每个单元格提供填写值。严格按照以下JSON格式返回:
{{"cells": [{{"row_header": "行标题", "col_header": "列标题", "value": "填写值", "confidence": 0.0到1.0的置信度}}]}}

注意:
1. 只填写有据可查的数据，不要编造
2. 数值数据保持原始精度
3. 如果找不到对应数据，value设为null，confidence设为0
4. 日期格式保持源数据格式
5. confidence反映数据来源的可靠程度"""

                llm_futures[row_header] = (
                    llm_pool.submit(extract_json, prompt),
                    cells,
                    sql_results,
                    semantic_text,
                )

            # Phase 3: Collect LLM results
            for row_header, (future, cells, sql_results, semantic_text) in llm_futures.items():
                try:
                    response = future.result(timeout=60)
                    data = json.loads(response)
                    fill_cells = data.get("cells", [])

                    for cell in cells:
                        matched = None
                        for fc in fill_cells:
                            if (fc.get("row_header", "").strip() == cell["row_header"].strip() and
                                    fc.get("col_header", "").strip() == cell["col_header"].strip()):
                                matched = fc
                                break
                        if not matched:
                            for fc in fill_cells:
                                if (cell["row_header"] and cell["row_header"] in fc.get("row_header", "")) or \
                                   (cell["col_header"] and cell["col_header"] in fc.get("col_header", "")):
                                    matched = fc
                                    break

                        if matched and matched.get("value") is not None:
                            results[cell["cell_ref"]] = {
                                "value": matched["value"],
                                "confidence": matched.get("confidence", 0.5)
                            }
                except Exception:
                    # Fallback: try individual cell filling
                    for cell in cells:
                        try:
                            result = _fill_single_cell(cell, sql_results, semantic_text, user_requirement)
                            if result:
                                results[cell["cell_ref"]] = result
                        except Exception:
                            pass
        finally:
            llm_pool.shutdown(wait=False)
    finally:
        retrieval_pool.shutdown(wait=False)

    return results


def _structured_search(row_header, col_headers, user_requirement="", doc_ids=None):
    """Search SQLite for structured data matching the query.
    Falls back to raw_text search when spreadsheet_data has no results.
    Delegates to search_spreadsheet_sql() with batched terms.
    """
    search_terms = [t for t in [row_header] + col_headers if t.strip()][:3]
    if not search_terms:
        return []

    # Batch query via unified search_spreadsheet_sql
    results = search_spreadsheet_sql(query_terms=search_terms, doc_ids=doc_ids)

    # Fallback: search raw_text if no spreadsheet results (use first term only for speed)
    if not results and search_terms:
        results = search_raw_text(search_terms[0], doc_ids=doc_ids)

    return results[:30]


def _fill_single_cell(cell, sql_results, semantic_text, user_requirement):
    """Fallback: fill a single cell using LLM."""
    query = f"查找「{cell['row_header']}」的「{cell['col_header']}」数据"
    context = ""
    if sql_results:
        context += "数据库结果:\n" + "\n".join(
            json.dumps(r["data"], ensure_ascii=False) for r in sql_results[:5]
        )
    context += f"\n文档内容:\n{semantic_text[:2000]}"

    prompt = f"""查询: {query}
{f'用户要求: {user_requirement}' if user_requirement else ''}

参考数据:
{context}

请直接返回该单元格应填的值。如果找不到，返回"未找到"。只返回值，不要解释。"""

    try:
        value = simple_query(prompt, max_tokens=200)
        value = value.strip().strip('"').strip("'")
        if value and value != "未找到":
            return {"value": value, "confidence": 0.6}
    except Exception:
        pass
    return None


def _fill_paragraph_placeholders(text, user_requirement, filename):
    """Fill placeholders in paragraph text."""
    store = get_vector_store()
    results = store.search(text, top_k=3)
    context = "\n".join([chunk["text"] for chunk, score in results])

    prompt = f"""以下文本中有空白占位符（如 {{{{字段名}}}}、____、（ ）、【 】）需要填写：
{text}

{f'用户要求: {user_requirement}' if user_requirement else ''}

参考资料：
{context[:2000]}

请返回填写完成后的完整文本。重要规则：
1. 保持每行开头的 [段落N] 标记不变
2. 只替换占位符，不要修改其他文字
3. 每个段落保持为独立的一行"""

    try:
        result = simple_query(prompt, max_tokens=1024, timeout=30)
        return result.strip()
    except Exception:
        return text


def _try_convert_value(value):
    """Try to convert string value to appropriate type."""
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None

    # Try integer
    try:
        if s.isdigit() or (s.startswith("-") and s[1:].isdigit()):
            return int(s)
    except (ValueError, IndexError):
        pass

    # Try float
    try:
        f = float(s)
        if "." in s or "e" in s.lower():
            return f
    except ValueError:
        pass

    # Percentage: keep as string to preserve meaning (e.g. "85%" stays "85%")
    if s.endswith("%"):
        return s

    return s
