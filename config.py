"""Configuration constants for the document processing system."""
import os

# DeepSeek API Configuration
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "sk-be1f1f14b27a416db43630d6ea09185d").strip()
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-chat"

# Embedding model
EMBEDDING_MODEL_NAME = "shibing624/text2vec-base-chinese"

# Chunking
CHUNK_MAX_CHARS = 1500
CHUNK_OVERLAP_CHARS = 100

# Database
DB_PATH = os.path.join(os.path.dirname(__file__), "data", "app.db")

# FAISS index
FAISS_INDEX_PATH = os.path.join(os.path.dirname(__file__), "data", "faiss_index")

# Upload directory
UPLOAD_DIR = os.path.join(os.path.dirname(__file__), "data", "uploads")
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "data", "outputs")

# Ensure directories exist
for d in [os.path.dirname(DB_PATH), UPLOAD_DIR, OUTPUT_DIR, FAISS_INDEX_PATH]:
    os.makedirs(d, exist_ok=True)

# LLM settings
LLM_MAX_TOKENS = 4096
LLM_TEMPERATURE = 0.1
