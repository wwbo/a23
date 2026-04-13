"""Unified LLM client using DeepSeek API (OpenAI-compatible)."""
import collections
import hashlib
import threading
import time
from openai import OpenAI
from config import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL, LLM_MAX_TOKENS, LLM_TEMPERATURE

_client = None

# Thread-safe LRU cache for identical prompts (max 256 entries, 10min TTL)
_cache = collections.OrderedDict()
_cache_lock = threading.Lock()
_CACHE_MAX = 256
_CACHE_TTL = 600  # 10 minutes


def _cache_key(messages, temperature, max_tokens, json_mode):
    raw = str(messages) + str(temperature) + str(max_tokens) + str(json_mode)
    return hashlib.md5(raw.encode()).hexdigest()


def _get_cached(key):
    with _cache_lock:
        if key in _cache:
            val, ts = _cache[key]
            if time.time() - ts < _CACHE_TTL:
                _cache.move_to_end(key)  # Mark as recently used
                return val
            del _cache[key]
    return None


def _set_cached(key, value):
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            _cache[key] = (value, time.time())
        else:
            if len(_cache) >= _CACHE_MAX:
                _cache.popitem(last=False)  # O(1) evict oldest
            _cache[key] = (value, time.time())


def is_llm_configured() -> bool:
    """Whether the DeepSeek API key is available."""
    return bool(DEEPSEEK_API_KEY)


def get_client():
    global _client
    if _client is None:
        if not is_llm_configured():
            raise RuntimeError("DEEPSEEK_API_KEY is not configured")
        _client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL)
    return _client


def chat(messages: list, temperature=None, max_tokens=None, json_mode=False, timeout: float = 60) -> str:
    """Send chat messages and return assistant response text.
    Args:
        timeout: per-request timeout in seconds (default 60s).
    """
    temp = temperature or LLM_TEMPERATURE
    tokens = max_tokens or LLM_MAX_TOKENS

    # Check cache for identical requests
    key = _cache_key(messages, temp, tokens, json_mode)
    cached = _get_cached(key)
    if cached is not None:
        return cached

    client = get_client()
    kwargs = {
        "model": DEEPSEEK_MODEL,
        "messages": messages,
        "temperature": temp,
        "max_tokens": tokens,
        "timeout": timeout,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    response = client.chat.completions.create(**kwargs)
    if not response.choices:
        raise RuntimeError("LLM API returned empty choices")
    result = response.choices[0].message.content or ""

    _set_cached(key, result)
    return result


def simple_query(prompt: str, system: str = "你是一个专业的文档信息提取助手。", **kwargs) -> str:
    """Convenience wrapper for single-turn queries."""
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt},
    ]
    return chat(messages, **kwargs)


def extract_json(prompt: str, system: str = "你是一个专业的信息提取助手。请严格按JSON格式返回结果。", timeout: float = 60) -> str:
    """Query LLM and expect JSON response."""
    return chat(
        [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        json_mode=True,
        timeout=timeout,
    )
