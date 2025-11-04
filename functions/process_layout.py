from shapely.geometry import box, Polygon
from surya.table_rec import TableRecPredictor
from sklearn.cluster import DBSCAN
from collections import defaultdict
from vietocr.tool.config import Cfg
from ultralytics import YOLO
from functions.vietocr_doctr import VietOCRDoctrPredictor
from functions.detect_doctr import detect_table_boxes_batch
import numpy as np
import torch
import json
import time
import cv2
import io
import os

device = "cuda" if torch.cuda.is_available() else "cpu"

config = Cfg.load_config_from_file(
    "functions/model/config_vietocr.yaml"
)
config["cnn"]["pretrained"] = False
config["device"] = device
vietocr_detector = VietOCRDoctrPredictor(config)
surya_table_predictor = TableRecPredictor(device=device)

yolov8n_layout = YOLO("functions/model/yolov8_layout.pt").to(device)

def detect_layout(img_list_np, model_doclayout_table, device):
    """Detect tọa độ bảng và layout trong danh sách ảnh.

    Parameters
    ----------
    img_list_np : List
        danh sách ảnh dạng numpy.

    Returns
    -------
    batch_table_results : List[List[bbox]]
        danh sách tọa độ các bảng trong từng trang.
    batch_layout_results : List[List[{'bbox': bbox}]]
        danh sách tọa độ các box layout trong từng trang.
    batch_avatar_results : List[List[bbox]]
        danh sách tọa độ các ảnh avatar trong từng trang.
    """
    try:
        img_list_bgr = [cv2.cvtColor(img, cv2.COLOR_BGR2RGB) for img in img_list_np]
        det_results_table = model_doclayout_table.predict(
            img_list_bgr, imgsz=1024, conf=0.9, device=device,
        )

        batch_table_results = []
        for det_res in det_results_table:
            table_result = []
            for box in det_res.boxes:
                if det_res.names[int(box.cls[0])] == "table":
                    x1, y1, x2, y2 = map(float, box.xyxy[0])
                    table_result.append((x1, y1, x2, y2))
            batch_table_results.append(table_result)

        batch_layout_results = []
        batch_avatar_results = []
        results_layouts = yolov8n_layout.predict(
            img_list_bgr, imgsz=1024, device=device, conf=0.4, iou=0.01, verbose=False
        )
        for det_res in results_layouts:
            layout_result = []
            list_avatar = []
            for box in det_res.boxes:
                if det_res.names[int(box.cls[0])] == "image":
                    x1, y1, x2, y2 = map(float, box.xyxy[0])
                    list_avatar.append((x1, y1, x2, y2))
                else:
                    x1, y1, x2, y2 = map(float, box.xyxy[0])
                    layout_result.append({"bbox": (x1, y1, x2, y2)})
            batch_layout_results.append(layout_result)
            batch_avatar_results.append(list_avatar)

        return batch_table_results, batch_layout_results, batch_avatar_results

    except Exception as e:
        raise ValueError(f"Lỗi detect layout của ảnh: {e}")


