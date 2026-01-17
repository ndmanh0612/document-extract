import pika
import json
import logging
import os
import time
import threading
from multiprocessing import Process, Value
from utils import send_to_webhook
from dotenv import load_dotenv
from functions.call_gpt import call_llm

# Load biến môi trường
load_dotenv()
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
LLM_CV_QUEUE = os.getenv("RABBITMQ_LLM_CV_QUEUE", "llm_cv_queue")
DLQ_CV_QUEUE = os.getenv("RABBITMQ_DLQ_CV_QUEUE", "dlq_cv_queue")
# RPM_QUEUE = os.getenv("RABBITMQ_RPM_QUEUE", "rpm_queue")


# Cấu hình logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

RECONNECT_DELAY = 5
MAX_WEBHOOK_RETRY = 3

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

# def get_next_message(channel, queue_name):
#     method, properties, body = channel.basic_get(queue=queue_name, auto_ack=False)
#     return method, properties, body

def send_to_dlq(body):
    """Push message vào DLQ"""
    try:
        conn = get_rabbitmq_connection()
        chan = conn.channel()
        chan.queue_declare(queue=DLQ_CV_QUEUE, durable=True)

        chan.basic_publish(
            exchange="",
            routing_key=DLQ_CV_QUEUE,
            body=body,
            properties=pika.BasicProperties(delivery_mode=2)
        )
        conn.close()
    except Exception:
        logging.exception("❌ Failed to push message to DLQ")

def safe_ack(ch, method):
    try:
        if ch.is_open:
            ch.basic_ack(method.delivery_tag)
    except Exception:
        logging.exception("❌ Ack failed")

