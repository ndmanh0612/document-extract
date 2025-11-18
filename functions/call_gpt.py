from PIL import Image, ImageDraw
from typing import List
from openai import OpenAI
from collections import OrderedDict
from dotenv import load_dotenv
import google.generativeai as genai
import concurrent.futures
import base64
import json
import logging
import time
import ast
import os
import io
import re

from functions.process_date import find_date_type, replace_datetime
from concurrent.futures import ThreadPoolExecutor
from google.api_core.exceptions import ResourceExhausted

load_dotenv()

api_key = os.getenv('OPENAI_API_KEY')
client = OpenAI(api_key=api_key)

genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
model_gemini = genai.GenerativeModel("gemini-2.5-flash")

DEFAULT_PARSE_IMAGE_SYSTEM_PROMT = r"""You are an AI assistant that processes images. Your task is to transcribe the content from the image into markdown format.

1. Do not use any '#' for a), b), c),... etc or 1), 2), 3),...etc
2. If you encounter a equation, notice the following rules:
    - The equation can be on multiple lines, detect all the lines of the equation.
- Convert the method in the image into a single latex block with all expressions inside a pair of dollar signs ($$). Try to get both legs before and after the equal sign(=) (i.e. $$ \text{Gross bonus amount} = \text{Bonus} \times \left(100 - \frac{\text{Date of absent in a year}}{22 \times 12}\right) $$)
3. Only respond with the markdown content, without any additional explanation or description.
4. Don't annotate ```markdown  in the response
"""


USER_PARSE_IMAGE_PROMPT = "Transcribe the content from the image into markdown format."


