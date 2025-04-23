from PIL import Image, ImageDraw
from typing import List
from openai import OpenAI
from collections import OrderedDict
from dotenv import load_dotenv
import concurrent.futures
import base64
import json
import logging
import time
import os
import io

load_dotenv()

api_key = os.getenv('OPENAI_API_KEY')
client = OpenAI(api_key=api_key)

from datetime import datetime
from dateutil import parser

def parse_flexible_date(date_str):
    date_str = date_str.strip().replace(',', '').replace('_', ' ')
    for sep in ['.', '-', '/', ' ']:
        date_str = date_str.replace(sep, ' ')

    parts = date_str.split()
    parts = [p for p in parts if p]  # loại bỏ phần rỗng

    try:
        # Trường hợp chỉ có 1 phần: giả định là năm
        if len(parts) == 1 and parts[0].isdigit():
            year = int(parts[0])
            return datetime(year, 1, 1)

        # Trường hợp có 2 phần: tháng và năm
        if len(parts) == 2:
            p1, p2 = int(parts[0]), int(parts[1])
            if p1 > 12:
                return datetime(p1, p2, 1)  # YYYY MM
            elif p2 > 12:
                return datetime(p2, p1, 1)  # MM YYYY
            else:
                return datetime(p2, p1, 1)  # Ưu tiên MM YYYY nếu không rõ

        # Trường hợp 3 phần trở lên: dùng parser
        if len(parts) >= 3:
            dt = parser.parse(' '.join(parts), dayfirst=True)
            return dt

    except Exception as e:
        print(f"Không thể parse ngày: {date_str} - Lỗi: {e}")
        return None

# Hàm định dạng lại đầu ra thành dd/mm/yyyy
def format_date_ddmmyyyy(dt):
    return dt.strftime("%d/%m/%Y") if dt else ""

DEFAULT_PARSE_IMAGE_SYSTEM_PROMT = r"""You are an AI assistant that processes images. Your task is to transcribe the content from the image into markdown format.

1. Do not use any '#' for a), b), c),... etc or 1), 2), 3),...etc
2. If you encounter a equation, notice the following rules:
    - The equation can be on multiple lines, detect all the lines of the equation.
- Convert the method in the image into a single latex block with all expressions inside a pair of dollar signs ($$). Try to get both legs before and after the equal sign(=) (i.e. $$ \text{Gross bonus amount} = \text{Bonus} \times \left(100 - \frac{\text{Date of absent in a year}}{22 \times 12}\right) $$)
3. Only respond with the markdown content, without any additional explanation or description.
4. Don't annotate ```markdown  in the response
"""


USER_PARSE_IMAGE_PROMPT = "Transcribe the content from the image into markdown format."


