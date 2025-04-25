# 📖 Tài liệu API OCR
**Version:** 1.0  
**Last Updated:** April 2025  

## 📌 Tổng Quan
Hệ thống OCR xử lý tài liệu, Extract CV ảnh và PDF thông qua RabbitMQ, gồm các thành phần chính:  
1. **Publisher**: Nhận request OCR từ API và đẩy vào RabbitMQ.  
2. **Consumer_OCR**: Nhận task OCR từ RabbitMQ, xử lý OCR, và gửi từng trang vào hàng đợi Page.  
3. **Consumer_Page**: Nhận từng trang OCR từ hàng đợi Page và gửi kết quả qua webhook.
4. **Consumer_CV**: Nhận task Extract CV từ API, xử lý OCR, extract thông tin và gửi kết quả qua webhook

---  

## 🚀 1. Publisher API (FastAPI)
### **1.1. Gửi yêu cầu OCR**
**Endpoint:**  
`POST/submit_ocr`  
**Mô tả:** Gửi yêu cầu OCR cho file, đẩy task vào RabbitMQ.

**Request Body:**  
```json
{
    "file_url": "https://example.com/sample.pdf",
    "transaction_id": "123456",
    "callback_url": "https://webhook.site/your-callback-url",
    "metadata": {}
}
```

**Response:**  
```json
{
    "error": True | False,
    "message": "Task submitted successfully",
    "transaction_id": "123456",
    "metadata": {}
}
```

**Lưu ý:**  
- Nếu `callback_url` không hợp lệ, API sẽ trả lỗi `400 Bad Request`.

### **1.2. Gửi yêu cầu Extract CV**
**Endpoint:**  
`POST/extract_cv`  
**Mô tả:** Gửi yêu cầu Extract CV cho file, danh sách các trường thông tin cần bóc: json_field đẩy task vào RabbitMQ.  

**Request Body:**  
```json
{
    "file_url": "https://example.com/sample.pdf",
    "transaction_id": "123456",
    "callback_url": "https://webhook.site/your-callback-url",
    "metadata": {
        "json_field": "Danh sách object các trường thông tin cần bóc"
    }
}
```

**Response:**  
```json
{
    "error": True | False,
    "message": "Task submitted successfully",
    "transaction_id": "123456"
}
```

**Lưu ý:**  
- Nếu `callback_url` không hợp lệ, API sẽ trả lỗi `400 Bad Request`.
- Danh sách object các trường cần bóc tách định nghĩa theo template bên dưới.

**Template danh sách các trường cần bóc tách:**
- Là một danh sách các đối tượng object, mỗi đối tượng là một trường thông tin cần trích xuất từ văn bản CV:
- Mỗi object thường có các key chính: 'title', 'description', 'type' và key phụ tùy từng 'type':
- Có một số loại object như sau:
```json
// Loại 1: Trường thông tin đơn: đã có sẵn data_type được định nghĩa trước trong danh sách bên dưới.
{
    "title": "Tên trường thông tin",
    "description": "", // Có thể để string rỗng hoặc thêm mô tả chi tiết để tăng độ chính xác bóc tách
    "type": "Là một trong các data_type được định nghĩa trước ở danh sách bên dưới"
}

- Example:
{
    "title": "candidate_name",
    "description": "",
    "type": "name"
}

==> Result:
{"candidate_name": "Ta Thi Thu Trang"} // Nếu có tên ứng viên
{"candidate_name": ""} // Nếu không có tên ứng viên
```

```json
// Loại 2: Trường thông tin đơn: chưa có data_type định nghĩa trước, để type là string và thêm 'description'.
{
    "title": "Tên trường thông tin",
    "description": "Mô tả nội dung của trường",
    "type": "string"
}

- Example:
{
    "tile": "candidate_age",
    "description": "Số tuổi của ứng viên",
    "type": "string"
}

==> Result:
{"candidate_age": "26"} // Nếu có tuổi ứng viên
{"candidate_age": ""} // Nếu không có tuổi ứng viên
```

