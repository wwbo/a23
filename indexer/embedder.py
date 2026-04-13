"""Text embedding using sentence-transformers."""
import numpy as np
from config import EMBEDDING_MODEL_NAME

_model = None
_embedding_dim = None


def get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(EMBEDDING_MODEL_NAME)
    return _model


def get_embedding_dim() -> int:
    """Return the actual embedding dimension of the configured model."""
    global _embedding_dim
    if _embedding_dim is None:
        model = get_model()
        dimension = getattr(model, "get_sentence_embedding_dimension", lambda: None)()
        if not dimension:
            dimension = len(model.encode(["测试"], show_progress_bar=False)[0])
        _embedding_dim = int(dimension)
    return _embedding_dim


def embed_texts(texts: list, batch_size: int = 64) -> np.ndarray:
    """Embed a list of texts into vectors with batched encoding for efficiency."""
    model = get_model()
    embeddings = model.encode(
        texts,
        show_progress_bar=False,
        normalize_embeddings=True,
        batch_size=batch_size,
    )
    return np.array(embeddings, dtype=np.float32)


def embed_query(text: str) -> np.ndarray:
    """Embed a single query text."""
    return embed_texts([text])[0]
