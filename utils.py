# utils.py
import os
import magic
import requests
from pathlib import Path
import logging
from urllib.parse import urlparse, unquote
from datetime import datetime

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
    "image/jpeg",  # .jpg, .jpeg
    "image/png",  # .png
    "application/pdf",  # .pdf
    "application/msword",  # .doc
    "application/vnd.ms-word",  # .doc (ít gặp)
    "application/CDFV2",  # .doc
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",  # .docx
    "application/epub+zip",  # .epub
    "application/vnd.oasis.opendocument.text",  # .odt
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",  # .pptx
    "application/vnd.ms-powerpoint",  # .ppt
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",  # .xlsx
    "application/vnd.ms-excel",  # .xls
    "application/vnd.oasis.opendocument.spreadsheet",  # .ods
    "application/octet-stream",
    # "text/plain",
}


# Giới hạn kích thước file (bytes) -500MB
MAX_FILE_SIZE = 500 * 1024 * 1024


# Mapping MIME type -> phần mở rộng
MIME_EXTENSION_MAP = {
    "application/pdf": ".pdf",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/epub+zip": ".epub",
    "application/vnd.oasis.opendocument.text": ".odt",
    "application/vnd.oasis.opendocument.spreadsheet": ".ods",
}


def download_file(url):
    """Tải file từ URL, lưu vào ./tmp/{timestamp}_{filename}"""
    try:
        response = requests.get(url, stream=True)
        response.raise_for_status()

        # 1️⃣ Lấy tên file
        content_disp = response.headers.get("Content-Disposition")
        if content_disp and "filename=" in content_disp:
            file_name = content_disp.split("filename=")[-1].strip().strip('"')
        else:
            parsed_url = urlparse(url)
            file_name = os.path.basename(unquote(parsed_url.path)) or "downloaded_file"

        # 2️⃣ Tạo thư mục ./tmp nếu chưa có
        tmp_dir = Path("./tmp")
        tmp_dir.mkdir(parents=True, exist_ok=True)

        # 3️⃣ Thêm timestamp vào tên file
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        full_file_name = f"{timestamp}_{file_name}"
        temp_path = tmp_dir / full_file_name

        # 4️⃣ Ghi file
        with open(temp_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)

        # 5️⃣ Đoán đuôi file nếu cần (nếu thiếu .ext)
        if "." not in file_name:
            mime = magic.Magic(mime=True)
            mime_type = mime.from_file(str(temp_path))
            extension = MIME_EXTENSION_MAP.get(mime_type, "")
            if extension:
                new_temp_path = temp_path.with_suffix(extension)
                temp_path.rename(new_temp_path)
                temp_path = new_temp_path

        # Trả về đường dẫn tuyệt đối
        abs_path = temp_path.resolve()

        logging.info(f"📂 File downloaded to: {abs_path}")
        return str(abs_path)

    except Exception as e:
        logging.error(f"❌ Download failed: {e}")
        return None


def is_valid_file(file):
    """Kiểm tra file hợp lệ: đúng định dạng, MIME type & kích thước."""
    try:
        # Kiểm tra nếu file là đường dẫn (str hoặc Path) hoặc file object
        if isinstance(file, (str, Path)):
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
        logging.info(f"📂 File_mime_type: {file_mime_type}, {type(file_mime_type)}")
        logging.info(f"📂 Ext: {ext}, {type(ext)}")
        if ext not in ALLOWED_EXTENSIONS:
            return False, "Unsupported file format."

        # # Kiểm tra MIME type
        # if file_mime_type not in ALLOWED_MIME_TYPES:
        #     return False, f"Invalid MIME type: {file_mime_type}"

        # Kiểm tra kích thước file
        if file_size > MAX_FILE_SIZE:
            return False, "File size exceeds the allowed limit of 500MB."

        return True, "✅ File is valid."
    except Exception as e:
        return False, f"Validation error: {str(e)}"


def send_to_webhook(callback_url: str, transaction_id: str, result: dict):
    try:
        author_token = result.get("metadata", {}).get("authorization", "")
        key_1office_token = result.get("metadata", {}).get("1office-token", "")
        headers = {"Authorization": author_token, "1office-token": key_1office_token}
        message = {"transaction_id": transaction_id, "data": result}
        response = requests.post(
            callback_url,
            json=message,
            headers=headers,
            timeout=60,  # Timeout 10 giây để tránh treo request
        )
        response.raise_for_status()  # Bắt lỗi nếu HTTP status code >= 400
        logging.info(f"Sent sucessful message : {message}")
        # logging.info(f"✅ Webhook sent successfully: {callback_url}, {message}")
        return "success"

    except requests.exceptions.HTTPError as e:
        status_code = e.response.status_code
        if status_code in [
            400,
            403,
            404,
            422,
        ]:  # Lỗi phía client (URL sai, không có quyền, dữ liệu không hợp lệ…)
            logging.error(f"❌ Webhook failed permanently ({status_code}): {e}")
            return "permanent_fail"
        elif status_code in [500, 503]:  #  Lỗi tạm thời phía server
            logging.error(
                f"🔄 Webhook temporary failure ({status_code}), will retry: {e}"
            )
            return "retry"

    except (
        requests.exceptions.ConnectionError
    ):  # Khi không thể kết nối đến callback_url (ví dụ: hostname sai, mất mạng…).
        logging.error("🔄 Webhook connection error, will retry.")
        return "retry"

    except (
        requests.exceptions.Timeout
    ):  # Khi request quá thời gian giới hạn (ở đây là timeout=10 giây).
        logging.error("🔄 Webhook timeout, will retry.")
        return "retry"

    except (
        requests.exceptions.RequestException
    ) as e:  # Đây là lỗi tổng quát, bắt mọi exception còn lại của requests.
        logging.error(f"❌ Unexpected error: {e}")
        return "permanent_fail"