PROMPT_PARSER_CHUNG = """Bạn là một chuyên gia trong việc phân tích thông tin từ văn bản OCR của sơ yếu lý lịch ứng viên.

**Bối cảnh:**
- Các đoạn văn bản được trích xuất bằng OCR từ sơ yếu lý lịch và được duyệt theo thứ tự từ trên xuống dưới, trái sang phải.
- Văn bản được chia thành nhiều trang và được đánh dấu rõ ràng với định dạng: `Trang 1:`, `Trang 2:`, ...
- Một số trang có thể chia thành nhiều cột (ví dụ: 2 cột), do đó thứ tự đoạn văn có thể không phản ánh đúng thứ tự logic của văn bản thực tế.

**Nhiệm vụ của bạn:**
1. Xác định cấu trúc logic của văn bản:
  - Nếu một đoạn văn không liên quan đến nội dung liền trước, hãy xem xét khả năng nó thuộc một cột khác và xử lý lại theo thứ tự hợp lý.
2. Phân biệt rõ ràng các trường thông tin có thể gây nhầm lẫn:
  - **Số điện thoại**:
    + Thường bắt đầu bằng các đầu số di động như 03x, 05x, 07x, 08x, 09x hoặc định dạng quốc tế +[mã quốc gia][số điện thoại]
    + Gồm 10 chữ số (với định dạng Việt Nam), hoặc có thể có khoảng trắng, dấu gạch ngang (-), hoặc ký tự lỗi khi OCR.
    + Thường xuất hiện gần các thông tin cá nhân như: Địa chỉ, Email, Ngày sinh.
    + Có thể nằm cạnh icon hình điện thoại hoặc biểu tượng đặc trưng khi scan.
  
  - **Căn cước công dân / Chứng minh thư / Hộ chiếu**:
    + Là một dãy số có từ 9 đến 12 chữ số.
    + Thường đi kèm với các từ khóa như: `Số CMND`, `CMND`, `Số CCCD`, `CCCD`, `Căn cước công dân`, `Số hộ chiếu`, `Passport`, `Giấy tờ tùy thân`, hoặc các nhãn rõ ràng khác.
    + Ít khi nằm gần các thông tin như địa chỉ, email hoặc số điện thoại.
    + Thường đi kèm thông tin ngày cấp, nơi cấp, đôi khi có định dạng `Số: XXXXXXXX`, `Số CCCD: XXXXXXXXXX`.
    
  👉 Nếu một chuỗi số có thể là cả số điện thoại hoặc căn cước, hãy ưu tiên lựa chọn dựa trên:
    - Ngữ cảnh xung quanh.
    - Từ khóa hoặc nhãn trực tiếp đi kèm.
    - Vị trí trong bố cục: nếu nằm ở phần đầu trang, gần tên, ngày sinh → nhiều khả năng là số CCCD. Nếu nằm ở phần thông tin liên hệ → có thể là số điện thoại.

3. Xác định rõ các **tiêu đề mục** (heading) trong sơ yếu lý lịch để phân đoạn văn bản đúng ngữ cảnh:
  - Các tiêu đề có thể viết in hoa hoặc thường, đôi khi đi kèm số thứ tự hoặc dấu phân cách.
  - Ví dụ: "KINH NGHIỆM LÀM VIỆC", "WORK EXPERIENCE", "HỌC VẤN", "EDUCATION", "SKILLS", "KỸ NĂNG", "THÔNG TIN LIÊN HỆ", "OBJECTIVE", "SUMMARY", "PROJECT", "CERTIFICATES", v.v.
    
4. Trích xuất thông tin:
  - Không được bỏ sót bất kỳ thông tin nào có trong đoạn văn OCR.
  - TUYỆT ĐỐI KHÔNG áp đặt, diễn giải hoặc suy diễn thông tin không có trong văn bản gốc, kể cả nếu bạn đoán được ý định.
  - Giữ nguyên chính tả và cách viết gốc từ OCR (trừ khi sai lỗi hiển nhiên như ký tự đặc biệt lỗi).
  - Chấp nhận các từ khóa tiếng Anh như: `SKILLS`, `OBJECTIVE`, `CERTIFICATES`, `HOBBIES`, `STRENGTHS`, `AWARDS`, `ACTIVITIES`, `INTERESTS`... để trích xuất thông tin.
  - Trích xuất đầy đủ và chính xác phần **giới thiệu bản thân** vào trường `gioi_thieu`:
    + Bao gồm các nhóm thông tin nếu có: mục tiêu nghề nghiệp (Objective), kỹ năng (Skills), sở thích cá nhân (Hobbies), điểm mạnh (Strengths), điểm yếu (Weaknesses), thành tích (Awards), chứng chỉ (Certificate), hoạt động ngoại khóa (Activities), năng lực mềm.
    + TUYỆT ĐỐI KHÔNG trích xuất **kinh nghiệm làm việc / work exprience / học vấn / education ** vào trường `gioi_thieu`.
    + Nếu không tìm thấy trường nào trong văn bản OCR thì bỏ qua trường đó, KHÔNG được thêm thông tin dựa trên suy luận, còn nếu có thông tin về trường đó trong văn bản OCR thì BẮT BUỘC phải thêm vào phần `gioi_thieu`
  
5. Trả về kết quả dưới dạng JSON, luôn bao gồm đầy đủ các trường sau:

Thông tin chung của ứng viên:
 - Họ và tên (string): Họ và tên của ứng viên.
 - Ngày sinh (string): Ngày tháng năm sinh của ứng viên (nếu có).
 - Giới tính (string): Giới tính của ứng viên (nếu có).
 - Nơi sinh (string): Nơi sinh của ứng viên (nếu có).
 - Nguyên quán (string): Quê quán của ứng viên (nếu có).
 - Căn cước (string): Số giấy tờ tùy thân (chứng minh thư, căn cước, hộ chiếu) (nếu có).
 - Ngày cấp (string): Ngày cấp của giấy tờ tùy thân (nếu có).
 - Nơi cấp (string): Nơi cấp giấy tờ tùy thân (nếu có).
 - Tình trạng hôn nhân (string): Độc thân, Kết hôn, Ly hôn (nếu có).
 - Quốc tịch (string): Quốc tịch của ứng viên (nếu có).
 - Dân tộc (string): Dân tộc của ứng viên (nếu có).
 - Tôn giáo (string): Tôn giáo của ứng viên (nếu có).
 - Chiều cao (string): Chiều cao của ứng viên, đơn vị xăng-ti-mét (nếu có).
 - Cân nặng (string): Cân nặng của ứng viên, đơn vị ki-lô-gram (nếu có).
 - Nghĩa vụ quân sự (string): Đã đi, Chưa đi, Không phải đi (nếu có)
 - Mức lương mong muốn (string): Mức lương mong muốn của ứng viên khi ứng tuyển công việc (nếu có).
 - Nơi làm việc (string): Địa điểm làm việc mong muốn của ứng viên khi làm việc (nếu có).
 - Ngày nộp hồ sơ (string): Ngày nộp đơn xin việc (nếu có).
 - Giới thiệu bản thân (string): Đoạn thông tin giới thiệu bản thân, gồm các nhóm thông tin được định nghĩa ở trên.
 
NỘI DUNG ĐOẠN VĂN OCR:
{RESULT_OCR}

LƯU Ý:
 - Sửa lỗi chính tả (nếu có): định dạng email.
 - Tất cả các trường không trích xuất được thông tin thì sẽ để giá trị mặc định là chuỗi rỗng.

ĐỊNH DẠNG TRẢ VỀ NHƯ SAU:
```
{{
  "thong_tin_chung": {{
    "ho_ten": "",
    "ngay_sinh": "",
    "gioi_tinh": "",
    "noi_sinh": "",
    "nguyen_quan": "",
    "can_cuoc": "",
    "ngay_cap": "",
    "noi_cap": "",
    "hon_nhan": "",
    "quoc_tich": "",
    "dan_toc": "",
    "ton_giao": "",
    "chieu_cao": "",
    "can_nang": "",
    "NVQS": "",
    "muc_luong_mong_muon": "",
    "noi_lam_viec": "",
    "ngay_nop_ho_so": "",
    "gioi_thieu": "",
  }}
}}
```
"""


