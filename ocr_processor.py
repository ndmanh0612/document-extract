import aiofiles
import asyncio
from pathlib import Path
from functions.utils import run_ocr
from functions.call_gpt import extract_field, process_dynamic_field

async def process_ocr(file_path):
    """Xử lý OCR trên file và trả về danh sách các trang"""

    file_name = Path(file_path).name
    # Gọi OCR với model
    text_pages, time_ocr = await run_ocr(
        str(file_path),
        use_gpt=True, 
        file_name=file_name
    )

    return text_pages, time_ocr

async def extract_cv(file_path, json_field):
    """Xử lý OCR trên file và trích xuất thông tin CV"""

    file_name = Path(file_path).name
    # Gọi OCR với model
    text_pages, time_ocr = await run_ocr(
        str(file_path),
        use_gpt=False, 
        file_name=file_name
    )

    if not text_pages:
        return "", "", "", time_ocr, ""

    text_string = ""
    for page in text_pages:
        text_string += page + "\n"

    result_extract, tokens_in, tokens_out, time_gpt = process_dynamic_field(text_string, json_field)
    return result_extract, tokens_in, tokens_out, time_ocr, time_gpt

