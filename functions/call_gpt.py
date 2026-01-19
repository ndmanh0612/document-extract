from PIL import Image, ImageDraw
from typing import List
from openai import OpenAI
from collections import OrderedDict
from dotenv import load_dotenv
from google import genai
from google.genai import types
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

load_dotenv()

openai_api_key = os.getenv("OPENAI_API_KEY")
client_openai = OpenAI(api_key=openai_api_key)
gemini_api_key = os.getenv("GEMINI_API_KEY")
client_gemini = genai.Client(api_key=gemini_api_key)

# Load các type custom
parent_dir = os.path.dirname(os.path.abspath(__file__))
json_type_path = os.path.join(parent_dir, "json_type.json")
with open(json_type_path, "r", encoding="utf-8") as f:
    CUSTOM_TYPES = json.load(f)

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

**BỐI CẢNH:**
- Các đoạn văn bản được trích xuất bằng OCR từ sơ yếu lý lịch và được duyệt theo thứ tự từ trên xuống dưới, trái sang phải.
- Văn bản được chia thành nhiều trang và được đánh dấu rõ ràng với định dạng: `Trang 1:`, `Trang 2:`, ...
- Một số trang có thể chia thành nhiều cột (ví dụ: 2 cột), do đó thứ tự đoạn văn có thể không phản ánh đúng thứ tự logic của văn bản thực tế.

-----

**NHIỆM VỤ CỦA BẠN:**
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
        
4. Trích xuất nội dung thông tin các trường và trả kết quả theo template:
    - TUYỆT ĐỐI KHÔNG áp đặt, diễn giải hoặc suy luận thông tin từ văn bản gốc, mà vốn dĩ nó không có trong văn bản gốc.
    - Giữ nguyên chính tả và cách viết gốc từ văn bản OCR (trừ khi sai lỗi hiển nhiên như ký tự đặc biệt lỗi).
    - Không được bỏ sót bất kỳ thông tin nào có trong đoạn văn OCR.
    - Trường thời gian BẮT BUỘC trả về dưới dạng chuỗi ngày/tháng/năm, CHỈ bao gồm các số và dấu gạch chéo "/" ngăn cách, TUYỆT ĐỐI KHÔNG chứa dấu ".", "-", khoảng trắng, hoặc các từ như "ngày", "tháng", "năm". (Ví dụ: tháng 4 2024 thì trả về 04/2024)
    - Trường thông tin dạng chuỗi sau khi trích xuất PHẢI được định dạng lại thành một câu văn hoàn chỉnh, liền mạch, không giữ nguyên các ký tự xuống dòng \n, tab \t, hay các ngắt dòng trình bày theo bố cục trong văn bản gốc (như trong CV). Mục tiêu là tạo ra một chuỗi có cấu trúc rõ ràng, dễ đọc và hợp lý về ngữ nghĩa.
    - Trường nào không có thông tin trong đoạn văn bản OCR thì để là rỗng "".

----- 

LƯU Ý:
- Sửa lỗi chính tả:
   + Định dạng email
   + Từ không có ý nghĩa do nhận diện OCR các icon
   + Từ viết sai chính tả, dấu câu do nhận diện sai trong quá trình OCR hoặc nội dung văn bản gốc sai chính tả.
- Tất cả các trường không trích xuất được thông tin thì sẽ để giá trị mặc định là chuỗi rỗng "".

-----