PROMPT_EXTRACT_DYNAMIC_FIELD = """Bạn là một chuyên gia trong việc phân tích thông tin từ văn bản OCR của sơ yếu lý lịch ứng viên.

**Bối cảnh:**
- Các đoạn văn bản được trích xuất bằng OCR từ sơ yếu lý lịch và được duyệt theo thứ tự từ trên xuống dưới, trái sang phải.
- Văn bản được chia thành nhiều trang và được đánh dấu rõ ràng với định dạng: `Trang 1:`, `Trang 2:`, ...
- Một số trang có thể chia thành nhiều cột (ví dụ: 2 cột), do đó thứ tự đoạn văn có thể không phản ánh đúng thứ tự logic của văn bản thực tế.

**Nhiệm vụ của bạn:**
1. Xác định cấu trúc logic của văn bản:
    - Nếu một đoạn văn không liên quan đến nội dung liền trước, hãy xem xét khả năng nó thuộc một cột khác và xử lý lại theo thứ tự hợp lý.
    
2. Xác định rõ các **tiêu đề mục** (heading) trong sơ yếu lý lịch để phân đoạn văn bản đúng ngữ cảnh:
    - Các tiêu đề có thể viết in hoa hoặc thường, đôi khi đi kèm số thứ tự hoặc dấu phân cách.
    - Ví dụ: "KINH NGHIỆM LÀM VIỆC", "WORK EXPERIENCE", "HỌC VẤN", "EDUCATION", "SKILLS", "KỸ NĂNG", "THÔNG TIN LIÊN HỆ", "OBJECTIVE", "SUMMARY", "PROJECT", "CERTIFICATES", v.v.
    - Phân biệt các loại địa chỉ: "nơi sinh", "nguyên quán", "thường trú", ..., dựa vào thông tin ngữ cảnh và từ khóa xung quanh để phân biệt, nếu là "nơi sinh" BẮT BUỘC PHẢI có cụm từ "nơi sinh" đi kèm, tương tự với "nguyên quán", ..., nếu bạn không thể xác định chính xác thì hãy MẶC ĐỊNH nó là địa chỉ "thường trú" và "chỗ ở hiện nay", TUYỆT ĐỐI không trích xuất vào "nơi sinh".
    - Các phần thông tin có thể được trích xuất nhiều lần, ví dụ: các công việc trong dự án có thể trích xuất vào cả "mô tả dự án" và "mô tả công việc" trong kinh nghiệm làm việc.

3. Trích xuất thông tin **Người tham chiếu / người xác nhận / người tham khảo**:
  - Nếu có thông tin về người tham chiếu (ví dụ: tên, chức vụ, công ty đang làm việc), dựa vào ngữ cảnh thông tin xung quanh để xác định công ty liên quan đến người tham chiếu.
  - Trích xuất chính xác thông tin tham chiếu vào đúng công ty
  - **Tuyệt đối không được cho chính ứng viên là người tham chiếu**.
  - Nếu không xác định được công ty liên quan đến người tham chiếu thì bỏ qua người tham chiếu.
        
4. Xác định rõ cấu trúc Template và tất cả các trường cần bóc thông tin trong danh sách:
    - Template là danh sách các trường thông tin cần bóc tách, mỗi trường là một đối tượng object có đầy đủ "title": tên trường, "description": mô tả của trường, "type": định dạng dữ liệu kiểu của trường.
        + Với những trường có "type" là "object" thì sẽ có thêm 1 khóa "properties" để định nghĩa các thuộc tính của object đó.
        + Với những trường có "type" là "arr" thì sẽ có thêm 1 khóa là "children" để định nghĩa các phần tử trong danh sách. "arr" BẮT BUỘC PHẢI kết hợp với "type" khác gọi là "type_child" để định nghĩa kiểu dữ liệu trả về của từng phần tử trong danh sách. Lúc này, tham chiếu chính xác đến "type_child" để xác định mô tả và kiểu dữ liệu trả về của "type_child", mỗi phần tử trong danh sách BẮT BUỘC PHẢI đúng kiểu dữ liệu "type_child".
    - Các ví dụ kết hợp arr với type_child:
        + Ví dụ 1: "type_child" là "project_work", có kiểu trả về là "List[str]", định nghĩa một danh sách các công việc thực hiện khi làm dự án, thì arr[project_work]: là danh sách của các phần tử, mỗi phần tử là một danh sách công việc, tức là PHẢI TRẢ VỀ danh sách của danh sách như sau: [[danh sách work1], [danh sách work2]], TUYỆT ĐỐI không được bịa thêm kiểu trả về hoặc các cặp key-value khác.
        + Ví dụ 2: "type_child" là "company", có kiểu trả về là "str", định nghĩa tên một công ty mà ứng viên làm trong kinh nghiệm làm việc, thì arr[company]: là danh sách của các phần tử, mỗi phần tử là một tên công ty, tức là PHẢI TRẢ VỀ List[str] như sau: [tên công ty 1, tên công ty 2], TUYỆT ĐỐI không được bịa thêm kiểu trả về hoặc các cặp key-value khác.
        + Tương tự với các "type_child" khác, tham chiếu chính xác đến mô tả trong danh sách các kiểu dữ liệu rồi trả về BẮT BUỘC PHẢI ép kiểu trả về chính xác như trong định nghĩa của kiểu dữ liệu.
    - Danh sách định dạng các kiểu dữ liệu của trường được định nghĩa như sau:
    {LIST_TYPE}
    
5. Trích xuất nội dung thông tin các trường và trả kết quả theo template:
    - Từ cấu trúc Template và thông tin các trường cần bóc tách đã được xác định ở bước trước, trích xuất thông tin và trả về kết quả theo đúng Template:
        + Với trường không có "type" là "arr" thì BẮT BUỘC trả về {{"title": tên trường, "description": mô tả của trường, "type": định dạng dữ liệu kiểu của trường, "value": "nội dung trích xuất"}}
        + Với trường có "type" là "arr" thì BẮT BUỘC trả về {{"title": tên trường, "description": mô tả của trường, "type": định dạng dữ liệu kiểu của trường, "value": [nội dung từng phần tử]}}
    - Trích xuất nội dung tương ứng với từng trường, khi nhiều trường có cùng kiểu dữ liệu "type" thì hãy sử dụng "description" để hiểu ngữ cảnh và tìm thông tin đúng, đảm bảo phân biệt chính xác.
        + Ví dụ: Tên của ứng viên có "type" là "name", tên của người giới thiệu cũng có "type" là "name" thì BẮT BUỘC PHẢI dựa vào "title" và "description", nếu không có "description" thì PHẢI dựa vào ngữ cảnh thông tin xung quanh để phân biệt và trích xuất đúng tên.
        + Làm tương tự với các "type" khác, ví dụ "phone", "email".
    - TUYỆT ĐỐI KHÔNG áp đặt, diễn giải hoặc suy luận thông tin từ văn bản gốc, mà vốn dĩ nó không có trong văn bản gốc.
    - Giữ nguyên chính tả và cách viết gốc từ văn bản OCR (trừ khi sai lỗi hiển nhiên như ký tự đặc biệt lỗi).
    - Với các trường thông tin là danh sách, BẮT BUỘC PHẢI trích xuất đầy đủ tất cả thông tin, không để thiếu thông tin nào.
    - Không được bỏ sót bất kỳ thông tin nào có trong đoạn văn OCR.
    - Trường thời gian BẮT BUỘC trả về dưới dạng chuỗi ngày/tháng/năm, CHỈ bao gồm các số và dấu gạch chéo "/" ngăn cách, TUYỆT ĐỐI KHÔNG chứa dấu ".", "-", khoảng trắng, hoặc các từ như "ngày", "tháng", "năm". (Ví dụ: tháng 4 2024 thì trả về 04/2024)
    - Trường thông tin dạng chuỗi sau khi trích xuất PHẢI được định dạng lại thành một câu văn hoàn chỉnh, liền mạch, không giữ nguyên các ký tự xuống dòng \n, tab \t, hay các ngắt dòng trình bày theo bố cục trong văn bản gốc (như trong CV). Mục tiêu là tạo ra một chuỗi có cấu trúc rõ ràng, dễ đọc và hợp lý về ngữ nghĩa.
    - Trường nào không có thông tin trong đoạn văn bản OCR thì để là rỗng "".
    - Trả về JSON đúng theo tiêu chuẩn RFC 8259 (JSON Interchange Format). Không sử dụng dấu nháy đơn, không có chú thích, không có dấu phẩy thừa. Tất cả khóa và chuỗi đều phải nằm trong dấu ngoặc kép (") (Ví dụ: {{Kết quả các trường trích xuất}}).

TEMPLATE DANH SÁCH CÁC TRƯỜNG CẦN BÓC TÁCH:
{LIST_FIELD}
 
NỘI DUNG ĐOẠN VĂN OCR:
{RESULT_OCR}

LƯU Ý:
- Sửa lỗi chính tả:
   + Định dạng email
   + Từ không có ý nghĩa do nhận diện OCR các icon
   + Từ viết sai chính tả, dấu câu do nhận diện sai trong quá trình OCR hoặc nội dung văn bản gốc sai chính tả.
- Tất cả các trường không trích xuất được thông tin thì sẽ để giá trị mặc định là chuỗi rỗng "".
"""


