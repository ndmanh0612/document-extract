import pandas as pd
from openpyxl import load_workbook
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def parse_excel(file_path):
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

        # Đọc text từ tất cả các sheet
        excel_data = pd.read_excel(file_path, sheet_name=None, engine=engine)

        result = []
        for sheet_name, df in excel_data.items():
            # Xoá các cột và dòng chỉ chứa NaN
            df.dropna(how='all', axis=0, inplace=True)  # Xoá dòng toàn NaN
            df.dropna(how='all', axis=1, inplace=True)  # Xoá cột toàn NaN

            # Thay thế các NaN còn lại bằng chuỗi rỗng
            df.fillna('', inplace=True)

            # Chuyển dữ liệu sheet thành list dict
            text_data = df.to_string(index=False)

            result.append(text_data)

        return result
    except Exception as e:
        logging.error(f"❌ Lỗi khi đọc file Excel: {e}")
        return []
