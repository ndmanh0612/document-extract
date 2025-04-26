import fitz
import torch
import numpy as np
import os
import base64
from io import BytesIO
from doclayout_yolo import YOLOv10
from pdf2image import convert_from_path
from functions.process_layout import detect_layout, post_process_pdf_text

device = "cuda" if torch.cuda.is_available() else "cpu"
model_doclayout = YOLOv10(
    "functions/model/doclayout_yolo_docstructbench_imgsz1024.pt"
).to(device)

def process_pdf_text(pdf_path, batch_size, dpi=300):
    """Trích xuất nội dung pdf text

    Parameters
    ----------
    pdf_path : str
        đường dẫn file pdf

    Returns
    ----------
    full_text : List[str]
        nội dung của từng trang
    is_pdf_text : bool
        có phải pdf_text không
    base64_avatars : List[base64]
        danh sách ảnh base64
    """
    is_pdf_text = True

    doc = fitz.open(pdf_path)

    images = convert_from_path(pdf_path, dpi=dpi)
    image_batches = [images[i:i + batch_size] for i in range(0, len(images), batch_size)]

    full_text = []
    base64_avatars = []

    for batch in image_batches:
        img_list_np = [np.array(img) for img in batch]
        list_tables_page, list_layout_page, list_avatar_page = detect_layout(
            img_list_np, model_doclayout, device
        )

        image_avatars = []
        for image, list_avatar in zip(batch, list_avatar_page):
            for avatar in list_avatar:
                x1, y1, x2, y2 = avatar
                image_avatar = image.crop((x1, y1, x2, y2))
                image_avatars.append(image_avatar)

        base64_avatars_batch = []

        for idx, image in enumerate(image_avatars):
            buffer = BytesIO()
            image.save(buffer, format="PNG")
            img_base64 = base64.b64encode(buffer.getvalue()).decode('utf-8')
            base64_avatars_batch.append(img_base64)

        text_pages = []
        for page_num in range(len(batch)):
            text_page = []
            text_position = []
            page = doc.load_page(page_num)
            blocks = page.get_text("blocks", [])
            
            if not blocks:
                text_pages.append(([], []))
            else:
                img = img_list_np[page_num].copy()
                img_height, img_width = img.shape[:2]

                # Kích thước PDF gốc
                pdf_width = page.rect.width
                pdf_height = page.rect.height
            
                for idx, block in enumerate(blocks):
                    x0, y0, x1, y1, text = block[0], block[1], block[2], block[3], block[4]
                    text_page.append(text)

                    # Chuyển đổi tọa độ theo tỷ lệ ảnh
                    x0 = int(x0 * img_width / pdf_width)
                    y0 = int(y0 * img_height / pdf_height)
                    x1 = int(x1 * img_width / pdf_width)
                    y1 = int(y1 * img_height / pdf_height)

                    text_position.append((x0, y0, x1, y1))
                text_pages.append((text_page, text_position))

        batch_text = post_process_pdf_text(
            text_pages, batch, list_tables_page, list_layout_page
        )

        batch_text = "\n".join(page_text for page_text in batch_text)
        torch.cuda.empty_cache()

        full_text.extend(batch_text.strip())
        base64_avatars.extend(base64_avatars_batch)

    file_text = ""
    for page_text in full_text[:batch_size]:
        file_text += page_text

    if len(file_text.split()) < 150:
        is_pdf_text = False

    return full_text, is_pdf_text, base64_avatars


