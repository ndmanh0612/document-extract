import os
import fitz  # PyMuPDF
import pypdfium2
import torch
import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

def extract_text_from_pdf(pdf_path):
    """Trích xuất text từ từng trang của PDF"""
    doc = fitz.open(pdf_path)
    extracted_texts = []
    
    for page in doc:
        text = page.get_text("text").strip()
        extracted_texts.append(text)
    
    return extracted_texts

def pdf_to_images(pdf_path, dpi=300):
    """Convert từng trang PDF thành ảnh"""
    pdf = pypdfium2.PdfDocument(pdf_path)
    images = []
    for page_num in range(len(pdf)):
        renderer = pdf.render(
            pypdfium2.PdfBitmap.to_pil, 
            page_indices=[page_num], 
            scale=dpi / 72
        )
        img = list(renderer)[0].convert("RGB")
        images.append(img)
    pdf.close()
    return images

def ocr_images(images, recognition_predictor, detection_predictor, langs=["vi"]):
    """Chạy OCR trên danh sách ảnh"""
    results = []
    for img in images:
        result = recognition_predictor([img], [langs], detection_predictor)
        results.append(result[0])
        torch.cuda.empty_cache()  # Giải phóng bộ nhớ GPU sau mỗi lần xử lý
    return results


def parse_pdf(file_path, recognition_predictor, detection_predictor, langs):
    extracted_texts = extract_text_from_pdf(file_path)
    
    # Chỉ OCR nếu trang không có text
    images_to_ocr = []
    pages_to_ocr = []

    for i, text in enumerate(extracted_texts):
        if not text:  # Trang không có text → OCR
            images_to_ocr.append(i)
    
    if images_to_ocr:
        images = pdf_to_images(file_path)
        ocr_results = ocr_images([images[i] for i in images_to_ocr], recognition_predictor, detection_predictor, [langs])
        
        # Chèn text OCR vào trang tương ứng
        for idx, page_idx in enumerate(images_to_ocr):
            extracted_texts[page_idx] = "\n".join([line.text for line in ocr_results[idx].text_lines])
    
    return extracted_texts