def post_process_layout(
    ocr_texts,
    text_positions,
    list_layout_page,
    table_markdowns,
    table_positions,
    page_tables,
):
    """Hậu xử lý để sắp xếp các box của bảng và text theo từng trang.

    Parameters
    ----------
    ocr_texts : List[List[str]]
        danh sách các text trong từng trang
    text_positions : List[List[bbox]]
        danh sách tọa độ các box text trong từng trang
    list_layout_page : List[List[{'bbox'}]]
        danh sách tọa độ các box layout trong từng trang
    table_markdowns : List[str]
        danh sách nội dung từng bảng
    table_positions : List[bbox]
        danh sách tọa độ từng bảng
    page_tables : List[idx]
        danh sách bảng thuộc trang nào

    Returns
    -------
    full_text : List[str]
        danh sách nội dung các trang đã ghép bảng và text
    """
    # Kiểm tra số lượng các phần tử của mảng bằng nhau
    assert len(ocr_texts) == len(list_layout_page), "Danh sách text trang và danh sách layout trang không bằng nhau"
    if table_markdowns:
        assert len(table_markdowns) == len(page_tables), "Danh sách text của bảng và danh sách vị trí của bảng không bằng nhau"

    page_texts = []
    for ocr_text, text_position, layout_page in zip(
        ocr_texts, text_positions, list_layout_page
    ):
        if not ocr_text:
            page_texts.append([])
        else:
            # Gộp lại để sort
            combined = list(zip(text_position, ocr_text))

            # Sort theo y1 (trên xuống), rồi x1 (trái sang phải)
            combined_sorted = sorted(combined, key=lambda item: (item[0][1], item[0][0]))

            # Tách kết quả
            sorted_boxes = [item[0] for item in combined_sorted]
            sorted_texts = [item[1] for item in combined_sorted]

            new_bbox = []
            for layout in layout_page:
                layout["texts"] = []
            for text, position in zip(sorted_texts, sorted_boxes):
                text_box = box(*position)
                area_text = text_box.area
                candidate_layouts = []
                
                if area_text > 0:
                    for layout in layout_page:
                        layout_box = box(*layout["bbox"])
                        area_intersection = layout_box.intersection(text_box).area

                        if area_intersection / area_text > 0.4:
                            candidate_layouts.append((layout, layout_box, area_intersection))

                # Nếu có nhiều layout thỏa mãn, chọn layout lớn nhất có thể
                if candidate_layouts:
                    best_layout = max(candidate_layouts, key=lambda x: x[1].area)[0]
                    best_layout["texts"].append(text)
                # Nếu không thì là 1 layout riêng
                else:
                    new_bbox.append((position, text))
            for layout in layout_page:
                if layout["texts"]:
                    new_bbox.append((layout["bbox"], "\n".join(layout["texts"])))
            page_texts.append(new_bbox)
    if table_markdowns is not None:
        for table_markdown, tables_position, page_table in zip(
            table_markdowns, table_positions, page_tables
        ):
            if table_markdown:
                page_texts[page_table].append((tables_position, table_markdown))

    full_text = []
    for idx, boxes in enumerate(page_texts):
        if not boxes:
            full_text.append("")
        else:
            sorted_boxes = sorted(boxes, key=lambda box: (box[0][1], box[0][0]))
            page_text = "\n".join(box[-1] for box in sorted_boxes)
            full_text.append(page_text)

    return full_text


def post_process_pdf_text(text_pages, images, list_tables_page, list_layout_page):
    """Hậu xử lý để sắp xếp các box của bảng và text theo từng trang.

    Parameters
    ----------
    text_pages : List[(List[str], List[bbox])]
        danh sách texts và positions trong từng trang
    images : List[PIL.Image]
        danh sách ảnh các trang
    list_tables_page : List[List[bbox]]
        danh sách tọa độ từng bảng trong từng trang
    list_layout_page : List[List[{'bbox'}]]
        danh sách tọa độ các box layout trong từng trang

    Returns
    ----------
    full_text : List[str]
        danh sách nội dung các trang đã ghép bảng và text
    """
    image_tables = []  # ảnh bảng
    table_positions = []  # vị trí bảng trong ảnh
    page_tables = []  # bảng thuộc về ảnh nào

    table_markdowns = ""

    text_tables = []
    ocr_texts = []
    text_positions = []
    for (text_page, text_position_page), (idx, image), list_tables in zip(text_pages, enumerate(images), list_tables_page):
        if not text_page:
            ocr_texts.append([])
            text_positions.append([])
        else:
            visited = {}
            text_layout = []
            text_position_layout = []
            for text in text_page:
                visited[text] = True
            for table in list_tables:
                text_table = []
                text_position = []
                x1, y1, x2, y2 = table
                table_bbox = box(*table)
                image_table = image.crop((x1, y1, x2, y2))
                image_tables.append(image_table)
                table_positions.append((x1, y1, x2, y2))
                page_tables.append(idx)

                for text, position in zip(text_page, text_position_page):
                    text_bbox = box(*position)
                    text_area = text_bbox.area
                    intersection_area = table_bbox.intersection(text_bbox).area

                    if text_area > 0 and intersection_area / text_area >= 0.5:
                        text_table.append(text)
                        text_position.append(position)
                        visited[text] = False
                text_tables.append((text_table, text_position))
            for text, position in zip(text_page, text_position_page):
                if visited[text] == True:
                    text_layout.append(text)
                    text_position_layout.append(position)
            ocr_texts.append(text_layout)
            text_positions.append(text_position_layout)

    if image_tables:
        # table_markdowns = table_recognition(image_tables, text_tables)
        assert len(image_tables) == len(text_tables), "Danh sách ảnh bảng và text của ảnh bảng không bằng nhau"
        table_markdowns = []
        for (list_text_table, list_text_position) in text_tables:
            table_text = "\n".join(text for text in list_text_table)
            table_markdowns.append(table_text.strip())


    full_text = post_process_layout(
        ocr_texts,
        text_positions,
        list_layout_page,
        table_markdowns,
        table_positions,
        page_tables,
    )

    return full_text


