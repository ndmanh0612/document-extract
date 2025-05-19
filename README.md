# **Setup & Run the Project**

## **1. Install Dependencies**

- Setup rabbitmq (with docker)

```bash
docker run -d --name rabbitmq \
  -p 5672:5672 -p 15672:15672 \
  -e RABBITMQ_DEFAULT_USER=admin \
  -e RABBITMQ_DEFAULT_PASS=admin123 \
  --restart=always \
  rabbitmq:3-management
```
- Install packages

```bash
sudo apt update
sudo apt install python3.10-dev
sudo apt install build-essential cmake
sudo apt install antiword libreoffice
python -m pip install --upgrade pip setuptools wheel
python -m pip install 'git+https://github.com/facebookresearch/detectron2.git'
pip install -r requirements_1.txt
pip install -r requirements_2.txt
```

## **2. Grant Permissions & Run the Script**

To ensure necessary permissions and execute the script, use these commands:

export OPENAI_API_KEY=...

export GEMINI_API_KEY=...

```sh
make run_all
```

Chi tiết api xử lý trong file OCR_API_Documentation.md
