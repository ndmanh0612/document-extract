import os
import io
import time
import fitz
import subprocess
import logging
import pika
import json
from pptx import Presentation
from PIL import Image
from functions.call_gpt import chat_image_ocr

USER_PROMPT = "OCR nội dung file tài liệu."

SYSTEM_PROMPT = """Bạn là một hệ thống OCR.

Nhiệm vụ của bạn là trích xuất TOÀN BỘ nội dung chữ xuất hiện trong hình ảnh một cách chính xác nhất có thể.

Yêu cầu bắt buộc:
- KHÔNG tóm tắt, KHÔNG diễn giải, KHÔNG dịch, KHÔNG giải thích.
- KHÔNG tự sửa lỗi chính tả hay ngữ pháp.
- KHÔNG thêm bất kỳ nội dung nào không xuất hiện trong ảnh.
- Giữ nguyên chính xác:
    + chữ hoa / chữ thường
    + dấu câu
    + xuống dòng
- Nếu ảnh có bảng, danh sách:
    + Giữ cấu trúc bằng text thuần (xuống dòng, thụt dòng).
- Nếu ảnh có nhiều ngôn ngữ:
    + giữ nguyên từng ngôn ngữ như trong ảnh.

Định dạng đầu ra:
- Chỉ trả về nội dung chữ đã OCR.
- Không dùng markdown.
- Không kèm nhận xét hay giải thích."""


logging.basicConfig(level=logging.INFO)

RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "admin")
RABBITMQ_PASSWORD = os.getenv("RABBITMQ_PASSWORD", "admin123")
QUEUE_OCR = os.getenv("RABBITMQ_QUEUE_OCR", "ocr_queue")
PAGE_QUEUE = os.getenv("RABBITMQ_PAGE_QUEUE", "page_queue")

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
    

def convert_to_pdf(file_path):
    try:
        s_time = time.time()
        base_dir = os.path.dirname(file_path)
        filename = os.path.basename(file_path)
        base_name, ext = os.path.splitext(filename)
        ext = ext.lower()
        
        pdf_target_path = os.path.join(base_dir, base_name + ".pdf")
        logging.info(f"📂 ĐANG CHUYỂN ĐỔI {file_path} SANG PDF")

        subprocess.run(
            ["libreoffice", "--headless", "--convert-to", "pdf", file_path, "--outdir", base_dir],
            check=True
        )

        logging.info(f"✅ CHUYỂN ĐỔI THÀNH CÔNG TIME: {round(time.time() - s_time, 2)}, FILE PATH: {pdf_target_path}")
        return pdf_target_path

    except Exception as e:
        logging.info(f"❌ XẢY RA LỖI KHI CHUYỂN ĐỔI SANG PDF: {e}")
        return None
    

def pdf_to_pil_images(file_path, zoom=3.0):
    """
    Convert all pages of a PDF to PIL Images (OCR-friendly)

    Args:
        file_path (str): path to PDF file
        zoom (float): render scale (3.0 ~ 216 DPI)

    Returns:
        List[PIL.Image.Image]
    """
    images = []

    doc = fitz.open(file_path)

    for page_index in range(len(doc)):
        page = doc.load_page(page_index)

        mat = fitz.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat, alpha=False)

        img_bytes = pix.tobytes("png")
        img_pil = Image.open(io.BytesIO(img_bytes)).convert("RGB")

        images.append(img_pil)

    doc.close()
    return images


def pil_to_bytes(pil_img, format="PNG"):
    buf = io.BytesIO()
    pil_img.save(buf, format=format)
    return buf.getvalue()


