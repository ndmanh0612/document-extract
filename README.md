# **Setup & Run the Project**

## **1. Install Dependencies**

To install the required packages and libraries, run the following commands:

```sh
sudo apt install antiword libreoffice
python -m pip install 'git+https://github.com/facebookresearch/detectron2.git'
pip install -r requirements.txt
```

## **2. Grant Permissions & Run the Script**

To ensure necessary permissions and execute the script, use these commands:

```sh
chmod +x run.sh
./run.sh
```

## **3. API Endpoints**

### 1. Upload File Directly

- **Endpoint:** `/upload-file/`
- **Method:** `POST`
- **Parameters:**
  - **file** (UploadFile, required): The file to be processed.
  - **callback_url** (Form, optional): The URL to send the results to.
  - **langs** (Form, optional, default: `"vi"`): The OCR language (options: `vi`, `en`).
  
- **Response:**

  ```json
  {
    "content": ["Nội dung trích xuất từ file"]
  }
  ```

### 2. Webhook Upload File

- **Endpoint:** `/webhook-upload-file/`
- **Method:** `POST`
- **Parameters:**
  - **file** (UploadFile, required): The file to be processed.
  - **callback_url** (HttpUrl, required): The URL to send the results to via webhook.

- **Response:**

  ```json
  {
    "sessionId": "unique_session_id",
    "message": "Processing started, results will be sent via webhook."
  }
  ```