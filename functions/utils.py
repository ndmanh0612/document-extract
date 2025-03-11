from PIL import Image, ImageDraw
import torch

from functions.process_table import (
    table_recognition,
    convert_table_matrix,
    matrix_to_markdown,
    detect_table,
)
from pdf2image import convert_from_path, convert_from_bytes


from functions.call_gpt import full_text_ocr
from functions.process_file_doc_docx import parse_doc_and_docx
from functions.process_epub import parse_epub
from functions.process_excel import parse_excel
from functions.process_odt import parse_odt
from functions.process_powerpoint import parse_ppt_and_pptx

# from process_file_doc_docx import parse_doc_and_docx
# from process_epub import parse_epub
# from process_excel import parse_excel
# from process_odt import parse_odt
# from process_powerpoint import parse_ppt_and_pptx

import asyncio
import io
import time
import os


def clean_text(text):
    lines = text.split("\n")
    cleaned_lines = []

    for line in lines:
        line = line.strip()

        # Nếu dòng hiện tại không bắt đầu bằng chữ thường và không phải dòng đầu tiên
        if line and line[0].islower() and cleaned_lines:
            cleaned_lines[-1] += " " + line
        else:
            cleaned_lines.append(line)

    return "\n".join(cleaned_lines)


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

        # Dùng model thuần bóc bảng
        else:
            image_tables = []
            table_texts = []

            for table in polygon_tables:
                x1 = table["x1"]
                y1 = table["y1"]
                x2 = table["x2"]
                y2 = table["y2"]
                image_table = image.crop((x1, y1, x2, y2))
                image_tables.append(image_table)
                draw.rectangle([x1, y1, x2, y2], fill="black")

            # Surya text
            s_time = time.time()
            predictions = recognition_predictor(
                [image], [langs], detection_predictor
            )
            print(f"time recognition: {time.time() - s_time}")
            text = "\n".join(line.text for line in predictions[0].text_lines)
            # text = clean_text(text)

            # Surya table_texts
            s_time = time.time()
            for image_table in image_tables:
                table_text = table_recognition(image_table, langs)
                table_text = convert_table_matrix(table_text)
                table_markdown = matrix_to_markdown(table_text)
                table_texts.append(table_markdown)
            print("time process table: ", time.time() - s_time)
            table_texts = "\n".join(table_texts)

            full_text = text + "\n" + table_texts

    # Nếu không có bảng
    else:

        s_time = time.time()
        predictions = recognition_predictor([image], [langs], detection_predictor)
        full_text = "\n".join(line.text for line in predictions[0].text_lines)
        torch.cuda.empty_cache()
        # full_text = clean_text(full_text)

    return full_text


async def process_file(file):
    # Local file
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


