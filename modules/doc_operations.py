"""Module 1: Natural language document operations.

Flow: user selects an indexed document → enters a natural language command
→ LLM classifies the intent → execute the corresponding operation.
"""
import os
import json
from docx import Document
from llm.client import chat, extract_json, is_llm_configured


def process_nl_command(command: str, doc_id: int = None) -> dict:
    """Process a natural language command for document operations.

    Args:
        command: Natural language instruction from the user.
        doc_id: ID of the selected indexed document (from database).
    Returns: {"action": str, "result": str, "output_path": str|None}
    """
    if not is_llm_configured():
        return {
            "action": "error",
            "result": "未配置 DEEPSEEK_API_KEY，文档智能操作功能暂不可用。请先在环境变量中配置可用的 DeepSeek API Key。",
            "output_path": None,
        }

    # Load the selected document
    doc_text = None
    doc_filename = None
    filepath = None
    if doc_id:
        filepath, doc_text, doc_filename = _resolve_indexed_doc(doc_id)

    has_doc = doc_text is not None and doc_text.strip() != ""

    # Use LLM to classify the command
    system = """你是一个文档操作助手。用户会用自然语言描述对文档的操作需求。
你需要解析用户指令，并返回JSON格式的操作描述。

支持的操作类型：
- create: 创建新文档
- edit: 编辑现有文档（修改内容、排版、格式）
- extract: 提取文档中的特定内容
- format: 调整文档格式（字体、标题、对齐等）
- summary: 总结文档内容
- convert: 转换文档格式或内容重组

返回格式：
{"action": "操作类型", "description": "操作描述", "params": {"相关参数"}}"""

    prompt = f"用户指令：{command}"
    if doc_filename:
        prompt += f"\n当前选中文档：{doc_filename}"

    try:
        result = extract_json(prompt, system=system)
        action_plan = json.loads(result)
    except Exception:
        action_plan = {"action": "chat", "description": command, "params": {}}

    action = action_plan.get("action", "chat")

    # Actions that require a document
    needs_doc = action in ("edit", "extract", "format", "summary", "convert")
    if needs_doc and not has_doc:
        return {
            "action": "error",
            "result": f"操作「{action}」需要先选择一个文档。请在上方下拉框中选择已索引文档后重试。",
            "output_path": None,
        }

    if action == "create":
        return _create_document(action_plan, command)
    elif action == "edit":
        return _edit_document(action_plan, command, doc_text, doc_filename, filepath)
    elif action == "extract":
        return _extract_content(command, doc_text)
    elif action == "format":
        return _edit_document(action_plan, command, doc_text, doc_filename, filepath)
    elif action == "summary":
        return _summarize_document(command, doc_text)
    elif action == "convert":
        return _edit_document(action_plan, command, doc_text, doc_filename, filepath)
    else:
        # General chat / unrecognized action — answer based on doc context if available
        messages = [
            {"role": "system", "content": "你是一个智能文档操作助手，帮助用户处理文档相关任务。"},
        ]
        if has_doc:
            messages.append({"role": "user", "content": f"当前文档《{doc_filename}》内容：\n{doc_text[:3000]}\n\n用户问题：{command}"})
        else:
            messages.append({"role": "user", "content": command})
        response = chat(messages)
        return {"action": "chat", "result": response, "output_path": None}


def _resolve_indexed_doc(doc_id: int):
    """Load an indexed document from DB.
    Returns: (filepath_or_None, raw_text, filename)
    """
    from database import get_document_by_id
    from config import UPLOAD_DIR
    doc = get_document_by_id(doc_id)
    if not doc:
        return None, None, None

    filename = doc.get("filename", "")
    raw_text = doc.get("raw_text", "")

    # Try to find the original file on disk
    for subdir in ("source", "extract", "operations", ""):
        candidate = os.path.join(UPLOAD_DIR, subdir, filename) if subdir else os.path.join(UPLOAD_DIR, filename)
        if os.path.exists(candidate):
            return candidate, raw_text, filename

    return None, raw_text, filename


def _create_document(plan, command):
    """Create a new document based on user instructions."""
    from config import OUTPUT_DIR
    prompt = f"""用户要求创建一个文档。请根据以下要求生成文档内容。
要求：{command}
操作计划：{json.dumps(plan, ensure_ascii=False)}

请直接返回文档应包含的内容文本。使用markdown格式来标注标题(# ## ###)和列表等。"""

    content = chat([
        {"role": "system", "content": "你是一个文档创建助手。"},
        {"role": "user", "content": prompt}
    ])

    doc = Document()
    _markdown_to_docx(content, doc)

    filename = plan.get("params", {}).get("filename", "新文档.docx")
    if not filename.endswith(".docx"):
        filename += ".docx"
    output_path = os.path.join(OUTPUT_DIR, filename)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    doc.save(output_path)

    return {"action": "create", "result": f"文档已创建：{filename}\n\n{content[:500]}", "output_path": output_path}


def _edit_document(plan, command, doc_text, doc_filename, filepath=None):
    """Edit an existing document."""
    text = doc_text[:3000] if doc_text else ""

    prompt = f"""用户要求对文档《{doc_filename}》进行编辑。
原文档内容（前3000字）：
{text}

用户要求：{command}

请返回修改后的完整文档内容。使用markdown格式标注标题(# ## ###)和列表(- *)。"""

    new_content = chat([
        {"role": "system", "content": "你是一个文档编辑助手。请根据用户要求修改文档内容。"},
        {"role": "user", "content": prompt}
    ])

    from config import OUTPUT_DIR
    doc = Document()
    _markdown_to_docx(new_content, doc)

    base = os.path.splitext(doc_filename or "文档")[0]
    filename = f"编辑_{base}.docx"
    output_path = os.path.join(OUTPUT_DIR, filename)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    doc.save(output_path)

    return {"action": "edit", "result": f"文档已编辑并保存：{filename}", "output_path": output_path}


def _extract_content(command, doc_text):
    """Extract specific content from a document."""
    text = doc_text[:4000] if doc_text else ""

    prompt = f"""从以下文档中提取用户需要的信息。
文档内容：
{text}

用户要求：{command}

请直接返回提取的内容。"""

    result = chat([
        {"role": "system", "content": "你是一个信息提取助手。"},
        {"role": "user", "content": prompt}
    ])

    return {"action": "extract", "result": result, "output_path": None}


def _summarize_document(command, doc_text):
    """Summarize a document."""
    text = doc_text[:4000] if doc_text else ""

    result = chat([
        {"role": "system", "content": "你是一个文档总结助手。请简洁准确地总结文档内容。"},
        {"role": "user", "content": f"请总结以下文档：\n\n{text}"}
    ])

    return {"action": "summary", "result": result, "output_path": None}


def _markdown_to_docx(content: str, doc: Document):
    """Convert markdown-formatted text into a docx Document."""
    for line in content.split("\n"):
        line = line.strip()
        if not line:
            continue
        if line.startswith("### "):
            doc.add_heading(line[4:], level=3)
        elif line.startswith("## "):
            doc.add_heading(line[3:], level=2)
        elif line.startswith("# "):
            doc.add_heading(line[2:], level=1)
        elif line.startswith("- ") or line.startswith("* "):
            doc.add_paragraph(line[2:], style="List Bullet")
        elif len(line) > 2 and line[0].isdigit() and line[1] in (".", "）"):
            doc.add_paragraph(line[2:].strip(), style="List Number")
        else:
            doc.add_paragraph(line)
