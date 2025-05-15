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
    "file_url": "https://example.com/sample.pdf", // link_url hoặc list link_url có thể download bằng requests.get
    "transaction_id": "123456", // đánh dấu id
    "callback_url": "https://webhook.site/your-callback-url", // link webhook để trả về dữ liệu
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
    "file_url": "https://example.com/sample.pdf", // link_url có thể download bằng requests.get
    "transaction_id": "123456", // đánh dấu id
    "callback_url": "https://webhook.site/your-callback-url", // link webhook để trả về dữ liệu
    "metadata": {
        "use_model": "gemini", // optional, `gpt` hoặc `gemini`, mặc định là `gemini`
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

| Data_type | Mô tả | Định dạng trả về | Ví dụ |
|---------|----------------|---------|---------|
| `language` | Ngôn ngữ chính được sử dụng trong văn bản OCR | str | English |
| `name` | Họ và tên của một người | str | Nguyễn Văn A |
| `referrer_name` | Họ và tên của người giới thiệu, tham khảo, tham chiếu, người đã giới thiệu ứng viên vào công ty | str | Nguyễn Quang Q |
| `referrer_phone` | Số điện thoại của người giới thiệu, tham khảo, tham chiếu | str | 0968584372 |
| `gender` | Giới tính của một người | str | Nam |
| `email` | Địa chỉ email của một người | str | nguyena@gmail.com |
| `dateofbirth` | Ngày sinh của một người | str | 20/11/2000 |
| `phone` | Số điện thoại của một người/công ty/tổ chức | str | 0967532235 |
| `fax` | Số fax của công ty/tổ chức | str | (024) 3555 1234 |
| `address` | Địa chỉ gốc được ghi trong văn bản OCR | str | Số 10 Hàng Đào, Hà Nội, Việt Nam |
| `address_detail` | Địa chỉ đã bóc tách ra các đơn vị hành chính |  object:<br> `{"country": "Tên quốc gia", "province": "Tên tỉnh", "ward": "Tên phường, xã"}` | `{"country": "Việt Nam", "province": "Hà Nội", "ward": ""}` |
| `personal_photo` | Danh sách chuỗi mã hóa base64 ảnh chân dung của ứng viên  | List[str] | ['mã hóa base64 ảnh 1', 'mã hóa base64 ảnh 2'] |
| `social_link` | Danh sách các trang mạng xã hội của ứng viên | List[str] | ['Link facebook', 'LinkedIn'] |
| `activity_name` | Tên một hoạt động (tình nguyện, ngoại khóa) mà ứng viên tham gia | str | Câu lạc bộ học tập |
| `activity_description` | Danh sách công việc mà ứng viên đã thực hiện khi tham gia hoạt động (tình nguyện, ngoại khóa) | List[str] | ['Soạn giáo trình', 'Bồi dưỡng học sinh giỏi', ...] |
| `introduction` | Thông tin giới thiệu của ứng viên: mục tiêu nghề nghiệp, sở thích | str | Trong vòng 5 năm tới, tôi muốn thành Trưởng phòng Marketing, ... |
| `date` | Ngày, tháng, năm tại một thời điểm | str | 20/10/2000 |
| `daterange` | Ngày, tháng, năm của một khoảng thời gian | object:<br> `{"from": "Thời điểm bắt đầu, type là date", "to": "Thời điểm kết thúc, type là date"}` | `{"from": "20/10/2020", "to": "30/10/2023"}` |
| `school_name` | Tên một trường, cơ sở đào tạo mà ứng viên từng học | str | Bách khoa Hà Nội |
| `major` | Tên một chuyên ngành học học tập mà ứng viên từng học | str | Công nghệ thông tin |
| `degree` | Cấp bậc, trình độ đào tạo của một cơ sở giáo dục | str | Đại học, Tiểu học, Tiến sĩ, ... |
| `education_format` | Hình thức đào tạo mà ứng viên học tại một cơ sở đào tạo | str | Chính quy, Từ xa, ... |
| `company` | Tên một công ty, tổ chức mà ứng viên từng làm việc | str | Công ty TNHH X |
| `job_title` | Vị trí công việc mà ứng viên làm trong một công ty, tổ chức | str | Marketing, Chăm sóc khách hàng, ... |
| `job_description` | Danh sách công việc mà ứng thực hiện khi làm cho một công ty, tổ chức | List[str] | ['Gọi điện triển khai phần mềm', 'Quay chụp các video giới thiệu sản phẩm của công ty', 'Đăng và quản lý các bài đăng trên các nền tảng mạng xã hội'] |
| `salary_expected` | Mức lương mong muốn của ứng viên | str | 10.000.000 VNĐ |
| `salary` | Mức lương ứng viên từng được nhận trong quá khứ | str | 5.000.000 VNĐ |
| `money` | Số tiền nói chung, không mang ý nghĩa là tiền lương | str | 8.000.000 VNĐ |
| `skills` | Danh sách các kỹ năng mà ứng viên đề cập | List[str] | ['Đám phán', 'Giao tiếp', 'Tư duy'] |
| `awards_certificate` | Danh sách các giải thưởng, thành tích, chứng chỉ mà ứng viên có | List[str] | ['Nhân viên xuất sắc', 'Tài năng triển vọng'] |
| `project_name` | Tên dự án, projecr mà ứng viên thực hiện trong quá khứ | str | Project: Lập trình web học tập, ... |
| `project_work` | Danh sách công việc mà ứng viên đã làm khi thực hiện, triển khai dự án, project | List[str] | ['Đàm phán, soạn thảo hợp đồng', 'Gặp gỡ khách hàng', 'Triển khai sản phẩm cho khách hàng'] |

**Lưu ý:**
- Data_type: `address` và `address_detail` chỉ định nghĩa là địa chỉ nói chung, trong trường hợp cần trích xuất rõ địa chỉ nơi sinh, nguyên quán, chỗ ở hiện nay, ... thì nên thêm mô tả rõ vào phần `description` để tăng độ chính xác.
- Ví dụ:
```json
{
        "title": "noi_sinh",
        "description": "Thông tin địa chỉ nơi sinh của ứng viên (nếu có)",
        "type": "address_detail"
},
{
        "title": "thuong_tru",
        "description": "Thông tin về địa chỉ thường trú của ứng viên (nếu có)",
        "type": "address_detail"
}
```

- Khi kết hợp `arr` với các loại `data_type` khác thì nên đặt `title` rõ ràng, thêm `description` để kết quả trả về được ép kiểu đúng.
- Ví dụ:
```json
{
    "title": "list_company_name",
    "description": "",
    "type": "arr[company]"
},
{
    "title": "list_company_position",
    "description": "",
    "type": "arr[job_title]"
}
```
==> Kết quả trả về:
```json
{
  "list_company_name": [
    "TOPCVX COMPANY",
    "TOPCVA COMPANY"
  ],
  "list_company_position": [
    "CUSTOMER SERVICE SPECIALIST",
    "CUSTOMER SUPPORT"
  ]
}
```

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
        "description": "Thông tin về địa chỉ thường trú của ứng viên (nếu có)",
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
- Nếu **file không đúng định dạng**: Gửi webhook với status `"failed"` và message `"Unsupported file format."` hoặc `"Invalid MIME type: {file_mime_type}"` hoặc `"File size exceeds the allowed limit of 500MB."`.
- Nếu **OCR thất bại**: Gửi webhook với status `"failed"` và message `"OCR processing error"`.

**Payload lỗi gửi webhook:**  
```json
{
    "transaction_id": "123456",
    "data": {
        "transaction_id": "123456",
        "file_url": "file_url",
        "status": "failed",
        "message": "Unsupported file format.",
        "pages": {}
    }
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
    "data": {
        "transaction_id": "123456",
        "file_url": "file_url",
        "status": "success",
        "message": "OCR completed successfully",
        "pages": {
            "page_number": 1,
            "text": "TOEIC là gì?\nTOEIC (Test of English for International Communication) là kỳ thi đánh giá năng lực tiếng Anh trong môi trường làm việc quốc tế.\nTOEIC gồm 2 kỹ năng chính: Listening & Reading (bài thi phổ biến nhất)."
        },
        "metadata": {}
    }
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
    "data": {
        "transaction_id": "123456",
        "file_url": "file_url",
        "status": "success",
        "message": "Extract CV completed successfully",
        "result_extract": "Nội dung trích xuất thông tin",
        "metadata": {
            "json_field": "Danh sách các trường cần trích xuất"
        }
    }
}
```

**Xử lý lỗi:**  
- Nếu webhook thất bại tạm thời: Retry.  
- Nếu webhook thất bại vĩnh viễn: Bỏ qua hoặc báo lỗi.  

---  

