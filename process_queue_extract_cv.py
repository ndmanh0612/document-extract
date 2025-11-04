import pika
import json
import logging
import asyncio
import os
import time
from utils import download_file, is_valid_file, send_to_webhook
from ocr_processor import ocr
from dotenv import load_dotenv

# Load biến môi trường
load_dotenv()

# Cấu hình RabbitMQ
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
QUEUE_EXTRACT_CV = os.getenv("RABBITMQ_QUEUE_EXTRACT_CV", "extract_cv_task_queue")
LLM_CV_QUEUE = os.getenv("RABBITMQ_LLM_CV_QUEUE", "llm_cv_queue")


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

def process_file(file_url, message):
    transaction_id = message["transaction_id"]
    callback_url = message["callback_url"]  # URL webhook
    use_gpt = message["use_gpt"]
    metadata = message.get("metadata", {})

    result_ocr, time_ocr, base64_avatars = "", 0.0, []

    # 1. Tải file từ URL
    file_path = download_file(file_url)
    if not file_path:
        error_msg = "Failed to download file"
        logging.error(f"❌ {error_msg}")
        connection = get_rabbitmq_connection()
        channel = connection.channel()
        channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)
        message_to_llm_queue = {
            "transaction_id": transaction_id, 
            "file_url": file_url, 
            "callback_url": callback_url,
            "status": "failed", 
            "message": error_msg, 
            "result_ocr": "",
            "result_extract": {},
            "metadata": metadata,
        }
        channel.basic_publish(
            exchange="",
            routing_key=LLM_CV_QUEUE,
            body=json.dumps(message_to_llm_queue),
            properties=pika.BasicProperties(delivery_mode=2)
        )
        logging.info(f"✅ Pushed transaction_id: {transaction_id} to LLM_CV_QUEUE")
        connection.close()
        return result_ocr, time_ocr, base64_avatars

    logging.info(f"✅ Done download file: {file_url}")

    # 2. Validate file
    is_valid, error_msg = is_valid_file(file_path)
    if not is_valid:
        logging.error(f"❌ {error_msg}")
        connection = get_rabbitmq_connection()
        channel = connection.channel()
        channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)
        message_to_llm_queue = {
            "transaction_id": transaction_id, 
            "file_url": file_url, 
            "callback_url": callback_url,
            "status": "failed", 
            "message": error_msg, 
            "result_ocr": "",
            "result_extract": {},
            "metadata": metadata,
        }
        channel.basic_publish(
            exchange="",
            routing_key=LLM_CV_QUEUE,
            body=json.dumps(message_to_llm_queue),
            properties=pika.BasicProperties(delivery_mode=2)
        )
        logging.info(f"✅ Pushed transaction_id: {transaction_id} to LLM_CV_QUEUE")
        connection.close()

        # Xóa đường dẫn file
        if os.path.exists(file_path):
            os.remove(file_path)
            logging.info(f"✅ Deleted file: {file_path}")
        else:
            logging.info(f"❌ Not found path to delete: {file_path}")
        return result_ocr, time_ocr, base64_avatars
    
    # 3. Validate danh sách các trường cần bóc tách
    json_field = metadata.get("json_field", {})
    if not isinstance(json_field, list) or not all(isinstance(item, dict) for item in json_field):
        error_msg = "Danh sách các trường trích xuất không hợp lệ"
        logging.error(f"❌ {error_msg}")
        connection = get_rabbitmq_connection()
        channel = connection.channel()
        channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)
        message_to_llm_queue = {
            "transaction_id": transaction_id, 
            "file_url": file_url, 
            "callback_url": callback_url,
            "status": "failed", 
            "message": error_msg, 
            "result_ocr": "",
            "result_extract": {},
            "metadata": metadata,
        }
        channel.basic_publish(
            exchange="",
            routing_key=LLM_CV_QUEUE,
            body=json.dumps(message_to_llm_queue),
            properties=pika.BasicProperties(delivery_mode=2)
        )
        logging.info(f"✅ Pushed transaction_id: {transaction_id} to LLM_CV_QUEUE")
        connection.close()

        # Xóa đường dẫn file
        if os.path.exists(file_path):
            os.remove(file_path)
            logging.info(f"✅ Deleted file: {file_path}")
        else:
            logging.info(f"❌ Not found path to delete: {file_path}")
        return result_ocr, time_ocr, base64_avatars
    
    # 4. Xử lý extract CV và gửi kết quả sang LLM_CV_QUEUE
    logging.info(f"🔍 Running extract CV for: {file_path}")
    result_ocr, time_ocr, base64_avatars = asyncio.get_event_loop().run_until_complete(ocr(file_path, use_gpt))

    # Xóa đường dẫn file
    if os.path.exists(file_path):
        os.remove(file_path)
        logging.info(f"✅ Deleted file: {file_path}")
    else:
        logging.info(f"❌ Not found path to delete: {file_path}")

    return result_ocr, time_ocr, base64_avatars

