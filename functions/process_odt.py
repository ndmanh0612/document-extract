from odf.opendocument import load
from odf.text import P
from functions.utils import postprocess_text
 # Import hàm xử lý văn bản
import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


def extract_text_from_odt(file_path):
    doc = load(file_path)
    text = []

    for element in doc.getElementsByType(P):
        # Kiểm tra xem element có firstChild không và chuyển về chuỗi
        text.append(str(element.firstChild) if element.firstChild else "")
    extracted_text = '\n'.join(text)
    return extracted_text

# Hàm insert dữ liệu vào Elasticsearch
def insert_odt_to_elasticsearch(file_path, es, index_name):

    # Trích xuất văn bản từ EPUB
    raw_text = extract_text_from_odt(file_path)
    # Chuẩn hóa và chia nhỏ văn bản
    text_chunks = postprocess_text(raw_text)
    file_name = file_path.split("/")[-1]
    # Insert từng đoạn văn bản vào Elasticsearch
    for idx, chunk in enumerate(text_chunks):
        doc = {
            "file_name": file_name,
            "page_number": str(idx + 1),
            "text": chunk
        }
        es.index(index=index_name, document=doc)

    logging.info(f"Hoàn tất xử lý và lưu file {file_name} vào Elasticsearch.")





