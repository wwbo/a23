"""Utility functions for file handling."""
import os
import shutil
import tempfile
from config import UPLOAD_DIR, OUTPUT_DIR


def get_file_type(filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()
    return ext


def save_uploaded_file(uploaded_file, subdir="") -> str:
    """Save a Streamlit uploaded file to disk. Returns file path."""
    target_dir = os.path.join(UPLOAD_DIR, subdir) if subdir else UPLOAD_DIR
    os.makedirs(target_dir, exist_ok=True)
    filepath = os.path.join(target_dir, uploaded_file.name)
    with open(filepath, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return filepath


def save_bytes_to_file(data: bytes, filename: str, subdir="outputs") -> str:
    """Save bytes to output directory. Returns file path."""
    target_dir = os.path.join(OUTPUT_DIR, subdir) if subdir else OUTPUT_DIR
    os.makedirs(target_dir, exist_ok=True)
    filepath = os.path.join(target_dir, filename)
    with open(filepath, "wb") as f:
        f.write(data)
    return filepath


def copy_file(src: str, dst_name: str) -> str:
    """Copy a file to the output directory."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    dst = os.path.join(OUTPUT_DIR, dst_name)
    shutil.copy2(src, dst)
    return dst
