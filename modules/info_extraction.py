"""Module 2: Information extraction from unstructured documents."""
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from parsers import parse_file
from database import insert_document, insert_spreadsheet_rows, insert_entities_batch, check_document_exists, delete_document_data
from indexer.chunker import chunk_by_sections, chunk_text, chunk_table_summary
from indexer.vector_store import get_vector_store
from llm.client import extract_json, simple_query

logger = logging.getLogger(__name__)

# Dynamic chunk limit: base 100, scales with document size, hard cap 500
MAX_CHUNKS_PER_DOC_DEFAULT = 100
MAX_CHUNKS_PER_DOC_LIMIT = 500


def process_document(filepath: str, use_llm: bool = False, skip_existing: bool = True) -> dict:
    """Process a document: parse, extract entities, store in DB and vector index.
    Args:
        use_llm: If True, use LLM for summary and entity extraction (slow). Default False for speed.
        skip_existing: If True, skip documents that are already indexed. Default True.
    Returns: {"doc_id": int, "filename": str, "entities": list, "chunk_count": int}
    """
    filename = os.path.basename(filepath)
    ext = os.path.splitext(filename)[1].lower()

    # Parse
    parsed = parse_file(filepath)
    text = parsed["text"]
    tables = parsed.get("tables", [])
    sections = parsed.get("sections", [])

    store = get_vector_store()

    # Check for duplicate document
    existing_id = check_document_exists(filename)
    if existing_id and skip_existing:
        return {"doc_id": existing_id, "filename": filename, "entities": [], "chunk_count": 0, "summary": "", "skipped": True}
    if existing_id:
        delete_document_data(existing_id)
        store.remove_sources([filename], auto_save=False)

    # Summary and entity extraction
    summary = ""
    entities_raw = []
    if use_llm:
        summary, entities_raw = _extract_summary_and_entities(text[:4000], filename)
    else:
        # Fast mode: use text truncation as summary, skip entity extraction
        summary = text[:200].replace('\n', ' ').strip() + "..." if len(text) > 200 else text.replace('\n', ' ').strip()

    # Store document in DB
    doc_id = insert_document(filename, ext, text, summary)

    # Store entities in DB
    entities = _store_entities(entities_raw, doc_id)

    # Store spreadsheet data in SQLite for structured queries
    if ext == ".xlsx" and "sheets_data" in parsed:
        for sheet in parsed["sheets_data"]:
            insert_spreadsheet_rows(
                doc_id,
                sheet["sheet_name"],
                sheet["headers"],
                sheet["rows"]
            )

    # Also store tables from docx/md in spreadsheet_data for structured queries
    if ext in (".docx", ".md") and tables:
        for i, table in enumerate(tables):
            rows_for_db = []
            for row in table.get("rows", []):
                rows_for_db.append(row)
            if rows_for_db:
                insert_spreadsheet_rows(
                    doc_id,
                    f"table_{i}",
                    table.get("headers", []),
                    rows_for_db
                )

    # Create chunks for vector index
    chunks = []
    if sections:
        chunks.extend(chunk_by_sections(sections, source=filename))
    else:
        chunks.extend(chunk_text(text, source=filename))

    # Add table summaries to vector index
    if tables:
        chunks.extend(chunk_table_summary(tables, source=filename))

    doc_chunk_limit = min(MAX_CHUNKS_PER_DOC_LIMIT, max(MAX_CHUNKS_PER_DOC_DEFAULT, len(text) // 800))
    if len(chunks) > doc_chunk_limit:
        original_count = len(chunks)
        chunks = chunks[:doc_chunk_limit]
        logger.warning(f"Document {filename}: truncated from {original_count} to {doc_chunk_limit} chunks")

    # Add to vector store and save immediately (single-doc mode)
    store.add_chunks(chunks, auto_save=True)

    return {
        "doc_id": doc_id,
        "filename": filename,
        "entities": entities,
        "chunk_count": len(chunks),
        "summary": summary
    }


def process_documents_batch(filepaths: list, progress_callback=None, use_llm: bool = False, skip_existing: bool = True) -> list:
    """Process multiple documents with optimized batching.
    Args:
        use_llm: If True, use LLM for summary/entities (slow). Default False for speed.
        skip_existing: If True, skip already indexed documents. Default True.
    progress_callback: optional callable(current_index, total, filename)
    """
    results = []
    total = len(filepaths)
    store = get_vector_store()

    # Phase 1: Parse all documents and optionally fire off LLM calls
    parsed_docs = []
    llm_futures = {}

    executor = ThreadPoolExecutor(max_workers=4) if use_llm else None
    try:
        for filepath in filepaths:
            filename = os.path.basename(filepath)
            ext = os.path.splitext(filename)[1].lower()

            # Skip already indexed documents
            existing_id = check_document_exists(filename)
            if existing_id and skip_existing:
                results.append({"doc_id": existing_id, "filename": filename, "entities": [], "chunk_count": 0, "summary": "", "skipped": True})
                if progress_callback:
                    progress_callback(len(results), total, filename)
                continue

            try:
                parsed = parse_file(filepath)
            except Exception as e:
                results.append({"filename": filename, "error": str(e)})
                if progress_callback:
                    progress_callback(len(results), total, filename)
                continue

            parsed_docs.append((filepath, filename, ext, parsed, existing_id))

            if use_llm and executor:
                text = parsed["text"]
                future = executor.submit(_extract_summary_and_entities, text[:4000], filename)
                llm_futures[filename] = future

        # Phase 2: Process each document
        for i, (filepath, filename, ext, parsed, existing_id) in enumerate(parsed_docs):
            if progress_callback:
                progress_callback(len(results) + i, total, filename)

            try:
                text = parsed["text"]
                tables = parsed.get("tables", [])
                sections = parsed.get("sections", [])

                if existing_id:
                    delete_document_data(existing_id)
                    store.remove_sources([filename], auto_save=False)

                # Get summary and entities
                if use_llm and filename in llm_futures:
                    summary, entities_raw = llm_futures[filename].result()
                else:
                    summary = text[:200].replace('\n', ' ').strip() + "..." if len(text) > 200 else text.replace('\n', ' ').strip()
                    entities_raw = []

                doc_id = insert_document(filename, ext, text, summary)
                entities = _store_entities(entities_raw, doc_id)

                if ext == ".xlsx" and "sheets_data" in parsed:
                    for sheet in parsed["sheets_data"]:
                        insert_spreadsheet_rows(
                            doc_id, sheet["sheet_name"],
                            sheet["headers"], sheet["rows"]
                        )

                if ext in (".docx", ".md") and tables:
                    for ti, table in enumerate(tables):
                        rows_for_db = [row for row in table.get("rows", [])]
                        if rows_for_db:
                            insert_spreadsheet_rows(
                                doc_id, f"table_{ti}",
                                table.get("headers", []), rows_for_db
                            )

                chunks = []
                if sections:
                    chunks.extend(chunk_by_sections(sections, source=filename))
                else:
                    chunks.extend(chunk_text(text, source=filename))
                if tables:
                    chunks.extend(chunk_table_summary(tables, source=filename))

                # Cap total chunks per document (dynamic based on doc size)
                doc_chunk_limit = min(MAX_CHUNKS_PER_DOC_LIMIT, max(MAX_CHUNKS_PER_DOC_DEFAULT, len(text) // 800))
                if len(chunks) > doc_chunk_limit:
                    original_count = len(chunks)
                    chunks = chunks[:doc_chunk_limit]
                    logger.warning(f"Document {filename}: truncated from {original_count} to {doc_chunk_limit} chunks")

                store.add_chunks(chunks, auto_save=False)

                results.append({
                    "doc_id": doc_id,
                    "filename": filename,
                    "entities": entities,
                    "chunk_count": len(chunks),
                    "summary": summary
                })
            except Exception as e:
                results.append({"filename": filename, "error": str(e)})
    finally:
        if executor:
            executor.shutdown(wait=False)

    # Phase 3: Save FAISS index once
    get_vector_store().save()

    if progress_callback:
        progress_callback(total, total, "完成")

    return results


def _extract_summary_and_entities(text: str, filename: str) -> tuple:
    """Extract summary and entities using LLM.

    Uses two parallel lighter calls instead of one heavy call for faster response.
    """
    from concurrent.futures import ThreadPoolExecutor

    def _get_summary():
        try:
            return simple_query(
                f"请用1-2句话概括以下文档《{filename}》的主要内容：\n\n{text[:2000]}",
                max_tokens=200,
                timeout=20,
            )
        except Exception:
            return filename

    def _get_entities():
        try:
            prompt = f"""从以下文档《{filename}》中提取关键实体。
请自动识别文档所属领域，提取该领域最重要的实体信息（如名称、编号、日期、数值、指标等）。
严格按JSON返回：{{"entities": [{{"type": "类型", "value": "值", "context": "上下文"}}]}}
限制：最多提取30个最重要的实体。

文档内容：
{text[:2500]}"""
            result = extract_json(prompt, timeout=40)
            data = json.loads(result)
            return data.get("entities", [])
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=2) as pool:
        summary_future = pool.submit(_get_summary)
        entities_future = pool.submit(_get_entities)
        summary = summary_future.result(timeout=25)
        entities = entities_future.result(timeout=45)

    return summary, entities


def _generate_summary(text: str, filename: str) -> str:
    """Generate a brief summary of the document."""
    try:
        return simple_query(
            f"请用2-3句话概括以下文档《{filename}》的主要内容：\n\n{text[:2000]}",
            max_tokens=200
        )
    except Exception:
        return filename


def _extract_entities_raw(text: str, filename: str) -> list:
    """Extract key entities from document text using LLM. Returns raw entity list."""
    try:
        prompt = f"""从以下文档《{filename}》中提取关键实体信息。
请自动识别文档所属领域，提取该领域最相关的实体，包括但不限于：
名称（人名、机构名、产品名等）、编号/代码、日期/时间、数值数据、关键指标等。

请以JSON格式返回，格式如下：
{{"entities": [{{"type": "实体类型", "value": "实体值", "context": "出现的上下文"}}]}}

文档内容：
{text[:3000]}"""

        result = extract_json(prompt)
        data = json.loads(result)
        return data.get("entities", [])
    except Exception:
        return []


def _store_entities(entities_raw: list, doc_id: int) -> list:
    """Store extracted entities into the database using batch insert."""
    insert_entities_batch(doc_id, entities_raw)
    return entities_raw


def extract_entities_for_doc(doc_id: int, use_llm: bool = False) -> dict:
    """Extract entities for an already-indexed document.

    Default (use_llm=False): fast regex-based extraction, returns instantly.
    Optional (use_llm=True): LLM-powered deep extraction, slower but richer.

    Returns: {"doc_id": int, "summary": str, "entities": list}
    """
    from database import get_document_by_id, get_connection, insert_entities_batch, get_entities_by_doc
    doc = get_document_by_id(doc_id)
    if not doc:
        return {"doc_id": doc_id, "summary": "", "entities": [], "error": "文档不存在"}

    text = doc.get("raw_text", "")
    filename = doc.get("filename", "")
    if not text:
        return {"doc_id": doc_id, "summary": "", "entities": [], "error": "文档无文本内容"}

    # Check if entities already exist in DB (cached from previous extraction)
    existing = get_entities_by_doc(doc_id)
    if existing and not use_llm:
        return {
            "doc_id": doc_id,
            "summary": doc.get("summary", ""),
            "entities": [{"type": e["entity_type"], "value": e["entity_value"], "context": e["context"]} for e in existing],
            "cached": True,
        }

    if use_llm:
        summary, entities_raw = _extract_summary_and_entities(text[:4000], filename)
    else:
        summary = text[:200].replace('\n', ' ').strip()
        if len(text) > 200:
            summary += "..."
        entities_raw = _extract_entities_by_regex(text)

    # Update summary in DB
    conn = get_connection()
    conn.execute("UPDATE documents SET summary = ? WHERE id = ?", (summary, doc_id))
    conn.commit()

    # Clear old entities and store new ones
    conn.execute("DELETE FROM extracted_entities WHERE doc_id = ?", (doc_id,))
    conn.commit()
    insert_entities_batch(doc_id, entities_raw)

    return {"doc_id": doc_id, "summary": summary, "entities": entities_raw}


def _extract_entities_by_regex(text: str) -> list:
    """Fast regex-based entity extraction — no LLM needed.

    Extracts: organizations, person names, places, dates, monetary values,
    percentages, and key numeric indicators.
    """
    import re
    entities = []
    seen = set()  # Deduplicate by (type, value)

    def _add(etype, value, context=""):
        value = value.strip()
        key = (etype, value)
        if key not in seen and len(value) >= 2:
            seen.add(key)
            entities.append({"type": etype, "value": value, "context": context[:80]})

    # Dates: 2024年3月15日, 2024-03-15, 2024/3/15
    for m in re.finditer(r'(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})[日]?', text):
        _add("日期", m.group(0), text[max(0, m.start()-20):m.end()+20])

    # Money: 100万元, 3.5亿元, 1000元
    for m in re.finditer(r'(\d[\d,.]*(?:\.\d+)?)\s*(?:万亿|亿|万|千|百)?\s*(?:元|美元|欧元|英镑|日元|港币)', text):
        _add("金额", m.group(0), text[max(0, m.start()-20):m.end()+20])

    # Percentages: 15.3%, 增长15.3个百分点
    for m in re.finditer(r'(\d+(?:\.\d+)?)\s*[%％]', text):
        _add("百分比", m.group(0), text[max(0, m.start()-20):m.end()+20])
    for m in re.finditer(r'(\d+(?:\.\d+)?)\s*个百分点', text):
        _add("百分比", m.group(0), text[max(0, m.start()-20):m.end()+20])

    # Chinese organizations: XX公司/集团/局/部/委/院/所/厅/处/中心/大学/学院/银行/医院
    org_pattern = r'([\u4e00-\u9fa5]{2,15}(?:公司|集团|有限|股份|局|部|委员会|委|院|所|厅|处|办|中心|协会|学会|大学|学院|中学|小学|银行|医院|研究院|研究所|基金会|事务所))'
    for m in re.finditer(org_pattern, text):
        _add("机构", m.group(1), text[max(0, m.start()-10):m.end()+10])

    # Places: XX省/市/区/县/镇/乡/街道
    place_pattern = r'([\u4e00-\u9fa5]{2,8}(?:省|自治区|市|区|县|镇|乡|街道|新区|开发区|特别行政区))'
    for m in re.finditer(place_pattern, text):
        _add("地名", m.group(1), text[max(0, m.start()-10):m.end()+10])

    # Generic numeric indicators: "X达到/为/约 N 单位" pattern
    # Domain-agnostic: captures any "指标名 + 数值 + 单位" pattern
    indicator_pattern = r'([\u4e00-\u9fa5]{2,8})(?:达到|达|为|约|高达|超过)?\s*(\d[\d,.]*(?:\.\d+)?)\s*(万亿|亿|万|千|百|%|％|个百分点|平方公里|公顷|亩|万人|人|元|万元|亿元|吨|万吨|千瓦|兆瓦)?'
    for m in re.finditer(indicator_pattern, text):
        name, value, unit = m.group(1), m.group(2), m.group(3) or ""
        full = f"{name}{value}{unit}".strip()
        if len(full) >= 4:  # Skip trivially short matches
            _add("指标", full, text[max(0, m.start()-20):m.end()+20])

    # Email addresses
    for m in re.finditer(r'[\w.+-]+@[\w-]+\.[\w.-]+', text):
        _add("邮箱", m.group(0), text[max(0, m.start()-10):m.end()+10])

    # Phone numbers: 1xxxxxxxxxx, xxx-xxxxxxxx
    for m in re.finditer(r'(?<!\d)(1[3-9]\d{9})(?!\d)', text):
        _add("电话", m.group(1), text[max(0, m.start()-10):m.end()+10])
    for m in re.finditer(r'(\d{3,4}-\d{7,8})', text):
        _add("电话", m.group(1), text[max(0, m.start()-10):m.end()+10])

    return entities


def semantic_query(query: str, top_k: int = 10) -> list:
    """Perform semantic search across indexed documents.
    Returns raw FAISS results for backward compatibility.
    """
    store = get_vector_store()
    results = store.search(query, top_k=top_k)
    return [{"text": chunk["text"], "source": chunk["source"],
             "section": chunk.get("section_title", ""), "score": score}
            for chunk, score in results]


def semantic_query_with_llm(query: str, top_k: int = 5) -> dict:
    """RAG with dual-channel retrieval: SQL structured search + FAISS semantic search.

    Solves the problem where FAISS alone cannot distinguish rows in homogeneous
    tables (e.g. 20,000 rows of air quality data all score similarly).

    Returns: {"answer": str, "sources": list[dict]}
    """
    import re
    from concurrent.futures import ThreadPoolExecutor
    from database import search_spreadsheet_sql, search_raw_text

    # Step 1: LLM extracts searchable keywords (domain-agnostic)
    primary_kw, secondary_kw = _tokenize_query(query)
    all_keywords = primary_kw + secondary_kw

    # Step 2: Dual-channel retrieval in parallel
    store = get_vector_store()

    def _faiss_search():
        return store.search(query, top_k=top_k)

    def _sql_search():
        if not primary_kw and not secondary_kw:
            return []
        # Strategy 1: AND with all primary keywords
        if primary_kw:
            results = search_spreadsheet_sql(query_terms=primary_kw, match_all=True)
            if results:
                return results
        # Strategy 2: AND with primary + secondary combined, try progressively
        # Drop one keyword at a time from the end to relax the constraint
        if len(primary_kw) > 1:
            for i in range(len(primary_kw) - 1, 0, -1):
                results = search_spreadsheet_sql(query_terms=primary_kw[:i], match_all=True)
                if results:
                    return results
        # Strategy 3: OR with all keywords for broadest results
        return search_spreadsheet_sql(query_terms=all_keywords, match_all=False)

    with ThreadPoolExecutor(max_workers=2) as pool:
        faiss_future = pool.submit(_faiss_search)
        sql_future = pool.submit(_sql_search)
        faiss_results = faiss_future.result()
        sql_results = sql_future.result()

    # Step 3: Build combined context
    context_parts = []
    sources = []

    # SQL results first (more precise for structured data queries)
    if sql_results:
        sql_text = "数据库精确查询结果:\n"
        for r in sql_results[:20]:
            sql_text += json.dumps(r["data"], ensure_ascii=False) + "\n"
        context_parts.append(sql_text)
        sources.append({
            "text": sql_text,
            "source": "数据库结构化查询",
            "section": f"匹配 {len(sql_results)} 条记录（关键词: {', '.join(all_keywords)}）",
            "score": 1.0,
        })

    # FAISS results
    for chunk, score in faiss_results:
        context_parts.append(f"[来源: {chunk['source']}]\n{chunk['text']}")
        sources.append({
            "text": chunk["text"],
            "source": chunk["source"],
            "section": chunk.get("section_title", ""),
            "score": score,
        })

    if not context_parts:
        return {"answer": "", "sources": []}

    context = "\n\n".join(context_parts)

    prompt = f"""请根据以下参考资料回答用户问题。

参考资料：
{context[:6000]}

用户问题：{query}

要求：
1. 只根据参考资料中的信息回答，不要编造
2. 给出简洁明确的答案
3. 如果有数据库精确查询结果，优先使用该数据
4. 如果参考资料中没有相关信息，请说明"""

    try:
        answer = simple_query(prompt, max_tokens=1024, timeout=30)
    except Exception:
        answer = ""

    return {"answer": answer, "sources": sources}


def _tokenize_query(query: str) -> list:
    """Use LLM to extract search keywords from a natural language query.

    This is domain-agnostic: the LLM understands context and can extract
    relevant terms from any type of query (air quality, finance, medical, etc.).

    Returns two lists: (primary_keywords, secondary_keywords)
    - primary: the most important terms for AND matching (high precision)
    - secondary: broader terms for OR fallback (high recall)

    Falls back to simple regex splitting if LLM is unavailable.
    """
    import re

    # Try LLM-based extraction (domain-agnostic)
    try:
        prompt = f"""从以下用户查询中提取用于数据库搜索的关键词。

用户查询：{query}

要求：
1. 提取所有可用于数据库LIKE搜索的关键词
2. primary: 最核心的筛选条件（如具体的名称、日期、数值等），用于AND精确匹配
3. secondary: 辅助关键词和同义词变体，用于OR宽泛匹配
4. 日期转为常见格式变体（如"2025年11月25日"→"2025-11-25"和"2025/11/25"）
5. 时间转为数据中可能的格式（如"上午11点"→"11:00"和"11:00:00"）
6. 地名/人名/机构名等要同时给出完整形式和简称（如"福山区"和"福山"）
7. 不要包含"查询""搜索"等指令词
8. 每个关键词尽量简短（2-6个字符），便于LIKE模糊匹配

返回JSON格式：
{{"primary": ["关键词1", "关键词2"], "secondary": ["变体1", "变体2"]}}"""

        resp = extract_json(prompt, timeout=15)
        data = json.loads(resp) if isinstance(resp, str) else resp
        primary = [str(t).strip() for t in data.get("primary", []) if str(t).strip()]
        secondary = [str(t).strip() for t in data.get("secondary", []) if str(t).strip()]
        if primary:
            return primary, secondary
    except Exception:
        pass

    # Fallback: simple regex extraction (no domain assumptions)
    tokens = []
    # Extract numbers and date-like patterns
    tokens.extend(re.findall(r'\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日]?', query))
    tokens.extend(re.findall(r'\d{1,2}:\d{2}(?::\d{2})?', query))
    # Extract Chinese word segments (2+ chars, skip common stop words)
    stops = {'查询', '搜索', '查找', '请问', '什么', '哪个', '多少', '怎么',
             '的', '是', '了', '在', '和', '与', '及', '等', '有'}
    remaining = query
    for s in stops:
        remaining = remaining.replace(s, ' ')
    tokens.extend(re.findall(r'[\u4e00-\u9fa5]{2,}', remaining))
    # Deduplicate
    seen = set()
    result = []
    for t in tokens:
        if t not in seen:
            seen.add(t)
            result.append(t)
    return result, []
