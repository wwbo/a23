"""Streamlit main application - Smart Document Processing System."""
import streamlit as st
import os
import time
import json
from config import UPLOAD_DIR, OUTPUT_DIR

st.set_page_config(page_title="智能文档处理系统", page_icon="📄", layout="wide")

# ============ 全局 CSS 主题 ============
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+SC:wght@300;400;500;700&display=swap');

.stApp {
    background-color: #F0F4F8;
    font-family: 'Noto Sans SC', 'Microsoft YaHei', 'PingFang SC', sans-serif;
}
.stApp > header { background-color: transparent; }

/* 侧边栏 */
section[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #13334C 0%, #1B6B93 100%);
    color: #FFFFFF;
}
section[data-testid="stSidebar"] .stMarkdown,
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] span {
    color: #E8F4FD !important;
}
section[data-testid="stSidebar"] .stExpander {
    background: rgba(255,255,255,0.08);
    border-radius: 10px;
    border: 1px solid rgba(255,255,255,0.15);
    margin-bottom: 8px;
}
section[data-testid="stSidebar"] .stButton > button {
    background: rgba(255,255,255,0.15);
    border: 1px solid rgba(255,255,255,0.3);
    color: white !important;
    border-radius: 8px;
    transition: all 0.3s ease;
}
section[data-testid="stSidebar"] .stButton > button:hover {
    background: rgba(255,255,255,0.25);
    transform: translateY(-1px);
    box-shadow: 0 4px 12px rgba(0,0,0,0.2);
}
section[data-testid="stSidebar"] hr { border-color: rgba(255,255,255,0.2); }
section[data-testid="stSidebar"] .stFileUploader {
    border-color: rgba(255,255,255,0.3) !important;
    background: rgba(255,255,255,0.08) !important;
}
section[data-testid="stSidebar"] .stFileUploader section,
section[data-testid="stSidebar"] .stFileUploader div,
section[data-testid="stSidebar"] .stFileUploader [data-testid="stFileUploaderDropzone"] {
    background: transparent !important;
    color: #E8F4FD !important;
}
section[data-testid="stSidebar"] .stFileUploader [data-testid="stFileUploaderDropzoneInstructions"] span,
section[data-testid="stSidebar"] .stFileUploader [data-testid="stFileUploaderDropzoneInstructions"] small,
section[data-testid="stSidebar"] .stFileUploader [data-testid="stFileUploaderDropzoneInstructions"] div {
    color: #A2D2FF !important;
}
section[data-testid="stSidebar"] .stFileUploader button {
    background: rgba(79,192,208,0.25) !important;
    border: 1px solid rgba(255,255,255,0.4) !important;
    color: white !important;
    border-radius: 6px;
}
section[data-testid="stSidebar"] .stFileUploader button:hover {
    background: rgba(79,192,208,0.45) !important;
}
section[data-testid="stSidebar"] .stFileUploader [data-testid="stFileUploaderFileName"] {
    color: #A2D2FF !important;
}