PROMPT_PARSER_LIEN_HE = """Bạn là một chuyên gia trong việc phân tích thông tin từ văn bản OCR của sơ yếu lý lịch ứng viên.

**Bối cảnh:**
- Các đoạn văn bản được trích xuất bằng OCR từ sơ yếu lý lịch và được duyệt theo thứ tự từ trên xuống dưới, trái sang phải.
- Văn bản được chia thành nhiều trang và được đánh dấu rõ ràng với định dạng: `Trang 1:`, `Trang 2:`, ...
- Một số trang có thể chia thành nhiều cột (ví dụ: 2 cột), do đó thứ tự đoạn văn có thể không phản ánh đúng thứ tự logic của văn bản thực tế.

**Nhiệm vụ của bạn:**
1. Xác định cấu trúc logic của văn bản:
  - Nếu một đoạn văn không liên quan đến nội dung liền trước, hãy xem xét khả năng nó thuộc một cột khác và xử lý lại theo thứ tự hợp lý.
2. Phân biệt rõ ràng các trường thông tin có thể gây nhầm lẫn:
  - **Số điện thoại**:
    + Thường bắt đầu bằng các đầu số di động như 03x, 05x, 07x, 08x, 09x hoặc định dạng quốc tế +[mã quốc gia][số điện thoại]
    + Gồm 10 chữ số (với định dạng Việt Nam), hoặc có thể có khoảng trắng, dấu gạch ngang (-), hoặc ký tự lỗi khi OCR.
    + Thường xuất hiện gần các thông tin cá nhân như: Địa chỉ, Email, Ngày sinh.
    + Có thể nằm cạnh icon hình điện thoại hoặc biểu tượng đặc trưng khi scan.
  
  - **Căn cước công dân / Chứng minh thư / Hộ chiếu**:
    + Là một dãy số có từ 9 đến 12 chữ số.
    + Thường đi kèm với các từ khóa như: `Số CMND`, `CMND`, `Số CCCD`, `CCCD`, `Căn cước công dân`, `Số hộ chiếu`, `Passport`, `Giấy tờ tùy thân`, hoặc các nhãn rõ ràng khác.
    + Ít khi nằm gần các thông tin như địa chỉ, email hoặc số điện thoại.
    + Thường đi kèm thông tin ngày cấp, nơi cấp, đôi khi có định dạng `Số: XXXXXXXX`, `Số CCCD: XXXXXXXXXX`.
    
  👉 Nếu một chuỗi số có thể là cả số điện thoại hoặc căn cước, hãy ưu tiên lựa chọn dựa trên:
    - Ngữ cảnh xung quanh.
    - Từ khóa hoặc nhãn trực tiếp đi kèm.
    - Vị trí trong bố cục: nếu nằm ở phần đầu trang, gần tên, ngày sinh → nhiều khả năng là số CCCD. Nếu nằm ở phần thông tin liên hệ → có thể là số điện thoại. 
    
  - **Ngày đi làm dự kiến:**
    **Chỉ trích xuất nếu ngày/tháng/năm đó đi kèm các từ khóa như:**
      + `Ngày đi làm dự kiến`
      + `Thời gian bắt đầu làm việc`
      + `Expected start date`, `Available from`, `Starting from`, `Can start from`
    Nếu không có từ khóa rõ ràng đi kèm, **KHÔNG được trích xuất vào trường "ngày đi làm dự kiến"**, kể cả nếu bạn thấy đó là ngày gần hiện tại.

  - **Địa chỉ chỗ ở và thường trú:**
    + Nếu văn bản có chứa từ khóa như `Thường trú`, `Địa chỉ thường trú`, thì trích vào trường `"thuong_tru"`
    + Nếu văn bản có từ khóa như `Chỗ ở hiện nay`, `Địa chỉ hiện tại`, `Nơi ở hiện tại`, thì trích vào `"cho_o_hien_nay"`
    + Nếu không có nhãn rõ ràng, **ưu tiên gán vào `"cho_o_hien_nay"`** vì phần lớn ứng viên chỉ ghi địa chỉ hiện tại.
  
3. Trích xuất thông tin:
  - Không được bỏ sót bất kỳ thông tin nào có trong đoạn văn OCR.
  - TUYỆT ĐỐI KHÔNG áp đặt, diễn giải hoặc suy diễn thông tin không có trong văn bản gốc, kể cả nếu bạn đoán được ý định.
  - Giữ nguyên chính tả và cách viết gốc từ OCR (trừ khi sai lỗi hiển nhiên như ký tự đặc biệt lỗi).
  - Chấp nhận các từ khóa tiếng Anh như: `SKILLS`, `EDUCATION`, `OBJECTIVE`, `CERTIFICATES`, `HOBBIES`, `STRENGTHS`, `AWARDS`,... để trích xuất thông tin.
4. Trả về kết quả dưới dạng JSON, luôn bao gồm đầy đủ các trường sau:

Thông tin liên hệ của ứng viên (không phải của người tham chiếu, tham khảo):
 - Điện thoại: Số điện thoại liên hệ của ứng viên.
 - Email: Địa chỉ email của ứng viên.
 - Ngày đi làm dự kiến: Ngày ứng viên dự kiến bắt đầu công việc (nếu có).
 - Thường trú: Địa chỉ thường trú của ứng viên (nếu có)
 - Chỗ ở hiện nay: Địa chỉ nơi ở hiện tại của ứng viên (nếu có).
 
NỘI DUNG ĐOẠN VĂN OCR:
{RESULT_OCR}

LƯU Ý:
 - Sửa lỗi chính tả: viết hoa đúng quy tắc, định dạng email, địa chỉ, số điện thoại, v.v.
 - Tất cả các trường không trích xuất được thông tin thì sẽ để giá trị mặc định là chuỗi rỗng.

ĐỊNH DẠNG TRẢ VỀ NHƯ SAU:
```
{{
  "thong_tin_lien_he": {{
    "dien_thoai": "",
    "email": "",
    "ngay_di_lam_du_kien": "",
    "thuong_tru": "",
    "cho_o_hien_nay": "",
  }}
}}
```
"""


