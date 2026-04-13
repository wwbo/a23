"""FAISS vector store for semantic search."""
import os
import json
import faiss
import numpy as np
from config import FAISS_INDEX_PATH
from indexer.embedder import embed_texts, embed_query, get_embedding_dim


class VectorStore:
    def __init__(self):
        self.embedding_dim = get_embedding_dim()
        self.index = self._new_index()
        self.metadata = []  # Parallel list of chunk metadata
        self._load()

    def _index_file(self):
        return os.path.join(FAISS_INDEX_PATH, "index.faiss")

    def _meta_file(self):
        return os.path.join(FAISS_INDEX_PATH, "metadata.json")

    def _new_index(self):
        return faiss.IndexFlatIP(self.embedding_dim)

    def _load(self):
        if not (os.path.exists(self._index_file()) and os.path.exists(self._meta_file())):
            return

        try:
            loaded_index = faiss.read_index(self._index_file())
            with open(self._meta_file(), "r", encoding="utf-8") as f:
                metadata = json.load(f)
        except Exception:
            self.index = self._new_index()
            self.metadata = []
            self.save()
            return

        self.metadata = metadata if isinstance(metadata, list) else []

        # Rebuild when the saved FAISS index is incompatible with the current embedding model.
        if loaded_index.d != self.embedding_dim or loaded_index.ntotal != len(self.metadata):
            self._rebuild_index(save=True)
            return

        self.index = loaded_index

    def _rebuild_index(self, save: bool = False):
        self.index = self._new_index()
        valid_chunks = [chunk for chunk in self.metadata if chunk.get("text")]
        self.metadata = valid_chunks
        if valid_chunks:
            embeddings = embed_texts([chunk["text"] for chunk in valid_chunks])
            self.index.add(embeddings)
        if save:
            self.save()

    def save(self):
        os.makedirs(FAISS_INDEX_PATH, exist_ok=True)
        faiss.write_index(self.index, self._index_file())
        with open(self._meta_file(), "w", encoding="utf-8") as f:
            json.dump(self.metadata, f, ensure_ascii=False)

    def add_chunks(self, chunks: list, auto_save: bool = True):
        """Add text chunks to the index.
        chunks: list of {"text": str, "source": str, "section_title": str}
        auto_save: if False, caller is responsible for calling save() later
        """
        if not chunks:
            return
        texts = [c["text"] for c in chunks]
        embeddings = embed_texts(texts)
        if embeddings.ndim != 2:
            raise ValueError("Embeddings must be a 2D array")
        if embeddings.shape[1] != self.index.d:
            if self.index.ntotal == 0:
                self.embedding_dim = int(embeddings.shape[1])
                self.index = self._new_index()
            else:
                raise ValueError(
                    f"Embedding dimension mismatch: index={self.index.d}, embeddings={embeddings.shape[1]}"
                )
        self.index.add(embeddings)
        self.metadata.extend(chunks)
        if auto_save:
            self.save()

    def search(self, query: str, top_k: int = 10) -> list:
        """Search for similar chunks. Returns list of (chunk, score)."""
        if self.index.ntotal == 0:
            return []
        query_vec = embed_query(query).reshape(1, -1)
        k = min(top_k, self.index.ntotal)
        scores, indices = self.index.search(query_vec, k)
        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < len(self.metadata):
                results.append((self.metadata[idx], float(score)))
        return results

    def clear(self):
        """Clear the entire index."""
        self.index = self._new_index()
        self.metadata = []
        self.save()

    def remove_sources(self, sources, auto_save: bool = True):
        """Remove all chunks from the given source filenames.
        Uses selective vector removal instead of full re-embedding when possible.
        """
        source_set = {source for source in sources if source}
        if not source_set:
            return

        # Find indices to keep
        keep_indices = []
        new_metadata = []
        for i, chunk in enumerate(self.metadata):
            if chunk.get("source") not in source_set:
                keep_indices.append(i)
                new_metadata.append(chunk)

        if len(new_metadata) == len(self.metadata):
            return

        # Update metadata first so _rebuild_index fallback uses correct data
        self.metadata = new_metadata

        # Reconstruct index from existing vectors (no re-embedding needed)
        if keep_indices and self.index.ntotal > 0:
            try:
                all_vectors = faiss.rev_swig_ptr(
                    self.index.get_xb(), self.index.ntotal * self.embedding_dim
                )
                all_vectors = np.array(all_vectors, dtype=np.float32).reshape(self.index.ntotal, self.embedding_dim)
                kept_vectors = all_vectors[keep_indices]
                self.index = self._new_index()
                self.index.add(kept_vectors)
            except (AttributeError, RuntimeError):
                # Fallback: re-embed if FAISS SWIG API not available
                self._rebuild_index(save=False)
        else:
            self.index = self._new_index()

        if auto_save:
            self.save()

    @property
    def count(self):
        return self.index.ntotal


# Singleton instance
_store = None


def get_vector_store() -> VectorStore:
    global _store
    if _store is None:
        _store = VectorStore()
    return _store
