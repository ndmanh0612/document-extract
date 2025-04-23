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
    "callback_url": "https://webhook.site/your-callback-url"
}
```

**Response:**  
```json
{
    "error": True | False
    "message": "Task submitted successfully",
    "transaction_id": "123456"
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
        "json_field": "danh sách object các trường thông tin cần bóc"
    }
}
```

**Response:**  
```json
{
    "error": True | False
    "message": "Task submitted successfully",
    "transaction_id": "123456"
}
```

**Lưu ý:**  
- Nếu `callback_url` không hợp lệ, API sẽ trả lỗi `400 Bad Request`.

---  

## ⚙️ 2. RabbitMQ Queues
Hệ thống sử dụng 3 queue chính:  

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
- Nếu **file không tải được**: Gửi webhook với status `"failed"` và message `"File download failed"`.
- Nếu **file không đúng định dạng**: Gửi webhook với status `"failed"` và message `"Invalid file format"`.
- Nếu **OCR thất bại**: Gửi webhook với status `"failed"` và message `"OCR processing error"`.

**Payload lỗi gửi webhook:**  
```json
{
    "transaction_id": "123456",
    "status": "failed",
    "message": "Invalid file format. Only PDF and images are supported.",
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
    "pages": {"page_number": 1, "text": "Nội dung trang 1"}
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
    "result_extract": "Kết quả trích xuất thông tin"
}
```

**Xử lý lỗi:**  
- Nếu webhook thất bại tạm thời: Retry.  
- Nếu webhook thất bại vĩnh viễn: Bỏ qua hoặc báo lỗi.  

---  