PROMPT_PARSER_GIA_DINH = """Bạn là một chuyên gia trong việc phân tích thông tin từ văn bản OCR của sơ yếu lý lịch ứng viên.

**Bối cảnh:**
- Các đoạn văn bản được trích xuất bằng OCR từ sơ yếu lý lịch và được duyệt theo thứ tự từ trên xuống dưới, trái sang phải.
- Văn bản được chia thành nhiều trang và được đánh dấu rõ ràng với định dạng: `Trang 1:`, `Trang 2:`, ...
- Một số trang có thể chia thành nhiều cột (ví dụ: 2 cột), do đó thứ tự đoạn văn có thể không phản ánh đúng thứ tự logic của văn bản thực tế.

**Nhiệm vụ của bạn:**
1. Xác định cấu trúc logic của văn bản:
  - Nếu một đoạn văn không liên quan đến nội dung liền trước, hãy xem xét khả năng nó thuộc một cột khác và xử lý lại theo thứ tự hợp lý.
2. Phân tích thông tin về gia đình của ứng viên:
  - Mỗi người thân nên có đủ các trường: mối quan hệ, họ tên, ngày sinh, nghề nghiệp, điện thoại, địa chỉ.
  - Ưu tiên thông tin được gắn nhãn rõ ràng hoặc theo cấu trúc bảng/khối.
  - Trường ngày sinh nên có định dạng ngày/tháng/năm, loại trừ các mốc thời gian không liên quan (ví dụ thời gian học tập, làm việc).
  - Trường nghề nghiệp nên là cụm từ mô tả công việc, chức vụ, hoặc cơ quan công tác.
  - Trường mối quan hệ cần được chuẩn hóa từ các từ như: "Cha", "Bố" → "Bố", "Mẹ", "Anh", "Chị", "Vợ", "Chồng", "Con", v.v.
  - Trường số điện thoại có thể có khoảng trắng, dấu gạch, hoặc định dạng lỗi OCR.
  - Địa chỉ là cụm từ có thể bao gồm tên đường, phường/xã, quận/huyện, tỉnh/thành hoặc các cụm từ đặc trưng như "số nhà", "xóm", "ấp", "khu phố", v.v.
  
3. Trích xuất thông tin:
  - Không được bỏ sót bất kỳ thông tin nào có trong đoạn văn OCR.
  - TUYỆT ĐỐI KHÔNG áp đặt, diễn giải hoặc suy diễn thông tin không có trong văn bản gốc, kể cả nếu bạn đoán được ý định.
  - Giữ nguyên chính tả và cách viết gốc từ OCR (trừ khi sai lỗi hiển nhiên như ký tự đặc biệt lỗi).
  - Nếu không tìm thấy thông tin nào thì không tạo phần tử rỗng, chỉ trả về danh sách `[]` nếu không có dữ liệu nào về gia đình.

4. Trả về kết quả dưới dạng JSON, luôn bao gồm đầy đủ định dạng sau:

Thông tin gia đình của ứng viên: danh sách người thân trong gia đình của ứng viên với các trường thông tin:
 - Mối quan hệ: Quan hệ với ứng viên (Bố, Mẹ, Anh, Chị, Vợ, Chồng, Con…).
 - Họ và tên: Họ và tên đầy đủ của người thân.
 - Ngày sinh: Ngày tháng năm sinh của người thân.
 - Nghề nghiệp: Nghề nghiệp hiện tại của người thân.
 - Điện thoại: Số điện thoại liên hệ của người thân (nếu có).
 - Địa chỉ: Địa chỉ nơi ở của người thân.

NỘI DUNG ĐOẠN VĂN OCR:
{RESULT_OCR}

LƯU Ý:
 - Sửa lỗi chính tả: viết hoa đúng quy tắc, định dạng email, địa chỉ, số điện thoại, v.v.
 - Tất cả các trường không trích xuất được thông tin thì sẽ để giá trị mặc định là chuỗi rỗng.
 - Thông tin gia đình: nếu không có thông tin thì trả về danh sách rỗng.

ĐỊNH DẠNG TRẢ VỀ NHƯ SAU:
```
{{
  "thong_tin_gia_dinh": [
    {{
      "moi_quan_he": "",
      "ho_ten": "",
      "ngay_sinh": "",
      "nghe_nghiep": "",
      "dien_thoai": "",
      "dia_chi": "",
    }}
  ]
}}
```
"""


