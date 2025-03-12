from PIL import Image, ImageDraw
from typing import List
from openai import OpenAI
import os
import base64
import logging
import io

DEFAULT_PARSE_IMAGE_SYSTEM_PROMT = r"""You are an AI assistant that processes images. Your task is to transcribe the content from the image into markdown format.

1. Do not use any '#' for a), b), c),... etc or 1), 2), 3),...etc
2. If you encounter a equation, notice the following rules:
    - The equation can be on multiple lines, detect all the lines of the equation.
- Convert the method in the image into a single latex block with all expressions inside a pair of dollar signs ($$). Try to get both legs before and after the equal sign(=) (i.e. $$ \text{Gross bonus amount} = \text{Bonus} \times \left(100 - \frac{\text{Date of absent in a year}}{22 \times 12}\right) $$)
3. Only respond with the markdown content, without any additional explanation or description.
4. Don't annotate ```markdown  in the response
"""

USER_PARSE_IMAGE_PROMPT = "Transcribe the content from the image into markdown format."

api_key = os.getenv('OPENAI_API_KEY')
client = OpenAI(api_key=api_key)

def _chat_with_images(
    images: List[Image.Image],  # List of PIL Image objects
    system_prompt: str,
    user_prompt: str,
    model: str = "gpt-4o-mini",
):
    images = [image.convert("RGB") for image in images]
    # Convert the images to base64
    base64_images = []
    for image in images:
        buffered = io.BytesIO()
        image.save(buffered, format="JPEG")
        base64_images.append(base64.b64encode(buffered.getvalue()).decode("utf-8"))
    content = []
    content.append({"type": "text", "text": user_prompt})
    for base64_image in base64_images:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"},
            }
        )
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content},
        ],
    )
    logging.info(
        f"Model: {model}, Token usage - Total: {response.usage.total_tokens}, Completion: {response.usage.completion_tokens}, Prompt: {response.usage.prompt_tokens}"
    )
    return response.choices[0].message.content


def full_text_ocr(
    image: Image.Image,
    system_prompt=DEFAULT_PARSE_IMAGE_SYSTEM_PROMT,
    user_prompt=USER_PARSE_IMAGE_PROMPT,
    model="gpt-4o-mini",
):
    return _chat_with_images([image], system_prompt, user_prompt, model=model)