def extract_largest_dict(text):
    stack = []
    max_dict_str = ""
    max_len = 0
    start_idx = -1

    for i, char in enumerate(text):
        if char == "{":
            if start_idx == -1:
                start_idx = i
            stack.append(i)
        elif char == "}":
            if stack:
                start = stack.pop()
                if not stack:
                    current_dict_str = text[start_idx : i + 1]
                    current_len = i - start_idx + 1
                    if current_len > max_len:
                        max_len = current_len
                        max_dict_str = current_dict_str
                    start_idx = -1
    if max_dict_str:
        try:
            # Chuyển đổi chuỗi JSON thành từ điển Python
            dict_obj = json.loads(max_dict_str)
            flag = dict_obj
        except json.JSONDecodeError:
            flag = None
    else:
        flag = None

    # again:
    if flag == None:
        pos = text.rfind("}")
        if pos == -1:
            return None
        text = text[:pos] + "}}" + text[pos + 1 :]
        stack = []
        max_dict_str = ""
        max_len = 0
        start_idx = -1

        for i, char in enumerate(text):
            if char == "{":
                if start_idx == -1:
                    start_idx = i
                stack.append(i)
            elif char == "}":
                if stack:
                    start = stack.pop()
                    if not stack:
                        current_dict_str = text[start_idx : i + 1]
                        current_len = i - start_idx + 1
                        if current_len > max_len:
                            max_len = current_len
                            max_dict_str = current_dict_str
                        start_idx = -1
        if max_dict_str:
            try:
                # Chuyển đổi chuỗi JSON thành từ điển Python
                dict_obj = json.loads(max_dict_str)
                return dict_obj
            except json.JSONDecodeError:
                return None
        else:
            return None
    else:
        return flag


