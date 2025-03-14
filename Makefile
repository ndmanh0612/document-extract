.PHONY: run_publisher run_consumer1 run_consumer2 run_all clean

# Khởi động Publisher (API)
run_publisher:
	python publisher.py

# Khởi động Consumer 1 (Xử lý OCR)
run_consumer1:
	python consumer_1.py

# Khởi động Consumer 2 (Gửi webhook)
run_consumer2:
	python consumer_2.py

# Chạy tất cả các service song song
run_all:
	@echo "🚀 Starting all services..."
	@make run_publisher & make run_consumer1 & make run_consumer2

# Dọn dẹp tiến trình
clean:
	@echo "🛑 Stopping all processes..."
	@pkill -f "python publisher.py" || true
	@pkill -f "python consumer_1.py" || true
	@pkill -f "python consumer_2.py" || true