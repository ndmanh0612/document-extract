import os
import uuid
import shutil
import requests
from pathlib import Path
from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from pydantic import HttpUrl
from surya.recognition import RecognitionPredictor
from surya.detection import DetectionPredictor
from dotenv import load_dotenv

# Load biến môi trường ở main.py
load_dotenv()
from functions.utils import surya_ocr

# Load model trước để dùng cho tất cả request
recognition_predictor = RecognitionPredictor()
detection_predictor = DetectionPredictor()

# Tạo instance FastAPI
app = FastAPI()

# 📌 Gửi kết quả đến Webhook
def send_to_webhook(callback_url, session_id, result):
    try:
        response = requests.post(callback_url, json={"sessionId": session_id, "data": result})
        response.raise_for_status()
        print(f"✅ Sent result to {callback_url}")
    except requests.exceptions.RequestException as e:
        print(f"❌ Failed to send webhook: {e}")

# 📌 API nhận file upload trực tiếp
@app.post("/upload-file/")
async def upload_file(
    file: UploadFile = File(...),
    callback_url: HttpUrl = Form(...),
    langs: str = "vi"
):
    session_id = str(uuid.uuid4())  
    file_path = ((f"/tmp/{session_id}_{file.filename}"))

    Path_file_path =  Path(f"/tmp/{session_id}_{file.filename}")

    # Lưu file tạm vào server
    with Path_file_path.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    langs = ["vi", "en"]
    use_gpt = True
    # Xử lý file
    extracted_content = await surya_ocr(recognition_predictor, detection_predictor, file_path, langs, use_gpt, file.filename)

    # Xóa file sau khi xử lý
    os.remove(Path_file_path)
    return {'content': extracted_content}



@app.post("/webhook-upload-file/")
async def upload_file(
    file: UploadFile = File(...),
    callback_url: HttpUrl = Form(...)
):
    session_id = str(uuid.uuid4()) 
    file_path = ((f"/tmp/{session_id}_{file.filename}"))

    Path_file_path =  Path(f"/tmp/{session_id}_{file.filename}")

    # Lưu file tạm vào server
    with Path_file_path.open("wb") as f:
        shutil.copyfileobj(file.file, f)

    langs = ["vi", "en"]
    use_gpt = True
    # Xử lý file
    extracted_content = await surya_ocr(recognition_predictor, detection_predictor, file_path, langs, use_gpt, file.filename)

    # Gửi kết quả đến Webhook
    send_to_webhook(str(callback_url), session_id, extracted_content)

    # Xóa file sau khi xử lý
    os.remove(file_path)
    return {"sessionId": session_id, "message": "Processing started, results will be sent via webhook."}