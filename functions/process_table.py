from PIL import Image, ImageDraw
from shapely.geometry import box, Polygon
from surya.table_rec import TableRecPredictor
from surya.recognition import RecognitionPredictor
from surya.detection import DetectionPredictor

import layoutparser as lp
import io

recognition_predictor = RecognitionPredictor()
detection_predictor = DetectionPredictor()
table_rec_predictor = TableRecPredictor()


model = lp.Detectron2LayoutModel(
    # "lp://TableBank/faster_rcnn_R_101_FPN_3x/config",
    "model/config.yaml",
    "model/model_final.pth",
    extra_config=["MODEL.ROI_HEADS.SCORE_THRESH_TEST", 0.8],
    #  label_map={0: "Text", 1: "Title", 2: "List", 3: "Table", 4: "Figure"})
    label_map={0: "Table"},
)


def detect_table(image_bytes):
    """Nhận vào image_bytes và xử lý bằng layoutparser"""
    try:
        bboxes = []
        image = Image.open(io.BytesIO(image_bytes))
        layout = model.detect(image)

        for box in layout._blocks:
            bboxes.append(
                {
                    "x1": box.block.x_1,
                    "y1": box.block.y_1,
                    "x2": box.block.x_2,
                    "y2": box.block.y_2,
                }
            )

        return bboxes
    except Exception as e:
        raise ValueError(f"Lỗi xử lý ảnh: {e}")


def merge_polygons(cells):
    if not cells:
        return None

    all_points = [point for cell in cells for point in cell.polygon]
    x_min = min(p[0] for p in all_points)
    y_min = min(p[1] for p in all_points)
    x_max = max(p[0] for p in all_points)
    y_max = max(p[1] for p in all_points)

    return [
        (x_min, y_min),
        (x_max, y_min),
        (x_max, y_max),
        (x_min, y_max),
    ]


def clean_text(text):
    lines = text.split("\n")
    cleaned_lines = []

    for line in lines:
        line = line.strip()  # Loại bỏ khoảng trắng thừa

        # Nếu dòng hiện tại không bắt đầu bằng chữ thường và không phải dòng đầu tiên
        if line and line[0].islower() and cleaned_lines:
            cleaned_lines[-1] += " " + line  # Nối với dòng trước đó
        else:
            cleaned_lines.append(line)

    return "\n".join(cleaned_lines)


def split_merged_cells(merged_groups):
    split_cells = []

    for cell in merged_groups:
        row_id = cell["row_id"]
        col_id = cell["col_id"]
        rowspan = cell["rowspan"]
        colspan = cell["colspan"]
        merged_bbox = cell["merged_bbox"]

        # Tạo từng cell nhỏ với cùng bbox nhưng thay đổi row_id và col_id
        for r in range(rowspan):
            for c in range(colspan):
                split_cells.append(
                    {
                        "row_id": row_id + r,
                        "col_id": col_id + c,
                        "merged_bbox": merged_bbox,  # Giữ nguyên bbox
                    }
                )

    return split_cells


def group_merged_cells(cells):
    cell_map = {}
    merged_groups = []

    for cell in cells:
        row_id = cell.row_id
        col_id = cell.col_id
        merge_up = bool(cell.merge_up)
        merge_down = bool(cell.merge_down)

        # Nếu ô này đã nằm trong nhóm nào đó, bỏ qua
        if (row_id, col_id) in cell_map:
            continue

        # Nếu ô merge xuống, tìm ô merge lên tương ứng
        group = [cell]
        next_row = row_id + 1

        while merge_down:
            next_cell = next(
                (c for c in cells if c.row_id == next_row and c.col_id == col_id), None
            )
            if next_cell and bool(next_cell.merge_up):
                group.append(next_cell)
                cell_map[(next_cell.row_id, next_cell.col_id)] = group
                next_row += 1
                merge_down = bool(next_cell.merge_down)
            else:
                break

        merged_polygon = merge_polygons(group)

        merged_bbox = [
            min(cell.bbox[0] for cell in group),
            min(cell.bbox[1] for cell in group),
            max(cell.bbox[2] for cell in group),
            max(cell.bbox[3] for cell in group),
        ]
        for cell in group:
            merged_groups.append(
                {
                    "row_id": cell.row_id,
                    "col_id": cell.col_id,
                    "rowspan": cell.rowspan,
                    "colspan": cell.colspan,
                    "merged_bbox": merged_bbox,
                    "merged_polygon": merged_polygon,
                }
            )

        cell_map[(row_id, col_id)] = group

    return merged_groups


def table_recognition(image, langs):
    json_data = []

    text_lines = infer_ocr(image, langs)

    # vì đã crop ảnh nên luôn chỉ có 1 table
    table_predictions = table_rec_predictor([image])

    for table in table_predictions:
        merged_groups = group_merged_cells(table.cells)
        # Tách các cell gộp thành các cell nhỏ
        split_cells = split_merged_cells(merged_groups)

    for text_data in text_lines:
        text_bbox = box(*text_data.bbox)
        text_area = text_bbox.area

        for cell in split_cells:
            merged_bbox = box(*cell["merged_bbox"])
            intersection_area = merged_bbox.intersection(text_bbox).area
            threshold = 0.9

            if intersection_area / text_area >= threshold:
                if "texts" not in cell:
                    cell["texts"] = []
                cell["texts"].append(text_data.text)

    for cell in split_cells:
        if cell.get("texts", False):
            text_line = "\n".join(cell["texts"])
            text_line = clean_text(text_line)
            json_data.append(
                {
                    "text": text_line.strip(),
                    "row_id": cell["row_id"],
                    "col_id": cell["col_id"],
                }
            )
        else:
            json_data.append(
                {"text": "", "row_id": cell["row_id"], "col_id": cell["col_id"]}
            )
    return json_data


def convert_table_matrix(table_json):
    # Tìm số hàng và số cột lớn nhất
    max_row = max(cell["row_id"] for cell in table_json)
    max_col = max(cell["col_id"] for cell in table_json)

    # Khởi tạo ma trận rỗng
    table_matrix = [["" for i in range(max_col + 1)] for j in range(max_row + 1)]

    # Điền dữ liệu vào ma trận
    for cell in table_json:
        row, col, text = cell["row_id"], cell["col_id"], cell["text"]
        table_matrix[row][col] = text

    return table_matrix


def matrix_to_markdown(matrix):
    if not matrix or not all(
        isinstance(row, list) and len(row) == len(matrix[0]) for row in matrix
    ):
        raise ValueError("Ma trận không hợp lệ hoặc không có số cột đồng nhất.")

    num_cols = len(matrix[0])

    # Tạo hàng phân cách cột
    markdown_str = f"| {' | '.join(['---'] * num_cols)} |\n"

    for row in matrix:
        markdown_str += f"| {' | '.join(cell if isinstance(cell, str) else str(cell) for cell in row)} |\n"

    return markdown_str


def infer_ocr(image, langs):
    if not isinstance(langs, list):
        langs = [langs]
    predictions = recognition_predictor([image], [langs], detection_predictor)
    return predictions[0].text_lines