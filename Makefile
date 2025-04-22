.PHONY: run_publisher run_consumer_ocr run_consumer_page run_consumer_cv run_all clean

# Khởi động Publisher (API)
run_publisher:
	python publisher.py

# Khởi động Consumer 1 (Xử lý queue_OCR)
run_consumer_ocr:
	python process_queue_ocr.py

# Khởi động Consumer 2 (Gửi từng page OCR qua webhook)
run_consumer_page:
	python process_queue_page.py

# Khởi động CV Consumer (Xử lý queue_CV)
run_consumer_cv:
	python process_queue_extract_cv.py

# Chạy tất cả các service song song
run_all:
	@echo "🚀 Starting all services..."
	@make run_publisher & make run_consumer_ocr & make run_consumer_page & make run_consumer_cv

# Dọn dẹp tiến trình
clean:
	@echo "🛑 Stopping all processes..."
	@ps aux | grep -E "python (publisher.py|process_queue_ocr.py|process_queue_page.py|process_queue_extract_cv.py)" | grep -v grep | awk '{print $$2}' | xargs -r kill -9
