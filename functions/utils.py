import re

CHUNK_SIZE = 2048 
MIN_SENTENCE_SIZE = 200  

def postprocess_text(text):
    """Chuẩn hóa văn bản: thay tab, giảm khoảng trắng, cắt theo câu mà không bị ngắt ngang."""
    text = re.sub(r'\t+', ' ', text)  
    text = re.sub(r'\n+', '\n', text)  
    text = text.strip()

    sentences = re.split(r'(?<=[.!?…])\s+', text)
    chunks = []
    current_chunk = ""

    for sentence in sentences:
        if len(current_chunk) + len(sentence) <= CHUNK_SIZE:
            current_chunk += " " + sentence if current_chunk else sentence
        else:
            if len(current_chunk) >= MIN_SENTENCE_SIZE:
                chunks.append(current_chunk.strip())
            current_chunk = sentence  

    if current_chunk.strip():
        chunks.append(current_chunk.strip())

    return chunks