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
import time
from utils import download_file, is_valid_file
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

def send_to_llm_queue(payload: dict):
    connection = get_rabbitmq_connection()
    channel = connection.channel()
    channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)

    channel.basic_publish(
        exchange="",
        routing_key=LLM_CV_QUEUE,
        body=json.dumps(payload),
        properties=pika.BasicProperties(delivery_mode=2)
    )
    logging.info(f"📨 Sent to LLM_CV_QUEUE:\n{payload}")
    connection.close()

def process_file(file_url, message):
    use_gpt = message["use_gpt"]
    metadata = message.get("metadata", {})

    result_ocr, msg_error, time_ocr, base64_avatars = "", "", 0.0, []

    # 1. Tải file từ URL
    file_path = download_file(file_url)
    if not file_path:
        msg_error = "Failed to download file"
        return result_ocr, msg_error, time_ocr, base64_avatars

    logging.info(f"✅ Done download file: {file_url}")

    # 2. Validate file
    is_valid, msg_error = is_valid_file(file_path)
    if not is_valid:
        # Xóa đường dẫn file
        if os.path.exists(file_path):
            os.remove(file_path)
            logging.info(f"✅ Deleted file: {file_path}")
        else:
            logging.info(f"❌ Not found path to delete: {file_path}")
        return result_ocr, msg_error, time_ocr, base64_avatars
    
    # 3. Validate danh sách các trường cần bóc tách
    json_field = metadata.get("json_field", {})
    if not isinstance(json_field, dict):
        msg_error = "Định dạng các trường thông tin trích xuất không hợp lệ"

        # Xóa đường dẫn file
        if os.path.exists(file_path):
            os.remove(file_path)
            logging.info(f"✅ Deleted file: {file_path}")
        else:
            logging.info(f"❌ Not found path to delete: {file_path}")
        return result_ocr, msg_error, time_ocr, base64_avatars
    
    # 4. Xử lý OCR CV và gửi kết quả sang LLM_CV_QUEUE
    logging.info(f"🔍 Running OCR CV for: {file_path}")
    result_ocr, time_ocr, base64_avatars = asyncio.get_event_loop().run_until_complete(ocr(file_path, use_gpt, metadata))

    # Xóa đường dẫn file
    if os.path.exists(file_path):
        os.remove(file_path)
        logging.info(f"✅ Deleted file: {file_path}")
    else:
        logging.info(f"❌ Not found path to delete: {file_path}")

    return result_ocr, "", time_ocr, base64_avatars

