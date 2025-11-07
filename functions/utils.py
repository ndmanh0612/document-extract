from PIL import Image, ImageDraw
from doctr.io import DocumentFile
from functions.process_file_doc_docx import parse_doc_and_docx
from functions.process_epub import parse_epub
from functions.process_excel import parse_excel
from functions.process_odt import parse_odt
from functions.process_powerpoint import parse_ppt_and_pptx, llm_read_pptx
from functions.process_pdf import process_pdf_text
from functions.process_image import infer_ocr
import regex as re
import time
import fitz
import logging
import os

def detect_text_meaningful(text, char_threshold=0.2, avg_word_len_threshold=10, printable_ratio_threshold=0.9):
    # Character-level
    allowed = re.compile(r"[\p{L}\p{N}\p{P}\s]", re.UNICODE)
    clean_text = re.sub(allowed, "", text)
    weird_ratio = len(clean_text) / max(len(text), 1)

    # Avg word length
    words = text.split()
    avg_word_len = len(text) / max(len(words), 1)

    # Printable ratio
    printable_ratio = sum(ch.isprintable() for ch in text) / max(len(text),1)

    char_ok = weird_ratio < char_threshold # kiểm tra tỷ lệ ký tự lạ
    avg_len_ok = avg_word_len < avg_word_len_threshold # kiểm tra độ dài trung bình 1 từ
    printable_ok = printable_ratio > printable_ratio_threshold # kiếm tra số ký tự in ra được

    is_meaningful = char_ok and avg_len_ok and printable_ok
    return is_meaningful, {
        "weird_ratio": weird_ratio,
        "avg_word_len": avg_word_len,
        "printable_ratio": printable_ratio
    }

def valid_pdf(file_path, word_count_threshold=150):
    doc = fitz.open(file_path)
    total_text = ""
    
    for page in doc:
        text = page.get_text()
        total_text += text + " "

    is_meaningful, matrix = detect_text_meaningful(total_text)
    word_count = len(total_text.strip().split())
    logging.info(f"VALID PDF TEXT:\nWord_count: {word_count}\nMatrix: {matrix}")

    if word_count < word_count_threshold or not is_meaningful:
        return False
    return True


async def run_ocr(file_path, batch_size, use_gpt, file_name, mode_use, metadata_to_hook):
    try:
        s_time = time.time()
        full_text = []
        base64_avatars = []
        push_page_queue = False

        _, ext = os.path.splitext(file_name)   # ext = ".docx"
        ext = ext.lower()

        logging.info(f"============================== START RUN OCR =============================")

        # ======== XỬ LÝ FILE PDF ==========
        if ext in [".pdf"]:
            is_pdf_text = valid_pdf(file_path)
            logging.info(f"✅ VALID PDF DONE, PDF_TEXT: {is_pdf_text}")
            if is_pdf_text:
                full_text, base64_avatars = process_pdf_text(file_path, batch_size=batch_size, mode_use=mode_use, metadata_to_hook=metadata_to_hook)
            else:
                docs = DocumentFile.from_pdf(file_path)
                if docs is None:
                    logging.error("❌ Lỗi Doctr đọc file pdf")
                    return [], 0, [], False
                logging.info(f"✅ DONE CONVERT TO IMAGE NUMPY AND START OCR PDF SCAN")
                images = [Image.fromarray(doc) for doc in docs]
                full_text, base64_avatars = infer_ocr(images, batch_size=batch_size, use_gpt=use_gpt, mode_use=mode_use, metadata_to_hook=metadata_to_hook)
                if len(images) != len(full_text):
                    logging.error(f"❌ Danh sách trang text và danh sách ảnh không bằng nhau")
                    return [], 0, [], False
            push_page_queue = True

        # ======== XỬ LÝ FILE IMAGE ==========
        elif ext in [".png", ".jpg", ".jpeg"]:
            doc = DocumentFile.from_images(file_path)
            if doc is None:
                logging.error("❌ Lỗi Doctr đọc file ảnh")
                return [], 0, [], False
            images = [Image.fromarray(doc[0])]
            full_text, base64_avatars = infer_ocr(images, batch_size=batch_size, use_gpt=use_gpt, mode_use=mode_use, metadata_to_hook=metadata_to_hook)
            if len(images) != len(full_text):
                logging.error(f"❌ Danh sách trang text và danh sách ảnh không bằng nhau")
                return [], 0, [], False
            push_page_queue = True

        # ======== XỬ LÝ FILE DOC ==========
        elif ext in [".doc", ".docx"]:
            full_text = parse_doc_and_docx(file_path)

        # ======== XỬ LÝ FILE EXCEL ==========
        elif ext in [".xlsx", ".xls", ".ods"]:
            full_text = parse_excel(file_path)

        # ======== XỬ LÝ FILE POWERPOINT ==========
        elif ext in [".ppt", ".pptx"]:
            full_text, push_page_queue = llm_read_pptx(file_path, metadata_to_hook)

        # ======== XỬ LÝ FILE EPUB ==========
        elif ext in [".epub"]:
            full_text = parse_epub(file_path)

        # ======== XỬ LÝ FILE ODT ==========
        elif ext in [".odt"]:
            full_text = parse_odt(file_path)

        time_ocr = round(time.time() - s_time, 2)

    except Exception as e:
        logging.error(f"❌ ERROR OCR: {e}")
        return [], 0, [], False

    return full_text, time_ocr, base64_avatars, push_page_queue

