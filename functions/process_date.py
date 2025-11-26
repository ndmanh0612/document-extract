import logging

def find_date_type(json_field: dict):
    """
    Tìm tất cả field có type == "datetime" hoặc "daterange".
    Trả về:
      - title_dates:      list path các trường datetime
      - title_daterange:  list path các trường daterange

    Path dạng dot path:
        ["profile.ngay_sinh", "lich_hen[].thoi_gian_bat_dau", ...]
    """
    title_dates = []
    title_dateranges = []

    def _search(node, path):
        """Đệ quy duyệt theo cấu trúc field."""
        if isinstance(node, dict):
            node_type = node.get("type")
            if node_type in ("datetime", "dateofbirth"):
                title_dates.append(".".join(path))

            elif node_type == "daterange":
                title_dateranges.append(".".join(path))

            if node_type == "object" and "properties" in node:
                for key, sub in node["properties"].items():
                    _search(sub, path + [key])
                return
            
            if node_type == "array" and "items" in node:
                _search(node["items"], path + ["[]"])
                return
            
            if "type" not in node and "properties" not in node and "items" not in node:
                for key, sub in node.items():
                    _search(sub, path + [key])
                return

            return

        if isinstance(node, list):
            for sub in node:
                _search(sub, path + ["[]"])
            return

    for key, value in json_field.items():
        _search(value, [key])

    return title_dates, title_dateranges


def parse_date(date_str):
    if not date_str:
        return date_str
    if any(char.isdigit() or char == '/' for char in date_str):
        try:
            if "/" in date_str:
                parts = date_str.strip().split("/")
            elif "." in date_str:
                parts = date_str.strip().split(".")
            elif "-" in date_str:
                parts = date_str.strip().split("-")
            else:
                parts = date_str.strip().split()
            if len(parts) == 1:
                # Chỉ có năm
                return f"01/01/{parts[0]}"
            elif len(parts) == 2:
                # Có tháng và năm
                return f"01/{parts[0].zfill(2)}/{parts[1]}"
            elif len(parts) == 3:
                # Đủ ngày, tháng, năm
                return f"{parts[0].zfill(2)}/{parts[1].zfill(2)}/{parts[2]}"
            else:
                return ""
        except Exception as e:
            logging.error(f"❌ Lỗi parse thời gian!!")
            return ""
    if all(word.isalpha() for word in date_str.strip().split()):
        return ""


def parse_daterange(daterange):
    if not isinstance(daterange, dict):
        return daterange
    time_from = daterange.get("from", "")
    time_from = parse_date(time_from)
    time_to = daterange.get("to", "")
    time_to = parse_date(time_to)
    return {"from": time_from, "to": time_to}


def replace_datetime(result_extract, path_dates, path_dateranges):
    """
    Replace datetime and daterange values inside result_extract according to paths.

    - path_dates: list of dot-paths where type == "datetime"
        e.g. ["thong_tin_chung.birthday", "events[].start"]
    - path_dateranges: list of dot-paths where type == "daterange"
        e.g. ["work.time", "projects.[].period"]

    The function mutates result_extract in-place and also returns it.
    """

    def _apply_func_to_path(obj, parts, func):
        """
        Apply func to the target(s) indicated by parts.
        func receives the existing value and should return the new value.
        """
        if not parts:
            return

        part = parts[0]
        if part == "[]":
            if isinstance(obj, list):
                if len(parts) == 1:
                    for i in range(len(obj)):
                        try:
                            obj[i] = func(obj[i])
                        except Exception:
                            pass
                else:
                    for item in obj:
                        _apply_func_to_path(item, parts[1:], func)
            else:
                return
            return

        if isinstance(obj, dict):
            if part not in obj:
                return
            if len(parts) == 1:
                try:
                    obj[part] = func(obj[part])
                except Exception:
                    pass
                return
            next_part = parts[1]
            if next_part == "[]":
                if not isinstance(obj.get(part), list):
                    return
                _apply_func_to_path(obj[part], parts[1:], func)
                return
            else:
                if not isinstance(obj.get(part), dict):
                    return
                _apply_func_to_path(obj[part], parts[1:], func)
                return

        if isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict):
                    _apply_func_to_path(item, parts, func)
            return

        return

    for path in path_dates or []:
        parts = path.split(".")
        def _func_datetime(value):
            if isinstance(value, list):
                return [parse_date(v) if isinstance(v, str) else v for v in value]
            if isinstance(value, dict):
                return value
            try:
                return parse_date(value) if isinstance(value, str) else value
            except Exception:
                return value

        _apply_func_to_path(result_extract, parts, _func_datetime)

    for path in path_dateranges or []:
        parts = path.split(".")

        def _func_daterange(value):
            if isinstance(value, dict):
                try:
                    return parse_daterange(value)
                except Exception:
                    return value
            if isinstance(value, str):
                parsed = parse_date(value)
                return {"from": parsed or "", "to": ""}
            if isinstance(value, list):
                new_list = []
                for v in value:
                    if isinstance(v, dict):
                        new_list.append(parse_daterange(v))
                    else:
                        new_list.append(v)
                return new_list
            return value

        _apply_func_to_path(result_extract, parts, _func_daterange)

    return result_extract