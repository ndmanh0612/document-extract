import fitz
import torch
import numpy as np
import os
import base64
from io import BytesIO
from doclayout_yolo import YOLOv10
from pdf2image import convert_from_path
from functions.process_layout import detect_layout, post_process_pdf_text
import json
import logging
import pika
from dotenv import load_dotenv
import time

# Load biến môi trường
load_dotenv()

device = "cuda" if torch.cuda.is_available() else "cpu"
model_doclayout = YOLOv10(
    "functions/model/doclayout_yolo_docstructbench_imgsz1024.pt"
).to(device)

# Cấu hình RabbitMQ
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
QUEUE_OCR = os.getenv("RABBITMQ_QUEUE_OCR", "ocr_queue")
PAGE_QUEUE = os.getenv("RABBITMQ_PAGE_QUEUE", "page_queue")

def get_rabbitmq_connection():
    credentials = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASSWORD)
    params = pika.ConnectionParameters(
        host=RABBITMQ_HOST,
        credentials=credentials,
        port=5672,
        connection_attempts=3,
        retry_delay=5,
        socket_timeout=10,
        heartbeat=600,
        blocked_connection_timeout=300
    )
    return pika.BlockingConnection(params)

def process_pdf_text(pdf_path, batch_size, dpi=200, mode_use="cv", metadata=None, url_idx=1, total_url=1, total_progress=0, no_failed=True, lst_url=[]):
    """Trích xuất nội dung pdf text

    Parameters
    ----------
    pdf_path : str
        đường dẫn file pdf
    mode_use : str (cv hoặc ocr)
        nếu là ocr thì trả về queue theo batch
    metadata : dict
        các tham số để gửi về page_quere
    url_idx : int
        thứ tự url trong list url
    total_url : int
        tổng số url trong list
    total_progress : float
        phần trăm hoàn thành ocr hiện tại
    no_failed : bool
        có file nào trong list url ocr failed chưa
    lst_url : List[Dict]
        danh sách trạng thái của các url

    Returns
    ----------
    full_text : List[str]
        nội dung của từng trang
    is_pdf_text : bool
        có phải pdf_text không
    base64_avatars : List[base64]
        danh sách ảnh base64
    """
    # is_pdf_text = True

    doc = fitz.open(pdf_path)
    s_time = time.time()
    print(f"START CONVERT TO IMAGE FOR PDF TEXT")
    images = convert_from_path(pdf_path, dpi=75, thread_count=min(8, os.cpu_count() // 2))
    print(f"TIME CONVERT: {round(time.time() - s_time,2)}")
    image_batches = [images[i:i + batch_size] for i in range(0, len(images), batch_size)]

    logging.info(f"START READ PDF TEXTTTTTT")
    full_text = []
    base64_avatars = []
    total_page = len(images)

    if mode_use == "ocr":
        transaction_id = metadata["transaction_id"]
        file_url = metadata["file_url"]
        callback_url = metadata["callback_url"]
        metadata = metadata["metadata"]

    for batch_id, batch in enumerate(image_batches):
        try:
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
        except:
            logging.error(f"❌ Xử lý lỗi batch {batch_id} của url_idx {url_idx}")
            return [], []

        # batch_text = "\n".join(page_text for page_text in batch_text)
        # torch.cuda.empty_cache()

        full_text.extend(batch_text)
        base64_avatars.extend(base64_avatars_batch)

        # Nếu là ocr thì bắn sang page_queue từng batch
        if mode_use == "ocr":
            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=PAGE_QUEUE, durable=True)

            # last_page_process = int(batch_id * batch_size + len(batch_text))
            progress = (len(batch_text) / total_page) * (1 / total_url)
            # print(f"progress: {progress}")
            total_progress += progress

            if (batch_id + 1) == len(image_batches):
                lst_url.append({
                    "url": file_url,
                    "status": "success",
                    "msg": "OCR success"
                })

            status = ""
            if url_idx == total_url and (batch_id + 1) == len(image_batches):
                if no_failed:
                    status = "success"
                    total_progress = 1
                else:
                    status = "failed"
            else:
                status = "processing"
            
            for number, text in enumerate(batch_text):
                page_number = int(batch_id * batch_size + number + 1)
                if status == "success":
                    page_message = {
                        "transaction_id": transaction_id,
                        "file_url": file_url,
                        "url_idx": url_idx,
                        "total_url": total_url,
                        "status": "success",
                        "total_progress": total_progress,
                        "page_number": page_number,
                        "text": text,
                        "message": "OCR success",
                        "callback_url": callback_url,
                        "status_last_msg": {
                            "status": status,
                            "progress": total_progress,
                            "lst_url": lst_url
                        },
                        "metadata": metadata
                    }
                elif status == "failed":
                    page_message = {
                        "transaction_id": transaction_id,
                        "file_url": file_url,
                        "url_idx": url_idx,
                        "total_url": total_url,
                        "status": "success",
                        "total_progress": total_progress,
                        "page_number": page_number,
                        "text": text,
                        "message": "OCR success",
                        "callback_url": callback_url,
                        "status_last_msg": {
                            "status": status,
                            "progress": total_progress,
                            "lst_url": lst_url
                        },
                        "metadata": metadata
                    }
                elif status == "processing":
                    page_message = {
                        "transaction_id": transaction_id,
                        "file_url": file_url,
                        "url_idx": url_idx,
                        "total_url": total_url,
                        "status": status,
                        "total_progress": total_progress,
                        "page_number": page_number,
                        "text": text,
                        "message": "OCR success",
                        "callback_url": callback_url,
                        "metadata": metadata
                    }
                channel.basic_publish(
                    exchange="",
                    routing_key=PAGE_QUEUE,
                    body=json.dumps(page_message),
                    properties=pika.BasicProperties(delivery_mode=2),
                )
                logging.info(f"✅ Pushed page: {page_number}, transaction_id: {transaction_id} to PAGE_QUEUE")

            connection.close()
            # ch.basic_ack(delivery_tag=method.delivery_tag)

    # file_text = ""
    # for page_text in full_text[:batch_size]:
    #     file_text += page_text

    # if len(file_text.split()) < 150:
    #     is_pdf_text = False

    return full_text, base64_avatars