def process_task(ch, method, properties, body):
    ch.basic_ack(delivery_tag=method.delivery_tag)
    """Xử lý OCR và gửi nội dung từng file vào LLM_CV_QUEUE"""
    message = json.loads(body)
    lst_file_url = message["file_url"]
    transaction_id = message["transaction_id"]
    callback_url = message["callback_url"]  # URL webhook
    use_gpt = message["use_gpt"]
    metadata = message.get("metadata", {})

    for url_idx, file_url in enumerate(lst_file_url):
        logging.info(f"📂 Processing file: {file_url}")

        if isinstance(file_url, str):
            result_ocr, time_ocr, base64_avatars = process_file(file_url, message)
            # Nếu kết quả OCR trả string rỗng
            if not result_ocr:
                error_msg = "OCR CV return empty"
                logging.error(f"❌ {error_msg}")
                connection = get_rabbitmq_connection()
                channel = connection.channel()
                channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)
                message_to_llm_queue = {
                    "transaction_id": transaction_id, 
                    "file_url": file_url, 
                    "callback_url": callback_url,
                    "status": "failed", 
                    "message": error_msg, 
                    "result_ocr": "",
                    "result_extract": {},
                    "metadata": metadata,
                }
                channel.basic_publish(
                    exchange="",
                    routing_key=LLM_CV_QUEUE,
                    body=json.dumps(message_to_llm_queue),
                    properties=pika.BasicProperties(delivery_mode=2)
                )
                logging.info(f"✅ Pushed transaction_id: {transaction_id} to LLM_CV_QUEUE")
                connection.close()
                return

            logging.info(f"✅ OCR success, sending result_ocr to LLM_CV_QUEUE for transaction {transaction_id}")
            logging.info(f"📂 Text OCR CV: \n{result_ocr}")

            metadata["time_ocr"] = time_ocr
            metadata["base64_avatars"] = base64_avatars

            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)
            message_to_llm_queue = {
                "transaction_id": f"{transaction_id}", 
                "file_url": file_url, 
                "callback_url": callback_url,
                "status": "success", 
                "message": "OCR success", 
                "result_ocr": result_ocr,
                "result_extract": {},
                "metadata": metadata,
            }
            channel.basic_publish(
                exchange="",
                routing_key=LLM_CV_QUEUE,
                body=json.dumps(message_to_llm_queue),
                properties=pika.BasicProperties(delivery_mode=2)
            )
            logging.info(f"✅ Pushed transaction_id: {transaction_id} to LLM_CV_QUEUE")
            connection.close()

        elif isinstance(file_url, list):
            final_ocr, final_time, final_base64_avatars = "", 0.0, []
            for item in file_url:
                if isinstance(item, str):
                    result_ocr, time_ocr, base64_avatars = process_file(item, message)
                    final_ocr += " " + result_ocr
                    final_time += float(time_ocr)
                    final_base64_avatars.extend(base64_avatars)

            if not final_ocr.strip():
                error_msg = "OCR CV return empty"
                logging.error(f"❌ {error_msg}")
                connection = get_rabbitmq_connection()
                channel = connection.channel()
                channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)
                message_to_llm_queue = {
                    "transaction_id": transaction_id, 
                    "file_url": file_url, 
                    "callback_url": callback_url,
                    "status": "failed", 
                    "message": error_msg, 
                    "result_ocr": "",
                    "result_extract": {},
                    "metadata": metadata,
                }
                channel.basic_publish(
                    exchange="",
                    routing_key=LLM_CV_QUEUE,
                    body=json.dumps(message_to_llm_queue),
                    properties=pika.BasicProperties(delivery_mode=2)
                )
                logging.info(f"✅ Pushed transaction_id: {transaction_id} to LLM_CV_QUEUE")
                connection.close()
                return

            logging.info(f"✅ OCR success, sending result_ocr to LLM_CV_QUEUE for transaction {transaction_id}")
            logging.info(f"📂 Text OCR CV: \n{final_ocr}")

            metadata["time_ocr"] = final_time
            metadata["base64_avatars"] = final_base64_avatars

            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)
            message_to_llm_queue = {
                "transaction_id": f"{transaction_id}", 
                "file_url": file_url, 
                "callback_url": callback_url,
                "status": "success", 
                "message": "OCR success", 
                "result_ocr": final_ocr,
                "result_extract": {},
                "metadata": metadata,
            }

            print(f"message_to_llm_queue: {message_to_llm_queue}")

            channel.basic_publish(
                exchange="",
                routing_key=LLM_CV_QUEUE,
                body=json.dumps(message_to_llm_queue),
                properties=pika.BasicProperties(delivery_mode=2)
            )
            logging.info(f"✅ Pushed transaction_id: {transaction_id} to LLM_CV_QUEUE")
            connection.close()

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
