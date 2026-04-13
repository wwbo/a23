# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Activate environment
conda activate a23

# Run Streamlit Web UI (main entry point)
streamlit run app.py

# Run FastAPI REST API server (port 8000)
python api_server.py
```

No test suite exists. Manual testing uses files in `测试数据/`.

## Architecture

This is a Chinese document processing system that extracts information from unstructured documents (docx/xlsx/md/txt) and auto-fills template spreadsheets using LLM + vector search.

### Data Flow

```
Documents → parsers/ (format-specific) → unified {text, tables, sections}
  → indexer/chunker.py (3 strategies: by-section, sliding-window, table-summary)
  → indexer/embedder.py (text2vec-base-chinese, 384-dim)
  → indexer/vector_store.py (FAISS IndexFlatIP, persistent)
  + database.py (SQLite: documents, entities, spreadsheet rows as JSON)
  + llm/client.py (DeepSeek API entity extraction)

Template Filling (modules/template_filler.py):
  Analyze template structure (auto-detect headers, empty cells)
  → Cross-column filtering: filters (date, city, etc.) match against full source row,
    not just template-mapped columns (supports filtering by columns outside template)
  → Dual-channel retrieval (parallel):
      Channel 1: SQLite batched LIKE queries (OR-combined terms)
      Channel 2: FAISS semantic search (top-8)
  → LLM extracts cell values from combined results (batch by row)
    For text-only docs: chunked LLM extraction splits large documents (~5000 chars
    per chunk at paragraph boundaries) into multiple LLM calls with 180s timeout,
    avoiding truncation and timeout failures on data-rich documents.
    Geographic detail preservation (e.g. "中国湖南省" not "中国")
    and automatic unit conversion (万元→元, 万人→人数)
  → Confidence scoring (≥0.9 green, 0.7-0.9 yellow, <0.7 red)
  → Output filled_*.xlsx/docx with color-coded cells
```

### Key Patterns

- **Singletons with lazy init**: VectorStore (`_store`), LLM client (`_client`), SentenceTransformer model (`_model`) — expensive resources loaded once on first access
- **Thread-local DB connections**: `database.py` uses `threading.local()` to reuse one SQLite connection per thread instead of open/close per call
- **Batch DB operations**: `insert_entities_batch()` and `insert_spreadsheet_rows()` use `executemany` for bulk inserts in a single transaction
- **LLM response caching**: `llm/client.py` caches responses by prompt hash (256 entries, 10min TTL) to avoid redundant API calls
- **Dual-channel parallel retrieval**: Template filling runs SQLite and FAISS searches concurrently via `ThreadPoolExecutor`
- **Merged LLM tasks**: `info_extraction.py` combines summary generation and entity extraction into a single LLM call (`_extract_summary_and_entities`)
- **Incremental vector removal**: `VectorStore.remove_sources()` extracts kept vectors directly from the FAISS index instead of re-embedding all text
- **Encoding fallback chain**: Text parsers try utf-8 → gbk → gb2312 → latin-1
- **Document dedup**: `check_document_exists()` in database.py prevents duplicate indexing; old data deleted on re-upload
- **Chunked LLM extraction**: `_extract_records_with_llm` splits large text-only documents into ~5000-char chunks at paragraph boundaries, calls LLM per chunk with 180s timeout, and merges results — prevents timeout/truncation on data-rich documents
- **Async wrapping**: api_server.py uses `asyncio.to_thread()` for all sync module calls

### Module Connections

- `parsers/__init__.py` — `PARSER_MAP` dispatches by extension to format-specific parsers
- `modules/info_extraction.py` — orchestrates parsing → chunking → FAISS indexing → SQLite storage → LLM entity extraction
- `modules/template_filler.py` — the core evaluation module; analyzes templates, retrieves data, fills cells with confidence scores
- `modules/doc_operations.py` — NL command → LLM classification → document create/edit/extract/format/summary
- `config.py` — all configuration constants (API keys, model names, paths, chunking params); auto-creates data directories on import
- `database.py` — calls `init_db()` on import; has indexes on `doc_id` foreign keys and `documents.filename`

### Configuration (config.py)

- LLM: DeepSeek API (`deepseek-chat`), temperature=0.1, max_tokens=4096
- Embeddings: `shibing624/text2vec-base-chinese`, 384 dimensions
- Chunking: 1000 chars max, 100 char overlap
- Storage: `data/app.db` (SQLite), `data/faiss_index/` (persistent FAISS)