```json
// Loại 3: Trường thông tin có type là object:
// - Phải có thêm khóa là 'properties' để định nghĩa các thuộc tính của object đó.
{
    "title": "Tên trường thông tin",
    "description": "Mô tả chung nội dung của trường",
    "type": "object",
    "properties": [
        // Danh sách các thuộc tính
    ]
}

- Example:
{
    "title": "general_information",
    "description": "Mô tả các thông tin chung của ứng viên",
    "type": "object",
    "properties": [
        {
            "title": "candidate_name",
            "description": "",
            "type": "name"
        },
        {
            "title": "candidate_gender",
            "description": "",
            "type": "gender"
        },
        {
            "tile": "candidate_age",
            "description": "Số tuổi của ứng viên",
            "type": "string"
        }
    ]
}

==> Result: Object sẽ trả đúng, đủ key, key nào không có thông tin sẽ trả string rỗng.
{
    "general_information": {
        "candidate_name": "Ta Thi Thu Trang",
        "candidate_gender": "", // Ứng viên không ghi giới tính
        "candidate_age": "26"
    }
}
```

```json
// Loại 4: Trường thông tin có type là arr đơn:
// - Bắt buộc phải đi kèm data_type của phần tử trong danh sách.
// - Tương tự như trường thông tin đơn, nếu data_type được định nghĩa sẵn, có thể để 'description' là string rỗng, ngược lại, phải thêm 'description'.
{
    "title": "Tên trường thông tin",
    "description": "",
    "type": "arr[data_type]"
}

- Example 1:
{
    "title": "list_company",
    "description": "", 
    "type": "arr[company]" // type được định nghĩa trước
}

==> Result: Trong trường hợp có dữ liệu thì danh sách có phần tử
{
    "list_company": [
        "CMC global",
        "Synodus",
        "Monstarlab"
    ]
}

- Example 2:
{
    "title": "list_age_family",
    "description": "Danh sách tuổi các thành viên trong gia đình ứng viên",
    "type": "arr[string]" // type chưa được định nghĩa trước
}

==> Result: Trong trường hợp không có dữ liệu thì trả về danh sách rỗng
{
    "list_age_family": []
}
```

```json
// Loại 5: Trường thông tin có type là arr object:
// - Phải có thêm khóa là 'children' để định nghĩa các thuộc tính của từng phần tử.
{
    "title": "Tên trường thông tin",
    "description": "Mô tả chung nội dung của trường",
    "type": "arr[object]",
    "children": [
        // Danh sách các thuộc tính của phần tử
    ]
}

- Example:
{
    "title": "work_exprience",
    "description": "Thông tin về kinh nghiệm làm việc của ứng viên",
    "type": "arr[object]",
    "children": [
        {
            "title": "company_name",
            "description": "",
            "type": "company"
        },
        {
            "title": "title",
            "description": "",
            "type": "job_title"
        },
        {
            "title": "description",
            "description": "",
            "type": "job_description"
        }
    ]
}

==> Result: Mảng có phần tử nếu có thông tin, hoặc mảng rỗng
{
    "work_exprience": [
        {
            "company_name": "Diamge Share Việt Nam",
            "title": "TESTER",
            "description": [
                "Phân tích, đóng góp, xây dựng ý kiến về SRS",
                "Estimate task, quản lý tiến độ task và báo cáo",
                "Tạo test case, chuẩn bị data test"
            ]
        },
        {
            "company_name": "Hybrid Technologies",
            "title": "TESTER",
            "description": [
                "Estimate các task và phân tích nghiệp vụ",
                "Tạo test case, tạo checklist, chuẩn bị data test",
                "Test API sử dụng tool Postman"
            ]
        }
    ]
}

{
    "work_exprience": [] // Mảng rỗng
}

```

