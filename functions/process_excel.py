import pandas as pd
from openpyxl import load_workbook
from elasticsearch import Elasticsearch
from functions.utils import postprocess_text  # Hàm xử lý văn bản
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def read_excel(file_path):
    """Đọc tất cả các sheet trong file Excel và trích xuất nội dung text"""
    try:
        file_name = file_path.split("/")[-1]

        # Xác định engine
        if file_path.lower().endswith(".xlsx"):
            engine = "openpyxl"
        elif file_path.lower().endswith(".xls"):
            engine = "xlrd"
        elif file_path.lower().endswith(".ods"):
            engine = "odf"
        else:
            raise ValueError("File không được hỗ trợ.")

        # Đọc text từ tất cả các sheet
        excel_data = pd.read_excel(file_path, sheet_name=None, engine=engine)

        result = []
        for sheet_name, df in excel_data.items():
            # Chuyển dữ liệu sheet thành list dict
            text_data = df.to_string(index=False)

            # Chuẩn hóa văn bản và chia nhỏ theo đoạn (nếu cần)
            text_chunks = postprocess_text(text_data)

            for idx, chunk in enumerate(text_chunks):
                doc = {
                    "file_name": file_name,
                    "page_number": str(sheet_name),  # Đảm bảo page_number là string
                    "text": chunk  # Chỉ lấy nội dung text, không có ảnh
                }
                result.append(doc)

        return result
    except Exception as e:
        logging.error(f"Lỗi khi đọc file Excel: {e}")
        return []

def insert_excel_to_elasticsearch(file_path, es, index_name):
    """Đọc file Excel và lưu vào Elasticsearch"""
    documents = read_excel(file_path)

    if not documents:
        logging.error("Không có dữ liệu để insert vào Elasticsearch.")
        return

    for idx, doc in enumerate(documents):
        es.index(index=index_name, document=doc)
        logging.info(f"Đã insert sheet {doc['page_number']} vào Elasticsearch.")

    logging.info(f"Process and save into Elasticsearch successful.")

# if __name__ == "__main__":
#     # Kết nối Elasticsearch
#     es = Elasticsearch("http://localhost:9200")

#     # File Excel cần xử lý
#     file_path = "/home/nam/namnt/project/ocr_project/data_test/test.xlsx"
#     index_name = "excel_documents"  # Tên index trong Elasticsearch

#     # Insert vào Elasticsearch
#     insert_excel_to_elasticsearch(file_path, es, index_name)
