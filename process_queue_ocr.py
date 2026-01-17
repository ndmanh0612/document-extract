import os
import sys
 
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
print("ROOT_DIR: ", ROOT_DIR)
sys.path.append(ROOT_DIR)
os.chdir(ROOT_DIR)
 
print("Current working directory (sau khi set):", os.getcwd())


import pika
import json
import logging
import asyncio
import os
from utils import download_file, is_valid_file, send_to_webhook
from ocr_processor import ocr_with_queue
from dotenv import load_dotenv

# Load biến môi trường
load_dotenv()

# Cấu hình RabbitMQ
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
QUEUE_OCR = os.getenv("RABBITMQ_QUEUE_OCR", "ocr_queue")
PAGE_QUEUE = os.getenv("RABBITMQ_PAGE_QUEUE", "page_queue")

# Cấu hình logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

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
    

def process_task(ch, method, properties, body):
    """Xử lý OCR và gửi từng trang vào PAGE_QUEUE"""
    ch.basic_ack(delivery_tag=method.delivery_tag)
    message = json.loads(body)
    lst_file_url = message["file_url"]
    transaction_id = message["transaction_id"]
    callback_url = message["callback_url"]  # URL webhook
    use_gpt = message["use_gpt"]
    metadata = message.get("metadata", {})
    mode_ocr = metadata.get("mode_ocr", "ocr_queue")
    total_url = len(lst_file_url) # Tổng số url được upload
    total_progress = 0 # Phần trăm tiến độ hoàn thành OCR (0 --> 1)
    no_failed = True # Check xem có file nào ocr fail không
    lst_url = [] # Thông tin ocr của từng url

    for url_idx, file_url in enumerate(lst_file_url):
        logging.info(f"📂 Processing file: {file_url}")
        url_idx = int(url_idx + 1)

        # 1. Tải file từ URL
        file_path = download_file(file_url)
        if not file_path:
            no_failed = False
            error_msg = "Failed to download file"
            logging.error(f"❌ {error_msg}")
            lst_url.append({
                "url": file_url,
                "status": "failed",
                "msg": error_msg,
                "content_full": ""
            })
            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=PAGE_QUEUE, durable=True)
            page_message = {
                "transaction_id": transaction_id,
                "file_url": file_url,
                "url_idx": url_idx,
                "total_url": total_url,
                "status": "failed",
                "total_progress": total_progress,
                "page_number": 0,
                "text": "",
                "message": error_msg,
                "callback_url": callback_url,
                "metadata": metadata
            }
            if url_idx == total_url:
                page_message["status_last_msg"] = {
                    "status": "failed",
                    "progress": total_progress,
                    "lst_url": lst_url
                }
            channel.basic_publish(
                exchange="",
                routing_key=PAGE_QUEUE,
                body=json.dumps(page_message),
                properties=pika.BasicProperties(delivery_mode=2),
            )
            logging.info(f"✅ Pushed transaction_id: {transaction_id} to PAGE_QUEUE")
            connection.close()
            continue

        logging.info(f"✅ Done download file: {file_url}")
        # 2. Validate file
        is_valid, error_msg = is_valid_file(file_path)
        if not is_valid:
            no_failed = False
            logging.error(f"❌ {error_msg}")
            lst_url.append({
                "url": file_url,
                "status": "failed",
                "msg": error_msg,
                "content_full": ""
            })
            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=PAGE_QUEUE, durable=True)
            page_message = {
                "transaction_id": transaction_id,
                "file_url": file_url,
                "url_idx": url_idx,
                "total_url": total_url,
                "status": "failed",
                "total_progress": total_progress,
                "page_number": 0,
                "text": "",
                "message": error_msg,
                "callback_url": callback_url,
                "metadata": metadata
            }
            if url_idx == total_url:
                page_message["status_last_msg"] = {
                    "status": "failed",
                    "progress": total_progress,
                    "lst_url": lst_url
                }
            channel.basic_publish(
                exchange="",
                routing_key=PAGE_QUEUE,
                body=json.dumps(page_message),
                properties=pika.BasicProperties(delivery_mode=2),
            )
            # Xóa đường dẫn file
            if os.path.exists(file_path):
                os.remove(file_path)
                logging.info(f"✅ Deleted file: {file_path}")
            else:
                logging.info(f"❌ Not found path to delete: {file_path}")
            logging.info(f"✅ Pushed transaction_id: {transaction_id} to PAGE_QUEUE")
            connection.close()
            continue

        # 3. Xử lý OCR & Gửi vào PAGE_QUEUE
        logging.info(f"🔍 Running OCR for: {file_path}")
        metadata_to_hook = {
            "transaction_id": transaction_id,
            "file_url": file_url,
            "callback_url": callback_url,
            "url_idx": url_idx,
            "total_url": total_url,
            "total_progress": total_progress,
            "no_failed": no_failed,
            "lst_url": lst_url,
            "mode_ocr": mode_ocr,
            "metadata": metadata
        }
        pages, time_ocr, push_page_queue = asyncio.get_event_loop().run_until_complete(ocr_with_queue(file_path, use_gpt, metadata_to_hook))
        logging.info(f"🔍 Time_ocr: {time_ocr}")

        # Xóa đường dẫn file
        if os.path.exists(file_path):
            os.remove(file_path)
            logging.info(f"✅ Deleted file: {file_path}")
        else:
            logging.info(f"❌ Not found path to delete: {file_path}")

        if not pages:
            no_failed = False
            error_msg = "OCR processing error"
            logging.error(f"❌ {error_msg}")
            lst_url.append({
                "url": file_url,
                "status": "failed",
                "msg": error_msg,
                "content_full": ""
            })
            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=PAGE_QUEUE, durable=True)
            page_message = {
                "transaction_id": transaction_id,
                "file_url": file_url,
                "url_idx": url_idx,
                "total_url": total_url,
                "status": "failed",
                "total_progress": total_progress,
                "page_number": 0,
                "text": "",
                "message": error_msg,
                "callback_url": callback_url,
                "metadata": metadata
            }
            if url_idx == total_url:
                page_message["status_last_msg"] = {
                    "status": "failed",
                    "progress": total_progress,
                    "lst_url": lst_url
                }
            channel.basic_publish(
                exchange="",
                routing_key=PAGE_QUEUE,
                body=json.dumps(page_message),
                properties=pika.BasicProperties(delivery_mode=2),
            )
            logging.info(f"✅ Pushed transaction_id: {transaction_id} to PAGE_QUEUE")
            connection.close()
            continue

        # Cập nhật tiến độ OCR list url
        total_progress += (1 / total_url)

        if not push_page_queue:
            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=PAGE_QUEUE, durable=True)

            content_full = "\n".join(pages)

            lst_url.append({
                "url": file_url,
                "status": "success",
                "msg": "OCR success",
                "content_full": content_full
            })
            
            status = ""
            if url_idx == total_url:
                if no_failed:
                    status = "success"
                    total_progress = 1
                else:
                    status = "failed"
            else:
                status = "processing"
            for number, text in enumerate(pages):
                page_number = int(number + 1)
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
                if status in ["success", "failed"] and (number + 1) == len(pages):
                    page_message["status"] = "success"
                    page_message["status_last_msg"] = {
                        "status": status,
                        "progress": total_progress,
                        "lst_url": lst_url
                    }
                channel.basic_publish(
                    exchange="",
                    routing_key=PAGE_QUEUE,
                    body=json.dumps(page_message),
                    properties=pika.BasicProperties(delivery_mode=2),
                )
                logging.info(f"✅ Pushed page: {page_number}, transaction_id: {transaction_id} to PAGE_QUEUE")

            connection.close()

def start_consumer():
    """Khởi động consumer chính để xử lý OCR"""
    connection = get_rabbitmq_connection()
    channel = connection.channel()
    channel.queue_declare(queue=QUEUE_OCR, durable=True)

    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=QUEUE_OCR, on_message_callback=process_task)

    logging.info("🚀 Waiting for OCR tasks...")
    channel.start_consuming()

if __name__ == "__main__":
    start_consumer()
