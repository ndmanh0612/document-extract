import os
import uuid
import shutil
import logging
from pathlib import Path
from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from pydantic import HttpUrl
from dotenv import load_dotenv
from surya.recognition import RecognitionPredictor
from surya.detection import DetectionPredictor
from functions.utils import surya_ocr
from database import init_db, update_transaction, insert_transaction
from utils import is_valid_file, send_to_webhook

# Cấu hình logger
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Load biến môi trường
load_dotenv()

# Khởi tạo database
init_db()

# Load model OCR vào RAM (không load lại mỗi request)
recognition_predictor = RecognitionPredictor()
detection_predictor = DetectionPredictor()

# Tạo instance FastAPI
app = FastAPI()

# 📌 API nhận file upload trực tiếp
@app.post("/upload-file/")
async def upload_file(
    file: UploadFile = File(..., description="File to be processed"), langs: str = Form("vi")
):
    session_id = str(uuid.uuid4())
    file_path = Path(f"/tmp/{session_id}_{file.filename}")

    # ✅ Validate file
    is_valid, message = is_valid_file(file)
    if not is_valid:
        raise HTTPException(status_code=400, detail={"status": "error", "message": message})

    try:
        with file_path.open("wb") as f:
            shutil.copyfileobj(file.file, f)

        langs = ["vi", "en"]
        use_gpt = True
        extracted_content = await surya_ocr(
            recognition_predictor,
            detection_predictor,
            str(file_path),
            langs,
            use_gpt,
            file.filename,
        )

        return {
            "status": "success",
            "sessionId": session_id,
            "data": extracted_content,
        }

    except Exception as e:
        logger.error(f"❌ Error processing file: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail={
                "status": "error",
                "message": "Internal server error during OCR processing.",
                "detail": str(e),
            },
        )

    finally:
        if file_path.exists():
            os.remove(file_path)


# 📌 API nhận file upload và gửi kết quả qua webhook
@app.post("/webhook-upload-file/")
async def webhook_upload_file(
    file: UploadFile = File(..., description="File to be processed"),
    callback_url: HttpUrl = Form(...),
):
    session_id = str(uuid.uuid4())
    file_path = Path(f"/tmp/{session_id}_{file.filename}")

    # ✅ Validate file
    is_valid, message = is_valid_file(file)
    if not is_valid:
        raise HTTPException(status_code=400, detail={"status": "error", "message": message})

    insert_transaction(session_id, file.filename, "pending", str(callback_url))

    try:
        with file_path.open("wb") as f:
            shutil.copyfileobj(file.file, f)

        update_transaction(session_id, "processing")

        langs = ["vi", "en"]
        use_gpt = True
        extracted_content = await surya_ocr(
            recognition_predictor,
            detection_predictor,
            str(file_path),
            langs,
            use_gpt,
            file.filename,
        )

        # ✅ Send to webhook
        try:
            send_to_webhook(str(callback_url), session_id, extracted_content, update_transaction)
        except Exception as e:
            update_transaction(session_id, "failed")
            raise HTTPException(
                status_code=502,
                detail={"status": "error", "message": "Failed to send data to webhook.", "detail": str(e)},
            )

        return {
            "status": "success",
            "sessionId": session_id,
            "message": "Processing started successfully. The result will be sent via webhook.",
        }

    except Exception as e:
        logger.error(f"❌ Error processing file: {e}", exc_info=True)
        update_transaction(session_id, "failed")
        raise HTTPException(
            status_code=500,
            detail={"status": "error", "message": "Internal server error during OCR processing.", "detail": str(e)},
        )

    finally:
        if file_path.exists():
            os.remove(file_path)