def clean_text(text):
    lines = text.split("\n")
    cleaned_lines = []

    for line in lines:
        line = line.strip()
        # Nếu dòng hiện tại không bắt đầu bằng chữ thường và không phải dòng đầu tiên
        if line and line[0].islower() and cleaned_lines:
            cleaned_lines[-1] += " " + line  # Nối với dòng trước đó
        else:
            cleaned_lines.append(line)

    return "\n".join(cleaned_lines)


def process_text_cell(words_with_boxes):
    word_positions = np.array(
        [((x1 + x2) / 2, (y1 + y2) / 2) for (x1, y1, x2, y2), _ in words_with_boxes]
    )

    # Dùng DBSCAN để nhóm từ thành các dòng dựa trên vị trí y_center
    dbscan = DBSCAN(eps=10, min_samples=1, metric="euclidean").fit(
        word_positions[:, 1].reshape(-1, 1)
    )
    labels = dbscan.labels_

    # Gom từ theo dòng
    lines = {}
    for idx, label in enumerate(labels):
        if label not in lines:
            lines[label] = []
        lines[label].append(words_with_boxes[idx])

    # Sắp xếp theo dòng (theo tọa độ y), rồi trong mỗi dòng sắp xếp từ trái sang phải (theo x_min)
    sorted_lines = sorted(
        lines.values(), key=lambda line: np.mean([bbox[1] for bbox, _ in line])
    )
    sorted_text = [
        " ".join(word for _, word in sorted(line, key=lambda x: x[0][0]))
        for line in sorted_lines
    ]

    return "\n".join(sorted_text)


def get_text_table(list_image):
    """Lấy text của ảnh bảng

    Parameters
    ----------
    list_image : List[PIL.Image]
        danh sách ảnh bảng PIL.Image

    Returns
    ----------
    text_tables : List[(List[str], List[bbox])]
        danh sách texts và bboxes của từng ảnh bảng
    """

    s_time = time.time()
    text_tables = []
    bbox_text_tables = detect_table_boxes_batch(list_image)
    for image, bbox_text_table in zip(list_image, bbox_text_tables):
        if not bbox_text_table:
            text_tables.append(([], []))
        else:
            image_texts = []
            text_positions = []
            for bbox in bbox_text_table:
                x_min, y_min, x_max, y_max = bbox
                image_texts.append(image.crop((x_min, y_min, x_max, y_max)))
                text_positions.append((x_min, y_min, x_max, y_max))
            print(f"Time crop ảnh: {round(time.time() - s_time, 4)}")
            s_time = time.time()
            texts = vietocr_detector.predict_batch(image_texts)
            print(f"Time ocr text ảnh: {round(time.time() - s_time, 4)}")
            s_time = time.time()
            text_tables.append((texts, text_positions))

    return text_tables


