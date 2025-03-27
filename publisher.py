import pika
import json
import uuid
import logging
import uvicorn
import requests
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, HttpUrl
from requests.exceptions import RequestException
from typing import Optional, Dict

# Cấu hình logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

# Cấu hình RabbitMQ
RABBITMQ_HOST = "localhost"
QUEUE_NAME = "ocr_task_queue"

# Khởi tạo FastAPI
app = FastAPI()

# Model request đầu vào
class OCRRequest(BaseModel):
    file_url: HttpUrl  # Đảm bảo URL hợp lệ
    transaction_id: str
    callback_url: HttpUrl | None = None  # Tùy chọn, nếu cần webhook
    metadata: Optional[Dict] = None  # Tùy chọn, có thể chứa bất kỳ dữ liệu nào

# Check webhook url
def is_valid_webhook(url: str) -> bool:
    """Hàm kiểm tra webhook có hợp lệ không"""
    try:
        response = requests.head(url, timeout=3)  # Dùng HEAD để kiểm tra nhanh
        return response.status_code in {200, 204}  # 200 OK, 204 No Content
    except RequestException:
        return False
    
def publish_message(message):
    """Gửi task OCR vào RabbitMQ"""
    try:
        connection = pika.BlockingConnection(pika.ConnectionParameters(host=RABBITMQ_HOST))
        channel = connection.channel()
        channel.queue_declare(queue=QUEUE_NAME, durable=True)

        channel.basic_publish(
            exchange="",
            routing_key=QUEUE_NAME,
            body=json.dumps(message),
            properties=pika.BasicProperties(delivery_mode=2),  # Đảm bảo lưu vào disk
        )

        connection.close()
        logging.info(f"✅ Task {message['task_id']} sent to queue.")

    except Exception as e:
        logging.error(f"❌ Failed to publish message: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to submit task")

@app.post("/submit")
async def submit_task(request: OCRRequest):
    """API nhận request và đẩy task vào RabbitMQ"""
    task_id = str(uuid.uuid4())  # Sinh ID task

    # Kiểm tra callback_url nếu có
    if request.callback_url and not is_valid_webhook(request.callback_url):
        raise HTTPException(status_code=400, detail="❌ Callback URL is not reachable.")

    message = {
        "task_id": task_id,
        "file_url": str(request.file_url),
        "transaction_id": request.transaction_id,
        "callback_url": str(request.callback_url) if request.callback_url else None,
        "metadata": request.metadata if request.metadata else {}
    }

    publish_message(message)

    return {
        "error": False,
        "message": "Task submitted successfully",
        "transaction_id": request.transaction_id
    }


# Hàm main để chạy Uvicorn
if __name__ == "__main__":
    uvicorn.run("publisher:app", host="0.0.0.0", port=8000, reload=True)