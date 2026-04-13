"""FastAPI server providing async API interface for the document processing system."""
import os
import json
import asyncio
import shutil
import tempfile
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, JSONResponse
import uvicorn


@asynccontextmanager
async def lifespan(app):
    """Application lifespan: initialize DB on startup."""
    from database import init_db
    init_db()
    yield


app = FastAPI(
    title="智能文档处理系统 API",
    description="提供文档智能操作、信息提取、语义查询和智能填表的API接口",
    version="1.0.0",
    lifespan=lifespan
)


@app.post("/api/extract", summary="上传文档并提取信息")
async def extract_document(file: UploadFile = File(...)):
    """Upload a document and extract entities and key information."""
    from config import UPLOAD_DIR
    from modules.info_extraction import process_document

    # Save uploaded file
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    safe_filename = os.path.basename(file.filename)
    filepath = os.path.join(UPLOAD_DIR, safe_filename)
    with open(filepath, "wb") as f:
        content = await file.read()
        f.write(content)

    try:
        result = await asyncio.to_thread(process_document, filepath)
        return JSONResponse({
            "status": "success",
            "doc_id": result["doc_id"],
            "filename": result["filename"],
            "entity_count": len(result.get("entities", [])),
            "chunk_count": result.get("chunk_count", 0),
            "summary": result.get("summary", ""),
            "entities": result.get("entities", [])
        })
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/documents", summary="列出所有已索引文档")
async def list_documents():
    """List all indexed documents."""
    from database import get_all_documents
    docs = await asyncio.to_thread(get_all_documents)
    return {"status": "success", "count": len(docs), "documents": docs}


@app.get("/api/entities/{doc_id}", summary="获取文档实体")
async def get_entities(doc_id: int):
    """Get extracted entities for a specific document."""
    from database import get_entities_by_doc, get_document_by_id

    doc = await asyncio.to_thread(get_document_by_id, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    entities = await asyncio.to_thread(get_entities_by_doc, doc_id)
    return {
        "status": "success",
        "doc_id": doc_id,
        "filename": doc["filename"],
        "entities": entities
    }


@app.post("/api/query", summary="语义查询")
async def semantic_search(query: str = Form(...), top_k: int = Form(default=10)):
    """Perform semantic search across indexed documents."""
    from modules.info_extraction import semantic_query
    results = await asyncio.to_thread(semantic_query, query, top_k)
    return {"status": "success", "query": query, "results": results}


@app.post("/api/fill-template", summary="智能填写模板")
async def fill_template_api(
    file: UploadFile = File(...),
    requirement: str = Form(default=""),
    doc_ids: str = Form(default=""),
):
    """Upload a template file and automatically fill it with data from indexed documents.
    doc_ids: comma-separated document IDs to use as data sources (empty = all).
    """
    from config import UPLOAD_DIR
    from modules.template_filler import fill_template

    # Save template
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    safe_filename = os.path.basename(file.filename)
    filepath = os.path.join(UPLOAD_DIR, f"template_{safe_filename}")
    with open(filepath, "wb") as f:
        content = await file.read()
        f.write(content)

    parsed_doc_ids = None
    if doc_ids.strip():
        parsed_doc_ids = [int(x.strip()) for x in doc_ids.split(",") if x.strip().isdigit()]

    try:
        result = await asyncio.to_thread(fill_template, filepath, requirement, doc_ids=parsed_doc_ids)
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])

        return {
            "status": "success",
            "filled_count": result["filled_count"],
            "total_fields": result["total_fields"],
            "confidence_stats": result["confidence_stats"],
            "time_seconds": result["time_seconds"],
            "download_url": f"/api/download/{os.path.basename(result['output_path'])}"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/download/{filename}", summary="下载填写后的文件")
async def download_file(filename: str):
    """Download a filled template file."""
    from config import OUTPUT_DIR
    # Security: prevent path traversal
    safe_name = os.path.basename(filename)
    filepath = os.path.join(OUTPUT_DIR, safe_name)
    # Verify the resolved path is within OUTPUT_DIR
    real_output = os.path.realpath(OUTPUT_DIR)
    real_filepath = os.path.realpath(filepath)
    if not real_filepath.startswith(real_output):
        raise HTTPException(status_code=403, detail="Access denied")
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(filepath, filename=safe_name)


@app.post("/api/doc-operation", summary="文档智能操作")
async def doc_operation(
    command: str = Form(...),
    doc_id: int = Form(default=None),
):
    """Execute a natural language document operation (create, edit, extract, format, summary, convert).

    Args:
        command: Natural language instruction, e.g. "总结这篇文档", "提取所有人名".
        doc_id: ID of the target indexed document (optional for create).
    """
    from modules.doc_operations import process_nl_command

    try:
        result = await asyncio.to_thread(process_nl_command, command, doc_id)
        resp = {
            "status": "success" if result.get("action") != "error" else "error",
            "action": result.get("action", ""),
            "result": result.get("result", ""),
        }
        if result.get("output_path"):
            resp["download_url"] = f"/api/download/{os.path.basename(result['output_path'])}"
        return resp
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/query-llm", summary="语义查询（含LLM综合回答）")
async def semantic_search_with_llm(query: str = Form(...), top_k: int = Form(default=5)):
    """Perform semantic search and use LLM to synthesize an answer from retrieved sources."""
    from modules.info_extraction import semantic_query_with_llm
    try:
        result = await asyncio.to_thread(semantic_query_with_llm, query, top_k)
        return {"status": "success", "query": query, **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/extract-entities/{doc_id}", summary="提取文档实体")
async def extract_entities_api(doc_id: int, use_llm: bool = True):
    """Trigger entity extraction for a specific document.

    Args:
        doc_id: Document ID.
        use_llm: If True, use LLM for deep extraction; otherwise regex-based fast extraction.
    """
    from modules.info_extraction import extract_entities_for_doc
    from database import get_document_by_id

    doc = await asyncio.to_thread(get_document_by_id, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    try:
        result = await asyncio.to_thread(extract_entities_for_doc, doc_id, use_llm)
        entities = result.get("entities", [])
        return {
            "status": "success",
            "doc_id": doc_id,
            "filename": doc["filename"],
            "summary": result.get("summary", ""),
            "entity_count": len(entities),
            "entities": entities
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/health", summary="健康检查")
async def health_check():
    return {"status": "healthy", "service": "智能文档处理系统"}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