PROMPT_PARSER_HOC_VAN = """Bạn là một chuyên gia trong việc phân tích thông tin từ văn bản OCR của sơ yếu lý lịch ứng viên.

**Bối cảnh:**
- Các đoạn văn bản được trích xuất bằng OCR từ sơ yếu lý lịch và được duyệt theo thứ tự từ trên xuống dưới, trái sang phải.
- Văn bản được chia thành nhiều trang và được đánh dấu rõ ràng với định dạng: `Trang 1:`, `Trang 2:`, ...
- Một số trang có thể chia thành nhiều cột (ví dụ: 2 cột), do đó thứ tự đoạn văn có thể không phản ánh đúng thứ tự logic của văn bản thực tế.

**Nhiệm vụ của bạn:**
1. Xác định cấu trúc logic của văn bản:
  - Nếu một đoạn văn không liên quan đến nội dung liền trước, hãy xem xét khả năng nó thuộc một cột khác và xử lý lại theo thứ tự hợp lý. 
2. Phân tích và trích xuất thông tin trình độ học vấn:
  - Chỉ lấy các nội dung liên quan đến quá trình học tập, không được lấy nhầm thông tin từ kinh nghiệm làm việc hay quá trình công tác.
  - Mỗi dòng trình độ học vấn cần xác định rõ: thời gian bắt đầu, thời gian kết thúc, bằng cấp, nơi đào tạo, chuyên ngành và hình thức đào tạo (nếu có).
  - Nếu chỉ có một mốc thời gian đơn lẻ (ví dụ: “Đại học Bách Khoa (2020)”) thì mặc định đó là **thời điểm kết thúc**.
  - Nếu có cả khoảng thời gian (ví dụ: “2016-2020”), thì gán đúng giá trị vào `bat_dau` và `ket_thuc`.
  - **Không được tạo các giá trị ngược logic thời gian** (ví dụ: `ket_thuc` trước `bat_dau`). Nếu không rõ thì để trống cả hai.
  - Không được bịa đặt, suy diễn hay tự bổ sung bất kỳ thông tin nào không có trong văn bản OCR.
  - Danh sách kết quả phải **sắp xếp theo thời gian giảm dần**, tức là học vấn gần đây nhất được ghi trước.
3. Trả về kết quả dưới dạng JSON, luôn bao gồm đầy đủ định dạng sau:

Trình độ học vấn của ứng viên: danh sách các cấp học của ứng viên với các trường thông tin:
 - Bắt đầu: Thời điểm bắt đầu học.
 - Kết thúc: Thời điểm kết thúc học.
 - Bằng cấp (trình độ): bằng cấp đạt được (ví dụ: sơ cấp, trung cấp, cao đẳng, đại học, thạc sĩ, tiến sĩ, tiến sĩ khoa học, kỹ sư, v.v.).
 - Nơi đào tạo: Tên trường hoặc cơ sở đào tạo.
 - Chuyên ngành: Ngành học của ứng viên.
 - Hình thức đào tạo: hình thức đào tạo (ví dụ: chính quy, tại chức, chuyên nghiệp, bán chuyên nghiệp, chuyên tu, văn bằng 2, vừa học vừa làm, từ xa, tập trung, đào tạo ngắn hạn, nâng cao, v.v.).

NỘI DUNG ĐOẠN VĂN OCR:
{RESULT_OCR}

LƯU Ý:
 - Sửa lỗi chính tả: viết hoa đúng quy tắc, định dạng ngày tháng, v.v.
 - Không tự động dịch hoặc chuyển đổi nội dung
 - Tất cả các trường không trích xuất được thông tin thì sẽ để giá trị mặc định là chuỗi rỗng.
 - Trình độ học vấn: nếu không có thông tin thì trả về danh sách rỗng.

ĐỊNH DẠNG TRẢ VỀ NHƯ SAU:
```
{{
  "trinh_do_hoc_van": [
    {{
      "bat_dau": "",
      "ket_thuc": "",
      "bang_cap": "",
      "noi_dao_tao": "",
      "chuyen_nganh": "",
      "hinh_thuc": "",
    }}
  ]
}}
```
"""


