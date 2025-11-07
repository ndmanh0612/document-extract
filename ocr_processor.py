import aiofiles
import asyncio
import json
import logging
from pathlib import Path
from functions.utils import run_ocr
from functions.call_gpt import gemini_extract_field, process_dynamic_field

async def ocr_with_queue(file_path, use_gpt, metadata_to_hook):
    """Xử lý OCR trên file, trả về danh sách các trang và gửi kết quả từng file về webhook theo metadata"""

    file_name = Path(file_path).name
    text_pages, time_ocr, base64_avatars, push_page_queue = await run_ocr(
        str(file_path),
        batch_size=32,
        use_gpt=use_gpt, 
        file_name=file_name,
        mode_use="ocr",
        metadata_to_hook=metadata_to_hook
    )

    return text_pages, time_ocr, push_page_queue


async def ocr(file_path, use_gpt):
    """Xử lý OCR trên file và trả về nội dung file, sử dụng model CV"""

    file_name = Path(file_path).name
    text_pages, time_ocr, base64_avatars, push_page_queue = await run_ocr(
        str(file_path),
        batch_size=32,
        use_gpt=use_gpt, 
        file_name=file_name,
        mode_use="cv",
        metadata_to_hook=None
    )
    text_string = ""
    for page in text_pages:
        text_string += page + "\n"

    return text_string.strip(), time_ocr, base64_avatars

