# Demo 运行说明

## 一、环境要求

| 项目 | 要求 |
|------|------|
| 操作系统 | Windows 10/11 或 Linux |
| Python | 3.10 及以上 |
| 包管理 | conda（推荐）或 pip |
| 网络 | 需要访问 DeepSeek API（https://api.deepseek.com） |
| 首次运行 | 需要下载 sentence-transformers 模型（约 400MB） |

## 二、安装步骤

### 1. 激活 conda 环境

```bash
conda activate a23
```

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

依赖清单（requirements.txt）：
- streamlit >= 1.30.0（Web UI 框架）
- fastapi >= 0.109.0（REST API 框架）
- uvicorn >= 0.27.0（ASGI 服务器）
- python-docx >= 1.1.0（Word 文档处理）
- openpyxl >= 3.1.2（Excel 文档处理）
- python-multipart >= 0.0.6（文件上传支持）
- openai >= 1.12.0（DeepSeek API 兼容客户端）
- faiss-cpu >= 1.7.4（向量检索引擎）
- sentence-transformers >= 2.3.0（文本向量化）
- numpy >= 1.24.0
- pandas >= 2.1.0
- aiofiles >= 23.2.1

### 3. 配置 API Key（可选）

系统已内置默认 API Key。如需使用自己的 Key，可通过环境变量设置：

```bash
export DEEPSEEK_API_KEY="your-api-key-here"
```

或在 Windows 中：
```cmd
set DEEPSEEK_API_KEY=your-api-key-here
```

## 三、启动方式

### 方式 1：Streamlit Web UI（推荐）

```bash
streamlit run app.py
```

启动后在浏览器中访问 http://localhost:8501

### 方式 2：FastAPI REST API

```bash
python api_server.py
```

启动后 API 服务运行在 http://localhost:8000

API 文档：http://localhost:8000/docs（Swagger UI 自动生成）

## 四、使用流程

### 步骤 1：上传并索引源文档

1. 在左侧边栏"文档管理"区域，点击"上传源文档"
2. 选择测试数据集中的所有文档（支持 docx/xlsx/md/txt 格式）
3. 点击"索引所有文档"按钮
4. 等待进度条完成，系统将自动完成：
   - 文档解析
   - 实体提取
   - 向量索引构建
   - 数据库存储

### 步骤 2：查看信息提取结果（可选）

1. 切换到"信息提取"Tab
2. 在"已存储数据"区域查看索引文档列表
3. 选择文档查看提取的实体
4. 使用"语义查询"搜索特定信息

### 步骤 3：智能填表

1. 切换到"智能填表"Tab
2. 上传模板文件（Excel 或 Word 格式）
3. 可选：填写具体的填表要求说明
4. 点击"开始智能填表"
5. 查看填写结果：
   - 填写字段数 / 总字段数
   - 填写率
   - 响应时间
   - 置信度分布
6. 点击"下载填写后的模板"获取结果文件

### 步骤 4：批量填表（可选）

1. 在"批量填表"区域上传多个模板文件
2. 点击"批量填写"
3. 系统依次处理每个模板并提供下载

## 五、API 接口测试

### 健康检查

```bash
curl http://localhost:8000/api/health
```

预期响应：
```json
{"status": "healthy", "service": "智能文档处理系统"}
```

### 上传文档提取信息

```bash
curl -X POST http://localhost:8000/api/extract \
  -F "file=@测试数据/word/文档.docx"
```

### 列出已索引文档

```bash
curl http://localhost:8000/api/documents
```

### 语义查询

```bash
curl -X POST http://localhost:8000/api/query \
  -F "query=2024年GDP增长率" \
  -F "top_k=5"
```

### 智能填写模板

```bash
curl -X POST http://localhost:8000/api/fill-template \
  -F "file=@模板.xlsx" \
  -F "requirement=填写2024年各城市经济数据"
```

### 下载填写结果

```bash
curl -O http://localhost:8000/api/download/filled_模板.xlsx
```

## 六、目录结构

```
A23/
├── app.py                 # Streamlit Web UI 主程序
├── api_server.py          # FastAPI REST API 服务
├── config.py              # 系统配置
├── database.py            # 数据库操作层
├── requirements.txt       # Python 依赖
├── modules/               # 三大核心模块
│   ├── doc_operations.py  # 模块1：文档智能操作
│   ├── info_extraction.py # 模块2：信息提取
│   └── template_filler.py # 模块3：智能填表
├── parsers/               # 多格式文档解析器
│   ├── docx_parser.py
│   ├── xlsx_parser.py
│   ├── md_parser.py
│   └── txt_parser.py
├── indexer/               # 向量索引与检索
│   ├── chunker.py         # 文本分块
│   ├── embedder.py        # 向量编码
│   └── vector_store.py    # FAISS 向量存储
├── llm/                   # LLM 客户端
│   └── client.py          # DeepSeek API 调用
├── utils/                 # 工具函数
│   └── helpers.py
├── data/                  # 运行时数据（自动生成）
│   ├── app.db             # SQLite 数据库
│   ├── faiss_index/       # FAISS 向量索引
│   ├── uploads/           # 上传文件暂存
│   └── outputs/           # 填写结果输出
├── 测试数据/              # 测试用文档和模板
└── docs/                  # 项目文档
```

## 七、常见问题

**Q: 首次运行很慢？**
A: 首次运行需要下载 text2vec-base-chinese 模型（约 400MB），后续运行会自动缓存。

**Q: 提示 API Key 错误？**
A: 请检查 DeepSeek API Key 是否有效，可在 config.py 中查看或通过环境变量 DEEPSEEK_API_KEY 设置。

**Q: 填表准确率不高？**
A: 确保已上传并索引了所有相关源文档。源文档中包含的数据越全面，填表准确率越高。

**Q: 用户要求中指定了日期/城市过滤但结果为空？**
A: 系统支持跨列过滤——即使模板中没有"日期"列，只要源数据中有对应列，过滤条件仍然生效。请确保用户要求中的日期格式与源数据一致（如 2025-11-25 09:00:00）。

**Q: Word 文档中的省份数据填表时显示为笼统的国家名？**
A: 系统已支持地理位置精细化提取，会自动使用文档中最详细的地理信息（如"中国湖南省"而非"中国"）。如仍有问题，请检查源文档内容是否包含省份信息。

**Q: Word 文档中的数值单位与模板不一致（如万元 vs 元）？**
A: 系统已支持数值单位自动转换，会将"万元"、"万人"等自动转换为基本单位（如 7.3万元 → 73000）。

**Q: 处理中文文档出现乱码？**
A: 系统已内置智能编码检测（UTF-8/GBK/GB2312），如仍有问题请确保文档编码为标准格式。