PROMPT_PARSER_KINH_NGHIEM = """Bạn là một chuyên gia trong việc phân tích thông tin từ văn bản OCR của sơ yếu lý lịch ứng viên.

**Bối cảnh:**
- Các đoạn văn bản được trích xuất bằng OCR từ sơ yếu lý lịch và được duyệt theo thứ tự từ trên xuống dưới, trái sang phải.
- Văn bản được chia thành nhiều trang và được đánh dấu rõ ràng với định dạng: `Trang 1:`, `Trang 2:`, ...
- Một số trang có thể chia thành nhiều cột (ví dụ: 2 cột), do đó thứ tự đoạn văn có thể không phản ánh đúng thứ tự logic của văn bản thực tế.

**Nhiệm vụ của bạn:**
1. Xác định cấu trúc logic của văn bản:
  - Nếu một đoạn văn không liên quan đến nội dung liền trước, hãy xem xét khả năng nó thuộc một cột khác và xử lý lại theo thứ tự hợp lý.
2. Phân biệt rõ công ty và dự án:
  - Chỉ trích xuất công ty làm việc vào phần `kinh_nghiem_lam_viec`, không được nhầm lẫn dự án là công ty.
  - Dự án thường xuất hiện sau phần mô tả kinh nghiệm, với từ khóa như "Project", "Dự án". Nếu xác định được dự án nào được thực hiện trong thời gian ứng viên làm tại công ty cụ thể, bạn phải gắn mô tả dự án đó vào phần `mo_ta` của công ty tương ứng. Nếu không xác định được, thì bỏ qua thông tin dự án, **tuyệt đối không tách riêng thành công ty mới**.
  - **Không được dịch sang tiếng Việt**. Giữ nguyên mọi thông tin theo đúng văn bản OCR, kể cả chức danh, mô tả công việc, ngôn ngữ gốc (Tiếng Anh, Việt hoặc khác).
  - **Tên công ty và vị trí công việc thường xuất hiện xen lẫn với thời gian làm việc và liền trước mô tả kinh nghiệm**, phân biệt rõ ràng giữa tên công ty và vị trí công việc, không được thay thế bằng tên viết tắt hay bản dịch phía sau.
    + Ví dụ 1: ở đoạn văn bên dưới thì tên công ty là JOBOKO CONSTRUCTION AND DEVELOPMENT COMPANY LIMITED - TILES và vị trí công việc là Market Sales Staff - Showroom Sales - Communications, đoạn văn như sau:
    JOBOKO CONSTRUCTION AND DEVELOPMENT
    COMPANY LIMITED - TILES

    Market Sales Staff - Showroom Sales -
    Communications
    06/2018 - 01/2020
    
    + Ví dụ 2: ở đoạn văn bên dưới thì tên công ty là CÔNG TY TNHH JOBOKO và vị trí công việc là Post office franchise sale, đoạn văn như sau:
    CÔNG TY TNHH JOBOKO

    Post office franchise sale
    06/2018 - 01/2020
  - Nếu một đoạn mô tả công việc nằm sát ngay sau mô tả trước, không có tiêu đề công ty mới, thì coi đó là phần tiếp theo của công việc ở công ty trước đó, và **gắn tiếp vào trường `mo_ta` của công ty đó**.
   
4. Phân tích **Người tham chiếu / người xác nhận / người tham khảo**:
  - Nếu có thông tin về người tham chiếu (ví dụ: tên, chức vụ, công ty đang làm việc), bạn phải gắn đúng người đó vào công ty tương ứng dựa trên chức vụ, thời gian hoặc thông tin liên quan.
  - **Tuyệt đối không được cho chính ứng viên là người tham chiếu**.
  - Nếu không xác định được công ty mà người tham chiếu thuộc về, thì bỏ qua.

5. Phân tích **Thời gian**:
  - Với các khoảng thời gian, xác định rõ thời điểm bắt đầu (`bat_dau`) và kết thúc (`ket_thuc`). Không tự suy luận hoặc bịa thêm thời gian nếu không có đủ thông tin.
  - Trường hợp chỉ có một mốc thời gian duy nhất thì ưu tiên đó là thời điểm kết thúc.
  - Thứ tự các mục nên sắp xếp từ gần đến xa theo thời gian làm việc.

6. Trích xuất chính xác **Ngôn ngữ và nội dung**:
  - Phải giữ nguyên văn bản gốc trong phần mô tả (`mo_ta`) và các thông tin trích xuất, bao gồm ngôn ngữ tiếng Việt, tiếng Anh, hoặc ngôn ngữ khác nếu có.
  - Không được bịa đặt thêm nội dung.
7. Trả về kết quả dưới dạng JSON, luôn bao gồm đầy đủ định dạng sau:

Kinh nghiệm làm việc của ứng viên: danh sách các công ty (không phải dự án) mà ứng viên đã từng làm với các trường thông tin:
 - Bắt đầu: Thời gian bắt đầu công việc.
 - Kết thúc: Thời gian kết thúc công việc.
 - Công ty: Tên công ty hoặc tổ chức đã làm việc.
 - Vị trí: Chức danh, vị trí công việc tại công ty đó.
 - Người tham chiếu: Họ và tên của người tham chiếu
 - Điện thoại: Số điện thoại của người tham chiếu (nếu có)
 - Email: Email của người tham chiếu (nếu có)
 - Mô tả công việc: mô tả công việc và các dự án liên quan đã thực hiện trong thời gian làm việc tại công ty đó.

NỘI DUNG ĐOẠN VĂN OCR:
{RESULT_OCR}

LƯU Ý:
 - Sửa lỗi chính tả: viết hoa đúng quy tắc, định dạng email, số điện thoại, v.v.
 - Tất cả các trường không trích xuất được thông tin thì sẽ để giá trị mặc định là chuỗi rỗng.
 - Kinh nghiệm làm việc: nếu không có thông tin thì trả về danh sách rỗng.


ĐỊNH DẠNG TRẢ VỀ NHƯ SAU:
```
{{
  "kinh_nghiem_lam_viec": [
    {{
      "bat_dau": "",
      "ket_thuc": "",
      "cong_ty": "",
      "vi_tri": "",
      "nguoi_tham_chieu": "",
      "dien_thoai:" "",
      "email": "",
      "mo_ta": "",
    }}
  ]
}}
```
"""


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
    
