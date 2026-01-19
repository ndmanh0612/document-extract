import os
import pika
import json
import uuid
import logging
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, HttpUrl, Field
from typing import Optional, Dict, List, Union
from dotenv import load_dotenv  # Load ENV
from utils import download_file, is_valid_file
from fastapi.encoders import jsonable_encoder
from ocr_processor import ocr
from urllib.parse import urlparse
import socket

from prometheus_client import (
    Counter,
    Gauge,
    generate_latest,
    CONTENT_TYPE_LATEST,
    make_asgi_app,
)
import pynvml
import time
import psutil

# Load biến môi trường từ file .env
load_dotenv()

# Cấu hình logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

# Load cấu hình từ ENV
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
QUEUE_OCR = os.getenv("RABBITMQ_QUEUE_OCR", "ocr_queue")
QUEUE_EXTRACT_CV = os.getenv("RABBITMQ_QUEUE_EXTRACT_CV", "extract_cv_task_queue")
QUEUE_LLM_EXTRACT_DIRECT = os.getenv(
    "RABBITMQ_QUEUE_LLM_EXTRACT_DIRECT", "llm_extract_direct"
)

# Khởi tạo FastAPI
app = FastAPI()


# Model request đầu vào
class TaskQueueRequest(BaseModel):
    file_url: List[HttpUrl] | HttpUrl  # Đảm bảo URL hợp lệ
    transaction_id: str
    use_gpt: bool = False
    callback_url: HttpUrl  # Đảm bảo webhook trả về hợp lệ
    metadata: Optional[Dict] = Field(default_factory=lambda: {"json_field": None})


class TaskExtractRequest(BaseModel):
    file_url: List[Union[HttpUrl, List[HttpUrl]]]  # Đảm bảo URL hợp lệ
    transaction_id: str
    use_gpt: bool = False
    callback_url: HttpUrl  # Đảm bảo webhook trả về hợp lệ
    metadata: Optional[Dict] = Field(default_factory=lambda: {"json_field": None})


class OCRRequest(BaseModel):
    file_url: List[HttpUrl] | HttpUrl  # Đảm bảo URL hợp lệ
    use_gpt: bool = False
    metadata: Optional[Dict]


# --- 1. Metric đếm tổng số request HTTP
REQUEST_COUNT = Counter("http_requests_total", "Total HTTP requests")


@app.middleware("http")
async def count_requests(request: Request, call_next):
    REQUEST_COUNT.inc()
    response = await call_next(request)
    return response


# --- 2. Metrics tài nguyên hệ thống (CPU, RAM)
CPU_USAGE = Gauge("cpu_usage_percent", "CPU usage percent")
MEMORY_USED = Gauge("memory_used_bytes", "Memory used in bytes")
MEMORY_TOTAL = Gauge("memory_total_bytes", "Total memory in bytes")


def update_system_metrics():
    CPU_USAGE.set(psutil.cpu_percent(interval=1))
    mem = psutil.virtual_memory()
    MEMORY_USED.set(mem.used)
    MEMORY_TOTAL.set(mem.total)


# --- 3. Metrics GPU bằng pynvml (nếu có GPU NVIDIA)
try:
    pynvml.nvmlInit()
    gpu_handle = pynvml.nvmlDeviceGetHandleByIndex(0)

    GPU_UTIL = Gauge("gpu_utilization_percent", "GPU utilization percent")
    GPU_MEM_USED = Gauge("gpu_memory_used_bytes", "GPU memory used in bytes")
    GPU_MEM_TOTAL = Gauge("gpu_memory_total_bytes", "GPU total memory in bytes")

    def update_gpu_metrics():
        util = pynvml.nvmlDeviceGetUtilizationRates(gpu_handle)
        mem = pynvml.nvmlDeviceGetMemoryInfo(gpu_handle)

        GPU_UTIL.set(util.gpu)
        GPU_MEM_USED.set(mem.used)
        GPU_MEM_TOTAL.set(mem.total)

