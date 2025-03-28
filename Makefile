.PHONY: run_publisher run_consumer1 run_consumer2 run_all clean

# Khởi động Publisher (API)
run_publisher:
	python publisher.py

# Khởi động Consumer 1 (Xử lý OCR)
run_consumer1:
	python add_page_to_queue.py

# Khởi động Consumer 2 (Gửi webhook)
run_consumer2:
	python process_page_in_queue.py

# Chạy tất cả các service song song
run_all:
	@echo "🚀 Starting all services..."
	@make run_publisher & make run_consumer1 & make run_consumer2

# Dọn dẹp tiến trình
clean:
	@echo "🛑 Stopping all processes..."
	@pkill -f "python publisher.py" || true
	@pkill -f "python add_page_to_queue.py" || true
	@pkill -f "python process_page_in_queue.py" || true