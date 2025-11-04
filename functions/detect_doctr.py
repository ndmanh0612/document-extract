from PIL import Image
from doctr.io import DocumentFile
from doctr.models.detection import detection_predictor
import numpy as np
import torch
import time
import cv2
import os

device = "cuda" if torch.cuda.is_available() else "cpu"
det_model = detection_predictor("db_resnet50", pretrained=True).to(device)

def group_boxes_by_line_and_sub_lines(boxes, y_threshold_ratio, horizontal_threshold):
    """Gom nhóm các text nhỏ lại thành sub-line

    Parameters
    ----------
    boxes : numpy.ndarray
        danh sách các box text
    y_threshold_ratio : float
        ngưỡng để xác định text thuộc 1 dòng
    horizontal_threshold : float
        ngưỡng để tách dòng text thành các sub-line

    Returns
    ----------
    final_sub_lines : List[bbox]
        danh sách các box text sau khi gom nhóm
    """
    boxes = np.array(boxes)
    sorted_idxs = np.argsort(boxes[:, 1])
    boxes_sorted = boxes[sorted_idxs]

    if boxes_sorted.size == 0:
        return []

    lines = []
    current_line = [boxes_sorted[0]]

    for box in boxes_sorted[1:]:
        box_y_center = (box[1] + box[3]) / 2
        current_line_y_centers = [(b[1] + b[3]) / 2 for b in current_line]
        mean_y_center = np.mean(current_line_y_centers)

        current_heights = [b[3] - b[1] for b in current_line]
        median_height = np.median(current_heights)

        if abs(box_y_center - mean_y_center) < median_height * y_threshold_ratio:
            current_line.append(box)
        else:
            lines.append(current_line)
            current_line = [box]
    if current_line:
        lines.append(current_line)

    final_sub_lines = []
    for line in lines:
        line_sorted = sorted(line, key=lambda b: b[0])
        sub_lines = []
        current_sub_line = [line_sorted[0]]
        for box in line_sorted[1:]:
            gap = box[0] - current_sub_line[-1][2]
            if gap > horizontal_threshold:
                sub_lines.append(current_sub_line)
                current_sub_line = [box]
            else:
                current_sub_line.append(box)
        if current_sub_line:
            sub_lines.append(current_sub_line)
        for sub_line in sub_lines:
            sub_line = np.array(sub_line)
            x_min, y_min = int(np.min(sub_line[:, 0])), int(np.min(sub_line[:, 1]))
            x_max, y_max = int(np.max(sub_line[:, 2])), int(np.max(sub_line[:, 3]))
            final_sub_lines.append((x_min, y_min, x_max, y_max))

    return final_sub_lines

def detect_text_boxes_batch(images, y_threshold_ratio=0.65, horizontal_threshold=18):
    """Detect các box text trong ảnh (đã che bảng)

    Parameters
    ----------
    images : List[PIL.Image]
        danh sách ảnh bảng
    y_threshold_ratio : float
        ngưỡng để xác định text thuộc 1 dòng. Defaults to 0.65
    horizontal_threshold : float
        ngưỡng để tách dòng text thành các sub-line. Defaults to 18

    Returns
    ----------
    all_boxes : List[List[bbox]]
        danh sách các box text của từng bảng
    """
    try:
        processed_images = [np.array(img.convert("RGB")) for img in images]
        detections = det_model(processed_images)

        all_boxes = []
        for i, det in enumerate(detections):
            h, w = images[i].size[::-1]
            boxes_norm = det["words"][:, :4]
            boxes = (boxes_norm * np.array([w, h, w, h])).astype(int)
            sorted_boxes = group_boxes_by_line_and_sub_lines(boxes, y_threshold_ratio, horizontal_threshold)
            all_boxes.append(sorted_boxes)

        return all_boxes
    except Exception as e:
        print(f"Lỗi trong việc detect box text của ảnh không có bảng")
        raise e

def detect_table_boxes_batch(images, y_threshold_ratio=0.2, horizontal_threshold=0.5):
    """Detect các box text trong ảnh bảng

    Parameters
    ----------
    images : List[PIL.Image]
        danh sách ảnh bảng
    y_threshold_ratio : float
        ngưỡng để xác định text thuộc 1 dòng. Defaults to 0.2
    horizontal_threshold : float
        ngưỡng để tách dòng text thành các sub-line. Defaults to 0.5

    Returns
    ----------
    all_boxes : List[List[bbox]]
        danh sách các box text của từng bảng
    """
    try:
        processed_images = [np.array(img.convert("RGB")) for img in images]
        detections = det_model(processed_images)

        all_boxes = []
        for i, det in enumerate(detections):
            h, w = images[i].size[::-1]
            boxes_norm = det["words"][:, :4]
            boxes = (boxes_norm * np.array([w, h, w, h])).astype(int)
            sorted_boxes = group_boxes_by_line_and_sub_lines(boxes, y_threshold_ratio, horizontal_threshold)
            all_boxes.append(sorted_boxes)

        return all_boxes
    except Exception as e:
        print(f"Lỗi trong việc detect box text của ảnh bảng")
        raise e

# def draw_boxes_on_images(images, all_boxes, output_folder="/mnt/chientm/output"):
#     for i, (img, boxes) in enumerate(zip(images, all_boxes)):
#         img_np = np.array(img.convert("RGB"))  # Chuyển PIL Image sang numpy array
#         for (x_min, y_min, x_max, y_max) in boxes:
#             cv2.rectangle(img_np, (x_min, y_min), (x_max, y_max), (0, 255, 0), 2)  # Vẽ bounding box màu xanh lá
#         output_path = f"{output_folder}/output_{i}.jpg"
#         success = cv2.imwrite(output_path, cv2.cvtColor(img_np, cv2.COLOR_RGB2BGR))
#         if not success:
#             print(f"Failed to save image: {output_path}")
#         else:
#             print(f"Saved image: {output_path}")

