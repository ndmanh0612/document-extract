from PIL import Image
import torch
import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def ocr_img(img_path, recognition_predictor, detection_predictor, langs=["vi"]):
    image = Image.open(img_path)
    predictions = recognition_predictor([image], [langs], detection_predictor)
    torch.cuda.empty_cache() 
    return predictions[0]


def index_to_elasticsearch(file_name, result, es, index_name):
    page_text = "\n".join([line.text for line in result.text_lines])
    doc = {"file_name": file_name, "page_number": '1', "text": page_text}
    es.index(index=index_name, document=doc)

def index_image(file_path, recognition_predictor, detection_predictor, langs, file, es, index_name):
    ocr_results = ocr_img(file_path, recognition_predictor, detection_predictor,[langs])
    index_to_elasticsearch(file.filename, ocr_results, es, index_name)
    logging.info(f"Process and save into Elasticsearch sucessful.")
