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
        print(f"⚠️ Gemini JSON parse: {e}")
        print("Raw response:", text)
        return None
    except Exception as e:
        if log_id:
            with session_scope() as session:
                log_third_party_response(session, log_id, {"error": str(e)})
        print(f"❌ Gemini OCR: {e}")
        return None

def extract_vehicle_details_from_gemini(image_data, api_key, input_type="base64", user_id=None):
    """
    Extracts full vehicle details from an image using Gemini vision model.
    """
    genai.configure(api_key=api_key)
    model = genai.GenerativeModel("models/gemini-2.0-flash")

    if input_type == "base64":
        parts = [{"inline_data": {"mime_type": "image/jpeg", "data": image_data}}]
    else:
        parts = [{"file_data": {"mime_type": "image/jpeg", "file_uri": image_data}}]

    prompt = """
    Extract all available vehicle details from this Certificate of Registration image.
    Return strictly JSON in this format:
    {
      "rc_number": "",
      "owner_name": "",
      "father_name": "",
      "maker_model": "",
      "maker_description": "",
      "fuel_type": "",
      "vehicle_category": "",
      "vehicle_category_description": "",
      "registration_date": "YYYY-MM-DD",
      "manufacturing_date_formatted": "MM/YYYY",
      "insurance_upto": "YYYY-MM-DD",
      "insurance_company": "",
      "insurance_policy_number": "",
      "vehicle_engine_number": "",
      "vehicle_chasi_number": "",
      "registered_at": "",
      "present_address": "",
      "permanent_address": "",
      "cubic_capacity": "",
      "wheelbase": "",
      "seat_capacity": "",
      "norms_type": "",
      "color": "",
      "rc_status": "ACTIVE",
      "blacklist_status": "",
      "financed": "",
      "financer": "",
      "permit_number": "",
      "permit_type": "",
      "permit_valid_upto": "YYYY-MM-DD",
      "tax_upto": "YYYY-MM-DD",
      "fit_up_to": "YYYY-MM-DD",
      "pucc_upto": "YYYY-MM-DD",
      "vehicle_gross_weight": "", (in Kgs)
      "unladen_weight": "", (in Kgs)
      "body_type": "",
      "no_cylinders": "",
      "state": ""
    }
    If a field is not found, leave it as an empty string.
    Ensure dates are in YYYY-MM-DD format if possible.
    """

    try:
        log_id = None
        req_payload = {"prompt": prompt, "input_type": input_type}
        try:
             with session_scope() as session:
                log_id = log_third_party_request(session, "Gemini", "ExtractFullVehicleDetails", user_id, req_payload)
        except Exception:
            pass

        response = model.generate_content([prompt] + parts)
        text = response.text.strip()
        
        if log_id:
            with session_scope() as session:
                log_third_party_response(session, log_id, {"text": text})

        text = re.sub(r"^```(?:json)?", "", text.strip())
        text = re.sub(r"```$", "", text.strip())
        text = text.strip()

        parsed = json.loads(text)
        
        def safe_float(val):
            if not val: return 0.0
            try:
                clean_val = re.sub(r'[^\d.]', '', str(val))
                return float(clean_val)
            except:
                return 0.0

        gross = safe_float(parsed.get("vehicle_gross_weight"))
        unladen = safe_float(parsed.get("unladen_weight"))
        
        if gross > 0:
            parsed["vehicle_gross_weight"] = str(round(gross / 1000, 3))
            parsed["unladen_weight"] = str(round(unladen / 1000, 3))
            parsed["payload_wt"] = str(round((gross - unladen) / 1000, 3))
        
        return {
            "data": parsed,
            "success": True,
            "status_code": 200,
            "message": "Extracted via Gemini AI",
            "source": "gemini"
        }

    except Exception as e:
        if log_id:
            with session_scope() as session:
                log_third_party_response(session, log_id, {"error": str(e)})
        print(f"❌ Gemini Extraction failed: {e}")
        return None