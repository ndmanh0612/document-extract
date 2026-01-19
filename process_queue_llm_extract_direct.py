import os
import sys

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
print("ROOT_DIR: ", ROOT_DIR)
sys.path.append(ROOT_DIR)
os.chdir(ROOT_DIR)

print("Current working directory (sau khi set):", os.getcwd())

import os
import io
import fitz
import time
import pika
import json
import logging

from PIL import Image
from dotenv import load_dotenv
from multiprocessing import Process
from concurrent.futures import ThreadPoolExecutor, TimeoutError


from functions.call_gpt import call_llm
from functions.process_file_doc_docx import parse_doc_and_docx
from utils import download_file, is_valid_file, send_to_webhook


# Load biến môi trường
load_dotenv()

# Cấu hình RabbitMQ
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
QUEUE_LLM_EXTRACT_DIRECT = os.getenv(
    "RABBITMQ_QUEUE_LLM_EXTRACT_DIRECT", "llm_extract_direct"
)


# Cấu hình logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)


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
        blocked_connection_timeout=300,
    )
    return pika.BlockingConnection(params)


def delete_file_path(file_path):
    if os.path.exists(file_path):
        os.remove(file_path)
        logging.info(f"✅ Deleted file: {file_path}")
    else:
        logging.info(f"❌ Not found path to delete: {file_path}")


def push_callback_url(callback_url, transaction_id, msg_to_hook, worker_id):
    max_retry = 3
    count_retry = 0
    while count_retry < max_retry:
        result = send_to_webhook(callback_url, transaction_id, msg_to_hook)
        count_retry += 1
        if result == "success":
            logging.info(
                f"✅ [Consumer {worker_id}] Webhook success for transaction_id={transaction_id}, callback_url={callback_url}"
            )
            return

        elif result == "permanent_fail":
            logging.error(
                f"❌ [Consumer {worker_id}] Permanent webhook fail for transaction_id={transaction_id}"
            )
            return

        logging.warning(
            f"🔁 [Consumer {worker_id}] Webhook retry ({count_retry}/{max_retry}) for transaction_id={transaction_id}"
        )
        time.sleep(3)

    logging.warning(
        f"🚨 [Consumer {worker_id}] Max retry reached, pushing to DLQ for transaction_id={transaction_id}"
    )


def load_image_pil(file_path):
    """
    Load image without any resizing / normalization
    """
    img = Image.open(file_path)
    return img.convert("RGB")


def pdf_first_page_to_pil(pdf_path, zoom=3.0):
    doc = fitz.open(pdf_path)
    page = doc.load_page(0)

    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)

    img_bytes = pix.tobytes("png")
    img_pil = Image.open(io.BytesIO(img_bytes)).convert("RGB")

    doc.close()
    return img_pil