**Danh sách các data_type định nghĩa trước của trường thông tin:**
- `language`: Chuỗi string chỉ ngôn ngữ chính được sử dụng trong nội dung văn bản.
- `name`: Chuỗi string chỉ tên người.
- `gender`: Chuỗi string chỉ giới tính.
- `email`: Chuỗi string chỉ địa chỉ email.
- `dateofbirth`: Chuỗi string chỉ ngày sinh nhật.
- `phone`: Chuỗi string chỉ số điện thoại.
- `fax`: Chuỗi string chỉ số fax.
- `address`: Chuỗi string chỉ địa chỉ.
- `address_detail`: Object chỉ địa chỉ, với 3 key:
```json
{
    "country": "Tên quốc gia",
    "province": "Tên tỉnh",
    "ward": "Tên phường, xã"
}
```
- `introduction`: Chuỗi string mô tả thông tin giới thiệu của ứng viên: mục tiêu nghề nghiệp, sở thích, điểm mạnh, điểm yếu.
- `date`: Chuỗi string chỉ một thời điểm: dd/mm/yyyy.
- `daterange`: Object chỉ khoảng thời điểm, với 2 key:
```json
{
    "from": "Thời điểm bắt đầu, type là date",
    "to": "Thời điểm kết thúc, type là date"
}
```
- `salary_expected`: Chuỗi string chỉ mức lương ứng viên mong muốn nhận được.
- `salary`: Chuỗi string chỉ tiền lương ứng viên từng được nhận trong quá khứ.
- `money`: Chuỗi string chỉ tiền nói chung, không mang ý nghĩa là tiền lương.
- `skills`: Danh sách các kỹ năng mà ứng viên có, mỗi kỹ năng là một string.
- `awards_certificate`: Danh sách các giải thường, thành tích, chứng chỉ mà ứng viên từng nhận được, mỗi phần tử là một string.
- `school_name`: Chuỗi string chỉ tên một trường, cơ sở đào tạo mà ứng viên từng học.
- `major`: Chuỗi string chỉ tên một chuyên ngành học tập mà ứng viên từng học.
- `degree`: Chuỗi string chỉ cấp bậc đào tạo của một cơ sở đào tạo giáo dục mà ứng viên từng học.
- `education_format`: Chuỗi string chỉ hình thức đào tạo mà ứng viên từng học tại một cơ sở đào tạo.
- `company`: Chuỗi string chỉ tên một công ty, tổ chức mà ứng viên từng làm việc.
- `job_title`: Chuỗi string chỉ vị trí công việc trong một công ty mà ứng viên từng làm việc.
- `job_description`: Danh sách mô tả công việc mà ứng viên từng làm khi làm việc tại một công ty trong quá khứ, mỗi phần tử là một string
- `project_name`: Chuỗi string chỉ tên một dự án mà ứng viên từng tham gia.
- `project_work`: Danh sách công việc mà ứng viên từng làm khi tham gia một dự án, mỗi phần tử là một string.
- `referrer_name`: Chuỗi string chỉ tên của một người tham chiếu, giới thiệu.
- `referrer_phone`: Chuỗi string chỉ số điện thoại của một người tham chiếu, giới thiệu.
- `activity_name`: Chuỗi string chỉ tên của một hoạt động (nói chung): tình nguyện, ngoại khóa mà ứng viên đã tham gia.
- `activity_description`: Danh sách công việc từng làm khi ứng viên tham gia một hoạt động trong quá khứ, mỗi phần tử là một string.


**Ví dụ hoàn chỉnh định nghĩa một 'json_field' trong 'metadata' và kết quả trả về:**
```json
[
    {
        "title": "thong_tin_chung",
        "description": "Mô tả các thông tin chung của ứng viên",
        "type": "object",
        "properties": [
            {
                "title": "ho_ten",
                "description": "",
                "type": "name"
            },
            {
                "title": "gioi_tinh",
                "description": "",
                "type": "gender"
            },
            {
                "title": "tuoi",
                "description": "Số tuổi của ứng viên",
                "type": "string"
            },
            {
                "title": "so_dien_thoai",
                "description": "",
                "type": "phone"
            }
        ]
    },
    {
        "title": "ngay_di_lam_du_kien",
        "description": "Ngày ứng viên dự kiến có thể bắt đầu đi làm",
        "type": "date"
    },
    {
        "title": "thuong_tru",
        "description": "",
        "type": "address_detail"
    },
    {
        "title": "gioi_thieu",
        "description": "",
        "type": "introduction"
    },
    {
        "title": "language",
        "description": "",
        "type": "language"
    },
    {
        "title": "hoat_dong",
        "description": "Thông tin về các hoạt động của ứng viên",
        "type": "arr[object]",
        "children": [
            {
                "title": "time",
                "description": "Thời gian tham gia hoạt động",
                "type": "daterange"
            },
            {
                "title": "ten_hoat_dong",
                "description": "",
                "type": "activity_name"
            },
            {
                "title": "mo_ta_hoat_dong",
                "description": "",
                "type": "activity_description"
            }
        ]
    },
    {
        "title": "list_company",
        "description": "",
        "type": "arr[company]"
    }
]


- Kết quả trả về:
{
    "thong_tin_chung": {
        "ho_ten": "Ta Thi Thu Trang",
        "gioi_tinh": "",
        "tuoi": "24",
        "so_dien_thoai": "0814021999"
    },
    "ngay_di_lam_du_kien": "",
    "thuong_tru": {
        "country": "Việt Nam",
        "province": "Hà Nội",
        "ward": "Cầu Giấy"
    },
    "gioi_thieu": "As a Quality Engineer (QE) with 2 years of experience in the IT industry, I have expertise in both Manual and Automation Testing. I have hands-on experience working with Java and testing frameworks such as Selenium, Cucumber, JUnit 5 with Page Object Model (POM), and CI/CD. Additionally, I have knowledge of other frameworks like RestAssured, Karate, and Serenity (using the Screenplay pattern). With my current skills and experience, I am eager to explore opportunities in the banking domain and contribute to the growth of the organization.",
    "language": "English",
    "hoat_dong": [],
    "list_company": [
        "CMC global",
        "Synodus",
        "Monstarlab"
    ]
}
```

