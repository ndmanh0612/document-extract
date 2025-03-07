import os
import subprocess
import logging
from pptx import Presentation
from functions.utils import postprocess_text  # Hàm xử lý văn bản

logging.basicConfig(level=logging.INFO)

def convert_ppt_to_pptx(ppt_path):
    """Chuyển đổi file .ppt sang .pptx bằng LibreOffice và trả về đường dẫn file mới"""
    output_dir = os.path.dirname(ppt_path)  # Lấy thư mục chứa file gốc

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
        logging.error(f"Lỗi khi chuyển đổi {ppt_path}: {e}")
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
        logging.error(f"Lỗi khi đọc file PPTX: {e}")
        return None

def insert_ppt_to_elasticsearch(file_path, es, index_name):
    """Xử lý file PPT/PPTX và lưu nội dung vào Elasticsearch"""
    # Chuyển đổi PPT -> PPTX nếu cần
    if file_path.lower().endswith(".ppt"):
        pptx_path = convert_ppt_to_pptx(file_path)
        if not pptx_path:
            logging.error(f"Không thể chuyển đổi {file_path} sang PPTX.")
            return
    else:
        pptx_path = file_path  # Nếu đã là .pptx thì không cần convert

    # Trích xuất văn bản
    raw_texts = extract_text_from_pptx(pptx_path)
    if not raw_texts:
        logging.error(f"Không có nội dung trong file: {file_path}")
        return

    # Chuẩn hóa văn bản
    file_name = os.path.basename(file_path)
    for idx, text in enumerate(raw_texts):
        chunks = postprocess_text(text)
        for chunk_idx, chunk in enumerate(chunks):
            doc = {
                "file_name": file_name,
                "page_number": str(idx + 1),  # Slide = page
                "text": chunk
            }
            es.index(index=index_name, document=doc)

    logging.info(f"Process and save {file_name} into Elasticsearch sucessful.")

# if __name__ == "__main__":
#     es = Elasticsearch("http://localhost:9200")
#     file_path = "/home/nam/namnt/project/ocr_project/data_test/samplepptx.pptx"  # Đổi thành đường dẫn file thực tế
#     index_name = "ppt_documents"

#     insert_ppt_to_elasticsearch(file_path, es, index_name)
