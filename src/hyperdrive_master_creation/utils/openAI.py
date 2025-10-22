import json
import google.generativeai as genai
import requests
from PIL import Image
import io
import re

def extract_rc_id_from_gemini(image_url: str, api_key: str) -> str | None:
    """
    Calls Gemini Vision model to extract RC ID number from an image URL.
    """
    try:
        response = requests.get(image_url)
        response.raise_for_status()
        img = Image.open(io.BytesIO(response.content))
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel("models/gemini-2.5-flash")
        prompt = (
                    "You are a highly accurate OCR engine specialized in Indian documents. "
                    "Read the vehicle Registration Certificate (RC) from the image and extract "
                    "only the registration number (e.g., AN01Q6173). "
                    "Return ONLY a raw JSON object in this exact format:\n"
                    '{"id_number": "<number>"}'
                )

        response = model.generate_content([prompt, img])
        text = response.text.strip().replace("```json", "").replace("```", "").strip()
        print(f"🤖 Gemini Raw Response: {text}")
        # Simple JSON parse fallback
        try:
            data = json.loads(text)
            return data.get("id_number")
        except json.JSONDecodeError:
            # Fallback: if JSON parsing fails, search the raw text
            # This regex is more flexible and matches the 'AN01Q6173' format
            print("⚠️ JSON parsing failed. Attempting regex fallback.")
            match = re.search(r"[A-Z]{2}\d{1,2}[A-Z]{1,2}\d{4}", text)
            return match.group(0) if match else None
    except requests.exceptions.RequestException as e:
        print(f"🔥 Failed to download image: {e}")
        return None
    except Exception as e:
        print(f"⚠️ Gemini OCR failed: {e}")
        return None