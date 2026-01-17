import os, cv2
import fitz
import time
import torch
import logging
import numpy as np
import regex as re
import io

from PIL import Image
from transformers import AutoImageProcessor, AutoModelForImageClassification

from functions.process_file_doc_docx import parse_doc_and_docx
from functions.process_epub import parse_epub
from functions.process_excel import parse_excel
from functions.process_odt import parse_odt
from functions.process_powerpoint import parse_ppt_and_pptx, llm_read_pptx
from functions.process_pdf import process_pdf_text
from functions.process_image import infer_ocr
from functions.call_gpt import chat_image_ocr

MODEL_NAME = "amaye15/Beit-Base-Image-Orientation-Fixer"
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

CANNY_CONFIGS = [
    (50, 150),
    (75, 200),
    (100, 250),
    (120, 300),
]

HOUGH_THRESHOLDS = [150, 180, 200]

processor = AutoImageProcessor.from_pretrained(MODEL_NAME)
model = AutoModelForImageClassification.from_pretrained(MODEL_NAME)
model.to(DEVICE)
model.eval()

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


def detect_text_meaningful(text, char_threshold=0.2, avg_word_len_threshold=10, printable_ratio_threshold=0.9):
    # Character-level
    allowed = re.compile(r"[\p{L}\p{N}\p{P}\s]", re.UNICODE)
    clean_text = re.sub(allowed, "", text)
    weird_ratio = len(clean_text) / max(len(text), 1)

    # Avg word length
    words = text.split()
    avg_word_len = len(text) / max(len(words), 1)

    # Printable ratio
    printable_ratio = sum(ch.isprintable() for ch in text) / max(len(text),1)

    char_ok = weird_ratio < char_threshold # kiểm tra tỷ lệ ký tự lạ
    avg_len_ok = avg_word_len < avg_word_len_threshold # kiểm tra độ dài trung bình 1 từ
    printable_ok = printable_ratio > printable_ratio_threshold # kiếm tra số ký tự in ra được

    is_meaningful = char_ok and avg_len_ok and printable_ok
    return is_meaningful, {
        "weird_ratio": weird_ratio,
        "avg_word_len": avg_word_len,
        "printable_ratio": printable_ratio
    }


def valid_pdf(file_path, word_count_threshold=150):
    doc = fitz.open(file_path)
    total_text = ""
    
    for page in doc:
        text = page.get_text()
        total_text += text + " "

    is_meaningful, matrix = detect_text_meaningful(total_text)
    word_count = len(total_text.strip().split())
    logging.info(f"VALID PDF TEXT:\nWord_count: {word_count}\nMatrix: {matrix}")

    if word_count < word_count_threshold or not is_meaningful:
        return False
    return True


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


def pil_to_cv2(image_pil):
    """PIL RGB → cv2 BGR"""
    return cv2.cvtColor(np.array(image_pil), cv2.COLOR_RGB2BGR)


def cv2_to_pil(image_bgr):
    """cv2 BGR → PIL RGB"""
    return Image.fromarray(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB))


def rotate_image_physical(image_bgr, angle):
    """
    Rotate image physically using PIL (expand canvas)
    angle > 0 : CCW
    """
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb)
    rotated = pil_img.rotate(angle, expand=True)
    return cv2.cvtColor(np.array(rotated), cv2.COLOR_RGB2BGR)


def infer_orientation_angle(image_bgr):
    """
    Infer coarse orientation using model
    Return angle to rotate
    """
    pil_img = Image.fromarray(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB))
    inputs = processor(images=pil_img, return_tensors="pt").to(DEVICE)

    with torch.no_grad():
        outputs = model(**inputs)
        pred_id = outputs.logits.argmax(dim=-1).item()

    label = model.config.id2label[pred_id]

    label_to_angle = {
        "0": 0,
        "90": -90,
        "180": -180,
        "270": -270,
    }

    angle = label_to_angle.get(label, 0)
    logging.info(f"[MODEL] {label} → rotate {angle}°")

    return angle


