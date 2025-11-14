import json
import google.generativeai as genai
import requests
from PIL import Image
import io
import re

import json
import re
import google.generativeai as genai

def extract_rc_id_from_gemini(image_data, api_key, input_type="base64"):
    """
    Extracts the RC number from an image using Gemini OCR.

    Args:
        image_data (str): base64 image data or HTTPS URL
        api_key (str): Gemini API key
        input_type (str): "base64" or "url"

    Returns:
        str | None: extracted RC ID
    """
    genai.configure(api_key=api_key)
    model = genai.GenerativeModel("models/gemini-2.0-flash")

    if input_type == "base64":
        parts = [{"inline_data": {"mime_type": "image/jpeg", "data": image_data}}]
    else:
        parts = [{"file_data": {"mime_type": "image/jpeg", "file_uri": image_data}}]

    prompt = """
    Extract only the vehicle registration number (RC ID) from this image.
    Return strictly JSON in this format:
    {"id_number": "<RC_NUMBER>", "enrich": true}
    """

    try:
        response = model.generate_content([prompt] + parts)
        text = response.text.strip()
        print("🧠 Gemini raw response:", text)

        text = re.sub(r"^```(?:json)?", "", text.strip())
        text = re.sub(r"```$", "", text.strip())
        text = text.strip()

        parsed = json.loads(text)
        rc_id = parsed.get("id_number")
        if rc_id:
            return rc_id.strip()

        print("⚠️ No 'id_number' found in Gemini output.")
        return None

    except json.JSONDecodeError as e:
        print(f"⚠️ Gemini JSON parse failed: {e}")
        print("Raw response:", text)
        return None
    except Exception as e:
        print(f"❌ Gemini OCR error: {e}")
        return None
