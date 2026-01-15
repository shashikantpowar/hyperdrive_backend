import json
import google.generativeai as genai
import requests
from PIL import Image
import io
import re

import json
import re
import google.generativeai as genai
from app_config.session import session_scope
from utils.helper import log_third_party_request, log_third_party_response
from app_config.secrets import secrets

def extract_rc_id_from_gemini(image_data, api_key, input_type="base64", user_id=None):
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
        log_id = None
        req_payload = {"prompt": prompt, "input_type": input_type}
        try:
             with session_scope() as session:
                log_id = log_third_party_request(session, "Gemini", "ExtractRC", user_id, req_payload)
        except Exception:
            pass

        response = model.generate_content([prompt] + parts)
        text = response.text.strip()
        
        if log_id:
            with session_scope() as session:
                log_third_party_response(session, log_id, {"text": text})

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
        if log_id:
            with session_scope() as session:
                log_third_party_response(session, log_id, {"error": str(e)})
        print(f"❌ Gemini OCR error: {e}")
        return None

    # if openai_api_key is None:
    #     print("❌ No OpenAI API key provided for fallback.")
    #     return None

    # try:
    #     client = OpenAI(api_key=openai_api_key)

    #     if input_type == "base64":
    #         img_bytes = base64.b64decode(image_data)
    #     else:
    #         # URL — let OpenAI pull it directly
    #         img_bytes = None

    #     prompt_openai = """
    #     Extract only the vehicle registration number (RC ID) from this image.
    #     Return strictly JSON:
    #     {"id_number": "<RC_NUMBER>", "enrich": true}
    #     """

    #     if img_bytes:
    #         result = client.chat.completions.create(
    #             model="gpt-4o",
    #             messages=[
    #                 {
    #                     "role": "user",
    #                     "content": [
    #                         {"type": "text", "text": prompt_openai},
    #                         {"type": "image", "image": img_bytes},
    #                     ],
    #                 }
    #             ],
    #         )
    #     else:
    #         result = client.chat.completions.create(
    #             model="gpt-4o",
    #             messages=[
    #                 {
    #                     "role": "user",
    #                     "content": [
    #                         {"type": "text", "text": prompt_openai},
    #                         {"type": "input_image", "image_url": image_data},
    #                     ],
    #                 }
    #             ],
    #         )

    #     output_text = result.choices[0].message.content.strip()

    #     # Clean JSON
    #     output_text = re.sub(r"^```(?:json)?", "", output_text)
    #     output_text = re.sub(r"```$", "", output_text)
    #     parsed = json.loads(output_text)

    #     rc_id = parsed.get("id_number")
    #     if rc_id:
    #         print("⭐ OpenAI fallback success →", rc_id)
    #         return rc_id.strip()

    #     print("⚠️ OpenAI did not return id_number.")
    #     return None

    # except Exception as e:
    #     print(f"❌ Fallback OpenAI OCR failed: {e}")
    #     return None