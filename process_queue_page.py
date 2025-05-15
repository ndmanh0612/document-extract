import pika
import json
import logging
import os
import time
from utils import send_to_webhook
from dotenv import load_dotenv

# Load biến môi trường
load_dotenv()
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "guest")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "guest")
PAGE_QUEUE = os.getenv("RABBITMQ_PAGE_QUEUE", "page_queue")
DLQ_OCR_QUEUE = os.getenv("RABBITMQ_DLQ_OCR_QUEUE", "dlq_ocr_queue")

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

def process_page(ch, method, properties, body):
    ch.basic_ack(delivery_tag=method.delivery_tag)
    """Gửi từng trang qua webhook và xử lý retry nếu thất bại"""
    message = json.loads(body)
    transaction_id = message["transaction_id"]
    file_url = message["file_url"]
    url_idx = message['url_idx']
    total_url = message['total_url']
    status = message["status"]
    total_progress = message["total_progress"]
    page_number = message["page_number"]
    text = message["text"]
    callback_url = message["callback_url"]
    metadata = message["metadata"]
    message = message.get("message", "")

    # if not callback_url:
    #     logging.error(f"⚠️ Missing callback_url for transaction {transaction_id}, skipping.")
    #     # ch.basic_ack(delivery_tag=method.delivery_tag)
    #     return

    logging.info(f"📤 Sending page {page_number} to webhook for transaction {transaction_id}")

    if status == "failed":
        message = message
    elif status == "processing":
        message = "Processing OCR"
    elif status == "success":
        message = "OCR completed successfully"
    message_to_hook = {
        "transaction_id": transaction_id, 
        "file_url": file_url,
        "url_idx": url_idx,
        "total_url": total_url,
        "status": status,
        "progress": round(total_progress, 2),
        "message": message,
        "pages": {"page_number": page_number, "text": text},
        "metadata": metadata
    }

    # print(f"Callback_url: {callback_url}")
    # Gửi webhook và kiểm tra phản hồi
    max_retry = 3
    count_retry = 0
    while True:
        result = send_to_webhook(
            callback_url,
            transaction_id,
            message_to_hook
        )
        count_retry += 1
        if result == "success":
            logging.info(f"✅ Successfully sent page {page_number} for transaction {transaction_id}")
            break
            # ch.basic_ack(delivery_tag=method.delivery_tag)

        elif result == "permanent_fail":
            logging.error(f"❌ Webhook permanently failed for page {page_number}, skipping.")
            break
            # ch.basic_ack(delivery_tag=method.delivery_tag)  # Không retry

        elif result == "retry":
            logging.warning(f"🔄 Sent Webhook fail, retry {count_retry}")
            time.sleep(3)  # Chờ 3 giây trước khi retry

        if count_retry >= max_retry:
            logging.warning(f"❌ Retry fail, pushing page {page_number} to DLQ.")
            # Đẩy vào Dead Letter Queue (DLQ) để retry sau
            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=DLQ_OCR_QUEUE, durable=True)

            dlq_message = {
                "transaction_id": transaction_id,
                "file_url": file_url,
                "page_number": page_number,
                "text": text,
                "callback_url": callback_url,
                "metadata": metadata
            }

            channel.basic_publish(
                exchange="",
                routing_key=DLQ_OCR_QUEUE,
                body=json.dumps(dlq_message),
                properties=pika.BasicProperties(delivery_mode=2),
            )

            connection.close()
            # ch.basic_ack(delivery_tag=method.delivery_tag)  # Xác nhận đã xử lý
            break

        # elif result == "retry":
        #     logging.warning(f"🔄 Temporary failure, pushing page {page_number} to DLQ.")

        # Đẩy vào Dead Letter Queue (DLQ) để retry sau
        # connection = get_rabbitmq_connection()
        # channel = connection.channel()
        # channel.queue_declare(queue=DLQ_OCR_QUEUE, durable=True)

        # dlq_message = {
        #     "transaction_id": transaction_id,
        #     "file_url": file_url,
        #     "page_number": page_number,
        #     "text": text,
        #     "callback_url": callback_url,
        #     "metadata": metadata
        # }

        # channel.basic_publish(
        #     exchange="",
        #     routing_key=DLQ_OCR_QUEUE,
        #     body=json.dumps(dlq_message),
        #     properties=pika.BasicProperties(delivery_mode=2),
        # )

        # connection.close()
        # ch.basic_ack(delivery_tag=method.delivery_tag)  # Xác nhận đã xử lý

def start_page_consumer():
    """Khởi động consumer để gửi webhook từ PAGE_QUEUE"""
    connection = get_rabbitmq_connection()
    channel = connection.channel()
    channel.queue_declare(queue=PAGE_QUEUE, durable=True)

    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=PAGE_QUEUE, on_message_callback=process_page)

    logging.info("🚀 Waiting for OCR pages...")
    channel.start_consuming()

if __name__ == "__main__":
    start_page_consumer()
