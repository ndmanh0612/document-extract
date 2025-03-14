from PIL import Image, ImageDraw
from shapely.geometry import box, Polygon

import layoutparser as lp
import io


model = lp.Detectron2LayoutModel(
    "functions/model/config.yaml",
    "functions/model/model_final.pth",
    extra_config=["MODEL.ROI_HEADS.SCORE_THRESH_TEST", 0.8],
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