except pynvml.NVMLError:
    gpu_handle = None
    print(
        "NVIDIA GPU not found or NVML init failed. GPU metrics will not be available."
    )


# --- 4. Định kỳ cập nhật metrics CPU, RAM, GPU
def metrics_collector():
    while True:
        update_system_metrics()
        if gpu_handle:
            update_gpu_metrics()
        time.sleep(5)  # 5 giây cập nhật 1 lần


import threading

collector_thread = threading.Thread(target=metrics_collector, daemon=True)
collector_thread.start()

# --- 5. Mount endpoint /metrics để Prometheus scrape
metrics_app = make_asgi_app()
app.mount("/metrics", metrics_app)


def get_rabbitmq_connection():
    credentials = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASSWORD)
    params = pika.ConnectionParameters(host=RABBITMQ_HOST, credentials=credentials)
    return pika.BlockingConnection(params)


def is_valid_webhook(url: str, timeout: float = 3.0) -> bool:
    """
    Kiểm tra webhook từ URL có đang "sống" (nghe port không).
    """
    try:
        parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception as e:
        logging.error(f"⚠️ Webhook check failed: {e}")
        return False


def publish_message_ocr(message):
    """Gửi task OCR vào RabbitMQ"""
    try:
        connection = get_rabbitmq_connection()
        channel = connection.channel()
        channel.queue_declare(queue=QUEUE_OCR, durable=True)

        channel.basic_publish(
            exchange="",
            routing_key=QUEUE_OCR,
            body=json.dumps(message),
            properties=pika.BasicProperties(delivery_mode=2),  # Đảm bảo lưu vào disk
        )

        connection.close()
        logging.info(f"✅ Task {message['task_id']} sent to queue {QUEUE_OCR}.")

    except Exception as e:
        logging.error(f"❌ Failed to publish message OCR: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to submit task OCR")


def publish_message_extract_cv(message):
    """Gửi task Extract CV vào RabbitMQ"""
    try:
        connection = get_rabbitmq_connection()
        channel = connection.channel()
        mode_extract = message.get("metadata", {}).get("mode_extract", "extract_infor")

        if mode_extract == "extract_infor":
            queue = QUEUE_EXTRACT_CV
        elif mode_extract == "direct":
            queue = QUEUE_LLM_EXTRACT_DIRECT

        channel.queue_declare(queue=queue, durable=True)

        channel.basic_publish(
            exchange="",
            routing_key=queue,
            body=json.dumps(message),
            properties=pika.BasicProperties(delivery_mode=2),  # Đảm bảo lưu vào disk
        )

        connection.close()
        logging.info(f"✅ Task {message['task_id']} sent to queue {queue}.")

    except Exception as e:
        logging.error(f"❌ Failed to publish message Extract CV: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to submit task Extract CV")


@app.post("/submit_ocr")
async def submit_task_ocr(item: TaskQueueRequest, request: Request):
    """API nhận request và đẩy task vào RabbitMQ, OCR và gửi kết quả từng trang tài liệu về Page_Queue"""
    author_token = request.headers.get("authorization", "")
    key_1office_token = request.headers.get("1office-token", "")

    if item.callback_url:
        if not is_valid_webhook(str(item.callback_url)):
            raise HTTPException(
                status_code=400, detail="❌ Callback URL is not reachable."
            )

    task_id = str(uuid.uuid4())
    file_url = item.file_url
    metadata = item.metadata
    metadata["authorization"] = author_token
    metadata["1office-token"] = key_1office_token
    if isinstance(file_url, HttpUrl):
        file_url = [str(file_url)]
    if isinstance(file_url, List):
        file_url = [str(url) for url in file_url]

    metadata = item.metadata if item.metadata else {}
    if not metadata.get("mode_ocr", ""):
        metadata["mode_ocr"] = "ocr_queue"

    message = {
        "task_id": task_id,
        "file_url": file_url,
        "transaction_id": item.transaction_id,
        "use_gpt": item.use_gpt,
        "callback_url": str(item.callback_url),
        "metadata": metadata,
    }

    logging.info(f"Task message: {message}, callback_url: {item.callback_url}")
    publish_message_ocr(message)

    return {
        "error": False,
        "message": "Task submitted OCR successfully",
        "transaction_id": item.transaction_id,
    }


