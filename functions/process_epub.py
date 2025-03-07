from ebooklib import epub
from bs4 import BeautifulSoup
from functions.utils import postprocess_text  # Import hàm xử lý văn bản
import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Hàm trích xuất văn bản từ EPUB
def extract_text_from_epub(file_path):
    book = epub.read_epub(file_path)
    text = []
    
    for item in book.get_items():
        if item.media_type == 'application/xhtml+xml':
            soup = BeautifulSoup(item.content, 'html.parser')
            text.append(soup.get_text())

    return '\n'.join(text)

# Hàm insert dữ liệu vào Elasticsearch
def insert_epub_to_elasticsearch(file_path, es, index_name):

    # Trích xuất văn bản từ EPUB
    raw_text = extract_text_from_epub(file_path)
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

    logging.info(f"Process and save {file_name} into Elasticsearch sucessful.")
