import pika
import json
import logging
import asyncio
import os
from utils import download_file, is_valid_file, send_to_webhook
from ocr_processor import process_ocr  
from surya.recognition import RecognitionPredictor
from surya.detection import DetectionPredictor
from dotenv import load_dotenv

# Load biến môi trường
load_dotenv()

# Cấu hình RabbitMQ
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
TASK_QUEUE = os.getenv("TASK_QUEUE", "ocr_task_queue")
PAGE_QUEUE = os.getenv("PAGE_QUEUE", "ocr_page_queue")

# Cấu hình logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# Load model
recognition_predictor = RecognitionPredictor()
detection_predictor = DetectionPredictor()

def process_task(ch, method, properties, body):
    """Xử lý OCR và gửi từng trang vào PAGE_QUEUE hoặc webhook nếu lỗi"""
    message = json.loads(body)
    file_url = message["file_url"]
    transaction_id = message["transaction_id"]
    callback_url = message.get("callback_url")  # URL webhook
    metadata = message.get("meta_data", {})

    logging.info(f"📂 Processing file: {file_url}")

    # 1. Tải file từ URL
    file_path = download_file(file_url)
    if not file_path:
        error_msg = "❌ Failed to download file"
        logging.error(error_msg)
        if callback_url:
            send_to_webhook(callback_url, transaction_id, {"transaction_id": transaction_id, "status": "failed", "message": error_msg, "pages": []})
        ch.basic_ack(delivery_tag=method.delivery_tag)
        return

    # 2. Validate file
    is_valid, msg = is_valid_file(file_path)
    if not is_valid:
        logging.error(f"❌ Validation failed: {msg}")
        if callback_url:
            send_to_webhook(callback_url, transaction_id, {"transaction_id": transaction_id, "status": "failed", "message": msg, "pages": []})
        ch.basic_ack(delivery_tag=method.delivery_tag)
        return

    # 3. Xử lý OCR & Gửi vào PAGE_QUEUE
    logging.info(f"🔍 Running OCR for: {file_path}")
    pages = asyncio.get_event_loop().run_until_complete(process_ocr(file_path, recognition_predictor, detection_predictor))

    if not pages:
        error_msg = "❌ OCR process returned no text"
        logging.error(error_msg)
        if callback_url:
            send_to_webhook(callback_url, transaction_id, {"transaction_id": transaction_id, "status": "failed", "message": error_msg, "pages": []})
        ch.basic_ack(delivery_tag=method.delivery_tag)
        return

    credentials = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASSWORD)
    parameters = pika.ConnectionParameters(host=RABBITMQ_HOST, credentials=credentials)
    connection = pika.BlockingConnection(parameters)
    channel = connection.channel()
    channel.queue_declare(queue=PAGE_QUEUE, durable=True)

    for page_number, text in enumerate(pages):
        page_message = {
            "transaction_id": transaction_id,
            "page_number": page_number + 1,
            "text": text,
            "callback_url": callback_url,
            "metadata": metadata
        }
        channel.basic_publish(
            exchange="",
            routing_key=PAGE_QUEUE,
            body=json.dumps(page_message),
            properties=pika.BasicProperties(delivery_mode=2),
        )
        logging.info(f"✅ Pushed page {page_number + 1} to PAGE_QUEUE")

    connection.close()
    ch.basic_ack(delivery_tag=method.delivery_tag)

def start_consumer():
    """Khởi động consumer chính để xử lý OCR"""
    credentials = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASSWORD)
    parameters = pika.ConnectionParameters(host=RABBITMQ_HOST, credentials=credentials)
    connection = pika.BlockingConnection(parameters)
    channel = connection.channel()
    channel.queue_declare(queue=TASK_QUEUE, durable=True)

    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=TASK_QUEUE, on_message_callback=process_task)

    logging.info("🚀 Waiting for OCR tasks...")
    channel.start_consuming()

if __name__ == "__main__":
    start_consumer()
