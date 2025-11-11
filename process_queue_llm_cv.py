import pika
import json
import logging
import os
import time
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
RPM_QUEUE = os.getenv("RABBITMQ_RPM_QUEUE", "rpm_queue")
WAIT_DURATION = 5  # seconds

# Cấu hình logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# Sử dụng multiprocessing.Value để chia sẻ biến giữa các process
WAIT_UNTIL = Value("d", 0.0)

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

def get_next_message(channel, queue_name):
    method, properties, body = channel.basic_get(queue=queue_name, auto_ack=False)
    return method, properties, body

def process_message(ch, method, properties, body, wait_until, worker_id, from_rpm=False):
# def process_llm_cv(ch, method, properties, body, worker_id):
    # ch.basic_ack(delivery_tag=method.delivery_tag)
    """Gửi nội dung trích xuất từng file qua webhook và xử lý retry nếu thất bại"""
    message_queue = json.loads(body)
    transaction_id = message_queue["transaction_id"]
    file_url = message_queue["file_url"]
    callback_url = message_queue["callback_url"]
    status = message_queue["status"]
    result_ocr = message_queue["result_ocr"]
    result_extract = message_queue['result_extract']
    metadata = message_queue["metadata"]
    message = message_queue["message"]

    tokens_in = 0
    tokens_out = 0
    time_llm = 0
    time_ocr = metadata.get("time_ocr", 0)
    use_model = metadata.get("use_model", "gemini")

    queue_name = "rpm_queue" if from_rpm else "llm_cv_queue"
    logging.info(f"🔄 [Consumer {worker_id}] Processing message from {queue_name} - transaction_id={transaction_id} - file_url={file_url}")

    # Nếu đang trong thời gian chờ vì rate limit
    now = time.time()
    if wait_until.value > now:
        wait_duration = round(wait_until.value - now, 2)
        logging.info(f"⏱️ [Consumer {worker_id}] Waiting {wait_duration}s due to rate limit")
        time.sleep(wait_duration)
        logging.info(f"✅ [Consumer {worker_id}] Wait over, resuming processing")

    
    if status == "success":
        json_field = metadata["json_field"]
        base64_avatars = metadata.get("base64_avatars", [])
        result_extract, tokens_in, tokens_out, time_llm, use_model = call_llm(result_ocr, json_field, base64_avatars, use_model)

        if result_extract == "rate_limit":
            logging.warning(f"[Worker {worker_id}] 🚫 Hit RPM limit for transaction_id={transaction_id}. Requeuing to {RPM_QUEUE}")
            # Set thời gian chờ cho mọi consumer
            wait_until.value = time.time() + WAIT_DURATION
            # Đẩy lại vào queue RPM
            ch.basic_publish(
                exchange="",
                routing_key=RPM_QUEUE,
                body=body,
                properties=pika.BasicProperties(delivery_mode=2),
            )
            # ch.basic_ack(delivery_tag=method.delivery_tag)
            return

        elif not result_extract:
            logging.error(f"❌ [Consumer {worker_id}] Empty result from LLM for transaction_id={transaction_id}")
            status = "failed"
            message = "Empty result from LLM"
    
    logging.info(f"📤 [Consumer {worker_id}] Sending transaction {transaction_id} to webhook for url {file_url}")

    message_to_hook = {
        "transaction_id": transaction_id, 
        "file_url": file_url,
        "status": status,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "time_ocr": time_ocr,
        "time_llm": time_llm,
        "use_model": use_model,
        "message": message,
        "result_extract": result_extract,
        "metadata": metadata
    }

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
            logging.info(f"✅ [Consumer {worker_id}] Webhook success for transaction_id={transaction_id}")
            break

        elif result == "permanent_fail":
            logging.error(f"❌ [Consumer {worker_id}] Permanent webhook fail for transaction_id={transaction_id}")
            break

        elif result == "retry":
            logging.warning(f"🔁 [Consumer {worker_id}] Webhook retry {count_retry} for transaction_id={transaction_id}")
            time.sleep(3)

        if count_retry >= max_retry:
            logging.warning(f"🚨 [Consumer {worker_id}] Max retry reached, pushing to DLQ for transaction_id={transaction_id}")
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
            break
        
    # Chỉ gọi ack sau khi xử lý webhook xong, hoặc đã push vào DLQ
    ch.basic_ack(delivery_tag=method.delivery_tag)

def start_consumer(worker_id, wait_until):
    """Khởi động một consumer để gửi webhook từ LLM_CV_QUEUE"""
    connection = get_rabbitmq_connection()
    channel = connection.channel()
    channel.queue_declare(queue=LLM_CV_QUEUE, durable=True)
    channel.queue_declare(queue=RPM_QUEUE, durable=True)
    channel.basic_qos(prefetch_count=1)

    # def wrapped_callback(ch, method, properties, body):
    #     process_llm_cv(ch, method, properties, body, worker_id)

    # channel.basic_consume(queue=LLM_CV_QUEUE, on_message_callback=wrapped_callback)
    # logging.info(f"🚀 [Consumer {worker_id}] Waiting for messages...")
    # channel.start_consuming()
    logging.info(f"🚀 [Worker {worker_id}] Ready")

    while True:
        method, props, body = get_next_message(channel, RPM_QUEUE)
        if method:
            logging.info(f"📦 [Consumer {worker_id}] Found message in {RPM_QUEUE}, giving priority")
            process_message(channel, method, props, body, wait_until, worker_id, from_rpm=True)
            continue
        
        method, props, body = get_next_message(channel, LLM_CV_QUEUE)
        if not method:
            time.sleep(1)
            continue
        process_message(channel, method, props, body, wait_until, worker_id, from_rpm=False)
        

if __name__ == "__main__":
    NUM_CONSUMERS = 4
    processes = []

    for i in range(NUM_CONSUMERS):
        p = Process(target=start_consumer, args=(i + 1, WAIT_UNTIL))
        p.start()
        processes.append(p)

    for p in processes:
        p.join()
