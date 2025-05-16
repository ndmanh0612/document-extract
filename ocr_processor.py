import aiofiles
import asyncio
import json
import logging
from pathlib import Path
from functions.utils import run_ocr
from functions.call_gpt import gemini_extract_field, process_dynamic_field
from functions.process_date import find_date_type, replace_datetime
from concurrent.futures import ThreadPoolExecutor

def collect_types(fields):
    types = set()

    def traverse(field):
        field_type = field.get("type", "")
        if field_type:
            # Nếu là mảng: arr[xxx]
            if field_type.startswith("arr["):
                # Trích riêng type bên trong arr[...]
                inner_type = field_type[4:-1]  # Lấy xxx từ arr[xxx]
                types.add(inner_type)
                if "children" in field:
                    for child in field["children"]:
                        traverse(child)
            elif field_type == "object" and "properties" in field:
                for prop in field["properties"]:
                    traverse(prop)
            else:
                types.add(field_type)


    for field in fields:
        traverse(field)

    return types

def replace_avatar_keys(obj, list_key_avatar, base64_avatars):
    for key_avatar in list_key_avatar:
        if isinstance(obj, dict):
            for key in obj:
                if key == key_avatar:
                    obj[key] = base64_avatars
                else:
                    replace_avatar_keys(obj[key], list_key_avatar, base64_avatars)
        elif isinstance(obj, list):
            for item in obj:
                replace_avatar_keys(item, list_key_avatar, base64_avatars)

def find_personal_photos(data):
    titles = []

    if isinstance(data, dict):
        if data.get("type") == "personal_photo":
            titles.append(data.get("title"))
        # Kiểm tra các nested keys như "properties", "children", ...
        for key in ["properties", "children"]:
            if key in data:
                titles.extend(find_personal_photos(data[key]))

    elif isinstance(data, list):
        for item in data:
            titles.extend(find_personal_photos(item))

    return titles

async def process_ocr(file_path, metadata, url_idx, total_url, total_progress, no_failed, lst_url):
    """Xử lý OCR trên file và trả về danh sách các trang"""

    file_name = Path(file_path).name
    text_pages, time_ocr, base64_avatars, push_page_queue = await run_ocr(
        str(file_path),
        batch_size=8,
        use_gpt=True, 
        file_name=file_name,
        mode_use="ocr",
        metadata=metadata,
        url_idx=url_idx,
        total_url=total_url,
        total_progress=total_progress,
        no_failed=no_failed,
        lst_url=lst_url
    )

    return text_pages, time_ocr, push_page_queue

def split_field(json_field):
    list_field_object = []
    list_field_array = []
    list_field_else = []
    list_all = []
    for idx, item in enumerate(json_field):
        if item["type"] == "object":
            list_field_object.append(item)
        elif item["type"].startswith("arr"):
            list_field_array.append(item)
        else:
            list_field_else.append(item)
    list_all.append(list_field_object)
    list_all.append(list_field_array)
    list_all.append(list_field_else)
    return list_all

def extract_single_field(field, text_string, base64_avatars, use_model):
    if not field:
        return {}, 0, 0, 0

    list_type_user = collect_types(field)
    list_key_avatar = find_personal_photos(field)
    list_key_dates, list_key_daterange = find_date_type(field)

    current_dir = Path.cwd()
    json_type_path = f"{current_dir}/functions/json_type.json"
    with open(json_type_path, "r", encoding="utf-8") as f:
        list_type = json.load(f)

    type_default = list_type.get("default", [])
    type_cv = list_type.get("type_cv", [])

    json_type = []
    for item in type_cv:
        if item['type'] == 'date':
            if 'date' in list_type_user or 'daterange' in list_type_user:
                json_type.append(item)
        else:
            if item['type'] in list_type_user:
                json_type.append(item)
    json_type.extend(type_default)

    if use_model == "gpt":
        result_extract, tokens_in, tokens_out, time_llm = process_dynamic_field(text_string, field, json_type)
    elif use_model == "gemini":
        result_extract, tokens_in, tokens_out, time_llm = gemini_extract_field(text_string, field, json_type)

    replace_avatar_keys(result_extract, list_key_avatar, base64_avatars)
    replace_datetime(result_extract, list_key_dates, list_key_daterange)

    return result_extract, tokens_in, tokens_out, time_llm

async def extract_cv(file_path, json_field, use_model):
    """Xử lý OCR trên file và trích xuất thông tin CV"""

    if not isinstance(json_field, list):
        logging.error(f"❌ Json_field phải là list các trường cần bóc")
        return "", "", "", "", ""

    try:
        file_name = Path(file_path).name
        text_pages, time_ocr, base64_avatars, push_page_queue = await run_ocr(
            str(file_path),
            batch_size=8,
            use_gpt=False, 
            file_name=file_name,
            mode_use="cv",
            metadata=None,
            url_idx=1,
            total_url=1,
            total_progress=0,
            no_failed=True,
            lst_url=[],
        )

        text_string = ""
        for page in text_pages:
            text_string += page + "\n"
        
        if not text_string.strip():
            logging.error(f"❌ Text OCR là chuỗi rỗng")
            return "", "", "", "", ""
    except:
        logging.error(f"❌ OCR lỗi")
        return "", "", "", "", ""
    
    logging.info(f"📂 Text OCR CV: \n{text_string.strip()}")
    
    # list_json_field = split_field(json_field)

    # # Dùng ThreadPoolExecutor để xử lý song song các nhóm field
    # with ThreadPoolExecutor(max_workers=3) as executor:
    #     futures = [
    #         executor.submit(extract_single_field, field, text_string.strip(), base64_avatars, use_model)
    #         for field in list_json_field
    #     ]
    #     results = [future.result() for future in futures]

    # # Gộp kết quả
    # final_result = {}
    # total_tokens_in = 0
    # total_tokens_out = 0
    # total_time_llm = 0

    # for result_extract, tokens_in, tokens_out, time_llm in results:
    #     final_result.update(result_extract)
    #     total_tokens_in += tokens_in
    #     total_tokens_out += tokens_out
    #     total_time_llm = max(total_time_llm, time_llm)
    
    # return final_result, total_tokens_in, total_tokens_out, time_ocr, total_time_llm

    list_type_user = collect_types(json_field)
    list_key_avatar = find_personal_photos(json_field)
    list_key_dates, list_key_daterange = find_date_type(json_field)

    json_type = []

    current_dir = Path.cwd()
    json_type_path = f"{current_dir}/functions/json_type.json"
    with open(json_type_path, "r", encoding="utf-8") as f:
        list_type = json.load(f)
    
    type_default = list_type.get("default", [])
    type_cv = list_type.get("type_cv", [])
    for item in type_cv:
        if item['type'] == 'date':
            if 'date' in list_type_user or 'daterange' in list_type_user:
                json_type.append(item)
        else:
            if item['type'] in list_type_user:
                json_type.append(item)
    json_type.extend(type_default)

    if use_model == "gpt":
        result_extract, tokens_in, tokens_out, time_llm = process_dynamic_field(text_string.strip(), json_field, json_type)
    elif use_model == "gemini":
        result_extract, tokens_in, tokens_out, time_llm = gemini_extract_field(text_string.strip(), json_field, json_type)

    replace_avatar_keys(result_extract, list_key_avatar, base64_avatars)

    replace_datetime(result_extract, list_key_dates, list_key_daterange)
    
    return result_extract, tokens_in, tokens_out, time_ocr, time_llm