def detect_skew_angle_hough(image_bgr, canny_low, canny_high, hough_thresh):
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)

    edges = cv2.Canny(blur, canny_low, canny_high)

    lines = cv2.HoughLines(edges, 1, np.pi / 180, hough_thresh)
    if lines is None:
        return None

    angles = []
    for line in lines[:100]:
        _, theta = line[0]
        angle = (theta - np.pi / 2) * 180 / np.pi
        angles.append(angle)

    return float(np.median(angles))


def vote_best_hough_angle(image_bgr):
    """
    Run Hough with multiple param configs and vote best angle
    """
    angle_candidates = []

    for low, high in CANNY_CONFIGS:
        for hough_th in HOUGH_THRESHOLDS:
            angle = detect_skew_angle_hough(
                image_bgr,
                canny_low=low,
                canny_high=high,
                hough_thresh=hough_th,
            )
            if angle is None:
                continue

            angle_candidates.append(angle)
            logging.info(f"[HOUGH] Canny({low},{high}) T={hough_th} → {angle:.2f}")

    if not angle_candidates:
        logging.info("[HOUGH] No valid angle")
        return 0.0

    final_angle = float(np.median(angle_candidates))

    return final_angle


def crop_black_border(image_bgr, thresh_val=10):
    """
    Crop vùng ảnh thật, loại bỏ nền đen sau khi xoay
    """
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)

    _, mask = cv2.threshold(gray, thresh_val, 255, cv2.THRESH_BINARY)

    contours, _ = cv2.findContours(
        mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )

    if not contours:
        return image_bgr

    largest = max(contours, key=cv2.contourArea)

    x, y, w, h = cv2.boundingRect(largest)

    cropped = image_bgr[y:y+h, x:x+w]
    return cropped


def normalize_image_pil(image_pil):
    """
    Pipeline:
    1. Model orientation
    2. Hough fine skew (multi-param)

    Normalize image orientation & skew
    Input: PIL Image (RGB)
    Output: PIL Image (RGB), model_angle, hough_angle
    """

    image_bgr = pil_to_cv2(image_pil)

    model_angle = infer_orientation_angle(image_bgr)
    img_after_model = rotate_image_physical(image_bgr, model_angle)

    hough_angle = vote_best_hough_angle(img_after_model)

    img_final = img_after_model
    if abs(hough_angle) > 0:
        img_final = rotate_image_physical(img_after_model, hough_angle)

    img_final = crop_black_border(img_final)

    return img_final, model_angle, hough_angle