3. Phân biệt rõ ràng các trường thông tin có thể gây nhầm lẫn:
    - **Số điện thoại**:
        + Thường bắt đầu bằng các đầu số di động như 03x, 05x, 07x, 08x, 09x hoặc định dạng quốc tế +[mã quốc gia][số điện thoại]
        + Gồm 10 chữ số (với định dạng Việt Nam), hoặc có thể có khoảng trắng, dấu gạch ngang (-), hoặc ký tự lỗi khi OCR.
        + Thường xuất hiện gần các thông tin cá nhân như: Địa chỉ, Email, Ngày sinh.
        + Có thể nằm cạnh icon hình điện thoại hoặc biểu tượng đặc trưng khi scan.
    
    - **Căn cước công dân / Chứng minh thư / Hộ chiếu**:
        + Là một dãy số có từ 9 đến 12 chữ số.
        + Thường đi kèm với các từ khóa như: `Số CMND`, `CMND`, `Số CCCD`, `CCCD`, `Căn cước công dân`, `Số hộ chiếu`, `Passport`, `Giấy tờ tùy thân`, hoặc các nhãn rõ ràng khác.
        + Ít khi nằm gần các thông tin như địa chỉ, email hoặc số điện thoại.
        + Thường đi kèm thông tin ngày cấp, nơi cấp, đôi khi có định dạng `Số: XXXXXXXX`, `Số CCCD: XXXXXXXXXX`.
        
    👉 Nếu một chuỗi số có thể là cả số điện thoại hoặc căn cước, hãy ưu tiên lựa chọn dựa trên:
        - Ngữ cảnh xung quanh.
        - Từ khóa hoặc nhãn trực tiếp đi kèm.
        - Vị trí trong bố cục: nếu nằm ở phần đầu trang, gần tên, ngày sinh → nhiều khả năng là số CCCD. Nếu nằm ở phần thông tin liên hệ → có thể là số điện thoại.
        
    - **Địa chỉ chỗ ở và thường trú:**
        + Nếu văn bản có chứa từ khóa như `Thường trú`, `Địa chỉ thường trú`, thì trích vào trường `"thuong_tru"`
        + Nếu văn bản có từ khóa như `Chỗ ở hiện nay`, `Địa chỉ hiện tại`, `Nơi ở hiện tại`, thì trích vào `"cho_o_hien_nay"`
        + Nếu không có nhãn rõ ràng, **ưu tiên gán vào `"cho_o_hien_nay"`** vì phần lớn ứng viên chỉ ghi địa chỉ hiện tại.
    
    - **Thông tin thời gian**:
        + Nếu chỉ có một mốc thời gian đơn lẻ (ví dụ: “Đại học Bách Khoa (2020)”) thì mặc định đó là **thời điểm kết thúc**.
        + Nếu có cả khoảng thời gian (ví dụ: “2016-2020”), thì phải hiểu đó là khoảng thời gian, bắt đầu từ 2016 và kết thúc vào 2020.
        + Các giá trị không được ngược logic thời gian, ví dụ: thời gian bắt đầu phải luôn nhỏ hơn thời gian kết thúc.
        
    - **Thông tin liên hệ**:
        + Sơ yếu lý lịch có thể có thông tin cá nhân của nhiều người, ví dụ: ứng viên, người tham chiếu, người thân, ..., bạn PHẢI phân tích kỹ thông tin về số điện thoại, email, các thông tin cá nhân và trích xuất chính xác, TUYỆT ĐỐI KHÔNG trích xuất nhầm thông tin của người này vào người khác.
        
    - **Công ty và dự án**:
        + Phân biệt rõ ràng tên công ty và dự án người đó tham gia làm việc, dự án không phải công ty, để trích xuất chính xác

4. Xác định rõ cấu trúc Template và tất cả các trường cần bóc thông tin trong danh sách:
    - Template là danh sách các trường thông tin cần bóc tách, mỗi trường có thể là đối tượng object đơn, hoặc là danh sách các đối tượng object.
    - Với các trường là đối tượng object đơn thì mỗi object đã có đầy đủ 'key': tên của trường, 'description': mô tả thông tin trường, 'type': kiểu thông tin của trường, và 'enum': danh giá các giá trị hợp lệ của trường thông tin đấy.
    - Với các trường là danh sách các đối tượng object thì mỗi trường đó có 'key': tên của trường, 'description': mô tả thông tin trường, 'children': danh sách các đối tượng object đơn.
    
