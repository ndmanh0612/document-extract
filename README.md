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
  - **file** (UploadFile, required): The file to be processed. This should be a valid file format for OCR processing.
  - **langs** (Form, optional, default: `"vi"`): The OCR languages to be used for extracting text. Options include `"vi"` for Vietnamese and `"en"` for English. By default, both Vietnamese and English (`"vi", "en"`) are used for processing.
  
- **Response:**

  ```json
  {
    "status": "success",
    "sessionId": "unique_session_id",
    "data": "Extracted content from the file"
  }
  ```

### 2. Webhook Upload File

- **Endpoint:** `/webhook-upload-file/`
- **Method:** `POST`
- **Parameters:**
  - **file** (UploadFile, required): The file to be processed. This should be a valid file format for OCR processing.
  - **callback_url** (HttpUrl, required): The URL to which the results will be sent via a webhook after processing.
  
- **Response:**

  ```json
  {
    "status": "success",
    "sessionId": "unique_session_id",
    "message": "Processing started successfully. The result will be sent via webhook."
  }
  ```
