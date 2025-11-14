import logging

def find_date_type(data):
    title_dates = []
    title_daterange = []

    if isinstance(data, dict):
        if data.get("type") == "date":
            title_dates.append(data.get("title"))
        elif data.get("type") == "daterange":
            title_daterange.append(data.get("title"))
        # Kiểm tra các nested keys như "properties", "children", ...
        for key in ["properties", "children"]:
            if key in data:
                dates, dateranges = find_date_type(data[key])
                title_dates.extend(dates)
                title_daterange.extend(dateranges)

    elif isinstance(data, list):
        for item in data:
            dates, dateranges = find_date_type(item)
            title_dates.extend(dates)
            title_daterange.extend(dateranges)

    return title_dates, title_daterange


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


def replace_datetime(obj, list_key_dates, list_key_daterange):
    if isinstance(obj, dict):
        for key in obj:
            if key in list_key_dates:
                obj[key] = parse_date(obj[key].get("value", ""))
            elif key in list_key_daterange:
                obj[key] = parse_daterange(obj[key])
            else:
                replace_datetime(obj[key], list_key_dates, list_key_daterange)
    elif isinstance(obj, list):
        for item in obj:
            replace_datetime(item, list_key_dates, list_key_daterange)

