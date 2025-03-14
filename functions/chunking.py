import re

def clean_text(text):
    lines = text.split("\n")
    cleaned_lines = []

    for line in lines:
        line = line.strip()

        # Nếu dòng hiện tại không bắt đầu bằng chữ thường và không phải dòng đầu tiên
        if line and line[0].islower() and cleaned_lines:
            cleaned_lines[-1] += " " + line
        else:
            cleaned_lines.append(line)

    return "\n".join(cleaned_lines)


def chunk_text(text: str, max_length: int = 10000) -> list:
    """
    Chia nhỏ văn bản thành các đoạn có độ dài tối đa max_length, đảm bảo không cắt giữa câu.
    """
    text = clean_text(text)  # Làm sạch văn bản trước khi xử lý
    sentences = re.split(r'(?<=[.!?])\s+', text)  # Tách văn bản thành câu
    chunks = []
    current_chunk = ""
    
    for sentence in sentences:
        if len(current_chunk) + len(sentence) <= max_length:
            current_chunk += (" " if current_chunk else "") + sentence
        else:
            if current_chunk:
                chunks.append(current_chunk)
            current_chunk = sentence
    
    if current_chunk:
        chunks.append(current_chunk)
    
    return chunks