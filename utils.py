# utils.py
import os
import magic
import requests
from pathlib import Path
import logging


# Cấu hình logging
logging.basicConfig(
    level=logging.INFO,  # Mức log: DEBUG, INFO, WARNING, ERROR, CRITICAL
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Danh sách định dạng file được hỗ trợ
ALLOWED_EXTENSIONS = {
    ".jpg",
    ".png",
    ".jpeg",
    ".pdf",
    ".docx",
    ".doc",
    ".epub",
    ".odt",
    ".ppt",
    ".pptx",
    ".xlsx",
    ".xls",
    ".ods",
}

ALLOWED_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "application/pdf",
    "application/msword",  
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/plain",
    "application/epub+zip",
    "application/vnd.oasis.opendocument.text",
    "application/vnd.oasis.opendocument.spreadsheet", 
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
}


# Giới hạn kích thước file (bytes) -500MB
MAX_FILE_SIZE = 500 * 1024 * 1024


def is_valid_file(file):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return False, "❌ Unsupported file format."

    mime = magic.Magic(mime=True)
    file_mime_type = mime.from_buffer(file.file.read(2048))
    file.file.seek(0)
    if file_mime_type not in ALLOWED_MIME_TYPES:
        return False, f"❌ Invalid MIME type: {file_mime_type}"

    file.file.seek(0, os.SEEK_END)
    file_size = file.file.tell()
    file.file.seek(0)
    if file_size > MAX_FILE_SIZE:
        return False, "❌ File size exceeds the allowed limit of 500MB."

    return True, "✅ File is valid."


def send_to_webhook(callback_url: str, session_id: str, result: dict, update_transaction):
    response = requests.post(
        callback_url, json={"sessionId": session_id, "data": result}, timeout=5
    )
    response.raise_for_status()