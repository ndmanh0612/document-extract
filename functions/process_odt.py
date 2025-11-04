from odf.opendocument import load
from odf.text import P
from functions.chunking import chunk_text
import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')


def parse_odt(file_path):
    try:
        doc = load(file_path)
        text = []
        for element in doc.getElementsByType(P):
            text.append(str(element.firstChild) if element.firstChild else "")
        extracted_text = '\n'.join(text)
        chunks = chunk_text(extracted_text)
        if not chunks:
            chunks = [extracted_text]
        return chunks
    except:
        logging.error(f"❌ Xử lý lỗi file .odt")
        return []