def _chat_with_images(
    images: List[Image.Image],  # List of PIL Image objects
    system_prompt: str,
    user_prompt: str,
    model: str = "gpt-4o-mini",
):
    images = [image.convert("RGB") for image in images]
    # Convert the images to base64
    base64_images = []
    for image in images:
        buffered = io.BytesIO()
        image.save(buffered, format="JPEG")
        base64_images.append(base64.b64encode(buffered.getvalue()).decode("utf-8"))
    content = []
    content.append({"type": "text", "text": user_prompt})
    for base64_image in base64_images:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"},
            }
        )
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ],
    )
    logging.info(
        f"Model: {model}, Token usage - Total: {response.usage.total_tokens}, Completion: {response.usage.completion_tokens}, Prompt: {response.usage.prompt_tokens}"
    )
    return response.choices[0].message.content


def gpt_ocr_page_table(
    image: Image.Image,
    system_prompt=DEFAULT_PARSE_IMAGE_SYSTEM_PROMT,
    user_prompt=USER_PARSE_IMAGE_PROMPT,
    model="gpt-4o-mini",
):
    # return _chat_with_images([image], system_prompt, user_prompt, model=model)

    retries = 0
    MAX_RETRIES = 5
    TIME_DELAY = 5

    while retries < MAX_RETRIES:
        try:
            result = _chat_with_images([image], system_prompt, user_prompt, model=model)
            return result
        except Exception as e:
            retries += 1
            time.sleep(TIME_DELAY)
            logging.warning(f"❌ Lỗi khi gọi Gemini: {e}. Thử lại {retries}/{MAX_RETRIES}...")
            if retries == MAX_RETRIES:
                logging.error("Đã thử tối đa số lần. STOP.")
                return ""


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
        return {}, 0, 0, 0, ""

    list_type_user = collect_types(field)
    list_key_avatar = find_personal_photos(field)
    list_key_dates, list_key_daterange = find_date_type(field)

    parent_dir = os.path.dirname(os.path.abspath(__file__))
    json_type_path = f"{parent_dir}/json_type.json"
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
        result_extract, tokens_in, tokens_out, time_llm, use_model = process_dynamic_field(text_string, field, json_type)
    elif use_model == "gemini":
        result_extract, tokens_in, tokens_out, time_llm, use_model = gemini_extract_field(text_string, field, json_type)

    replace_avatar_keys(result_extract, list_key_avatar, base64_avatars)
    replace_datetime(result_extract, list_key_dates, list_key_daterange)

    return result_extract, tokens_in, tokens_out, time_llm, use_model


def process_dynamic_field(text_ocr, json_field, json_type):
    s_time = time.time()
    prompt = PROMPT_EXTRACT_DYNAMIC_FIELD.format(
        RESULT_OCR=text_ocr, LIST_FIELD=json_field, LIST_TYPE=json_type
    )
    try:
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
        )
        token_usage = response.usage.total_tokens
        completion_tokens = response.usage.completion_tokens
        prompt_tokens = response.usage.prompt_tokens
        result = response.choices[0].message.content
        result = extract_largest_dict(result)
        logging.info(f"============= GPT EXTRACT =============\n{result}")
        time_gpt = round(time.time() - s_time, 2)

        return result, prompt_tokens, completion_tokens, time_gpt, "gpt"
    except Exception as e:
        logging.error(f"❌ ERROR call GPT: {e}")
        return {}, 0, 0, 0, ""


