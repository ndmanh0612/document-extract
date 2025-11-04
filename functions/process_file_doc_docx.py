import os
import mammoth
from docx import Document  # Thêm thư viện này để đọc file .docx bằng python-docx
import subprocess  # Dùng để chuyển .doc sang .docx nếu cần
from functions.chunking import chunk_text
import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


def convert_doc_to_docx(doc_path):
    """Chuyển đổi file .doc sang .docx bằng LibreOffice và trả về đường dẫn file mới"""
    output_dir = os.path.dirname(doc_path)  # Lấy thư mục chứa file
    try:
        subprocess.run(
            ["libreoffice", "--headless", "--convert-to", "docx", doc_path, "--outdir", output_dir], 
            check=True
        )
        new_docx_path = doc_path + "x"  # Đổi đuôi file từ .doc -> .docx
        if os.path.exists(new_docx_path):
            return new_docx_path
        else:
            # Nếu không tìm thấy file đích, thử lấy từ thư mục output_dir
            docx_filename = os.path.basename(doc_path).replace(".doc", ".docx")
            new_docx_path = os.path.join(output_dir, docx_filename)
            return new_docx_path if os.path.exists(new_docx_path) else None
    except Exception as e:
        logging.error(f"Lỗi khi chuyển đổi {doc_path}: {e}")
        return None
    
def extract_text_from_docx(file_path):
    """Đọc file .docx bằng python-docx."""
    try:
        doc = Document(file_path)
        text = "\n".join([para.text for para in doc.paragraphs])
        return text
    except Exception as e:
        logging.error(f"Lỗi khi đọc file .docx bằng python-docx: {e}")
        return ""

def parse_doc_and_docx(file_path):
    """Xử lý cả file .doc và .docx."""
    if file_path.endswith(".doc"):
        logging.info(f"📂 File Doc: {file_path}")
        file_path = convert_doc_to_docx(file_path)
        if not file_path:
            logging.error(f"❌ Không thể chuyển đổi {file_path} sang Docx!!!")
            return []

    try:
        with open(file_path, "rb") as doc_file:
            logging.info(f"📂 Đọc file: {file_path}")
            result = mammoth.extract_raw_text(doc_file)
        print(f"PROCESINGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGG")
        text = result.value or ""
        print(text)
    except Exception:
        logging.warning("Mammoth thất bại, thử đọc bằng python-docx...")
        text = extract_text_from_docx(file_path)

    chunks = chunk_text(text)
    if not chunks:
        chunks = [text]
    return chunks