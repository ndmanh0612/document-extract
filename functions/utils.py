from PIL import Image, ImageDraw
from doctr.io import DocumentFile
from functions.process_file_doc_docx import parse_doc_and_docx
from functions.process_epub import parse_epub
from functions.process_excel import parse_excel
from functions.process_odt import parse_odt
from functions.process_powerpoint import parse_ppt_and_pptx
from functions.process_pdf import process_pdf_text
from functions.process_image import infer_ocr
import time
import fitz
import logging

def valid_pdf(file_path):
    doc = fitz.open(file_path)
    total_text = ""
    
    for page in doc:
        text = page.get_text()
        total_text += text + " "
    
    word_count = len(total_text.strip().split())

    if word_count < 150:
        return False
    return True


async def run_ocr(file_path, batch_size, use_gpt, file_name, mode_use, metadata, url_idx, total_url, total_progress, no_failed, lst_url):
    s_time = time.time()
    full_text = []
    base64_avatars = []
    push_page_queue = False

    logging.info(f"============================== START RUN OCR =============================")

    # ======== XỬ LÝ FILE PDF ==========
    if file_name.endswith(".pdf"):
        is_pdf_text = valid_pdf(file_path)
        logging.info(f"VALID PDF DONEEEEEEEEEEEEEEEEEEE, PDF_TEXT: {is_pdf_text}")
        if is_pdf_text:
            full_text, base64_avatars = process_pdf_text(file_path, batch_size=batch_size, mode_use=mode_use, metadata=metadata, url_idx=url_idx, total_url=total_url, total_progress=total_progress, no_failed=no_failed, lst_url=lst_url)
        else:
            docs = DocumentFile.from_pdf(file_path)
            if docs is None:
                logging.error("❌ Lỗi Doctr đọc file pdf")
                return [], 0, [], False
            logging.info(f"DONE CONVERT TO IMAGE NUMPY AND START OCR PDF SCAN")
            images = [Image.fromarray(doc) for doc in docs]
            full_text, base64_avatars = infer_ocr(images, batch_size=batch_size, use_gpt=use_gpt, mode_use=mode_use, metadata=metadata, url_idx=url_idx, total_url=total_url, total_progress=total_progress, no_failed=no_failed, lst_url=lst_url)
            if len(images) != len(full_text):
                logging.error(f"❌ Danh sách trang text và danh sách ảnh không bằng nhau")
                return [], 0, [], False
        push_page_queue = True

    # ======== XỬ LÝ FILE IMAGE ==========
    elif file_name.endswith((".png", ".jpg", ".jpeg")):
        doc = DocumentFile.from_images(file_path)
        if doc is None:
            logging.error("❌ Lỗi Doctr đọc file ảnh")
            return [], 0, [], False
        images = [Image.fromarray(doc[0])]
        full_text, base64_avatars = infer_ocr(images, batch_size=batch_size, use_gpt=use_gpt, mode_use=mode_use, metadata=metadata, url_idx=url_idx, total_url=total_url, total_progress=total_progress, no_failed=no_failed, lst_url=lst_url)
        if len(images) != len(full_text):
            logging.error(f"❌ Danh sách trang text và danh sách ảnh không bằng nhau")
            return [], 0, [], False
        push_page_queue = True

    # ======== XỬ LÝ FILE DOC ==========
    elif file_name.endswith(("doc", "docx")):
        full_text = parse_doc_and_docx(file_path)

    # ======== XỬ LÝ FILE EXCEL ==========
    elif file_name.endswith(("xlsx", "xls", "ods")):
        full_text = parse_excel(file_path)

    # ======== XỬ LÝ FILE POWERPOINT ==========
    elif file_name.endswith(("ppt", "pptx")):
        full_text = parse_ppt_and_pptx(file_path)

    # ======== XỬ LÝ FILE EPUB ==========
    elif file_name.endswith("epub"):
        full_text = parse_epub(file_path)

    # ======== XỬ LÝ FILE ODT ==========
    elif file_name.endswith("odt"):
        full_text = parse_odt(file_path)

    time_ocr = round(time.time() - s_time, 2)

    return full_text, time_ocr, base64_avatars, push_page_queue

