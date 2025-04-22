# utils.py
import os
import magic
import requests
from pathlib import Path
import logging
from urllib.parse import urlparse, unquote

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


# Mapping MIME type -> phần mở rộng
MIME_EXTENSION_MAP = {
    "application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/msword": ".doc", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-excel": ".xls", "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.ms-powerpoint": ".ppt", "application/epub+zip": ".epub",
    "application/vnd.oasis.opendocument.text": ".odt",
}

def download_file(url):
    """Tải file từ URL, giữ nguyên định dạng file."""
    try:
        response = requests.get(url, stream=True)
        response.raise_for_status()

        # 1️⃣ Lấy tên file từ header nếu có
        content_disp = response.headers.get("Content-Disposition")
        if content_disp and "filename=" in content_disp:
            file_name = content_disp.split("filename=")[-1].strip().strip('"')
        else:
            # 2️⃣ Nếu không có header, lấy từ URL
            parsed_url = urlparse(url)
            file_name = os.path.basename(unquote(parsed_url.path))  # Decode URL-encoded characters

        temp_path = f"/tmp/{file_name or 'downloaded_file'}"
        with open(temp_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)

        # 3️⃣ Nếu file không có phần mở rộng, đoán từ nội dung
        if "." not in file_name:
            mime = magic.Magic(mime=True)
            mime_type = mime.from_file(temp_path)
            extension = MIME_EXTENSION_MAP.get(mime_type, "")
            if extension:
                file_name += extension
                final_path = f"/tmp/{file_name}"
                os.rename(temp_path, final_path)
            else:
                final_path = temp_path
        else:
            final_path = temp_path

        return final_path
    except Exception as e:
        print(f"❌ Download failed: {e}")
        return None

def is_valid_file(file):
    """Kiểm tra file hợp lệ: đúng định dạng, MIME type & kích thước."""
    try:
        # Kiểm tra nếu file là đường dẫn (str) hoặc file object
        if isinstance(file, str):
            file_path = Path(file)
            ext = file_path.suffix.lower()
            with open(file, "rb") as f:
                file_mime_type = magic.Magic(mime=True).from_buffer(f.read(2048))
                f.seek(0, os.SEEK_END)
                file_size = f.tell()
        else:  # FastAPI UploadFile
            ext = Path(file.filename).suffix.lower()
            file_mime_type = magic.Magic(mime=True).from_buffer(file.file.read(2048))
            file.file.seek(0, os.SEEK_END)
            file_size = file.file.tell()
            file.file.seek(0)

        # Kiểm tra phần mở rộng
        if ext not in ALLOWED_EXTENSIONS:
            return False, "❌ Unsupported file format."

        # Kiểm tra MIME type
        if file_mime_type not in ALLOWED_MIME_TYPES:
            return False, f"❌ Invalid MIME type: {file_mime_type}"

        # Kiểm tra kích thước file
        if file_size > MAX_FILE_SIZE:
            return False, "❌ File size exceeds the allowed limit of 500MB."

        return True, "✅ File is valid."
    except Exception as e:
        return False, f"❌ Validation error: {str(e)}"

def send_to_webhook(callback_url: str, transaction_id: str, result: dict):
    try:
        message = {"transaction_id": transaction_id, "data": result}
        logging.info(f"Sent sucessful message : {message}")
        response = requests.post(
            callback_url,
            json= message,
            timeout=5  # Timeout 5 giây để tránh treo request
        )
        response.raise_for_status()  # Bắt lỗi nếu HTTP status code >= 400
        logging.info(f"✅ Webhook sent successfully: {callback_url}")
        return "success"

    except requests.exceptions.HTTPError as e:
        status_code = e.response.status_code
        if status_code in [400, 403, 404, 422]:
            logging.error(f"❌ Webhook failed permanently ({status_code}): {e}")
            return "permanent_fail"
        elif status_code in [500, 503]:
            logging.warning(f"🔄 Webhook temporary failure ({status_code}), will retry: {e}")
            return "retry"

    except requests.exceptions.ConnectionError:
        logging.warning("🔄 Webhook connection error, will retry.")
        return "retry"

    except requests.exceptions.Timeout:
        logging.warning("🔄 Webhook timeout, will retry.")
        return "retry"

    except requests.exceptions.RequestException as e:
        logging.error(f"❌ Unexpected error: {e}")
        return "permanent_fail"
    
