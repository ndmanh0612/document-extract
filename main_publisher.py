import uvicorn

# Hàm main để chạy Uvicorn
if __name__ == "__main__":
    uvicorn.run("publisher:app", host="0.0.0.0", port=8002, workers=1, reload=True)