def process_task(worker_id, timeout):
    def _callback(ch, method, properties, body):
        try:
            message = json.loads(body)
            lst_file_url = message["file_url"]
            transaction_id = message["transaction_id"]
            callback_url = message["callback_url"]
            metadata = message.get("metadata", {})

            for file_url in lst_file_url:
                logging.info(f"[Consumer {worker_id}] 📂 Processing: {file_url}")

                if not isinstance(file_url, str):
                    continue

                file_path = download_file(file_url)
                if not file_path:
                    logging.error("Failed to download file")
                    msg_to_hook = {
                        "status": "failed",
                        "time_llm": 0,
                        "msg_error": "failed download file",
                        "result_extract": {},
                        "metadata": metadata,
                    }
                    push_callback_url(
                        callback_url, transaction_id, msg_to_hook, worker_id
                    )
                    continue

                logging.info(f"✅ Done download file: {file_url}")
                is_valid, msg_error = is_valid_file(file_path)
                if not is_valid:
                    delete_file_path(file_path)
                    logging.error(msg_error)
                    msg_to_hook = {
                        "status": "failed",
                        "time_llm": 0,
                        "msg_error": "failed valid file",
                        "result_extract": {},
                        "metadata": metadata,
                    }
                    push_callback_url(
                        callback_url, transaction_id, msg_to_hook, worker_id
                    )
                    continue

                json_field = metadata.get("json_field", {})
                if not isinstance(json_field, dict):
                    delete_file_path(file_path)
                    logging.error("Invalid json_field format")
                    msg_to_hook = {
                        "status": "failed",
                        "time_llm": 0,
                        "msg_error": "failed json_schema",
                        "result_extract": {},
                        "metadata": metadata,
                    }
                    push_callback_url(
                        callback_url, transaction_id, msg_to_hook, worker_id
                    )
                    continue

                try:
                    text_ocr = ""
                    img_pil = None
                    ext = os.path.splitext(file_path)[1].lower()

                    logging.info(f"🔍 LLM extract direct for: {file_path}")

                    if ext == ".pdf":
                        logging.info(f"===== USE MODE LLM_EXTRACT FOR PDF =====")
                        img_pil = pdf_first_page_to_pil(file_path, zoom=3.0)

                    elif ext in [".png", ".jpg", ".jpeg"]:
                        logging.info(f"===== USE MODE LLM_EXTRACT FOR IMAGE =====")
                        img_pil = load_image_pil(file_path)

                    elif ext in [".doc", ".docx"]:
                        logging.info(f"===== USE MODE LLM_EXTRACT FOR DOCX =====")
                        full_text = parse_doc_and_docx(file_path)
                        text_ocr = "\n".join(full_text)

                    with ThreadPoolExecutor(max_workers=1) as executor:
                        future = executor.submit(
                            call_llm,
                            text_ocr=text_ocr,
                            json_field=json_field,
                            base64_avatars=[],
                            use_model="gemini",
                            image_pil=img_pil,
                        )

                        try:
                            (
                                result_extract,
                                tokens_in,
                                tokens_out,
                                time_llm,
                                use_model,
                            ) = future.result(timeout=timeout)
                        except TimeoutError:
                            logging.error(
                                f"[Consumer {worker_id}] ⏱️ LLM timeout > {timeout}, skip result !!"
                            )
                            delete_file_path(file_path)
                            msg_to_hook = {
                                "status": "failed",
                                "time_llm": 0,
                                "msg_error": f"timeout > {timeout}",
                                "result_extract": {},
                                "metadata": metadata,
                            }
                            push_callback_url(
                                callback_url, transaction_id, msg_to_hook, worker_id
                            )
                            return

                    logging.info(
                        f"Token in: {tokens_in}, token_out: {tokens_out}, time_llm: {time_llm}"
                    )

                    delete_file_path(file_path)
                    msg_to_hook = {
                        "status": "success",
                        "time_llm": time_llm,
                        "msg_error": "",
                        "result_extract": result_extract,
                        "metadata": metadata,
                    }
                    push_callback_url(
                        callback_url, transaction_id, msg_to_hook, worker_id
                    )

                except Exception as e:
                    logging.error(f"[Consumer {worker_id}] ❌ Extract error: {e}")
                    delete_file_path(file_path)
                    msg_to_hook = {
                        "status": "failed",
                        "time_llm": 0,
                        "msg_error": "exception",
                        "result_extract": {},
                        "metadata": metadata,
                    }
                    push_callback_url(
                        callback_url, transaction_id, msg_to_hook, worker_id
                    )

        finally:
            ch.basic_ack(delivery_tag=method.delivery_tag)

    return _callback


def start_consumer(worker_id: int, timeout: int = 20):
    connection = get_rabbitmq_connection()
    channel = connection.channel()
    channel.queue_declare(queue=QUEUE_LLM_EXTRACT_DIRECT, durable=True)

    channel.basic_qos(prefetch_count=1)
    channel.basic_consume(
        queue=QUEUE_LLM_EXTRACT_DIRECT,
        on_message_callback=process_task(worker_id, timeout),
    )

    logging.info(f"🚀 [Consumer {worker_id}] Waiting for tasks...")
    channel.start_consuming()


if __name__ == "__main__":
    NUM_CONSUMERS = 8
    processes = []

    for i in range(NUM_CONSUMERS):
        p = Process(target=start_consumer, args=(i + 1,))
        p.start()
        processes.append(p)

    for p in processes:
        p.join()
