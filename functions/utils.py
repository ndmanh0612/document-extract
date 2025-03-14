from PIL import Image, ImageDraw
import torch
from functions.process_table import detect_table
from pdf2image import convert_from_path, convert_from_bytes
from functions.call_gpt import full_text_ocr
from functions.process_file_doc_docx import parse_doc_and_docx
from functions.process_epub import parse_epub
from functions.process_excel import parse_excel
from functions.process_odt import parse_odt
from functions.process_powerpoint import parse_ppt_and_pptx
import asyncio
import io
import time
import os

# Nhận vào image_bytes, ngôn ngữ ocr và có sử dụng gpt bóc bảng không và trả về full_text của ảnh
def get_full_text(recognition_predictor, detection_predictor, image_bytes, langs, use_gpt):
    s_time = time.time()
    polygon_tables = detect_table(image_bytes)

    print(f"time detect_table: {time.time() - s_time}")

    if isinstance(image_bytes, io.BytesIO):
        image_bytes = image_bytes.getvalue()

    image = Image.open(io.BytesIO(image_bytes))
    draw = ImageDraw.Draw(image)

    # Nếu có bảng trong ảnh
    if polygon_tables:
        # Dùng gpt bóc bảng
        if use_gpt:
            s_time = time.time()
            if not isinstance(image_bytes, Image.Image):
                image_bytes = Image.open(io.BytesIO(image_bytes))
            full_text = full_text_ocr(image_bytes)
            print(f"time gpt: {time.time() - s_time}")

    # Nếu không có bảng
    else:
        s_time = time.time()
        predictions = recognition_predictor([image], [langs], detection_predictor)
        full_text = "\n".join(line.text for line in predictions[0].text_lines)
        torch.cuda.empty_cache()
        full_text = clean_text(full_text)

    return full_text


async def process_file(file):
    if isinstance(file, str) and os.path.exists(file):
        # Local PDF file
        if file.lower().endswith(".pdf"):
            images = convert_from_path(file, dpi=300, fmt="png", thread_count=8)
            image_bytes_list = []
            for image in images:
                image_bytes = io.BytesIO()
                image.save(image_bytes, format="PNG")
                image_bytes.seek(0)
                image_bytes_list.append(image_bytes.read())
            return image_bytes_list
        # Local image file
        else:
            with open(file, "rb") as f:
                return [f.read()]
    # Upload file
    elif hasattr(file, "filename"):
        # Uploaded PDF file
        if file.filename.lower().endswith(".pdf"):
            pdf_bytes = await file.read()
            images = convert_from_bytes(pdf_bytes, dpi=300, fmt="png", thread_count=8)
            image_bytes_list = []
            for image in images:
                image_bytes = io.BytesIO()
                image.save(image_bytes, format="PNG")
                image_bytes.seek(0)
                image_bytes_list.append(image_bytes.read())
            return image_bytes_list
        # Uploaded image file
        else:
            return [await file.read()]
    else:
        return []


async def surya_ocr(recognition_predictor, detection_predictor, file, langs, use_gpt, file_name):
    full_text = []

    if file_name.endswith(".pdf"):
        full_text = []
        image_bytes_list = await process_file(file)
        for image_byte in image_bytes_list:
            full_text.append(get_full_text(recognition_predictor, detection_predictor, image_byte, langs, use_gpt))

    # ======== XỬ LÝ FILE IMAGE ==========
    elif file_name.endswith((".png", ".jpg", ".jpeg")):

        image_bytes_list = await process_file(file)
        for image_byte in image_bytes_list:
            full_text = [get_full_text(recognition_predictor, detection_predictor, image_byte, langs, use_gpt)]

    # ======== XỬ LÝ FILE DOC ==========
    elif file_name.endswith(("doc", "docx")):
        full_text = parse_doc_and_docx(file)

    # ======== XỬ LÝ FILE EXCEL ==========
    elif file_name.endswith(("xlsx", "xls", "ods")):
        full_text = parse_excel(file)

    # ======== XỬ LÝ FILE PP ==========
    elif file_name.endswith(("ppt", "pptx")):
        full_text = parse_ppt_and_pptx(file)

     # ======== XỬ LÝ FILE EPUB ==========
    elif file_name.endswith("epub"):
        full_text = parse_epub(file)

    # ======== XỬ LÝ FILE ODT ==========
    elif  file_name.endswith("odt"):
        full_text = parse_odt(file)
    
    return full_text