def process_message(ch, method, properties, body, worker_id):
    """Gửi nội dung trích xuất từng file qua webhook và xử lý retry nếu thất bại"""
    try:
        message_queue = json.loads(body)
    except Exception as e:
        logging.error(f"[{worker_id}] Invalid JSON. Send DLQ. Error={e}")
        send_to_dlq(body)
        safe_ack(ch, method)
        return
    
    message_queue["metadata"]["base64_avatars"] = []
    logging.info(message_queue)
    
    transaction_id = message_queue["transaction_id"]
    file_url = message_queue["file_url"]
    callback_url = message_queue["callback_url"]
    status = message_queue["status"]
    progress = message_queue.get("progress", 0)
    total_url = message_queue.get("total_url", 1)
    message_ocr = message_queue.get("message_ocr", "")
    result_ocr = message_queue["result_ocr"]
    metadata = message_queue["metadata"]

    is_last_msg = message_queue.get("is_last_msg", False)
    final_result = message_queue.get("final_result", [])
    
    result_extract = {}
    tokens_in = 0
    tokens_out = 0
    time_llm = 0
    time_ocr = metadata.get("time_ocr", 0)
    use_model = metadata.get("use_model", "gemini")

    logging.info(f"🔄 [Consumer {worker_id}] Processing - transaction_id={transaction_id} - file_url={file_url}")

    message_to_hook = {
        "transaction_id": transaction_id, 
        "file_url": file_url
    }

    if status == "failed":
        metadata["base64_avatars"] = []
        message_to_hook.update({
            "status": status,
            "progress": progress,
            "is_last_msg": is_last_msg,
            "message": message_ocr,
            "result_ocr": result_ocr,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "time_ocr": time_ocr,
            "time_llm": time_llm,
            "use_model": use_model,
            "result_extract": result_extract,
            "final_result": final_result,
            "metadata": metadata
        })

    elif status == "success":
        json_field = metadata.get("json_field", {})
        base64_avatars = metadata.get("base64_avatars", [])

        llm_result = {}

        def run_llm():
            nonlocal llm_result
            llm_result = dict(
                zip(
                    ["result", "tokens_in", "tokens_out", "time_llm", "use_model"],
                    call_llm(result_ocr, json_field, base64_avatars, use_model)
                )
            )

        t = threading.Thread(target=run_llm)
        t.start()

        while t.is_alive():
            ch.connection.process_data_events(time_limit=1)
            time.sleep(0.2)
        
        # result_extract, tokens_in, tokens_out, time_llm, use_model = call_llm(result_ocr, json_field, base64_avatars, use_model)

        result_extract = llm_result["result"]
        tokens_in = llm_result["tokens_in"]
        tokens_out = llm_result["tokens_out"]
        time_llm = llm_result["time_llm"]
        use_model = llm_result["use_model"]
        
        metadata["base64_avatars"] = []

        if not result_extract:
            logging.error(f"❌ [Consumer {worker_id}] Empty result from LLM for transaction_id={transaction_id}")
            progress = progress - 1 / total_url
            message_to_hook.update({
                "status": "failed",
                "progress": progress,
                "is_last_msg": is_last_msg,
                "message": "Empty result from LLM",
                "tokens_in": tokens_in,
                "result_ocr": result_ocr,
                "tokens_out": tokens_out,
                "time_ocr": time_ocr,
                "time_llm": time_llm,
                "use_model": use_model,
                "result_extract": {},
                "final_result": final_result,
                "metadata": metadata
            })
        else:
            logging.info(f"📤 [Consumer {worker_id}] Sending transaction {transaction_id} to webhook for url {file_url}")
            message_to_hook.update({
                "status": status,
                "progress": progress,
                "is_last_msg": is_last_msg,
                "message": "Extract success",
                "result_ocr": result_ocr,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "time_ocr": time_ocr,
                "time_llm": time_llm,
                "use_model": use_model,
                "result_extract": result_extract,
                "final_result": final_result,
                "metadata": metadata
            })

    # Gửi webhook và kiểm tra phản hồi
    max_retry = 3
    count_retry = 0
    while count_retry < max_retry:
        result = send_to_webhook(
            callback_url,
            transaction_id,
            message_to_hook
        )
        count_retry += 1
        if result == "success":
            logging.info(f"✅ [Consumer {worker_id}] Webhook success for transaction_id={transaction_id}, callback_url={callback_url}")
            ch.basic_ack(delivery_tag=method.delivery_tag)
            return

        elif result == "permanent_fail":
            logging.error(f"❌ [Consumer {worker_id}] Permanent webhook fail for transaction_id={transaction_id}")
            send_to_dlq(body)
            ch.basic_ack(delivery_tag=method.delivery_tag)
            return
        
        logging.warning(f"🔁 [Consumer {worker_id}] Webhook retry ({count_retry}/{max_retry}) for transaction_id={transaction_id}")
        time.sleep(3)

    logging.warning(f"🚨 [Consumer {worker_id}] Max retry reached, pushing to DLQ for transaction_id={transaction_id}")
    send_to_dlq(body)
        
    # Chỉ gọi ack sau khi xử lý webhook xong, hoặc đã push vào DLQ
    ch.basic_ack(delivery_tag=method.delivery_tag)

def start_consumer(worker_id):
    """Khởi động một consumer để gửi webhook từ LLM_CV_QUEUE"""
    while True:
        try:
            connection = get_rabbitmq_connection()
            channel = connection.channel()
            channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)
            channel.queue_declare(queue=DLQ_CV_QUEUE, durable=True)
            channel.basic_qos(prefetch_count=1)

            def callback(ch, method, properties, body):
                process_message(ch, method, properties, body, worker_id)

            channel.basic_consume(
                queue=LLM_CV_QUEUE,
                on_message_callback=callback,
                auto_ack=False
            )

            logging.info(f"🚀 [Worker {worker_id}] Ready")
            channel.start_consuming()

    
        # method, props, body = get_next_message(channel, LLM_CV_QUEUE)
        # if not method:
        #     time.sleep(1)
        #     continue
        # process_message(channel, method, props, body, worker_id)

        except pika.exceptions.AMQPConnectionError:
            logging.error(f"[Worker {worker_id}] Connection lost, retrying...")
            time.sleep(RECONNECT_DELAY)
        except Exception:
            logging.exception(f"[Worker {worker_id}] Fatal error")
            time.sleep(RECONNECT_DELAY)
        

if __name__ == "__main__":
    NUM_CONSUMERS = 4
    processes = []

    for i in range(NUM_CONSUMERS):
        p = Process(target=start_consumer, args=(i + 1,))
        p.start()
        processes.append(p)

    for p in processes:
        p.join()