---  

## ⚙️ 2. RabbitMQ Queues
Hệ thống sử dụng 5 queue chính:  

| Queue Name | Vai Trò |
|------------|---------|
| `ocr_queue` | Nhận task OCR từ Publisher |
| `page_queue` | Chứa từng trang OCR từ Consumer 1 |
| `dlq_ocr_queue` | Dead Letter Queue (DLQ) lưu trang lỗi của OCR |
| `extract_cv_task_queue` | Nhận task Extract CV từ Publisher |
| `dlq_cv_queue` | Dead Letter Queue (DLQ) lưu trang lỗi của Extract CV |

---

## 🔍 3. Consumer_OCR - Xử Lý OCR
**Luồng xử lý:**  
1. Lấy task từ `ocr_queue`.  
2. Tải file từ URL.  
3. Kiểm tra định dạng file.  
4. Chạy OCR, tách thành từng trang.  
5. Đẩy từng trang vào `page_queue`.  

**Xử lý lỗi:**  
- Nếu **file không tải được**: Gửi webhook với status `"failed"` và message `"Failed to download file"`.
- Nếu **file không đúng định dạng**: Gửi webhook với status `"failed"` và message `"Validation failed"`.
- Nếu **OCR thất bại**: Gửi webhook với status `"failed"` và message `"OCR processing error"`.

**Payload lỗi gửi webhook:**  
```json
{
    "transaction_id": "123456",
    "status": "failed",
    "message": "Failed to download file",
    "pages": []
}
```

---  

## 📤 4. Consumer_Page - Gửi từng trang kết quả qua Webhook  
**Luồng xử lý:**  
1. Lấy từng trang OCR từ `page_queue`.
2. Gửi dữ liệu đến `callback_url`.  
3. Nếu gửi thất bại, retry hoặc đẩy vào `dlq_ocr_queue`.  

**Webhook Payload:**  
```json
{
    "transaction_id": "123456",
    "status": "success",
    "message": "OCR completed successfully",
    "pages": {"page_number": 1, "text": "Nội dung trang 1"},
    "metadata": {}
}
```

**Xử lý lỗi:**  
- Nếu webhook thất bại tạm thời: Retry.  
- Nếu webhook thất bại vĩnh viễn: Bỏ qua hoặc báo lỗi.  

---  

## 📤 4. Consumer_CV - Xử lý Extract CV và gửi kết quả qua Webhook  
**Luồng xử lý:**  
1. Lấy từng trang OCR từ `extract_cv_task_queue`.
2. Gửi dữ liệu đến `callback_url`.  
3. Nếu gửi thất bại, retry hoặc đẩy vào `dlq_cv_queue`.  

**Webhook Payload:**  
```json
{
    "transaction_id": "123456",
    "status": "success",
    "message": "Extract CV completed successfully",
    "result_extract": "Kết quả trích xuất thông tin",
    "metadata": {}
}
```

**Xử lý lỗi:**  
- Nếu webhook thất bại tạm thời: Retry.  
- Nếu webhook thất bại vĩnh viễn: Bỏ qua hoặc báo lỗi.  

---  

