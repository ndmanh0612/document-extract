import aiofiles
from pathlib import Path
from functions.utils import surya_ocr

async def process_ocr(file_path, recognition_predictor, detection_predictor):
    """Xử lý OCR trên file và trả về danh sách các trang"""

    file_name = Path(file_path).name
    # Gọi OCR với model
    text_pages = await surya_ocr(
        recognition_predictor, 
        detection_predictor, 
        str(file_path), 
        ["vi", "en"], 
        use_gpt=True, 
        file_name=file_name
    )

    return text_pages