def process_task(ch, method, properties, body):
    ch.basic_ack(delivery_tag=method.delivery_tag)
    """Xử lý OCR và gửi nội dung từng file vào LLM_CV_QUEUE"""
    message = json.loads(body)
    lst_file_url = message["file_url"]
    transaction_id = message["transaction_id"]
    callback_url = message["callback_url"]
    metadata = message.get("metadata", {})
    progress = 0
    final_result = []

    for url_idx, file_url in enumerate(lst_file_url):
        logging.info(f"📂 Processing file: {file_url}")

        if isinstance(file_url, str):
            result_ocr, msg_error, time_ocr, base64_avatars = process_file(file_url, message)
            # Nếu kết quả OCR trả lỗi
            if msg_error or not result_ocr:
                status = "failed"
                msg_error = msg_error if msg_error else "OCR CV return empty"
                logging.error(f"❌ {msg_error}")
                final_result.append({
                    "file_url": file_url,
                    "status": status,
                    "message": msg_error
                })
                metadata["base64_avatars"] = []
                message_to_llm_queue = {
                    "transaction_id": transaction_id,
                    "file_url": file_url,
                    "callback_url": callback_url,
                    "status": status,
                    "progress": progress,
                    "total_url": len(lst_file_url),
                    "message_ocr": msg_error,
                    "result_ocr": "",
                    "metadata": metadata,
                }
                if url_idx + 1 == len(lst_file_url):
                    message_to_llm_queue["is_last_msg"] = True
                    message_to_llm_queue["final_result"] = final_result
                send_to_llm_queue(message_to_llm_queue)
                continue

            # chỉ OCR success thì mới update progress
            status = "success"
            logging.info(f"📂 Text OCR CV:\n{result_ocr}")
            message_ocr = "OCR success"
            progress = progress + 1 / len(lst_file_url)
            final_result.append({
                "file_url": file_url,
                "status": status,
                "message": message_ocr
            })

            metadata["time_ocr"] = time_ocr
            metadata["base64_avatars"] = base64_avatars

            metadata["base64_avatars"] = []
            message_to_llm_queue = {
                "transaction_id": transaction_id,
                "file_url": file_url,
                "callback_url": callback_url,
                "status": status,
                "progress": progress,
                "total_url": len(lst_file_url),
                "message_ocr": message_ocr,
                "result_ocr": result_ocr,
                "metadata": metadata,
            }
            if url_idx + 1 == len(lst_file_url):
                message_to_llm_queue["is_last_msg"] = True
                message_to_llm_queue["final_result"] = final_result
            send_to_llm_queue(message_to_llm_queue)

        elif isinstance(file_url, list):
            list_result_ocr = []
            is_failed = False
            final_ocr, final_time, final_base64_avatars = "", 0.0, []
            for item in file_url:
                if isinstance(item, str):
                    result_ocr, msg_error, time_ocr, base64_avatars = process_file(item, message)
                    if msg_error or not result_ocr:
                        is_failed = True
                        msg_error = msg_error if msg_error else "OCR CV return empty"
                        logging.error(f"❌ {msg_error}")
                        list_result_ocr.append({
                            "file_url": item,
                            "status": "failed",
                            "message": msg_error
                        })
                    else:
                        message_ocr = "OCR success"
                        logging.info(f"{message_ocr}")
                        list_result_ocr.append({
                            "file_url": item,
                            "status": "success",
                            "message": message_ocr
                        })

                    final_ocr += " " + result_ocr
                    final_time += float(time_ocr)
                    final_base64_avatars.extend(base64_avatars)

            # Nếu tồn tại 1 URL failed, đánh dấu failed 
            if is_failed:
                final_result.append({
                    "file_url": file_url,
                    "status": "failed",
                    "message": list_result_ocr
                })

                metadata["base64_avatars"] = []
                message_to_llm_queue = {
                    "transaction_id": transaction_id,
                    "file_url": file_url,
                    "callback_url": callback_url,
                    "status": "failed",
                    "progress": progress,
                    "total_url": len(lst_file_url),
                    "message_ocr": "failed",
                    "result_ocr": "",
                    "metadata": metadata,
                }
                if url_idx + 1 == len(lst_file_url):
                    message_to_llm_queue["is_last_msg"] = True
                    message_to_llm_queue["final_result"] = final_result
                send_to_llm_queue(message_to_llm_queue)
                continue
            
            # Chỉ khi tất cả các url trong đó đều success thì update progress
            logging.info(f"📂 Text OCR CV:\n{final_ocr}")
            message_ocr = "OCR success"
            progress = progress + 1 / len(lst_file_url)
            final_result.append({
                "file_url": file_url,
                "status": "success",
                "message": list_result_ocr
            })

            metadata["time_ocr"] = final_time
            metadata["base64_avatars"] = final_base64_avatars

            metadata["base64_avatars"] = []
            message_to_llm_queue = {
                "transaction_id": transaction_id,
                "file_url": file_url,
                "callback_url": callback_url,
                "status": "success",
                "progress": progress,
                "total_url": len(lst_file_url),
                "message_ocr": message_ocr,
                "result_ocr": final_ocr,
                "metadata": metadata,
            }
            if url_idx + 1 == len(lst_file_url):
                message_to_llm_queue["is_last_msg"] = True
                message_to_llm_queue["final_result"] = final_result
            send_to_llm_queue(message_to_llm_queue)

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