NỘI DUNG ĐOẠN VĂN OCR:
{result_ocr}
"""


def _pil_to_base64_jpeg(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=95)
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


def chat_image_ocr(
    images: List[Image.Image],
    system_prompt: str,
    user_prompt: str,
    provider: str = "gpt",  # "gpt" | "gemini"
    model: str | None = None,
) -> str:
    """
    Send images to LLM (GPT or Gemini) for OCR
    """

    assert provider in ["gpt", "gemini"], "provider must be 'gpt' or 'gemini'"

    images = [img.convert("RGB") for img in images]

    # ================= GPT =================
    if provider == "gpt":
        model = model or "gpt-4o-mini"

        content = [{"type": "text", "text": user_prompt}]
        for img in images:
            b64 = _pil_to_base64_jpeg(img)
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                }
            )

        response = client_openai.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": content},
            ],
            temperature=0.0,
        )

        logging.info(
            f"[GPT OCR] model={model} | total={response.usage.total_tokens} | "
            f"prompt={response.usage.prompt_tokens} | completion={response.usage.completion_tokens}"
        )

        return response.choices[0].message.content.strip()

    # ================= GEMINI =================
    else:
        model = model or "gemini-2.5-flash"

        parts = []

        # system prompt
        if system_prompt:
            parts.append(types.Part(text=system_prompt))

        # images
        for img in images:
            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=95)
            parts.append(
                types.Part(
                    inline_data=types.Blob(
                        data=buffer.getvalue(),
                        mime_type="image/jpeg",
                    )
                )
            )

        # user prompt
        parts.append(types.Part(text=user_prompt))

        response = client_gemini.models.generate_content(
            model=model,
            contents=parts,
            config=types.GenerateContentConfig(
                temperature=0.0,
            ),
        )

        logging.info(f"[GEMINI OCR] model={model}")

        return response.text.strip() if response.text else ""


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
            result = chat_image_ocr([image], system_prompt, user_prompt, provider="gpt")
            return result
        except Exception as e:
            retries += 1
            time.sleep(TIME_DELAY)
            logging.warning(
                f"❌ Lỗi khi gọi Gemini: {e}. Thử lại {retries}/{MAX_RETRIES}..."
            )
            if retries == MAX_RETRIES:
                logging.error("Đã thử tối đa số lần. STOP.")
                return ""


def gemini_extract_field(model, text_ocr, response_schema, image_pil=None):
    s_time = time.time()
    prompt = PROMPT_EXTRACT_DYNAMIC_FIELD.format(result_ocr=text_ocr)
    try:
        contents = []
        contents.append({"text": prompt})

        if image_pil is not None:
            buf = io.BytesIO()
            image_pil.save(buf, format="PNG")
            img_bytes = buf.getvalue()
            contents.append(
                {
                    "inline_data": {
                        "mime_type": "image/png",
                        "data": img_bytes,
                    }
                }
            )

        response = client_gemini.models.generate_content(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                temperature=0.0,
                response_mime_type="application/json",
                response_json_schema=response_schema,
            ),
        )
        result = response.text
        result = json.loads(result)
        logging.info(f"============= GEMINI EXTRACT =============\n{result}")
        token_in = response.usage_metadata.prompt_token_count
        token_out = response.usage_metadata.candidates_token_count
        time_gpt = round(time.time() - s_time, 2)

        return result, token_in, token_out, time_gpt, "gemini"

    except Exception as e1:
        logging.error(f"🔄 Gemini-2.5-flash lỗi, thử lại bằng gemini-2.0-flash: {e1}")
        try:
            result_gpt, token_in, token_out, time_gpt, use_model = gemini_extract_field(
                "gemini-2.0-flash", text_ocr, response_schema, image_pil
            )
            return result_gpt, token_in, token_out, time_gpt, use_model
        except Exception as e2:
            logging.error(f"❌ ERROR call gemini-2.0-flash: {e2}")
            return {}, 0, 0, 0, "gemini"


def _deep_copy(obj):
    return json.loads(json.dumps(obj))


def _is_schema_like(obj: dict) -> bool:
    """
    Kiểm tra nhanh xem obj có 'trông như' một JSON Schema hay không.
    (có "type" hoặc "properties" hoặc "items")
    """
    if not isinstance(obj, dict):
        return False
    return any(k in obj for k in ("type", "properties", "items"))


def _normalize_items_field(items_def, add_required=True):
    """
    Chuyển items_def thành một JSON Schema hợp lệ cho items.
    Nếu items_def là một map-of-fields (ví dụ { "link_url": {...} }) thì
    convert thành { "type":"object", "properties": {...}, "required": [...] }.
    Nếu items_def đã là 1 schema-like, normalize đệ quy.
    """
    if items_def is None:
        return {"type": "string"}

    # Nếu là custom type thì expand ngay
    if isinstance(items_def, dict):
        t = items_def.get("type")
        if t in CUSTOM_TYPES:
            return convert_field_to_schema_gemini(items_def)

    # Nếu items_def không phải schema-like -> coi là map-of-fields
    if not _is_schema_like(items_def):
        props = {}
        for k, v in items_def.items():
            props[k] = convert_field_to_schema_gemini(v)
        schema = {"type": "object", "properties": props}
        if add_required:
            schema["required"] = list(props.keys())
        return schema

    # Nếu items_def là schema-like, normalize đệ quy
    if isinstance(items_def, dict):
        # nếu items_def có "type":"object" và "properties", ensure convert các properties
        if items_def.get("type") == "object" and isinstance(
            items_def.get("properties"), dict
        ):
            props = {}
            for k, v in items_def["properties"].items():
                props[k] = convert_field_to_schema_gemini(v)
            items_def["properties"] = props
            if add_required:
                items_def["required"] = list(props.keys())
            return items_def
        # nếu items_def có "type":"array", normalize items bên trong
        if items_def.get("type") == "array":
            inner = items_def.get("items")
            items_def["items"] = _normalize_items_field(inner, add_required)
            # clean any "item" key to standardize
            items_def.pop("item", None)
            return items_def
        # nếu items_def là scalar schema (string/number/...), trả lại thôi
        return items_def

    return {"type": "string"}


def _ensure_required_for_object(schema: dict, add_required=True):
    """
    Nếu schema là object và có properties, đảm bảo thêm trường 'required' = list(properties.keys()).
    Áp dụng đệ quy cho nested objects/arrays. Trả về deep copy mới.
    """
    schema = _deep_copy(schema)

    if not isinstance(schema, dict):
        return schema

    if schema.get("type") == "object":
        props = schema.get("properties", {})
        normalized_props = {}
        for k, v in props.items():
            normalized_props[k] = convert_field_to_schema_gemini(v)
        schema["properties"] = normalized_props
        if add_required:
            schema["required"] = list(normalized_props.keys())

        # apply recursion: nếu child là object/array, ensure inside
        for k, v in schema["properties"].items():
            if isinstance(v, dict) and v.get("type") == "object":
                schema["properties"][k] = _ensure_required_for_object(v, add_required)
            elif isinstance(v, dict) and v.get("type") == "array":
                # normalize items of array
                inner = v.get("items")
                v["items"] = _normalize_items_field(inner, add_required)
                v.pop("item", None)
                if isinstance(v["items"], dict) and v["items"].get("type") == "object":
                    v["items"] = _ensure_required_for_object(v["items"], add_required)
                schema["properties"][k] = v

    elif schema.get("type") == "array":
        inner = schema.get("items")
        schema["items"] = _normalize_items_field(inner, add_required)
        schema.pop("item", None)
        if (
            isinstance(schema["items"], dict)
            and schema["items"].get("type") == "object"
        ):
            schema["items"] = _ensure_required_for_object(schema["items"], add_required)

    return schema


def convert_field_to_schema_gemini(field: dict):
    """
    Convert một field động sang JSON Schema Gemini (recursive, normalized).
    Hỗ trợ:
      - field["type"] có thể là custom type defined in CUSTOM_TYPES
      - field["type"] có thể là "object" (với properties), hoặc "array" (với items)
      - nếu field không có type, mặc định "string"
    """
    if not isinstance(field, dict):
        return {"type": "string", "description": ""}

    field_type = field.get("type", "string")
    description = field.get("description", "")

    # Custom type -> expand từ CUSTOM_TYPES + merge description
    if field_type in CUSTOM_TYPES:
        base_schema = _deep_copy(CUSTOM_TYPES[field_type])
        user_description = field.get("description", "")

        # Gộp mô tả CUSTOM_TYPE + mô tả user
        if user_description:
            # Nếu CUSTOM_TYPES có description -> append
            if "description" in base_schema:
                base_schema["description"] = (
                    base_schema["description"].rstrip() + " " + user_description.strip()
                )
            else:
                # CUSTOM_TYPES không có description -> lấy của user
                base_schema["description"] = user_description
        # Nếu user không định nghĩa description -> giữ nguyên

        # Chuẩn hóa object/array bên trong nếu có
        base_schema = _ensure_required_for_object(base_schema, add_required=True)
        return base_schema

    # User khai báo object
    if field_type == "object":
        props_schema = {}
        for key, sub in field.get("properties", {}).items():
            props_schema[key] = convert_field_to_schema_gemini(sub)
        schema = {
            "type": "object",
            "description": description,
            "properties": props_schema,
        }
        schema = _ensure_required_for_object(schema, add_required=True)
        return schema

    # User khai báo array
    if field_type == "array":
        item_def = field.get("items") or {"type": "string"}
        item_schema = _normalize_items_field(item_def, add_required=True)
        schema = {"type": "array", "description": description, "items": item_schema}
        return schema

    # Các kiểu cơ bản: string, number, boolean, integer
    if field_type in ("string", "number", "integer", "boolean"):
        return {"type": field_type, "description": description}

    # Fallback: coi như string
    return {"type": "string", "description": description}


def process_field_extract(json_field: dict):
    """
    Nhận JSON field user định nghĩa và convert sang JSON Schema Gemini chuẩn.
    Trả về schema chuẩn:
      {
        "type":"object",
        "properties": {...},
        "required": [...]
      }
    """
    properties = {}
    for key, field in json_field.items():
        properties[key] = convert_field_to_schema_gemini(field)

    response_schema = {
        "type": "object",
        "properties": properties,
        "required": list(properties.keys()),
    }

    response_schema = _ensure_required_for_object(response_schema, add_required=True)
    return response_schema


def find_personal_photos(json_field: dict):
    """
    Tìm tất cả field có type == "personal_photo" trong cấu trúc json_field mà user cung cấp.
    Trả về list các đường dẫn (dot paths) đến các field đó.
    Ví dụ: ["thong_tin_chung.personal_photo", "thong_tin_gia_dinh[].photo"]
    Ghi chú:
      - Dò đệ quy qua keys: 'properties', 'items' (hỗ trợ cả arr/object)
    """
    paths = []

    def _search(node, path):
        """
        node  : dict hoặc list
        path  : list các đoạn path (ví dụ ["hoat_dong", "[]", "avatar_study"])
        """

        # Trường hợp node là dict
        if isinstance(node, dict):

            # Nếu node tự nó có type → check ngay (là 1 field)
            node_type = node.get("type")

            if node_type == "personal_photo":
                # Ghép path thành chuỗi
                paths.append(".".join(path))
                # Không return — vẫn tiếp tục vì có thể nested thêm (hiếm nhưng an toàn)

            # Nếu là object → duyệt properties
            if node_type == "object" and "properties" in node:
                for key, sub in node["properties"].items():
                    _search(sub, path + [key])
                return

            # Nếu là array → duyệt items
            if node_type == "array" and "items" in node:
                _search(node["items"], path + ["[]"])
                return

            # Nếu user viết dạng map-of-fields (không có type / properties)
            # Ví dụ root: { "thong_tin_chung": {...}, "hoat_dong": {...} }
            if "type" not in node and "properties" not in node and "items" not in node:
                for key, sub in node.items():
                    _search(sub, path + [key])
                return

            return

        # Nếu node là list → duyệt từng item
        if isinstance(node, list):
            for item in node:
                _search(item, path + ["[]"])
            return

    # Bắt đầu từ root (map-of-fields) → duyệt theo key
    for key, value in json_field.items():
        _search(value, [key])

    return paths


def replace_avatar_keys(result_extract, path_avatars, base64_avatars):
    """
    Duyệt result_extract theo danh sách path (dot-path)
    và thay thế giá trị tại field đó bằng base64_avatars tương ứng.

    path_avatars: ["thong_tin_chung.avatar_candidate", "avatar"]
    base64_avatars: ["xxx1...", "xxx2..."]
    """

    def _set_on_obj(obj, parts, value):
        """
        Recursive setter.
        - If current part == "[]": operate on lists (iterate or create)
        - If last part: assign value
        - When encountering missing keys/lists, try to create sensible structure.
        """
        if not parts:
            return

        key = parts[0]

        if key == "[]":
            if isinstance(obj, list):
                if len(parts) == 1:
                    for idx in range(len(obj)):
                        obj[idx] = value
                else:
                    for idx in range(len(obj)):
                        _set_on_obj(obj[idx], parts[1:], value)
            else:
                if len(parts) == 1:
                    return
                else:
                    new_elem = {}
                    _set_on_obj(new_elem, parts[1:], value)
                    return
            return

        if isinstance(obj, dict):
            if len(parts) == 1:
                obj[key] = value
                return
            next_part = parts[1]
            if next_part == "[]":
                if key not in obj or not isinstance(obj[key], list):
                    obj[key] = []
                _set_on_obj(obj[key], parts[1:], value)
                return
            else:
                if key not in obj or not isinstance(obj[key], dict):
                    obj[key] = {}
                _set_on_obj(obj[key], parts[1:], value)
                return

        if isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict):
                    _set_on_obj(item, parts, value)
            return

        return

    if not path_avatars:
        return result_extract

    for path in path_avatars:
        parts = path.split(".")
        val = base64_avatars
        _set_on_obj(result_extract, parts, val)

    return result_extract


def call_llm(text_ocr, json_field, base64_avatars, use_model, image_pil=None):
    result_extract, tokens_in, tokens_out, time_llm, use_model = {}, 0, 0, 0, use_model
    try:
        path_dates, path_dateranges = find_date_type(json_field)
        path_avatars = find_personal_photos(json_field)
        response_schema = process_field_extract(json_field)

        # if use_model == "gpt":
        #     result_extract, tokens_in, tokens_out, time_llm, use_model = process_dynamic_field(text_ocr, json_field, json_type)
        # elif use_model == "gemini":
        #     result_extract, tokens_in, tokens_out, time_llm, use_model = gemini_extract_field(text_ocr, json_field, json_type)

        result_extract, tokens_in, tokens_out, time_llm, use_model = (
            gemini_extract_field(
                "gemini-2.5-flash", text_ocr, response_schema, image_pil
            )
        )
        replace_avatar_keys(result_extract, path_avatars, base64_avatars)
        replace_datetime(result_extract, path_dates, path_dateranges)
    except Exception as e:
        logging.error(f"❌ ERROR post_process: {e}")

    return result_extract, tokens_in, tokens_out, time_llm, use_model