def extract_json_content(text):
    try:
        # Tìm kiếm phần giữa giữa ```json và ```
        match = re.search(r"```json\s*(.*?)\s*```", text, re.DOTALL)
        
        if match:
            result = match.group(1).strip()  # Trả về nội dung JSON (giữa 2 dấu ```json và ```)
            return result
        else:
            return ""
            
    except Exception as e:
        logging.error(f"❌ Lỗi khi xử lý response từ Gemini")
        return ""
    

def gemini_extract_field(text_ocr, json_field, json_type):
    s_time = time.time()
    prompt = PROMPT_EXTRACT_DYNAMIC_FIELD.format(
        RESULT_OCR=text_ocr, LIST_FIELD=json_field, LIST_TYPE=json_type
    )
    try:
        response = model_gemini.generate_content(
            prompt,
            generation_config={
                "temperature": 0.0,
                "top_p": 1.0,
                "top_k": 1,
            }
        )
        result = response.text
        result = extract_json_content(result)
        result = json.loads(result)
        logging.info(f"============= GEMINI EXTRACT =============\n{result}")
        token_in = response.usage_metadata.prompt_token_count
        token_out = response.usage_metadata.candidates_token_count
        time_gpt = round(time.time() - s_time, 2)

        return result, token_in, token_out, time_gpt, "gemini"
    
    except ResourceExhausted as e:
        if e.code == 429 or "quota" in str(e).lower():
            logging.warning("⚠️  Rate limit (429) bị vượt quá.")
            return "rate_limit", 0, 0, 0, ""

    except Exception as e1:
        logging.error(f"❌ Gemini lỗi, thử extract lại bằng GPT: {e1}")
        try:
            result_gpt, token_in, token_out, time_gpt, use_model = process_dynamic_field(text_ocr, json_field, json_type)
            return result_gpt, token_in, token_out, time_gpt, use_model
        except Exception as e2:
            logging.error(f"❌ ERROR call GPT: {e2}")
            return {}, 0, 0, 0, ""


def call_llm(text_ocr, json_field, base64_avatars, use_model):
    # list_json_field = split_field(json_field)

    # # Dùng ThreadPoolExecutor để xử lý song song các nhóm field
    # with ThreadPoolExecutor(max_workers=3) as executor:
    #     futures = [
    #         executor.submit(extract_single_field, field, text_ocr, base64_avatars, use_model)
    #         for field in list_json_field
    #     ]
    #     results = [future.result() for future in futures]

    # # Gộp kết quả
    # final_result = {}
    # total_tokens_in = 0
    # total_tokens_out = 0
    # total_time_llm = 0
    # use_gpt = 0
    # use_gemini = 0

    # for result_extract, tokens_in, tokens_out, time_llm in results:
    #     final_result.update(result_extract)
    #     total_tokens_in += tokens_in
    #     total_tokens_out += tokens_out
    #     total_time_llm = max(total_time_llm, time_llm)
    #     if use_model == "gemini": 
    #         use_gemini += 1
    #     elif use_model == "gpt":
    #         use_gpt += 1
    
    # use_model = "gpt" if use_gpt >= use_gemini else "gemini"

    # return final_result, total_tokens_in, total_tokens_out, total_time_llm, use_model

    list_type_user = collect_types(json_field)
    list_key_avatar = find_personal_photos(json_field)
    list_key_dates, list_key_daterange = find_date_type(json_field)

    json_type = []

    parent_dir = os.path.dirname(os.path.abspath(__file__))
    json_type_path = f"{parent_dir}/json_type.json"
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
        result_extract, tokens_in, tokens_out, time_llm, use_model = process_dynamic_field(text_ocr, json_field, json_type)
    elif use_model == "gemini":
        result_extract, tokens_in, tokens_out, time_llm, use_model = gemini_extract_field(text_ocr, json_field, json_type)

    try:
        replace_avatar_keys(result_extract, list_key_avatar, base64_avatars)
        replace_datetime(result_extract, list_key_dates, list_key_daterange)
    except Exception as e:
        logging.error(f"❌ ERROR extract: {e}")
        pass
    
    return result_extract, tokens_in, tokens_out, time_llm, use_model