def llm_read_pptx(file_path, metadata_to_hook):
    pdf_target_path = convert_to_pdf(file_path)
    if pdf_target_path is None:
        full_text = parse_ppt_and_pptx(pdf_target_path)
        return full_text, False

    page_img_pil = pdf_to_pil_images(pdf_target_path, zoom=3.0)
    num_pages = len(page_img_pil)
    results = []

    for page_number in range(num_pages):
        s_time = time.time()
        page_pil = page_img_pil[page_number]
        page_number += 1
        file_type = "image/png"
        retry_count = 0
        max_retry = 3
        while retry_count < max_retry:
            try:
                # img_bytes = pil_to_bytes(page_pil, format="PNG")
                # result_text = chat_gemini(img_bytes, file_type)
                result_text = chat_image_ocr([page_pil], system_prompt=SYSTEM_PROMPT, user_prompt=USER_PROMPT, provider="gemini")
                result_text = result_text.strip() if result_text else ""
                results.append(result_text)
                s_time = time.time()

                if metadata_to_hook.get("mode_ocr", "") == "ocr_queue":
                    transaction_id = metadata_to_hook["transaction_id"]
                    file_url = metadata_to_hook["file_url"]
                    callback_url = metadata_to_hook["callback_url"]
                    url_idx = metadata_to_hook["url_idx"]
                    total_url = metadata_to_hook["total_url"]
                    total_progress = metadata_to_hook["total_progress"]
                    no_failed = metadata_to_hook["no_failed"]
                    lst_url = metadata_to_hook["lst_url"]
                    metadata = metadata_to_hook["metadata"]
                    connection = get_rabbitmq_connection()
                    channel = connection.channel()
                    channel.queue_declare(queue=PAGE_QUEUE, durable=True)

                    progress = (1 / num_pages) * (1 / total_url)
                    total_progress += progress

                    if len(results) == num_pages:
                        content_full = "\n".join(results)
                        lst_url.append({
                            "url": file_url,
                            "status": "success",
                            "msg": "OCR success",
                            "content_full": content_full
                        })

                    status = ""
                    if url_idx == total_url and len(results) == num_pages:
                        if no_failed:
                            status = "success"
                            total_progress = 1
                        else:
                            status = "failed"
                    else:
                        status = "processing"

                    page_message = {
                        "transaction_id": transaction_id,
                        "file_url": file_url,
                        "url_idx": url_idx,
                        "total_url": total_url,
                        "status": status,
                        "total_progress": total_progress,
                        "page_number": page_number,
                        "text": result_text,
                        "message": "OCR success",
                        "callback_url": callback_url,
                        "metadata": metadata
                    }
                    if status in ["success", "failed"]:
                        page_message["status"] = "success"
                        page_message["status_last_msg"] = {
                            "status": status,
                            "progress": total_progress,
                            "lst_url": lst_url
                        }
                    channel.basic_publish(
                        exchange="",
                        routing_key=PAGE_QUEUE,
                        body=json.dumps(page_message),
                        properties=pika.BasicProperties(delivery_mode=2),
                    )
                    logging.info(f"✅ Pushed page: {page_number}/{num_pages}, transaction_id: {transaction_id} to PAGE_QUEUE")

                    connection.close()

                break  # thành công => break retry loop
            except Exception as e:
                retry_count += 1
                time.sleep(5)
                logging.warning(f"❌ Lỗi khi gọi Gemini: {e}. Thử lại {retry_count}/{max_retry}...")
                if retry_count == max_retry:
                    logging.error(f"❌ Đã thử tối đa số lần. STOP, time: {round(time.time() - s_time, 2)}")
                    s_time = time.time()
                    result_text = ""
                    results.append(result_text)

        if metadata_to_hook.get("mode_ocr", "") == "llm_extract":
            break

    if os.path.exists(pdf_target_path):
        os.remove(pdf_target_path)
        logging.info(f"✅ Deleted file: {pdf_target_path}")
    else:
        logging.info(f"❌ Not found path to delete: {pdf_target_path}")

    logging.info("✅ Hoàn tất đọc toàn bộ PDF bằng Gemini.")
    return results, True


def convert_ppt_to_pptx(ppt_path):
    """Chuyển đổi file .ppt sang .pptx bằng LibreOffice và trả về đường dẫn file mới"""
    output_dir = os.path.dirname(ppt_path)

    try:
        subprocess.run(
            ["libreoffice", "--headless", "--convert-to", "pptx", ppt_path, "--outdir", output_dir], 
            check=True
        )

        # Xử lý đường dẫn file sau khi convert
        pptx_filename = os.path.basename(ppt_path).replace(".ppt", ".pptx")
        new_pptx_path = os.path.join(output_dir, pptx_filename)

        return new_pptx_path if os.path.exists(new_pptx_path) else None

    except subprocess.CalledProcessError as e:
        logging.error(f"❌ Lỗi khi chuyển đổi {ppt_path}: {e}")
        return None
    

def extract_text_from_pptx(file_path):
    """Trích xuất văn bản từ file PPTX"""
    try:
        prs = Presentation(file_path)
        slides_text = []

        for slide in prs.slides:
            slide_text = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    slide_text.append(shape.text.strip())

            slides_text.append("\n".join(slide_text))

        return slides_text
    except Exception as e:
        logging.error(f"❌ Lỗi khi đọc file PPTX: {e}")
        return None
    

def parse_ppt_and_pptx(file_path):
    # Chuyển đổi PPT -> PPTX nếu cần
    if str(file_path).lower().endswith(".ppt"):
        pptx_path = convert_ppt_to_pptx(file_path)
        if not pptx_path:
            logging.error(f"❌ Không thể chuyển đổi {file_path} sang .pptx!!!")
            return []
    else:
        pptx_path = file_path  # Nếu đã là .pptx thì không cần convert

    # Trích xuất văn bản
    raw_texts = extract_text_from_pptx(pptx_path)
    if not raw_texts:
        logging.error(f"❌ Không có nội dung trong file: {file_path}")
        return []

    return raw_texts