def table_recognition(list_image, text_images):
    """Detect cell rồi map text vào ô trong bảng, trả về nội dung bảng

    Parameters
    ----------
    list_image : List[PIL.Image]
        danh sách ảnh bảng PIL.Image
    text_images : List[(List[str], List[bbox])]
        danh sách text và position trong từng ảnh bảng

    Returns
    ----------
    table_texts : List[str]
        danh sách nội dung từng ảnh bảng
    """
    # Kiểm tra list_images và text_images có cùng số phần tử
    assert len(list_image) == len(text_images), "Danh sách ảnh bảng và text của ảnh bảng không bằng nhau"

    table_predictions = surya_table_predictor(list_image, batch_size=32)
    table_texts = []
    for table, (texts, text_positions) in zip(table_predictions, text_images):
        try:
            if not table:
                table_texts.append("")
            else:
                json_data = []
                for cell in table.cells:
                    json_data.append(
                        {
                            "bbox": cell.bbox,
                            "texts": [],
                            "cell_id": cell.cell_id,
                            "row_id": cell.row_id,
                            "col_id": cell.col_id,
                            "rowspan": cell.rowspan,
                            "colspan": cell.colspan,
                            "merge_up": cell.merge_up,
                            "merge_down": cell.merge_down,
                        }
                    )

                json_data = merged_cells(json_data)

                for text, position in zip(texts, text_positions):
                    text_bbox = box(*position)
                    text_area = text_bbox.area
                    best_iou = 0
                    best_cell = None

                    for cell in json_data:
                        cell_bbox = box(*cell["bbox"])
                        intersection_area = cell_bbox.intersection(text_bbox).area
                        iou = intersection_area / text_area if text_area > 0 else 0

                        if iou > best_iou:
                            best_iou = iou
                            best_cell = cell
                
                    if best_cell is not None:
                        best_cell["texts"].append((position, text))

                for cell in json_data:
                    try:
                        if cell["texts"]:
                            cell["texts"] = process_text_cell(cell["texts"])
                        else:
                            cell["texts"] = []
                    except Exception as e:
                        print("Lỗi khi xử lý text trong cell")
                        raise e
                table_text = generate_table_string(json_data)
                table_texts.append(table_text)
        except Exception as e:
            print("Lỗi khi chuyển table text sang string")
            raise e
    return table_texts


def merged_cells(cells):
    """
    Nhận vào danh sách các thông tin về cell trong bảng:
        {bbox, texts, cell_id, row_id, col_id, rowspan, colspan, merge_up, merge_down}
    """
    cell_map = {(cell["row_id"], cell["col_id"]): cell for cell in cells}
    merged_table_texts = []
    visited = set()

    def find_bottom_cell(row, col):
        """Đệ quy tìm ô dưới cùng trong chuỗi merge"""
        next_cell = cell_map.get((row + 1, col))
        if next_cell and next_cell.get("merge_up"):
            return find_bottom_cell(row + 1, col)
        return cell_map[(row, col)]

    for cell in cells:
        row, col = cell["row_id"], cell["col_id"]
        if (row, col) in visited:
            continue

        if cell.get("merge_down"):
            bottom_cell = find_bottom_cell(row, col)
            if bottom_cell["row_id"] > row:  # Đảm bảo có merge hợp lệ
                merged_bbox = [
                    cell["bbox"][0],  # x1 giữ nguyên
                    cell["bbox"][1],  # y1 giữ nguyên (của ô trên cùng)
                    bottom_cell["bbox"][2],  # x2 giữ nguyên
                    bottom_cell["bbox"][3],  # y2 từ ô dưới cùng
                ]
                merged_cell = {
                    **cell,
                    "bbox": merged_bbox,
                    "rowspan": bottom_cell["row_id"] - row + 1,
                    "colspan": cell["colspan"],
                }
                merged_table_texts.append(merged_cell)

                # Đánh dấu các ô đã merge
                for r in range(row, bottom_cell["row_id"] + 1):
                    visited.add((r, col))
                continue

        merged_table_texts.append(cell)  # Nếu không merge, giữ nguyên
        visited.add((row, col))

    return merged_table_texts


def generate_table_string(cells):
    # Xây dựng bảng dưới dạng dictionary với key là (row_id, col_id)
    table = defaultdict(lambda: "")
    max_row, max_col = 0, 0

    for cell in cells:
        row, col = cell["row_id"], cell["col_id"]
        text = cell["texts"]
        if isinstance(text, list):
            text = " ".join(text)
        text = clean_text(text)

        rowspan, colspan = cell.get("rowspan", 1), cell.get("colspan", 1)

        for r in range(row, row + rowspan):
            for c in range(col, col + colspan):
                table[(r, c)] = text

        max_row = max(max_row, row + rowspan - 1)
        max_col = max(max_col, col + colspan - 1)

    # Xây dựng chuỗi thể hiện bảng
    table_string = "-" * 50 + "\n"
    for r in range(max_row + 1):
        row_texts = []
        for c in range(max_col + 1):
            row_texts.append(table.get((r, c), ""))
        table_string += " | ".join(row_texts) + "\n" + "-" * 50 + "\n"

    return table_string

