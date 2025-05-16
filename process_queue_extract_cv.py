import pika
import json
import logging
import asyncio
import os
import time
from utils import download_file, is_valid_file, send_to_webhook
from ocr_processor import extract_cv
from dotenv import load_dotenv

# Load biến môi trường
load_dotenv()

# Cấu hình RabbitMQ
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
QUEUE_EXTRACT_CV = os.getenv("RABBITMQ_QUEUE_EXTRACT_CV", "extract_cv_task_queue")
DLQ_CV_QUEUE = os.getenv("RABBITMQ_DLQ_CV_QUEUE", "dlq_cv_queue")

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
    ch.basic_ack(delivery_tag=method.delivery_tag)
    """Xử lý OCR và gửi từng trang vào PAGE_QUEUE hoặc webhook nếu lỗi"""
    message = json.loads(body)
    file_url = message["file_url"]
    transaction_id = message["transaction_id"]
    callback_url = message["callback_url"]  # URL webhook
    metadata = message["metadata"]
    json_field = metadata.get("json_field", {})
    use_model = metadata.get("use_model", "gemini")

    logging.info(f"📂 Processing file: {file_url}")

    # 1. Tải file từ URL
    file_path = download_file(file_url)
    if not file_path:
        error_msg = "Failed to download file"
        logging.error(f"❌ {error_msg}")
        message_hook = {
            "transaction_id": transaction_id, 
            "file_url": file_url, 
            "status": "failed", 
            "message": error_msg, 
            "result_extract": {},
            "metadata": metadata,
        }
        result_to_hook = send_to_webhook(callback_url, transaction_id, message_hook)
        # ch.basic_ack(delivery_tag=method.delivery_tag)
        return

    logging.info(f"✅ Done download file: {file_url}")
    # 2. Validate file
    is_valid, msg = is_valid_file(file_path)
    if not is_valid:
        logging.error(f"❌ {msg}")
        message_hook = {
            "transaction_id": transaction_id, 
            "file_url": file_url, 
            "status": "failed", 
            "message": msg, 
            "result_extract": {},
            "metadata": metadata,
        }
        result_to_hook = send_to_webhook(callback_url, transaction_id, message_hook)
        # Xóa đường dẫn file
        if os.path.exists(file_path):
            os.remove(file_path)
            logging.info(f"✅ Deleted file: {file_path}")
        else:
            logging.info(f"❌ Not found path to delete: {file_path}")
        # ch.basic_ack(delivery_tag=method.delivery_tag)
        return

    # 3. Xử lý extract CV và gửi kết quả qua Webhook
    logging.info(f"🔍 Running extract CV for: {file_path}")
    result_extract, tokens_in, tokens_out, time_ocr, time_llm = asyncio.get_event_loop().run_until_complete(extract_cv(file_path, json_field, use_model))
    logging.info(f"🔍 Tokens in: {tokens_in}, Tokens out: {tokens_out}, Time_ocr: {time_ocr}, Time_LLM: {time_llm}, Model: {use_model}")

    # Xóa đường dẫn file
    if os.path.exists(file_path):
        os.remove(file_path)
        logging.info(f"✅ Deleted file: {file_path}")
    else:
        logging.info(f"❌ Not found path to delete: {file_path}")
        
    if not result_extract:
        error_msg = "Extract CV return empty"
        logging.error(f"❌ {error_msg}")
        message_hook = {
            "transaction_id": transaction_id, 
            "file_url": file_url, 
            "status": "failed", 
            "message": error_msg, 
            "result_extract": {},
            "metadata": metadata,
        }
        result_to_hook = send_to_webhook(callback_url, transaction_id, message_hook)
        # ch.basic_ack(delivery_tag=method.delivery_tag)
        return

    logging.info(f"📤 Sending result_extract to webhook for transaction {transaction_id}")

    message_to_hook = {
        "transaction_id": transaction_id, 
        "file_url": file_url, 
        "status": "success",
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "time_ocr": time_ocr,
        "time_llm": time_llm,
        "message": "Extract CV completed successfully", 
        "result_extract": result_extract,
        "metadata": metadata,
    }

    max_retry = 3
    count_retry = 0
    while True:
        # Gửi webhook và kiểm tra phản hồi
        result = send_to_webhook(
            callback_url,
            transaction_id,
            message_to_hook
        )
        count_retry += 1

        if result == "success":
            logging.info(f"✅ Successfully sent result_extract for transaction {transaction_id}")
            break
            # ch.basic_ack(delivery_tag=method.delivery_tag)

        elif result == "permanent_fail":
            logging.error(f"❌ Webhook permanently failed for transaction {transaction_id}, skipping.")
            break
            # ch.basic_ack(delivery_tag=method.delivery_tag)  # Không retry

        elif result == "retry":
            logging.warning(f"🔄 Sent Webhook fail, retry {count_retry}")
            time.sleep(3) # Chời 3 giây trước khi retry

        if count_retry >= max_retry:
            logging.warning(f"❌ Retry fail, pushing transaction {transaction_id} to DLQ.")
            # Đẩy vào Dead Letter Queue (DLQ) để retry sau
            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=DLQ_CV_QUEUE, durable=True)

            dlq_message = {
                "transaction_id": transaction_id,
                "file_url": file_url,
                "result_extract": result_extract,
                "callback_url": callback_url,
                "metadata": metadata
            }

            channel.basic_publish(
                exchange="",
                routing_key=DLQ_CV_QUEUE,
                body=json.dumps(dlq_message),
                properties=pika.BasicProperties(delivery_mode=2),
            )

            connection.close()
            # ch.basic_ack(delivery_tag=method.delivery_tag)  # Xác nhận đã xử lý
            break


def start_consumer():
    """Khởi động consumer extract CV để xử lý CV"""
    connection = get_rabbitmq_connection()
    channel = connection.channel()
    channel.queue_declare(queue=QUEUE_EXTRACT_CV, durable=True)

    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=QUEUE_EXTRACT_CV, on_message_callback=process_task)

    logging.info("🚀 Waiting for extract CV tasks...")
    channel.start_consuming()

if __name__ == "__main__":
    start_consumer()