async def run_ocr(file_path, batch_size, use_gpt, file_name, metadata_to_hook):
    try:
        s_time = time.time()
        full_text = []
        base64_avatars = []
        push_page_queue = False
        mode_ocr = metadata_to_hook.get("mode_ocr", "ocr_no_queue")

        _, ext = os.path.splitext(file_name)
        ext = ext.lower()

        logging.info(f"============================== START RUN OCR =============================")

        # ======== XỬ LÝ FILE PDF ==========
        if ext in [".pdf"]:
            if mode_ocr == "llm_extract":
                # Call LLM OCR trang đầu tiên
                s_time = time.time()
                logging.info(f"===== USE MODE LLM_EXTRACT")
                try:
                    c_time = time.time()
                    img_pil = pdf_first_page_to_pil(file_path, zoom=3.0)
                    con_time = round(time.time() - c_time, 2)
                except Exception as e:
                    logging.error(f"❌ Lỗi render PDF: {e}")
                    return [], 0, [], False
                
                logging.info(f"✅ DONE CONVERT TO IMAGE NUMPY AND START LLM OCR PDF SCAN: {con_time}")
                content_file = chat_image_ocr([img_pil], system_prompt=SYSTEM_PROMPT, user_prompt=USER_PROMPT, provider="gemini")
                time_ocr = round(time.time() - s_time, 2)
                return [content_file], time_ocr, [], False

            is_pdf_text = valid_pdf(file_path)
            logging.info(f"✅ VALID PDF DONE, PDF_TEXT: {is_pdf_text}")
            if is_pdf_text:
                full_text, base64_avatars = process_pdf_text(file_path, batch_size=batch_size, metadata_to_hook=metadata_to_hook)
            else:
                try:
                    page_img_pil = pdf_to_pil_images(file_path, zoom=3.0)
                except Exception as e:
                    logging.error(f"❌ Lỗi render PDF: {e}")
                    return [], 0, [], False
                
                logging.info(f"✅ DONE CONVERT TO IMAGE NUMPY AND START OCR PDF SCAN")

                images = []

                for page_pil in page_img_pil:
                    if mode_ocr == "extract_infor":
                        page_bgr, model_angle, hough_angle = normalize_image_pil(page_pil)

                        page_pil = cv2_to_pil(page_bgr)

                    images.append(page_pil)

                full_text, base64_avatars = infer_ocr(images, batch_size=batch_size, use_gpt=use_gpt, metadata_to_hook=metadata_to_hook)
                if len(images) != len(full_text):
                    logging.error(f"❌ Danh sách trang text và danh sách ảnh không bằng nhau")
                    return [], 0, [], False
            push_page_queue = True

        # ======== XỬ LÝ FILE IMAGE ==========
        elif ext in [".png", ".jpg", ".jpeg"]:
            try:
                img_pil = load_image_pil(file_path)
            except Exception as e:
                logging.error(f"❌ Lỗi đọc file ảnh: {e}")
                return [], 0, [], False

            # --- normalize nếu cần ---
            if mode_ocr == "extract_infor":
                img_bgr, model_angle, hough_angle = normalize_image_pil(img_pil)
                logging.info(
                    f"[NORMALIZE] model_angle={model_angle}, hough_angle={hough_angle}"
                )

                img_pil = cv2_to_pil(img_bgr)

            images = [img_pil]

            if mode_ocr == "llm_extract":
                # Call LLM OCR trang đầu tiên
                s_time = time.time()
                logging.info(f"✅ DONE CONVERT TO IMAGE NUMPY AND START LLM OCR PDF SCAN")
                content_file = chat_image_ocr(images, system_prompt=SYSTEM_PROMPT, user_prompt=USER_PROMPT, provider="gemini")
                time_ocr = round(time.time() - s_time, 2)
                return [content_file], time_ocr, [], False
            
            full_text, base64_avatars = infer_ocr(images, batch_size=batch_size, use_gpt=use_gpt, metadata_to_hook=metadata_to_hook)
            if len(images) != len(full_text):
                logging.error(f"❌ Danh sách trang text và danh sách ảnh không bằng nhau")
                return [], 0, [], False
            push_page_queue = True

        # ======== XỬ LÝ FILE DOC ==========
        elif ext in [".doc", ".docx"]:
            full_text = parse_doc_and_docx(file_path)

        # ======== XỬ LÝ FILE EXCEL ==========
        elif ext in [".xlsx", ".xls", ".ods"]:
            full_text = parse_excel(file_path)

        # ======== XỬ LÝ FILE POWERPOINT ==========
        elif ext in [".ppt", ".pptx"]:
            full_text, push_page_queue = llm_read_pptx(file_path, metadata_to_hook)

        # ======== XỬ LÝ FILE EPUB ==========
        elif ext in [".epub"]:
            full_text = parse_epub(file_path)

        # ======== XỬ LÝ FILE ODT ==========
        elif ext in [".odt"]:
            full_text = parse_odt(file_path)

        time_ocr = round(time.time() - s_time, 2)

    except Exception as e:
        logging.error(f"❌ ERROR OCR: {e}")
        return [], 0, [], False

    return full_text, time_ocr, base64_avatars, push_page_queue

