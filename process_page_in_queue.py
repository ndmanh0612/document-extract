import pika
import json
import logging
from utils import send_to_webhook

# Cấu hình RabbitMQ
RABBITMQ_HOST = "localhost"
PAGE_QUEUE = "ocr_page_queue"
DLQ_QUEUE = "ocr_dlq_queue"

# Cấu hình logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

def process_page(ch, method, properties, body):
    """Gửi từng trang qua webhook và xử lý retry nếu thất bại"""
    message = json.loads(body)
    transaction_id = message["transaction_id"]
    page_number = message["page_number"]
    text = message["text"]
    callback_url = message.get("callback_url")
    metadata = message.get("metadata", {})

    if not callback_url:
        logging.error(f"⚠️ Missing callback_url for transaction {transaction_id}, skipping.")
        ch.basic_ack(delivery_tag=method.delivery_tag)
        return

    logging.info(f"📤 Sending page {page_number} to webhook for transaction {transaction_id}")

    # Gửi webhook và kiểm tra phản hồi
    result = send_to_webhook(
        callback_url,
        transaction_id,
        {
            "transaction_id": transaction_id,
            "status": "success",
            "message": "OCR completed successfully",
            "pages": {"page_number": page_number, "text": text},
            "metadata": metadata
        }
    )

    if result == "success":
        logging.info(f"✅ Successfully sent page {page_number} for transaction {transaction_id}")
        ch.basic_ack(delivery_tag=method.delivery_tag)

    elif result == "permanent_fail":
        logging.error(f"❌ Webhook permanently failed for page {page_number}, skipping.")
        ch.basic_ack(delivery_tag=method.delivery_tag)  # Không retry

    elif result == "retry":
        logging.warning(f"🔄 Temporary failure, pushing page {page_number} to DLQ.")

        # Đẩy vào Dead Letter Queue (DLQ) để retry sau
        connection = pika.BlockingConnection(pika.ConnectionParameters(host=RABBITMQ_HOST))
        channel = connection.channel()
        channel.queue_declare(queue=DLQ_QUEUE, durable=True)

        dlq_message = {
            "transaction_id": transaction_id,
            "page_number": page_number,
            "text": text,
            "callback_url": callback_url,
            "metadata": metadata
        }

        channel.basic_publish(
            exchange="",
            routing_key=DLQ_QUEUE,
            body=json.dumps(dlq_message),
            properties=pika.BasicProperties(delivery_mode=2),
        )

        connection.close()
        ch.basic_ack(delivery_tag=method.delivery_tag)  # Xác nhận đã xử lý

def start_page_consumer():
    """Khởi động consumer để gửi webhook từ PAGE_QUEUE"""
    connection = pika.BlockingConnection(pika.ConnectionParameters(host=RABBITMQ_HOST))
    channel = connection.channel()
    channel.queue_declare(queue=PAGE_QUEUE, durable=True)

    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(queue=PAGE_QUEUE, on_message_callback=process_page)

    logging.info("🚀 Waiting for OCR pages...")
    channel.start_consuming()

if __name__ == "__main__":
    start_page_consumer()
