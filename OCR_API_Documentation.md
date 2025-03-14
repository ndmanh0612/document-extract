# 📖 Tài liệu API OCR
**Version:** 1.0  
**Last Updated:** March 2025  

## 📌 Tổng Quan
Hệ thống OCR xử lý tài liệu ảnh và PDF thông qua RabbitMQ, gồm 3 thành phần chính:  
1. **Publisher**: Nhận request OCR từ API và đẩy vào RabbitMQ.  
2. **Consumer 1**: Nhận task từ RabbitMQ, xử lý OCR, và gửi từng trang vào hàng đợi tiếp theo.  
3. **Consumer 2**: Nhận từng trang OCR từ hàng đợi và gửi kết quả qua webhook.  

---  

## 🚀 1. Publisher API (FastAPI)
### **1.1. Gửi yêu cầu OCR**
**Endpoint:**  
`POST /submit`  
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

---  

## ⚙️ 2. RabbitMQ Queues
Hệ thống sử dụng 3 queue chính:  

| Queue Name | Vai Trò |
|------------|---------|
| `ocr_task_queue` | Nhận task OCR từ Publisher |
| `ocr_page_queue` | Chứa từng trang OCR từ Consumer 1 |
| `ocr_dlq_queue` | Dead Letter Queue (DLQ) lưu trang lỗi |

---

## 🔍 3. Consumer 1 - Xử Lý OCR
**Luồng xử lý:**  
1. Lấy task từ `ocr_task_queue`.  
2. Tải file từ URL.  
3. Kiểm tra định dạng file.  
4. Chạy OCR, tách thành từng trang.  
5. Đẩy từng trang vào `ocr_page_queue`.  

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

## 📤 4. Consumer 2 - Gửi Webhook  
**Luồng xử lý:**  
1. Lấy từng trang OCR từ `ocr_page_queue`.  
2. Gửi dữ liệu đến `callback_url`.  
3. Nếu gửi thất bại, retry hoặc đẩy vào `ocr_dlq_queue`.  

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