/* 标签页 */
.stTabs [data-baseweb="tab-list"] {
    gap: 8px;
    background: white;
    border-radius: 12px;
    padding: 6px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.06);
}
.stTabs [data-baseweb="tab"] {
    border-radius: 8px;
    padding: 10px 24px;
    font-weight: 500;
    color: #6C757D;
    transition: all 0.3s ease;
}
.stTabs [aria-selected="true"] {
    background: linear-gradient(135deg, #1B6B93, #4FC0D0) !important;
    color: white !important;
    box-shadow: 0 3px 10px rgba(27,107,147,0.3);
}
.stTabs [data-baseweb="tab-highlight"] { display: none; }
.stTabs [data-baseweb="tab-border"] { display: none; }

/* 按钮 */
.stButton > button[data-testid="stBaseButton-primary"] {
    background: linear-gradient(135deg, #1B6B93, #4FC0D0) !important;
    border: none;
    border-radius: 8px;
    padding: 8px 24px;
    font-weight: 500;
    color: white !important;
    box-shadow: 0 3px 10px rgba(27,107,147,0.25);
    transition: all 0.3s ease;
}
.stButton > button[data-testid="stBaseButton-primary"]:hover {
    transform: translateY(-2px);
    box-shadow: 0 6px 20px rgba(27,107,147,0.35);
}
.stButton > button:not([data-testid="stBaseButton-primary"]) {
    border: 1.5px solid #1B6B93;
    color: #1B6B93 !important;
    border-radius: 8px;
    background: white;
    transition: all 0.3s ease;
}
.stButton > button:not([data-testid="stBaseButton-primary"]):hover {
    background: #E8F4FD;
    transform: translateY(-1px);
}

/* 指标卡片 */
div[data-testid="stMetric"] {
    background: white;
    border-radius: 12px;
    padding: 16px 20px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.06);
    border-left: 4px solid #1B6B93;
    transition: transform 0.2s ease;
}
div[data-testid="stMetric"]:hover {
    transform: translateY(-3px);
    box-shadow: 0 6px 20px rgba(0,0,0,0.1);
}
div[data-testid="stMetric"] label { color: #6C757D; font-size: 0.85rem; }
div[data-testid="stMetric"] [data-testid="stMetricValue"] { color: #1B6B93; font-weight: 700; }

/* 文件上传器 */
.stFileUploader {
    border: 2px dashed #A2D2FF !important;
    border-radius: 12px;
    padding: 20px;
    background: rgba(162,210,255,0.05);
    transition: all 0.3s ease;
}
.stFileUploader:hover {
    border-color: #1B6B93 !important;
    background: rgba(27,107,147,0.03);
}

/* 数据表格 */
.stDataFrame { border-radius: 12px; overflow: hidden; box-shadow: 0 2px 8px rgba(0,0,0,0.06); }

/* 展开器 */
.stExpander {
    background: white;
    border-radius: 10px !important;
    border: 1px solid #E8F4FD !important;
    box-shadow: 0 1px 6px rgba(0,0,0,0.04);
    margin-bottom: 8px;
}

/* 聊天消息 */
.stChatMessage { border-radius: 12px; padding: 12px 16px; margin-bottom: 8px; }

/* 进度条 */
.stProgress > div > div { background: linear-gradient(90deg, #1B6B93, #4FC0D0); border-radius: 10px; }

/* 提示框 */
.stAlert { border-radius: 10px; border-left-width: 4px; }

/* 输入框 */
.stTextInput > div > div, .stTextArea > div > div {
    border-radius: 8px;
    border-color: #D0E0ED;
    transition: border-color 0.3s ease;
}
.stTextInput > div > div:focus-within, .stTextArea > div > div:focus-within {
    border-color: #1B6B93;
    box-shadow: 0 0 0 2px rgba(27,107,147,0.15);
}

/* 滚动条 */
::-webkit-scrollbar { width: 8px; }
::-webkit-scrollbar-track { background: #F0F4F8; }
::-webkit-scrollbar-thumb { background: #B0C4D8; border-radius: 4px; }
::-webkit-scrollbar-thumb:hover { background: #1B6B93; }

/* 自定义组件类 */
.hero-banner {
    background: linear-gradient(135deg, #13334C 0%, #1B6B93 50%, #4FC0D0 100%);
    padding: 2.5rem 2rem;
    border-radius: 16px;
    margin-bottom: 1.5rem;
    box-shadow: 0 8px 32px rgba(19,51,76,0.3);
    text-align: center;
}
.hero-banner h1 {
    color: white; font-size: 2.2rem; font-weight: 700;
    margin-bottom: 0.5rem; letter-spacing: 2px;
}
.hero-banner p { color: rgba(255,255,255,0.85); font-size: 1.05rem; margin: 0; }

.section-header {
    background: linear-gradient(90deg, #1B6B93, transparent);
    padding: 10px 20px; border-radius: 8px; margin: 1rem 0 0.8rem 0;
}
.section-header h2 { color: white; font-size: 1.3rem; margin: 0; font-weight: 600; }

.info-card {
    background: white; border-radius: 12px; padding: 20px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.06);
    border-top: 3px solid #1B6B93; margin-bottom: 1rem;
}

.confidence-badge {
    display: inline-block; padding: 4px 12px; border-radius: 20px;
    font-weight: 500; font-size: 0.9rem;
}
.confidence-high { background: rgba(46,204,113,0.15); color: #27AE60; border: 1px solid rgba(46,204,113,0.3); }
.confidence-medium { background: rgba(243,156,18,0.15); color: #E67E22; border: 1px solid rgba(243,156,18,0.3); }
.confidence-low { background: rgba(231,76,60,0.15); color: #C0392B; border: 1px solid rgba(231,76,60,0.3); }

.empty-state { text-align: center; padding: 3rem 2rem; color: #6C757D; }
.empty-state .empty-icon { font-size: 3rem; margin-bottom: 1rem; opacity: 0.5; }
.empty-state p { font-size: 1rem; }

.footer-bar {
    background: linear-gradient(135deg, #13334C, #1B6B93);
    border-radius: 12px; padding: 1.2rem 2rem; margin-top: 2rem; text-align: center;
}
.footer-bar p { color: rgba(255,255,255,0.8); margin: 2px 0; font-size: 0.85rem; }
.footer-bar .footer-tags span {
    display: inline-block; background: rgba(255,255,255,0.12);
    padding: 3px 10px; border-radius: 12px; margin: 3px 4px;
    font-size: 0.78rem; color: rgba(255,255,255,0.75);
}

@keyframes fadeInUp {
    from { opacity: 0; transform: translateY(20px); }
    to { opacity: 1; transform: translateY(0); }
}
.stTabs, .hero-banner, div[data-testid="stMetric"] { animation: fadeInUp 0.5s ease-out; }
</style>""", unsafe_allow_html=True)

# 顶部横幅
st.markdown("""
<div class="hero-banner">
    <h1>智能文档处理系统</h1>
    <p>基于大语言模型与向量检索的智能文档分析、信息提取与模板填写平台</p>
</div>
""", unsafe_allow_html=True)

# Initialize session state
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []
if "fill_history" not in st.session_state:
    st.session_state.fill_history = []

# Restore indexed documents from persistent database on first load
if "documents" not in st.session_state:
    from database import get_all_documents
    existing_docs = get_all_documents()
    st.session_state.documents = [
        {"doc_id": d["id"], "filename": d["filename"], "entities": [], "chunk_count": 0, "summary": d.get("summary", "")}
        for d in existing_docs
    ]
if "indexed" not in st.session_state:
    st.session_state.indexed = len(st.session_state.documents) > 0


def _get_fill_data_status() -> dict:
    """Inspect whether template filling can rely on vector or structured data."""
    from database import get_connection

    structured_rows = 0
    conn = get_connection()
    try:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM spreadsheet_data").fetchone()
        structured_rows = int(row["cnt"]) if row else 0
    finally:
        conn.close()

    vector_count = None
    vector_error = ""
    try:
        from indexer.vector_store import get_vector_store
        vector_count = int(get_vector_store().count)
    except Exception as exc:
        vector_error = str(exc)

    return {
        "structured_rows": structured_rows,
        "vector_count": vector_count,
        "vector_error": vector_error,
    }

# Sidebar: document management
with st.sidebar:
    st.markdown("""
    <div style="text-align:center; padding: 1rem 0 0.5rem 0; border-bottom: 1px solid rgba(255,255,255,0.15); margin-bottom: 1rem;">
        <div style="font-size: 2.5rem;">📁</div>
        <h2 style="color: white; font-size: 1.3rem; margin: 0.3rem 0 0;">文档管理</h2>
    </div>
    """, unsafe_allow_html=True)

    # Upload source documents
    st.markdown('<p style="font-weight:500; margin-bottom:0.3rem;">上传源文档</p>', unsafe_allow_html=True)
    uploaded_files = st.file_uploader(
        "上传源文档（支持 docx/xlsx/md/txt）",
        type=["docx", "xlsx", "md", "txt"],
        accept_multiple_files=True,
        key="source_docs"
    )

    if uploaded_files and st.button("🔄 索引所有文档", type="primary"):
        from utils.helpers import save_uploaded_file
        from modules.info_extraction import process_documents_batch

        progress = st.progress(0)
        status = st.empty()

        # Save all uploaded files first
        filepaths = []
        for f in uploaded_files:
            filepaths.append(save_uploaded_file(f, subdir="source"))

        # Use fast batch processing: skip LLM calls, skip already indexed docs
        def on_progress(current, total, filename):
            if total > 0:
                progress.progress(min(current + 1, total) / total)
            status.text(f"处理中: {filename} ({current + 1}/{total})" if current < total else "✅ 所有文档已索引完成！")

        results = process_documents_batch(filepaths, progress_callback=on_progress, use_llm=False, skip_existing=True)

        error_count = 0
        success_count = 0
        skip_count = 0
        for result in results:
            if "error" in result:
                st.error(f"处理 {result['filename']} 失败: {result['error']}")
                error_count += 1
            elif result.get("skipped"):
                skip_count += 1
            else:
                success_count += 1
                st.session_state.documents = [
                    doc for doc in st.session_state.documents
                    if doc["filename"] != result["filename"]
                ]
                st.session_state.documents.append(result)

        st.session_state.indexed = success_count > 0 or skip_count > 0
        status.text("✅ 所有文档已索引完成！")
        if success_count:
            st.success(f"成功索引 {success_count} 个文档" + (f"，跳过 {skip_count} 个已索引文档" if skip_count else ""))
        elif skip_count:
            st.info(f"所有 {skip_count} 个文档已索引过，无需重复索引")
        else:
            st.warning("本次没有成功索引任何文档，请检查错误信息后重试")

    # Show indexed documents
    if st.session_state.documents:
        st.divider()
        st.markdown(f"""
        <div style="display:flex; justify-content:space-between; align-items:center; margin: 0.5rem 0;">
            <span style="font-weight:600; color:#E8F4FD;">已索引文档</span>
            <span style="background:rgba(79,192,208,0.3); padding:2px 10px; border-radius:12px; font-size:0.85rem; color:#A2D2FF;">{len(st.session_state.documents)} 个</span>
        </div>
        """, unsafe_allow_html=True)
        for doc in st.session_state.documents:
            with st.expander(f"📄 {doc['filename']}"):
                st.write(f"**实体数**: {len(doc.get('entities', []))}")
                st.write(f"**分块数**: {doc.get('chunk_count', 0)}")
                if doc.get('summary'):
                    st.write(f"**摘要**: {doc['summary'][:200]}")

    # Clear index
    if st.session_state.documents:
        if st.button("🗑️ 清空索引"):
            from indexer.vector_store import get_vector_store
            get_vector_store().clear()
            st.session_state.documents = []
            st.session_state.indexed = False
            # Clear database
            from database import get_connection
            conn = get_connection()
            conn.executescript("DELETE FROM documents; DELETE FROM extracted_entities; DELETE FROM spreadsheet_data;")
            conn.close()
            st.rerun()

# Main content tabs
tab1, tab2, tab3 = st.tabs(["💬 文档智能操作", "🔍 信息提取", "📊 智能填表"])

# ============ Tab 1: Document Operations ============
with tab1:
    st.markdown("""<div class="section-header"><h2>文档智能操作</h2></div>
    <p style="color:#6C757D; font-size:0.9rem; margin: 0 0 1rem 4px;">
    选择已索引文档，通过自然语言指令进行创建、编辑、提取、格式调整等操作</p>""", unsafe_allow_html=True)

    # Select from indexed documents
    op_doc_id = None
    if st.session_state.documents:
        op_doc_map = {d["filename"]: d["doc_id"] for d in st.session_state.documents}
        selected_op_doc = st.selectbox("选择操作目标文档", list(op_doc_map.keys()), key="op_doc_select")
        if selected_op_doc:
            op_doc_id = op_doc_map[selected_op_doc]
    else:
        st.markdown("""<div class="empty-state">
            <div class="empty-icon">📂</div>
            <p>暂无已索引文档</p>
            <p style="font-size:0.85rem;">请先在左侧面板上传并索引文档</p>
        </div>""", unsafe_allow_html=True)

    # Chat interface
    for msg in st.session_state.chat_history:
        with st.chat_message(msg["role"]):
            st.write(msg["content"])
            if msg.get("download_path") and os.path.exists(msg["download_path"]):
                with open(msg["download_path"], "rb") as f:
                    st.download_button("📥 下载结果文件", f.read(),
                                       file_name=os.path.basename(msg["download_path"]),
                                       key=f"dl_{msg['download_path']}")

    user_input = st.chat_input("输入文档操作指令，例如：'总结这篇文档'、'提取所有人名'、'把标题改为XXX'")
    if user_input:
        st.session_state.chat_history.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.write(user_input)

        with st.chat_message("assistant"):
            with st.spinner("处理中..."):
                from modules.doc_operations import process_nl_command
                result = process_nl_command(user_input, doc_id=op_doc_id)
                st.write(result["result"])
                msg = {"role": "assistant", "content": result["result"]}
                if result.get("output_path") and os.path.exists(result["output_path"]):
                    msg["download_path"] = result["output_path"]
                    with open(result["output_path"], "rb") as f:
                        st.download_button("📥 下载结果文件", f.read(),
                                           file_name=os.path.basename(result["output_path"]))
                st.session_state.chat_history.append(msg)

# ============ Tab 2: Information Extraction ============
with tab2:
    st.markdown("""<div class="section-header"><h2>信息提取</h2></div>
    <p style="color:#6C757D; font-size:0.9rem; margin: 0 0 1rem 4px;">
    从已索引文档中提取关键信息、实体数据，存储到数据库</p>""", unsafe_allow_html=True)

    from database import get_all_documents, get_entities_by_doc
    docs = get_all_documents()

    if not docs:
        st.markdown("""<div class="empty-state">
            <div class="empty-icon">📂</div>
            <p>暂无已索引文档</p>
            <p style="font-size:0.85rem;">请先在左侧面板上传并索引文档</p>
        </div>""", unsafe_allow_html=True)
    else:
        col1, col2 = st.columns(2)

        with col1:
            st.subheader("实体提取")
            doc_options = {d["filename"]: d["id"] for d in docs}
            selected_extract = st.selectbox(
                "选择已索引文档进行实体提取",
                options=list(doc_options.keys()),
                key="extract_doc_select"
            )
            extract_doc_id = doc_options[selected_extract] if selected_extract else None

            btn_col1, btn_col2 = st.columns(2)
            do_fast = btn_col1.button("🔍 快速提取", type="primary", key="fast_extract")
            do_llm = btn_col2.button("🤖 深度提取(LLM)", key="llm_extract")

            if extract_doc_id and (do_fast or do_llm):
                from modules.info_extraction import extract_entities_for_doc
                if do_llm:
                    with st.spinner("正在调用 LLM 深度提取实体（可能需要30-60秒）..."):
                        result = extract_entities_for_doc(extract_doc_id, use_llm=True)
                else:
                    result = extract_entities_for_doc(extract_doc_id, use_llm=False)

                if result.get("error"):
                    st.error(result["error"])
                else:
                    tag = ""
                    if result.get("cached"):
                        tag = "（已缓存）"
                    elif do_llm:
                        tag = "（LLM深度提取）"
                    else:
                        tag = "（正则快速提取）"
                    st.success(f"提取完成{tag}！发现 {len(result.get('entities', []))} 个实体")
                    if result.get("summary"):
                        st.write("**文档摘要:**", result["summary"])
                    entities = result.get("entities", [])
                    if entities and isinstance(entities[0], dict) and "type" in entities[0]:
                        import pandas as pd
                        df = pd.DataFrame(entities)
                        st.dataframe(df, use_container_width=True)
                    elif not entities:
                        st.info("未发现实体，可尝试「深度提取(LLM)」获取更多结果。")

        with col2:
            st.subheader("语义查询")
            query = st.text_input("输入查询内容", placeholder="例如：查询某条件下的数据")
            search_clicked = st.button("🔎 搜索")
            if query and search_clicked:
                from modules.info_extraction import semantic_query_with_llm
                with st.spinner("正在检索并分析..."):
                    result = semantic_query_with_llm(query, top_k=5)
                    if result["answer"]:
                        st.markdown("**回答：**")
                        st.write(result["answer"])
                    if result["sources"]:
                        st.markdown("**参考来源：**")
                        for i, r in enumerate(result["sources"]):
                            with st.expander(f"来源 {i+1}：{r['source']}（相似度: {r['score']:.3f}）"):
                                st.write(r["text"])
                    elif not result["answer"]:
                        st.warning("未找到相关结果。")

        # Show database contents
        st.divider()
        st.markdown('<div class="section-header" style="margin-top:1.5rem;"><h2>已存储数据</h2></div>', unsafe_allow_html=True)

        import pandas as pd
        doc_df = pd.DataFrame(docs)
        st.markdown(f"""<div class="info-card">
            <span style="color:#6C757D;">已索引文档总数：</span>
            <span style="font-weight:700; color:#1B6B93; font-size:1.2rem;">{len(docs)} 个</span>
        </div>""", unsafe_allow_html=True)
        st.dataframe(doc_df[["id", "filename", "file_type", "upload_time"]])

        selected_doc = st.selectbox("选择文档查看实体", [d["filename"] for d in docs], key="view_entities_select")
        if selected_doc:
            doc_id = next((d["id"] for d in docs if d["filename"] == selected_doc), None)
            entities = get_entities_by_doc(doc_id) if doc_id else []
            if entities:
                ent_df = pd.DataFrame(entities)
                st.dataframe(ent_df[["entity_type", "entity_value", "context"]])
            else:
                st.info("该文档暂无提取的实体，请先点击上方「提取信息」按钮。")

# ============ Tab 3: Smart Template Filling ============
with tab3:
    st.markdown("""<div class="section-header"><h2>智能填表</h2></div>
    <p style="color:#6C757D; font-size:0.9rem; margin: 0 0 1rem 4px;">
    上传模板文件，系统自动从已索引文档中检索数据填写表格</p>""", unsafe_allow_html=True)

    if not st.session_state.documents:
        st.markdown("""<div class="empty-state">
            <div class="empty-icon">📋</div>
            <p>暂无可用数据源</p>
            <p style="font-size:0.85rem;">请先在左侧面板上传并索引源文档，然后再进行智能填表</p>
        </div>""", unsafe_allow_html=True)

    # Source document selection
    selected_doc_ids = None
    selected_doc_names = []
    if st.session_state.documents:
        # Build display list with doc_id to handle duplicate filenames
        doc_display_list = []
        doc_id_map = {}
        for doc in st.session_state.documents:
            name = doc["filename"]
            # Disambiguate duplicate filenames by appending doc_id
            if name in doc_id_map:
                display_name = f"{name} (ID:{doc['doc_id']})"
            else:
                display_name = name
            doc_display_list.append(display_name)
            doc_id_map[display_name] = doc["doc_id"]

        selected_doc_names = st.multiselect(
            "选择数据源文档（可多选，不选则使用全部已索引文档）",
            options=doc_display_list,
            key="selected_source_docs",
        )
        if selected_doc_names:
            selected_doc_ids = [doc_id_map[name] for name in selected_doc_names]

    # Template upload
    template_file = st.file_uploader("上传模板文件", type=["docx", "xlsx"], key="template_doc")
    user_req = st.text_area("填表要求（可选）", placeholder="例如：根据已索引的文档数据填写模板",
                            key="fill_requirement")

    has_indexed_data = st.session_state.indexed or len(st.session_state.documents) > 0
    if template_file and st.button("🚀 开始智能填表", type="primary", disabled=not has_indexed_data):
        from utils.helpers import save_uploaded_file
        from modules.template_filler import fill_template

        with st.spinner(f"正在分析并填写模板: {template_file.name}..."):
            start = time.time()
            filepath = save_uploaded_file(template_file, subdir="templates")

            # Check data availability before filling
            fill_data_status = _get_fill_data_status()
            vector_count = fill_data_status["vector_count"]
            structured_rows = fill_data_status["structured_rows"]

            if (vector_count or 0) == 0 and structured_rows == 0:
                st.error("❌ 当前既没有可用的向量索引，也没有结构化表格数据。请先在左侧上传源文档并点击「索引所有文档」按钮。")
                st.stop()

            if selected_doc_ids:
                st.info(f"📊 使用选定的 {len(selected_doc_ids)} 个数据源文档：{', '.join(selected_doc_names)}")
            elif vector_count and vector_count > 0:
                st.info(f"📊 当前索引中有 {vector_count} 个文本块，已索引 {len(st.session_state.documents)} 个文档")
            else:
                st.info(f"📊 当前向量索引不可用或为空，检测到 {structured_rows} 条结构化表格数据，将优先使用结构化填表。")
            result = fill_template(filepath, user_req, doc_ids=selected_doc_ids)

            elapsed = time.time() - start

            if "error" in result:
                st.error(f"填写失败: {result['error']}")
            else:
                st.success(f"✅ 填写完成！")

                # Show stats
                col1, col2, col3, col4 = st.columns(4)
                with col1:
                    st.metric("填写字段数", f"{result['filled_count']}/{result['total_fields']}")
                with col2:
                    accuracy = result['filled_count'] / max(result['total_fields'], 1) * 100
                    st.metric("填写率", f"{accuracy:.1f}%")
                with col3:
                    st.metric("响应时间", f"{result['time_seconds']:.1f}s")
                with col4:
                    stats = result.get("confidence_stats", {})
                    st.metric("高置信度", stats.get("high", 0))

                # Record fill history for statistics
                st.session_state.fill_history.append({
                    "filename": template_file.name,
                    "filled_count": result['filled_count'],
                    "total_fields": result['total_fields'],
                    "fill_rate": accuracy,
                    "time_seconds": result['time_seconds'],
                    "confidence_stats": result.get("confidence_stats", {}),
                })

                # Confidence breakdown
                stats = result.get("confidence_stats", {})
                high_c = stats.get('high', 0)
                medium_c = stats.get('medium', 0)
                low_c = stats.get('low', 0)
                total_conf = max(high_c + medium_c + low_c, 1)
                st.markdown("**置信度分布:**")
                conf_cols = st.columns(3)
                with conf_cols[0]:
                    st.markdown(f"""<div class="info-card" style="text-align:center; border-top-color:#2ECC71;">
                        <div style="font-size:1.8rem; font-weight:700; color:#27AE60;">{high_c}</div>
                        <div class="confidence-badge confidence-high">高置信度 (&gt;0.9)</div>
                        <div style="margin-top:8px;"><div style="background:#E8F8F0; border-radius:4px; height:6px; overflow:hidden;">
                            <div style="background:#2ECC71; width:{high_c/total_conf*100:.0f}%; height:100%;"></div>
                        </div></div>
                    </div>""", unsafe_allow_html=True)
                with conf_cols[1]:
                    st.markdown(f"""<div class="info-card" style="text-align:center; border-top-color:#F39C12;">
                        <div style="font-size:1.8rem; font-weight:700; color:#E67E22;">{medium_c}</div>
                        <div class="confidence-badge confidence-medium">中置信度 (0.7-0.9)</div>
                        <div style="margin-top:8px;"><div style="background:#FFF5E0; border-radius:4px; height:6px; overflow:hidden;">
                            <div style="background:#F39C12; width:{medium_c/total_conf*100:.0f}%; height:100%;"></div>
                        </div></div>
                    </div>""", unsafe_allow_html=True)
                with conf_cols[2]:
                    st.markdown(f"""<div class="info-card" style="text-align:center; border-top-color:#E74C3C;">
                        <div style="font-size:1.8rem; font-weight:700; color:#C0392B;">{low_c}</div>
                        <div class="confidence-badge confidence-low">低置信度 (&lt;0.7)</div>
                        <div style="margin-top:8px;"><div style="background:#FDE8E8; border-radius:4px; height:6px; overflow:hidden;">
                            <div style="background:#E74C3C; width:{low_c/total_conf*100:.0f}%; height:100%;"></div>
                        </div></div>
                    </div>""", unsafe_allow_html=True)

                # Download filled template
                if result.get("output_path") and os.path.exists(result["output_path"]):
                    with open(result["output_path"], "rb") as f:
                        st.download_button(
                            "📥 下载填写后的模板",
                            f.read(),
                            file_name=os.path.basename(result["output_path"]),
                            type="primary"
                        )

    # Batch template filling
    st.divider()
    st.markdown('<div class="section-header"><h2>批量填表</h2></div>', unsafe_allow_html=True)
    batch_templates = st.file_uploader("上传多个模板文件",
                                        type=["docx", "xlsx"],
                                        accept_multiple_files=True,
                                        key="batch_templates")
    batch_req = st.text_area("批量填表要求（可选）", key="batch_requirement")

    if batch_templates and st.button("🚀 批量填写", key="batch_fill"):
        from utils.helpers import save_uploaded_file
        from modules.template_filler import fill_template

        all_results = []
        progress = st.progress(0)

        for i, tf in enumerate(batch_templates):
            st.write(f"处理: {tf.name}...")
            filepath = save_uploaded_file(tf, subdir="templates")
            result = fill_template(filepath, batch_req, doc_ids=selected_doc_ids)
            all_results.append({"filename": tf.name, **result})
            progress.progress((i + 1) / len(batch_templates))

        # Summary
        st.success("批量填写完成！")
        for r in all_results:
            if "error" in r:
                st.error(f"{r['filename']}: {r['error']}")
            else:
                st.write(f"**{r['filename']}**: 填写 {r['filled_count']}/{r['total_fields']} 字段, "
                         f"耗时 {r.get('time_seconds', 0):.1f}s")
                if r.get("output_path") and os.path.exists(r["output_path"]):
                    with open(r["output_path"], "rb") as f:
                        st.download_button(f"📥 下载 {r['filename']}",
                                           f.read(),
                                           file_name=os.path.basename(r["output_path"]),
                                           key=f"dl_{r['filename']}")

# ============ Performance Statistics Panel ============
if st.session_state.fill_history:
    st.divider()
    st.markdown('<div class="section-header"><h2>处理性能统计</h2></div>', unsafe_allow_html=True)

    history = st.session_state.fill_history
    avg_fill_rate = sum(h["fill_rate"] for h in history) / len(history)
    avg_time = sum(h["time_seconds"] for h in history) / len(history)
    total_filled = sum(h["filled_count"] for h in history)
    total_fields = sum(h["total_fields"] for h in history)
    total_high = sum(h["confidence_stats"].get("high", 0) for h in history)
    total_medium = sum(h["confidence_stats"].get("medium", 0) for h in history)
    total_low = sum(h["confidence_stats"].get("low", 0) for h in history)

    stat_cols = st.columns(5)
    with stat_cols[0]:
        st.metric("已处理模板", f"{len(history)} 个")
    with stat_cols[1]:
        st.metric("平均填写率", f"{avg_fill_rate:.1f}%")
    with stat_cols[2]:
        st.metric("平均响应时间", f"{avg_time:.1f}s")
    with stat_cols[3]:
        st.metric("总填写字段", f"{total_filled}/{total_fields}")
    with stat_cols[4]:
        st.metric("高置信度占比", f"{total_high}/{total_high + total_medium + total_low}")

    with st.expander("查看详细记录"):
        import pandas as pd
        df = pd.DataFrame([{
            "模板文件": h["filename"],
            "填写字段": f"{h['filled_count']}/{h['total_fields']}",
            "填写率": f"{h['fill_rate']:.1f}%",
            "响应时间": f"{h['time_seconds']:.1f}s",
            "高置信度": h["confidence_stats"].get("high", 0),
            "中置信度": h["confidence_stats"].get("medium", 0),
            "低置信度": h["confidence_stats"].get("low", 0),
        } for h in history])
        st.dataframe(df, use_container_width=True)

# Footer
st.markdown("""
<div class="footer-bar">
    <p style="font-weight:500; font-size:0.95rem; color:rgba(255,255,255,0.95);">智能文档处理系统 v1.0</p>
    <p>基于 DeepSeek + FAISS + SQLite 构建</p>
    <div class="footer-tags" style="margin-top:8px;">
        <span>双通道混合检索</span>
        <span>LLM驱动模板分析</span>
        <span>置信度评分</span>
        <span>人机协同</span>
        <span>智能编码自适应</span>
        <span>文档去重</span>
        <span>增量索引</span>
        <span>性能实时统计</span>
    </div>
</div>
""", unsafe_allow_html=True)
