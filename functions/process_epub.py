from bs4 import BeautifulSoup
from functions.chunking import chunk_text
import logging
from ebooklib import epub
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# Hàm trích xuất văn bản từ EPUB
def parse_epub(file_path):
    try:
        book = epub.read_epub(file_path)
        text = []
        
        for item in book.get_items():
            if item.media_type == 'application/xhtml+xml':
                soup = BeautifulSoup(item.content, 'html.parser')
                text.append(soup.get_text())
        result = '\n'.join(text)
        chunks = chunk_text(result)
        if not chunks:
            chunks = [result]
        return chunks
    except:
        logging.error(f"❌ Xử lý lỗi file .epub")
        return []