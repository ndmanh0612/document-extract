import os
import mammoth
from docx import Document  # Thêm thư viện này để đọc file .docx bằng python-docx
import subprocess  # Dùng để chuyển .doc sang .docx nếu cần
from functions.utils import postprocess_text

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
        print(f"Lỗi khi chuyển đổi {doc_path}: {e}")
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

def extract_text_from_file(file_path):
    """Xử lý cả file .doc và .docx."""
    if file_path.endswith(".doc"):  
        file_path = convert_doc_to_docx(file_path)  
        if not file_path:
            return []

    try:
        with open(file_path, "rb") as doc_file:
            result = mammoth.extract_raw_text(doc_file)
        text = result.value or ""
    except Exception:
        logging.warning("Mammoth thất bại, thử đọc bằng python-docx...")
        text = extract_text_from_docx(file_path)

    return postprocess_text(text)

def save_to_elasticsearch(es, index_name, file_name, data):
    """Lưu các đoạn văn bản đã xử lý vào Elasticsearch."""
    for idx, chunk in enumerate(data):
        doc = {"file_name": file_name, "page_number": str(idx + 1), "text": chunk}
        es.index(index=index_name, document=doc)

def extract_text_from_doc(file_path, es, index_name):
    text_cleaned = extract_text_from_file(file_path)
    if not text_cleaned:
        logging.error(f"Không thể trích xuất nội dung từ {file_path}")
        return
    
    file_name = file_path.split("/")[-1]  
    save_to_elasticsearch(es, index_name, file_name, text_cleaned)
    logging.info(f"Process and save {file_name} into Elasticsearch sucessful.")

# if __name__ == "__main__":
#     from elasticsearch import Elasticsearch
#     es = Elasticsearch("http://localhost:9200")
#     index_name = "documents"
#     file_path = "/home/nam/namnt/project/data_test/AI/Ly-lich-ca-nhan-2-15.28.58-27.03.2019.doc"

#     extract_text_from_doc(file_path, es, index_name)
