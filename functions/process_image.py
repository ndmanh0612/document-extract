import torch
import numpy as np
from PIL import Image, ImageDraw
from concurrent.futures import ThreadPoolExecutor, as_completed
from functions.detect_doctr import detect_text_boxes_batch
from functions.process_layout import detect_layout, get_text_table, table_recognition, post_process_layout
from functions.call_gpt import gpt_ocr_page_table
from functions.vietocr_doctr import VietOCRDoctrPredictor
from vietocr.tool.config import Cfg
from doclayout_yolo import YOLOv10
import os
import json
import base64
import logging
from io import BytesIO
import pika
import os
from dotenv import load_dotenv

# Load biến môi trường
load_dotenv()

device = "cuda" if torch.cuda.is_available() else "cpu"

config = Cfg.load_config_from_file(
    "functions/model/config_vietocr.yaml"
)
config["cnn"]["pretrained"] = False
config["device"] = device
vietocr_detector = VietOCRDoctrPredictor(config)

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
    

def infer_ocr(images, batch_size, use_gpt=True, mode_use="cv", metadata=None, url_idx=0, total_url=0, total_progress=0, no_failed=True, lst_url=[]):
    """OCR xử lý danh sách ảnh

    Parameters
    ----------
    images : List[PIL.Image]
        danh sách ảnh cần OCR dạng PIL.Image
    use_gpt : bool
        sử dụng gpt để bóc các trang có bảng
    mode_use : str (cv hoặc ocr)
        nếu là ocr thì trả về queue theo batch
    metadata : dict
        các tham số để gửi về page_quere
    url_idx : int
        thứ tự url trong list url
    total_url : int
        tổng số url trong list
    total_progress : float
        tổng số url trong list
    no_failed : bool
        có file nào trong list url ocr failed chưa
    lst_url : List[Dict]
        danh sách trạng thái của các url
        
    Returns
    ----------
    full_text : List[str]
        nội dung của từng ảnh
    base64_avatars : List[base64]
        danh sách ảnh base64
    """
    image_batches = [images[i:i + batch_size] for i in range(0, len(images), batch_size)]

    full_text = []
    base64_avatars = []
    total_page = len(images)

    if mode_use == "ocr":
        transaction_id = metadata["transaction_id"]
        file_url = metadata["file_url"]
        callback_url = metadata["callback_url"]
        metadata = metadata["metadata"]

    for batch_id, batch in enumerate(image_batches):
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

        if not use_gpt: # Không sử dụng gpt bóc các trang có bảng
            try:
                processed_images = []  # ảnh sau khi che bảng
                image_tables = []  # ảnh bảng
                table_positions = []  # vị trí bảng trong ảnh
                page_tables = []  # bảng thuộc về ảnh nào

                for idx, (image, list_tables) in enumerate(zip(batch, list_tables_page)):
                    draw = ImageDraw.Draw(image)
                    for id, table in enumerate(list_tables):
                        x1, y1, x2, y2 = table
                        image_table = image.crop((x1, y1, x2, y2))
                        image_tables.append(image_table)
                        table_positions.append((x1, y1, x2, y2))
                        page_tables.append(idx)
                        draw.rectangle([x1, y1, x2, y2], fill="black")
                    processed_images.append(image)


                def process_table_ocr():
                    if not image_tables:
                        return None
                    result_images = get_text_table(image_tables)
                    table_texts = table_recognition(image_tables, result_images)
                    return table_texts

                def process_text_ocr():
                    text_positions = []  # text thuộc về page nào
                    ocr_texts = []
                    bbox_text_pages = detect_text_boxes_batch(processed_images)
                    for image, bbox_text_page in zip(processed_images, bbox_text_pages):
                        if not bbox_text_page:
                            text_positions.append([])
                            ocr_texts.append([])
                        else:
                            text_position = []  # vị trí dòng text trong page
                            image_texts = []  # ảnh dòng text
                            for bbox_text in bbox_text_page:
                                x_min, y_min, x_max, y_max = bbox_text
                                text_position.append((x_min, y_min, x_max, y_max))
                                image_texts.append(image.crop((x_min, y_min, x_max, y_max)))
                            text_positions.append(text_position)
                            ocr_texts.append(vietocr_detector.predict_batch(image_texts))
                    return ocr_texts, text_positions

                with ThreadPoolExecutor(max_workers=2) as executor:
                    future_table_ocr = executor.submit(process_table_ocr)
                    future_text_ocr = executor.submit(process_text_ocr)

                    results = {}
                    for future in as_completed([future_table_ocr, future_text_ocr]):
                        if future == future_table_ocr:
                            results["table_markdowns"] = future.result()
                        else:
                            results["ocr_texts"], results["text_positions"] = future.result()

                # Lấy kết quả từ dict
                table_markdowns = results["table_markdowns"]
                ocr_texts = results["ocr_texts"]
                text_positions = results["text_positions"]

                full_text_batch = post_process_layout(
                    ocr_texts,
                    text_positions,
                    list_layout_page,
                    table_markdowns,
                    table_positions,
                    page_tables,
                )
            except:
                logging.error(f"❌ Xử lý lỗi batch {batch_id} của url_idx {url_idx}")
                return [], []

            full_text.extend(full_text_batch)
            base64_avatars.extend(base64_avatars_batch)

        else: # Dùng gpt để bóc các trang có bảng
            try:
                full_text_batch = [""] * len(batch)
                list_image_use_gpt = []
                list_image_ocr = []
                list_layout = []
                type_page = []
                
                # Phân loại các trang có bảng và không có bảng
                for table_page, layout_page, (id, img) in zip(list_tables_page, list_layout_page, enumerate(batch)):
                    if table_page:  # Trang có bảng -> xử lý bằng GPT
                        list_image_use_gpt.append(img)
                        type_page.append("gpt")
                    else:  # Trang không có bảng -> xử lý OCR thông thường
                        list_image_ocr.append(img)
                        type_page.append("ocr")
                        list_layout.append(layout_page)

                def process_text_ocr():
                    text_positions = []  # text thuộc về page nào
                    ocr_texts = []
                    bbox_text_pages = detect_text_boxes_batch(list_image_ocr)
                    for image, bbox_text_page in zip(list_image_ocr, bbox_text_pages):
                        if not bbox_text_page:
                            text_positions.append([])
                            ocr_texts.append([])
                        else:
                            text_position = []  # vị trí dòng text trong page
                            image_texts = []  # ảnh dòng text
                            for bbox_text in bbox_text_page:
                                x_min, y_min, x_max, y_max = bbox_text
                                text_position.append((x_min, y_min, x_max, y_max))
                                image_texts.append(image.crop((x_min, y_min, x_max, y_max)))
                            text_positions.append(text_position)
                            ocr_texts.append(vietocr_detector.predict_batch(image_texts))
                    
                    text_pages = post_process_layout(
                        ocr_texts,
                        text_positions,
                        list_layout,
                        None,
                        [],
                        [],
                    )
                    return text_pages
                    
                def process_gpt_pages():
                    if not list_image_use_gpt:
                        return None
                    
                    gpt_results = []
                    for img in list_image_use_gpt:
                        text = gpt_ocr_page_table(img)
                        gpt_results.append(text)
                    
                    return gpt_results
                    
                # Xử lý song song OCR và GPT
                with ThreadPoolExecutor(max_workers=2) as executor:
                    future_gpt = executor.submit(process_gpt_pages)
                    future_ocr = executor.submit(process_text_ocr)
                    
                    results = {}
                    for future in as_completed([future_gpt, future_ocr]):
                        if future == future_gpt:
                            results["gpt_texts"] = future.result()
                        else:
                            results["ocr_texts"] = future.result()
                
                # Combine results in correct page order
                id_ocr = 0
                id_gpt = 0
                for id, type in enumerate(type_page):
                    if type == "ocr":
                        full_text_batch[id] = results["ocr_texts"][id_ocr]
                        id_ocr += 1
                    else:
                        full_text_batch[id] = results["gpt_texts"][id_gpt]
                        id_gpt += 1
            except:
                logging.error(f"❌ Xử lý lỗi batch {batch_id} của url_idx {url_idx}")
                return [], []


            full_text.extend(full_text_batch)
            base64_avatars.extend(base64_avatars_batch)

            # Nếu là ocr thì bắn sang page_queue từng batch
            if mode_use == "ocr":
                connection = get_rabbitmq_connection()
                channel = connection.channel()
                channel.queue_declare(queue=PAGE_QUEUE, durable=True)

                # last_page_process = int(batch_id * batch_size + len(full_text_batch))
                progress = (len(full_text_batch) / total_page) * (1 / total_url)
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

                for number, text in enumerate(full_text_batch):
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
        
        torch.cuda.empty_cache()

    return full_text, base64_avatars


