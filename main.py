import os
import pypdfium2
from fastapi import FastAPI, HTTPException, UploadFile, File
from surya.recognition import RecognitionPredictor
from surya.detection import DetectionPredictor
from elasticsearch import Elasticsearch
from functions.process_file_doc_docx import extract_text_from_doc
from functions.process_pdf_file import index_file_pdf
from functions.process_img import index_image
from functions.process_epub import insert_epub_to_elasticsearch
from functions.process_excel import insert_excel_to_elasticsearch
from functions.process_odt import insert_odt_to_elasticsearch
from functions.process_powerpoint import insert_ppt_to_elasticsearch
# Load pretrain model
recognition_predictor = RecognitionPredictor()
detection_predictor = DetectionPredictor()

# Define elasticsearch
es = Elasticsearch(["http://localhost:1200"], basic_auth=("elastic", "infini_rag_flow"))

# define app
app = FastAPI()


@app.post("/upload_file/")
def upload_file(file: UploadFile = File(...), index_name: str = "documents", langs: str = "vi"):
    file_path = f"/tmp/{file.filename}"
    with open(file_path, "wb") as f:
        f.write(file.file.read())
    
    file_extension = file.filename.split(".")[-1].lower()
    
    if file_extension == "pdf":
        index_file_pdf(file_path, recognition_predictor, detection_predictor, langs, file, es, index_name)

    elif file_extension == "docx" or file_extension == "doc":
        extract_text_from_doc(file_path, es, index_name)
    
    elif file_extension == "epub":
        insert_epub_to_elasticsearch(file_path, es, index_name)
    
    elif file_extension == "odt":
        insert_odt_to_elasticsearch(file_path, es, index_name)

    elif file_extension == "xlsx" or file_extension == "xls" or file_extension == "ods":
        insert_excel_to_elasticsearch(file_path, es, index_name)
    
    elif file_extension == "ppt" or file_extension == "pptx":
        insert_ppt_to_elasticsearch(file_path, es, index_name)

    elif file_extension in ["jpg", "jpeg", "png", "tiff"]:
        index_image(file_path, recognition_predictor, detection_predictor, langs, file, es, index_name)

    else:
        os.remove(file_path)
        raise HTTPException(status_code=400, detail="Unsupported file type")
    
    os.remove(file_path)  # Xóa file sau khi xử lý
    return {"message": f"Processed file {file.filename} sucessful!"}


@app.delete("/delete_index/")
def delete_index(index_name: str = "pdf_ocr"):
    if es.indices.exists(index=index_name):
        es.indices.delete(index=index_name)
        return {"message": f"Đã xóa index {index_name} thành công!"}
    else:
        raise HTTPException(status_code=404, detail=f"Index {index_name} không tồn tại")

@app.get("/search/")
def search_text(query: str, k: int = 10, index_name: str = "documents"):
    search_body = {
        "query": {
            "match": {"text": query}
        },
        "sort": [
            {"_score": "desc"}  # Sắp xếp theo score giảm dần
        ]
    }
    response = es.search(index=index_name, body=search_body, size=k)
    results = [
        {
            "file_name": hit["_source"]["file_name"],
            "text": hit["_source"]["text"],
            "score": hit["_score"]  # Bao gồm cả score trong kết quả
        }
        for hit in response["hits"]["hits"]
    ]
    
    return {"results": results}
