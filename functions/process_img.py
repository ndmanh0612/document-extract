from PIL import Image
import torch
import logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def ocr_img(img_path, recognition_predictor, detection_predictor, langs=["vi"]):
    image = Image.open(img_path)
    predictions = recognition_predictor([image], [langs], detection_predictor)
    torch.cuda.empty_cache() 
    return predictions[0]


def join_text(result):
    page_text = "\n".join([line.text for line in result.text_lines])
    return [page_text]


def parse_image(file_path, recognition_predictor, detection_predictor, langs, file):
    ocr_results = ocr_img(file_path, recognition_predictor, detection_predictor,[langs])
    return join_text(file.filename, ocr_results)
    