import os
import pika
import json
import uuid
import logging
import uvicorn
import requests
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, HttpUrl
from requests.exceptions import RequestException
from typing import Optional, Dict, List
from dotenv import load_dotenv  # Load ENV
from urllib.parse import urlparse
import socket

# Load biến môi trường từ file .env
load_dotenv()

# Cấu hình logging
logging.basicConfig(level=logging.INFO, 
                    format="%(asctime)s - %(levelname)s - %(message)s")

# Load cấu hình từ ENV
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
QUEUE_OCR = os.getenv("RABBITMQ_QUEUE_OCR", "ocr_queue")
QUEUE_EXTRACT_CV = os.getenv("RABBITMQ_QUEUE_EXTRACT_CV", "extract_cv_task_queue")

# Khởi tạo FastAPI
app = FastAPI()

# Model request đầu vào
class TaskRequest(BaseModel):
    file_url: List[HttpUrl] | HttpUrl  # Đảm bảo URL hợp lệ
    transaction_id: str
    callback_url: HttpUrl # Đảm bảo webhook trả về hợp lệ
    metadata: Optional[Dict] = None  # Tùy chọn, có thể chứa bất kỳ dữ liệu nào

def get_rabbitmq_connection():
    credentials = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASSWORD)
    params = pika.ConnectionParameters(host=RABBITMQ_HOST,credentials=credentials)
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
        channel.queue_declare(queue=QUEUE_EXTRACT_CV, durable=True)

        channel.basic_publish(
            exchange="",
            routing_key=QUEUE_EXTRACT_CV,
            body=json.dumps(message),
            properties=pika.BasicProperties(delivery_mode=2),  # Đảm bảo lưu vào disk
        )

        connection.close()
        logging.info(f"✅ Task {message['task_id']} sent to queue {QUEUE_EXTRACT_CV}.")

    except Exception as e:
        logging.error(f"❌ Failed to publish message Extract CV: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to submit task Extract CV")

@app.post("/submit_ocr")
async def submit_task_ocr(request: TaskRequest):
    """API nhận request và đẩy task vào RabbitMQ"""
    if request.callback_url:
        if not is_valid_webhook(str(request.callback_url)):
            raise HTTPException(status_code=400, detail="❌ Callback URL is not reachable.")
    
    task_id = str(uuid.uuid4())
    file_url = request.file_url
    if isinstance(file_url, HttpUrl):
        file_url = [str(file_url)]
    if isinstance(file_url, List):
        file_url = [str(url) for url in file_url]
    message = {
        "task_id": task_id,
        "file_url": file_url,
        "transaction_id": request.transaction_id,
        "callback_url": str(request.callback_url),
        "metadata": request.metadata if request.metadata else {}
    }
    
    logging.info(f"Task message: {message}")
    publish_message_ocr(message)
    
    return {
        "error": False,
        "message": "Task submitted OCR successfully",
        "transaction_id": request.transaction_id
    }

@app.post("/extract_cv")
async def extract_cv_task(request: TaskRequest):
    """API nhận request và đẩy task vào RabbitMQ"""
    if request.callback_url:
        if not is_valid_webhook(str(request.callback_url)):
            raise HTTPException(status_code=400, detail="❌ Callback URL is not reachable.")
    
    task_id = str(uuid.uuid4())
    file_url = request.file_url
    if isinstance(file_url, HttpUrl):
        file_url = str(file_url)
    if isinstance(file_url, List):
        file_url = str(file_url[0])
    message = {
        "task_id": task_id,
        "file_url": file_url,
        "transaction_id": request.transaction_id,
        "callback_url": str(request.callback_url),
        "metadata": request.metadata if request.metadata else {}
    }
    
    logging.info(f"Task message: {message}")
    publish_message_extract_cv(message)
    
    return {
        "error": False,
        "message": "Task submitted Extract CV successfully",
        "transaction_id": request.transaction_id
    }
# Hàm main để chạy Uvicorn
if __name__ == "__main__":
    uvicorn.run("publisher:app", host="0.0.0.0", port=8002, reload=True)