@app.post("/extract_cv")
async def extract_cv_task(request: TaskExtractRequest):
    """API nhận request và đẩy task vào RabbitMQ, OCR và gửi nội dung file vào LLM_Queue
    Param:
        - mode_ocr: default là "ocr_no_queue". Nếu là "llm_extract" thì sẽ call API LLM OCR trang tài liệu đầu tiên.
    """
    if request.callback_url:
        if not is_valid_webhook(str(request.callback_url)):
            raise HTTPException(
                status_code=400, detail="❌ Callback URL is not reachable."
            )

    task_id = str(uuid.uuid4())
    file_url = request.file_url
    if isinstance(file_url, HttpUrl):
        file_url = [str(file_url)]
    elif isinstance(file_url, list):
        file_url = [
            [str(u) for u in sublist] if isinstance(sublist, list) else str(sublist)
            for sublist in file_url
        ]

    metadata = request.metadata if request.metadata else {}

    message = {
        "task_id": task_id,
        "file_url": file_url,
        "transaction_id": request.transaction_id,
        "use_gpt": request.use_gpt,
        "callback_url": str(request.callback_url),
        "metadata": metadata,
    }

    message = jsonable_encoder(message)

    logging.info(f"Task message: {message}, callback_url: {request.callback_url}")
    publish_message_extract_cv(message)

    return {
        "error": False,
        "message": "Task submitted Extract CV successfully",
        "transaction_id": request.transaction_id,
    }


@app.post("/ocr_no_queue")
async def task_ocr_no_queue(request: OCRRequest):
    """API nhận request và trả về kết quả OCR, không sử dụng Queue"""
    logging.info(f"== TASK MESSAGE NO QUEUE ==\n{request}")

    file_url = request.file_url
    if isinstance(file_url, HttpUrl):
        lst_file_url = [str(file_url)]
    if isinstance(file_url, List):
        lst_file_url = [str(url) for url in file_url]

    use_gpt = request.use_gpt
    metadata = request.metadata if request.metadata else {}
    if not metadata.get("mode_ocr", ""):
        metadata["mode_ocr"] = "ocr_no_queue"

    result_ocr = []
    for file_url in lst_file_url:
        logging.info(f"📂 Processing file: {file_url}")

        # 1. Tải file từ URL
        file_path = download_file(file_url)
        if not file_path:
            error_msg = f"Failed to download file {file_url}"
            logging.error(f"❌ {error_msg}")
            result_ocr.append({"error": True, "message": error_msg, "content": ""})
            continue

        logging.info(f"✅ Done download file: {file_url}")
        # 2. Validate file
        is_valid, error_msg = is_valid_file(file_path)
        if not is_valid:
            error_msg = f"Valid failed: {file_url}, error_msg {error_msg}"
            logging.error(f"❌ {error_msg}")
            result_ocr.append({"error": True, "message": error_msg, "content": ""})
            # Xóa đường dẫn file
            if os.path.exists(file_path):
                os.remove(file_path)
                logging.info(f"✅ Deleted file: {file_path}")
            else:
                logging.info(f"❌ Not found path to delete: {file_path}")
            continue

        # 3. Xử lý OCR & Gửi vào PAGE_QUEUE
        logging.info(f"🔍 Running OCR for: {file_path}")
        text_file, time_ocr, base64_avatars = await ocr(file_path, use_gpt, metadata)
        logging.info(f"🔍 Time_ocr: {time_ocr}")

        result_ocr.append(
            {"error": False, "message": "OCR success", "content": text_file}
        )

        # Xóa đường dẫn file
        if os.path.exists(file_path):
            os.remove(file_path)
            logging.info(f"✅ Deleted file: {file_path}")
        else:
            logging.info(f"❌ Not found path to delete: {file_path}")

    return result_ocr