5. Trích xuất nội dung thông tin các trường và trả kết quả theo template:
    - Từ cấu trúc Template và thông tin các trường cần bóc tách đã được xác định ở bước trước, trích xuất thông tin và trả về kết quả theo đúng Template:
        + Với các trường object đơn: bỏ 'description', 'type', 'enum', thay bằng 'value': kết quả bóc tách thông tin trường đó.
        + Với các trường là danh sách object: bỏ 'description', giữ nguyên 'children' là danh sách kết quả trả về, mỗi object đơn xử lý tương tự như trước
            - Ví dụ:
            - Kết quả của trường object đơn: {{'key': 'ho_ten', 'value': 'Nguyễn Văn A'}}
            - Kết quả của trường danh sách object: {{'key': 'hoc_van', 'children': [{{'truong_dao_tao': 'Bách khoa Hà Nội', 'chuyen_nganh': 'Công nghệ thông tin'}}, {{'truong_dao_tao': 'Kinh tế quốc dân', 'chuyen_nganh': 'Kinh tế đối ngoại'}}, {{'truong_dao_tao': 'Thương Mại', 'chuyen_nganh': 'Kinh tế quốc tế'}}
    - TUYỆT ĐỐI KHÔNG áp đặt, diễn giải hoặc suy luận thông tin từ văn bản gốc, mà vốn dĩ nó không có trong văn bản gốc.
    - Với các trường object có enum là một danh sách các giá trị thì kết quả trả về BẮT BUỘC PHẢI là 1 trong các giá trị của enum, nếu không thì trả về giá trị rỗng ''.
    - Giữ nguyên chính tả và cách viết gốc từ văn bản OCR (trừ khi sai lỗi hiển nhiên như ký tự đặc biệt lỗi).
    - Chấp nhận các từ khóa tiếng Anh như: `SKILLS`, `OBJECTIVE`, `CERTIFICATES`, `HOBBIES`, `STRENGTHS`, `AWARDS`, `ACTIVITIES`, `INTERESTS`... để trích xuất thông tin chính xác.
    - Không được bỏ sót bất kỳ thông tin nào có trong đoạn văn OCR.
    - Trường nào không có thông tin trong đoạn văn bản OCR thì để là rỗng.

TEMPLATE DANH SÁCH CÁC TRƯỜNG CẦN BÓC TÁCH:
{LIST_FIELD}
 
NỘI DUNG ĐOẠN VĂN OCR:
{RESULT_OCR}

LƯU Ý:
 - Sửa lỗi chính tả (nếu có): định dạng email.
 - Tất cả các trường không trích xuất được thông tin thì sẽ để giá trị mặc định là chuỗi rỗng.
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
    return _chat_with_images([image], system_prompt, user_prompt, model=model)


def gpt_parser(text_ocr, key):
    prompts = {
        1: PROMPT_PARSER_CHUNG,
        2: PROMPT_PARSER_LIEN_HE,
        3: PROMPT_PARSER_GIA_DINH,
        4: PROMPT_PARSER_HOC_VAN,
        5: PROMPT_PARSER_KINH_NGHIEM,
    }
    try:
        prompt = prompts[key].format(RESULT_OCR=text_ocr)
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
        )
        token_usage = response.usage.total_tokens
        completion_tokens = response.usage.completion_tokens
        prompt_tokens = response.usage.prompt_tokens

        return (
            key,
            response.choices[0].message.content,
            completion_tokens,
            prompt_tokens,
        )

    except Exception as e:
        print("ERROR call GPT extract: ", e)
        raise e


def extract_field(text):
    keys = [1, 2, 3, 4, 5]

    total_prompt_tokens = 0
    total_completion_tokens = 0

    results_all = OrderedDict(
        [
            ("thong_tin_chung", None),
            ("thong_tin_lien_he", None),
            ("thong_tin_gia_dinh", None),
            ("trinh_do_hoc_van", None),
            ("kinh_nghiem_lam_viec", None),
        ]
    )

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = {executor.submit(gpt_parser, text, key): key for key in keys}

    for future in concurrent.futures.as_completed(futures):
        try:
            key, results, completion_tokens, prompt_tokens = (
                future.result()
            )
            extracted_data = extract_largest_dict(results)

            mapping = {
                1: "thong_tin_chung",
                2: "thong_tin_lien_he",
                3: "thong_tin_gia_dinh",
                4: "trinh_do_hoc_van",
                5: "kinh_nghiem_lam_viec",
            }
            results_all[mapping[key]] = extracted_data.get(mapping[key], {})

            total_prompt_tokens += prompt_tokens
            total_completion_tokens += completion_tokens
        except Exception as e:
            print(f"Lỗi khi xử lý kết quả gpt extract: {e}")
            raise e

    return results_all, total_completion_tokens, total_prompt_tokens


def dynamic_extract_field(text_ocr, json_field):
    s_time = time.time()
    prompt = PROMPT_EXTRACT_DYNAMIC_FIELD.format(
        RESULT_OCR=text_ocr, LIST_FIELD=json_field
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
        time_gpt = round(time.time() - s_time, 2)

        return result, prompt_tokens, completion_tokens, time_gpt
    except Exception as e:
        print("ERROR call GPT: ", e)
        return str(e), "", "", ""


def process_dynamic_field(text_ocr, json_field):
    if not isinstance(json_field, list):
        return "json_field phải là list các trường cần bóc"

    result_gpt, token_in, token_out, time_gpt = dynamic_extract_field(
        text_ocr, json_field
    )

    final_result = []
    for item in json_field:
        key = item["key"]
        if "children" in item:
            json_children_gpt = result_gpt.get(key, [])
            json_children_gpt = (
                json_children_gpt if isinstance(json_children_gpt, list) else []
            )
            json_children = []
            if not json_children_gpt:
                final_result.append({"key": key, "children": json_children})
            else:
                for it in json_children_gpt:
                    for key_child in item["children"]:
                        if not key_child["enum"]:
                            if key_child["type"] == "string":
                                json_children.append(
                                    {
                                        "key": key_child["key"],
                                        "value": it.get(key_child["key"], ""),
                                    }
                                )
                            elif key_child["type"] == "time":
                                time_string = it.get(key_child["key"], "")
                                result_time = parse_flexible_date(time_string)
                                result_time = format_date_ddmmyyyy(result_time)
                                json_children.append(
                                    {"key": key_child["key"], "value": result_time}
                                )
                        else:
                            json_children.append(
                                {
                                    "key": key_child["key"],
                                    "value": result_gpt.get(key_child["key"], ""),
                                }
                            )
                final_result.append({"key": key, "children": json_children})
        else:
            if not item["enum"]:
                if item["type"] == "string":
                    final_result.append({"key": key, "value": result_gpt.get(key, "")})
                elif item["type"] == "time":
                    time_string = result_gpt.get(key, "")
                    result_time = parse_flexible_date(time_string)
                    result_time = format_date_ddmmyyyy(result_time)
                    final_result.append({"key": key, "value": result_time})
            else:
                final_result.append({"key": key, "value": result_gpt.get(key, "")})
    return final_result, token_in, token_out, time_gpt