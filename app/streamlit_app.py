import streamlit as st
import time
import requests
import json
from typing import Optional, Dict, Any
import psycopg2
from sqlalchemy import create_engine, text
import json
import boto3
from datetime import datetime
import urllib.parse


db_config = {
    "DB_HOST": "mrpl-aurora-v2.cluster-cukiszzh1lyw.ap-south-1.rds.amazonaws.com", 
    "DB_USER": "stardust_prod",         
    "DB_PASS": "5t4rdu5tpr0d",        
    "DB_NAME": "mrpl",          
    "DB_PORT": 5432                           
}

#--- Step 2: Fetch DB credentials from AWS Secrets Manager ---
# def get_db_secret(secret_name, region_name="ap-south-1"):
#     client = boto3.client("secretsmanager", region_name=region_name)
#     # try:
#     response = client.get_secret_value(SecretId=secret_name)
#     secret = json.loads(response['SecretString'])
#     return secret
#     # except Exception as e:
#     #     raise e

# secret_name = "aurora_anurag"
#db_config = get_db_secret(secret_name)
# URL-encode the password
password_encoded = urllib.parse.quote_plus(db_config['DB_PASS'])

# --- Step 3: Create SQLAlchemy engine ---
# engine = create_engine(
#     f"postgresql+psycopg2://{db_config['DB_USER']}:{password_encoded}"
#     f"@{db_config['DB_HOST']}:{db_config.get('DB_PORT', 5432)}/{db_config['DB_NAME']}"
# )

# engine = create_engine(
#     f"postgresql+psycopg2://stardust_prod:5t4rdu5tpr0d"
#     f"@mrpl-aurora-v2.cluster-cukiszzh1lyw.ap-south-1.rds.amazonaws.com:5432/mrpl"
# )

db_url = (
    f"postgresql+psycopg2://{db_config['DB_USER']}:{db_config['DB_PASS']}"
    f"@{db_config['DB_HOST']}:{db_config['DB_PORT']}/{db_config['DB_NAME']}"
)

engine = create_engine(db_url)
# Define a consistent schema variable
SCHEMA = "hyperdrive"
SYSTEM_USER = 'glue_trip_creation_job'

# ====================================================================
# !!! IMPORTANT !!!
# PASTE YOUR ACTUAL SUREPASS API TOKEN HERE
# ====================================================================
SUREPASS_API_TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJmcmVzaCI6ZmFsc2UsImlhdCI6MTc2MjI0ODc2MSwianRpIjoiZjA1NzZjMzUtMDUzOC00ZTQyLTgyODgtMjM0N2EyODAzNGNiIiwidHlwZSI6ImFjY2VzcyIsImlkZW50aXR5IjoiZGV2LnVzZXJuYW1lXzJ2YWNxYWtxamxsMXZucGZraTNzdnp0dXhsbEBzdXJlcGFzcy5pbyIsIm5iZiI6MTc2MjI0ODc2MSwiZXhwIjoxNzY0ODQwNzYxLCJlbWFpbCI6InVzZXJuYW1lXzJ2YWNxYWtxamxsMXZucGZraTNzdnp0dXhsbEBzdXJlcGFzcy5pbyIsInRlbmFudF9pZCI6Im1haW4iLCJ1c2VyX2NsYWltcyI6eyJzY29wZXMiOlsidXNlciJdfX0.I41VpI-ZixpbxNmQHXs7lkszEn4MvzD8TgBFKZzdwU0" 
SUREPASS_API_TOKEN_PROD = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJmcmVzaCI6ZmFsc2UsImlhdCI6MTc1MTU0NTgzNCwianRpIjoiYTNkOTc4MmUtYTM3OS00NTFkLTg5OWQtYWUxOTNmZWM4MDkzIiwidHlwZSI6ImFjY2VzcyIsImlkZW50aXR5IjoiZGV2LnVzZXJuYW1lXzJ2YWNxYWtxamxsMXZucGZraTNzdnp0dXhsbEBzdXJlcGFzcy5pbyIsIm5iZiI6MTc1MTU0NTgzNCwiZXhwIjoyMzgyMjY1ODM0LCJlbWFpbCI6InVzZXJuYW1lXzJ2YWNxYWtxamxsMXZucGZraTNzdnp0dXhsbEBzdXJlcGFzcy5pbyIsInRlbmFudF9pZCI6Im1haW4iLCJ1c2VyX2NsYWltcyI6eyJzY29wZXMiOlsidXNlciJdfX0.0QrAbyw3C4QDzEd5nVtyPMmCjKH-Ns2cHAw-r-OY7CU"
# ====================================================================

# --- API Configuration ---
UAN_API_URL = "https://sandbox.surepass.app/api/v1/income/aadhaar-to-uan-lite"
MOBILE_TO_UAN_API_URL = "https://kyc-api.surepass.app/api/v1/income/epfo/find-uan"
UAN_DETAILS_API_URL = "https://kyc-api.surepass.app/api/v1/income/employment-history-uan-v2"
HEADERS = {
   'Authorization': f'Bearer {SUREPASS_API_TOKEN}',
   'Content-Type': 'application/json'
}

HEADERS2 = {
   'Authorization': f'Bearer {SUREPASS_API_TOKEN_PROD}',
   'Content-Type': 'application/json'
}

# --- Configuration for Mock Testing ---
# Use this specific Aadhaar number in the UI to trigger the sample response
TEST_AADHAAR = "292367598546" 
TEST_UAN = "XXXXXXXX8265" # The sample UAN from your Surepass response

NEW_TEST_AADHAAR = "854971043972" 
NEW_TEST_UAN = None # The sample UAN from your Surepass response

# --- Helper Functions ---

def validate_aadhaar(value: str) -> bool:
    """Validates if the cleaned string is a 12-digit number."""
    cleaned = value.replace(' ', '')
    return len(cleaned) == 12 and cleaned.isdigit()

def format_aadhaar(value: str) -> str:
    """Formats the Aadhaar number into blocks of 4 digits."""
    cleaned = value.replace(' ', '')
    blocks = [cleaned[i:i + 4] for i in range(0, len(cleaned), 4)]
    return ' '.join(blocks)

def update_aadhaar_input():
    """Formats the Aadhaar number in session state whenever the input changes."""
    current_value = st.session_state.aadhaar_input_raw 
    cleaned = current_value.replace(' ', '').replace('-', '')
    
    if len(cleaned) > 12:
        cleaned = cleaned[:12]
        
    formatted = ' '.join([cleaned[i:i + 4] for i in range(0, len(cleaned), 4)])
    st.session_state.aadhaar = formatted

def display_detail(col, label, value, is_uan=False):
    """Helper function to format key/value details in columns."""
    with col:
        st.markdown(f'<p class="detail-label">{label}</p>', unsafe_allow_html=True)
        style = "font-weight: 700; color: #1A5A9A;" if is_uan else "font-weight: 600;" 
        st.markdown(f'<p class="detail-value" style="{style}">{value}</p>', unsafe_allow_html=True)

def get_cached_response(input_type: str, input_value: str) -> Optional[str]:
    """Retrieves a cached API response from the database."""
    conn = None
    try:
        conn = psycopg2.connect(db_url.replace("postgresql+psycopg2", "postgresql"))
        #conn = psycopg2.connect(engine)
        cur = conn.cursor()
        
        # NOTE: Using BIGINT for input_value might require casting the input_value string
        cur.execute(
            """
            SELECT api_response 
            FROM stardust.uan_verification 
            WHERE input_type = %s AND input_value = %s;
            """,
            (input_type, input_value)
        )
        result = cur.fetchone()
        cur.close()
        return result[0] if result else None
        
    except (Exception, psycopg2.Error) as error:
        st.error(f"Database Read Error: {error}")
        return None
    finally:
        if conn:
            conn.close()

def insert_new_response(input_type: str, input_value: str, api_response: str):
    """Inserts a new successful API response into the database."""
    conn = None
    try:
        conn = psycopg2.connect(db_url.replace("postgresql+psycopg2", "postgresql"))
        #conn = psycopg2.connect(engine)
        cur = conn.cursor()
        
        cur.execute(
            """
            INSERT INTO stardust.uan_verification 
            (input_type, input_value, api_response, insert_time) 
            VALUES (%s, %s, %s, %s);
            """,
            (input_type, input_value, api_response, datetime.now())
        )
        conn.commit()
        cur.close()
        
    except (Exception, psycopg2.Error) as error:
        st.error(f"Database Write Error: {error}")
    finally:
        if conn:
            conn.close()

def get_uan_from_aadhaar_api(aadhaar_number: str) -> Optional[str]:
    """
    Checks for a test Aadhaar number first. If not a test, it calls the live API.
    """
    
    # --- MOCK TESTING CHECK ---
    if aadhaar_number == TEST_AADHAAR:
        time.sleep(1.0) 
        return TEST_UAN
    # ----------------------------------------

    if aadhaar_number == NEW_TEST_AADHAAR:
        #st.info("🧪 Test Mode: Using hardcoded sample UAN response.")
        time.sleep(1.0)
        return NEW_TEST_UAN
    # ----------------------------------------


    cached_response = get_cached_response('aadhaar_uan', aadhaar_number)
    if cached_response:
        st.info("✅ Cache Hit: UAN retrieved from database.")
        data = json.loads(cached_response)
        return data.get("data", {}).get("uan")

    
    # --- LIVE API CALL ---
    payload = json.dumps({ "id_number": aadhaar_number })
        
    try:
        response = requests.request("POST", UAN_API_URL, headers=HEADERS, data=payload)
        
        data = response.json()
        
        if data.get("success"):
            return data.get("data", {}).get("uan")
            if uan:
                insert_new_response('aadhaar_uan', aadhaar_number, response.text)
        else:
            pass
            # error_message = data.get("message", "Unknown business error.")
            # st.error(f"🚫 API Validation Failed: {error_message}")
            # return None

    except requests.exceptions.RequestException as e:
        st.error(f"🌍 Network Error: Could not connect to the API server. Details: {e}")
        return None
    except json.JSONDecodeError:
        st.error("API Error: Received invalid JSON response.")
        return None

def fetch_uan_employment_details(uan_number: str) -> Optional[Dict[str, Any]]:
    """
    Calls the Employment History By UAN V2 API and returns the structured data.
    """
    cached_response = get_cached_response('uan_history', uan_number)
    if cached_response:
        st.info("✅ Cache Hit: Employment history retrieved from database.")
        data = json.loads(cached_response)
        return data.get("data")
        
    payload = json.dumps({
       "id_number": uan_number
    })   
    try:
        response = requests.request("POST", UAN_DETAILS_API_URL, headers=HEADERS2, data=payload)
        #response.raise_for_status() 
        data = response.json()
        if data.get("success") and data.get("data") and data["data"].get("employment_history"):
            insert_new_response('uan_history', uan_number, data.text)
            # Returns the raw API response data, including the employment_history array
            return data["data"]
        else:
            insert_new_response('uan_history', uan_number, data.text)
            st.error("🚫 Details API Failed: No employment history found for this UAN.")
            return None

    except requests.exceptions.RequestException as e:
        st.error(f"🌍 Network Error: Failed to fetch UAN details. {e}")
        return None
    except json.JSONDecodeError:
        st.error("API Error: Received invalid JSON response for UAN details.")
        return None

# --- STREAMLIT APPLICATION FUNCTION ---

def uan_verification_app():

    # --- Configuration and Initialization ---
    st.set_page_config(
        page_title="UAN Verification",
        layout="centered",
        initial_sidebar_state="collapsed",
    )
    
    # Logo placement (Ensure path is correct)
    st.image("app/more_logo.png", width=100) 
    
    # --- Custom CSS for styling ---
    st.markdown("""
        <style>
            .main {
                background-color: #f0f0f0; 
            }
            /* You may need this to target the sidebar if used */
            section[data-testid="stSidebar"] {
                background-color: #e0e0e0;
            }
            .stTextInput>div>div>input {
                font-size: 18px; 
                letter-spacing: 2px;
                padding: 10px;
            }
            .uan-found-card {
                background-color: #F0F5F8; 
                border-left: 5px solid #70C5DE; 
                border-radius: 8px; 
                padding: 20px;
                margin-top: 20px;
                display: flex; 
                align-items: center;
                gap: 20px;
            }
            .uan-icon {
                color: #70C5DE; 
                font-size: 30px;
                flex-shrink: 0;
            }
            .uan-number-value {
                font-size: 24px; 
                font-weight: 700; 
                color: #1A5A9A; 
                margin-top: 5px; 
                margin-bottom: 0;
            }
            .uan-found-text {
                font-size: 16px;
                font-weight: 600;
                color: #1f2937; 
                margin-bottom: 0;
            }
            .not-linked-card {
                background-color: #fef2f2; 
                border-left: 5px solid #dc2626; 
                padding: 20px;
                border-radius: 8px;
                margin-top: 20px;
                display: flex; 
                align-items: center;
                gap: 20px;
            }
            .uan-notlinked-text {
                font-size: 16px;
                font-weight: 600;
                color: #dc2626; 
                margin-bottom: 0;
            }
            .uan-notlinked-icon {
                color: #dc2626; 
                font-size: 30px;
                flex-shrink: 0;
            }
            .detail-label {
                color: #6b7280; 
                font-size: 12px;
                margin-bottom: 0px;
            }
            .detail-value {
                font-weight: 600;
                font-size: 14px;
                margin-top: 0px;
            }
            .status-badge {
                background-color: #d1fae5; 
                color: #059669; 
                padding: 4px 10px;
                border-radius: 9999px; 
                font-size: 12px;
                font-weight: 500;
            }
            .status-badge-exited { 
                background-color: #fce2e2; /* Light red/pink background */
                color: #cc0000; /* Darker red text */
                padding: 4px 10px;
                border-radius: 9999px; 
                font-size: 12px;
                font-weight: 500;
            }
            .data-not-available-card {
                background-color: #fff8e1; /* Soft yellow background */
                border-left: 5px solid #ff9800; /* Orange border */
                padding: 20px;
                border-radius: 8px;
                margin-top: 20px;
                display: flex; 
                align-items: center;
                gap: 20px;
            }
            .data-not-available-text {
                font-size: 16px;
                font-weight: 600;
                color: #e65100; /* Darker orange text */
            }
        </style>
    """, unsafe_allow_html=True)
    
    st.title("UAN Verification")

    # --- State Management Initialization ---
    if 'uan_number' not in st.session_state:
        st.session_state.uan_number = None
    if 'show_not_linked' not in st.session_state:
        st.session_state.show_not_linked = False
    if 'uan_details' not in st.session_state:
        st.session_state.uan_details = None
    if 'aadhaar' not in st.session_state:
        st.session_state.aadhaar = ""
    if 'aadhaar_input_raw' not in st.session_state:
        st.session_state.aadhaar_input_raw = ""
    if 'is_submitted' not in st.session_state:
        st.session_state.is_submitted = False
    if 'is_valid' not in st.session_state:
        st.session_state.is_valid = True
    if 'detail_lookup_method' not in st.session_state:
        st.session_state.detail_lookup_method = 'Phone' 
    if 'detail_input_value' not in st.session_state:
        st.session_state.detail_input_value = ''
    if 'details_submitted' not in st.session_state:
        st.session_state.details_submitted = False
    if 'mobile_api_failed' not in st.session_state:
        st.session_state.mobile_api_failed = False

    # --- DEBUGGING BLOCK: DISPLAY ENTIRE STATE ---
    st.sidebar.subheader("🐞 Application State (Debug)")
    st.sidebar.json(st.session_state)
    # --- END DEBUGGING BLOCK ---

    # --- Callbacks ---
    
    def handle_submit():
        raw_aadhaar = st.session_state.aadhaar.replace(' ', '')
        if not validate_aadhaar(raw_aadhaar):
            st.error("❌ Invalid Aadhaar Number: Please enter a valid 12-digit Aadhaar number.")
            return

        with st.spinner('Verifying Aadhaar link...'):
            uan = get_uan_from_aadhaar_api(raw_aadhaar)
        if uan:
            st.session_state.uan_number = uan
            st.session_state.show_not_linked = False
            st.toast("UAN Found: UAN number successfully retrieved", icon="✅")
        else:
            st.session_state.uan_number = None
            st.session_state.show_not_linked = True
            st.toast("No UAN Found: UAN is not linked to this Aadhaar", icon="❌")
            
        st.session_state.is_submitted = True
        #st.rerun() # Forces the script to run again to show disabled button and result

    def handle_get_details_submit():
        input_type = st.session_state.detail_lookup_method
        input_value = st.session_state.detail_input_value.replace(' ', '')
    
        if not input_value:
            st.error(f"Please enter a valid {input_type}.")
            return

        st.session_state.details_submitted = True
        st.session_state.uan_details = None # Clear old details
        final_uan = None
        
        # --- Step 1: Phone Lookup ---
        if input_type == 'Phone':
            st.toast("Fetching UAN from Mobile Number...", icon="📞")
            with st.spinner('Calling Mobile to UAN API...'):

                cached_response = get_cached_response('mobile_to_uan', input_value)
                if cached_response:
                    st.toast("✅ Cache Hit: UAN retrieved from database.")
                    data = json.loads(cached_response)
                    #return data.get("data", {}).get("pf_uan")
                    if data.get("success") and data["data"].get("pf_uan"):
                        final_uan = data["data"]["pf_uan"]
                        st.toast(f"UAN Found: {final_uan}", icon="✅")
                    else:
                        #st.warning("UAN Not Linked to this Mobile Number. Please try UAN lookup.")
                        st.session_state.details_submitted = False # Re-enable button
                        st.session_state.detail_lookup_method = 'UAN' # Suggest UAN lookup
                        st.rerun()
                        return
        
                payload = json.dumps({"mobile_number": input_value})
                try:
                    response = requests.request("POST", MOBILE_TO_UAN_API_URL, headers=HEADERS2, data=payload)
                    #response.raise_for_status()
                    
                    
                    if response.status_code != 200:
                        if response.status_code == 422:
                            st.session_state.details_submitted = False # Re-enable button
                            st.session_state.detail_lookup_method = 'UAN' # Suggest UAN lookup
                            st.session_state.show_not_linked = True
                            #st.rerun()
                            #return
                        else:
                            st.session_state.details_submitted = False # Re-enable button
                            st.error(f"Mobile API failed with HTTP Status {response.status_code}. Data unavailable.")
                            st.rerun()
                            return
                        
                    data = response.json()
                    insert_new_response('mobile_to_uan', input_value, response.text)
    
                    if data.get("success") and data["data"].get("pf_uan"):
                        final_uan = data["data"]["pf_uan"]
                        #insert_new_response('mobile_to_uan', mobile_number, response.text)
                        st.toast(f"UAN Found: {final_uan}", icon="✅")
                    else:
                        #st.warning("UAN Not Linked to this Mobile Number. Please try UAN lookup.")
                        st.session_state.details_submitted = False # Re-enable button
                        st.session_state.detail_lookup_method = 'UAN' # Suggest UAN lookup
                        st.rerun()
                        return
    
                except requests.exceptions.RequestException as e:
                    st.session_state.mobile_api_failed = True
                    st.session_state.details_submitted = False
                    #st.warning("UAN Not Linked to this Mobile Number. Please try UAN lookup.")
                    st.session_state.details_submitted = False # Re-enable button
                    st.session_state.detail_lookup_method = 'UAN' # Suggest UAN lookup
                    st.rerun()
                    return
    
        # --- Step 2: Direct UAN Lookup (or continuation from Phone lookup) ---
        elif input_type == 'UAN':
            final_uan = input_value
            st.toast("Fetching Employment History...", icon="🔍")
    
        # --- Step 3: Fetch Employment History using Final UAN ---

        if final_uan:
            with st.spinner(f'Fetching details for UAN {final_uan}...'):
                # This calls the V2 API we defined earlier
                cached_response = get_cached_response('uan_history', input_value)
                
                if cached_response:
                    cached_response = json.loads(cached_response)
                    st.session_state.uan_details = cached_response
                    st.toast("Employment details loaded!", icon="📄")
                    if cached_response.get('status_code') != 200:
                        if cached_response.get('status_code') == 422:
                            st.session_state.details_submitted = False # Re-enable button
                            st.session_state.detail_lookup_method = 'UAN' # Suggest UAN lookup
                        else:
                            st.session_state.details_submitted = False # Re-enable button
                            st.error(f"Mobile API failed with HTTP Status {response.status_code}. Data unavailable.")
                            st.rerun()
                            return
                else:
                    details_response = fetch_uan_employment_details(final_uan)
                    if details_response == None:
                        st.session_state.details_submitted = False # Re-enable button
                        st.session_state.detail_lookup_method = 'UAN' # Suggest UAN lookup
                        st.error("🚫 No employment history found for this UAN.")
                        return
                    elif details_response.get('status_code') != 200:
                        if details_response.status_code == 422:
                            st.session_state.details_submitted = False # Re-enable button
                            st.session_state.detail_lookup_method = 'UAN' # Suggest UAN lookup
                            #st.rerun()
                            #return
                        else:
                            st.session_state.details_submitted = False # Re-enable button
                            st.error(f"Mobile API failed with HTTP Status {response.status_code}. Data unavailable.")
                            st.rerun()
                            return




        
                    else:
                        # Save the full API data response
                        st.session_state.uan_details = details_response
                        st.toast("Employment details loaded!", icon="📄")
        else:
            st.error("Could not retrieve employment history.")
    
        st.rerun()

    # --- 1. INPUT FIELD ---
    st.subheader("Enter Aadhaar Details")

    st.markdown('<p class="detail-label">Aadhaar Number <span style="color:red;">*</span></p>', unsafe_allow_html=True)
    st.text_input(
        "", 
        placeholder="XXXX XXXX XXXX",
        value=st.session_state.aadhaar,
        max_chars=14, 
        key="aadhaar_input_raw",
        on_change=update_aadhaar_input,
        disabled=st.session_state.is_submitted
    )
    
    st.markdown('<p style="font-size: 12px; color: #a1a1a1; margin-top: -10px;">Enter 12-digit Aadhaar number (Use 292367598546 to test)</p>', unsafe_allow_html=True)

    st.markdown("<br>", unsafe_allow_html=True)


    # --- 2. THE FORM BLOCK ---
    with st.form("aadhaar_form", clear_on_submit=False):
        
        st.markdown("**Click Submit to Verify**", unsafe_allow_html=True) 

        # Submit Button: Now uses on_click handler
        st.form_submit_button(
            label="Submit",
            on_click=handle_submit,
            use_container_width=True,
            type="primary",
            disabled=st.session_state.is_submitted or (len(st.session_state.aadhaar.replace(' ', '')) != 12)
        )

    # --- 4. RESET BUTTON LOGIC ---
    col_submit, col_reset = st.columns([0.75, 0.25])
    
    with col_reset:
        if st.session_state.uan_number or st.session_state.show_not_linked:
            
            if st.button("Reset", use_container_width=True):
                
                st.session_state.aadhaar = ""
                st.session_state.uan_number = None
                st.session_state.show_not_linked = False
                st.session_state.uan_details = None
                st.session_state.is_submitted = False
                st.session_state.is_valid = True
                st.session_state.detail_lookup_method = 'Phone'
                st.session_state.detail_input_value = ''
                st.session_state.details_submitted = False
                st.session_state.uan_found_via_phone = None
                st.session_state.mobile_api_failed = False
                
                st.rerun() 
            
    # --- Result Display Section ---

    # UAN Found Display
    if st.session_state.is_valid:
        if st.session_state.uan_number and not st.session_state.uan_details and not st.session_state.mobile_api_failed:
            st.markdown(f"""
                <div class="uan-found-card">
                    <div class="uan-icon"> ✅ </div>
                    <div style="flex-direction: column;">
                        <p class="uan-found-text">UAN Number Found</p>
                        <p class="uan-number-value">{st.session_state.uan_number}</p>
                    </div>
                </div>
            """, unsafe_allow_html=True)
            
            st.markdown('<div style="height: 25px;"></div>', unsafe_allow_html=True) 
            st.subheader("UAN Details Lookup")
    
            # --- 1. RADIO BUTTON (OUTSIDE FORM, for dynamic updates) ---
            st.radio(
                "Select Lookup Method:",
                ('Phone', 'UAN'),
                key='detail_lookup_method',
                horizontal=True
            )
            
            lookup_type = st.session_state.detail_lookup_method
            
            # --- Placeholder/Max Length Logic (OUTSIDE FORM) ---
            if lookup_type == 'UAN':
                placeholder_text = "Enter UAN Number (12 digits)"
                max_length = 14 # 12 digits + 2 spaces
            else:
                placeholder_text = "Enter Phone Number (10 digits)"
                max_length = 10
                
            # --- 2. THE FORM BLOCK (CONTAINS ONLY INPUT AND SUBMIT) ---
            # The form is defined ONCE here.
            with st.form("details_lookup_form", clear_on_submit=False):
                
                # Conditional Input Field
                st.text_input(
                    f"Enter {lookup_type} Number:",
                    placeholder=placeholder_text,
                    key='detail_input_value',
                    max_chars=max_length
                )
                
                # Submit Button
                st.form_submit_button(
                    label="Fetch Details",
                    on_click=handle_get_details_submit,
                    use_container_width=True,
                    type="primary",
                    disabled=st.session_state.details_submitted
                )
            
    
        # Not Linked Message
        elif st.session_state.show_not_linked:
            # --- 1. RADIO BUTTON (OUTSIDE FORM, for dynamic updates) ---
            st.radio(
                "Select Lookup Method:",
                ('Phone', 'UAN'),
                key='detail_lookup_method',
                horizontal=True
            )
            
            lookup_type = st.session_state.detail_lookup_method
            
            # --- Placeholder/Max Length Logic (OUTSIDE FORM) ---
            if lookup_type == 'UAN':
                placeholder_text = "Enter UAN Number (12 digits)"
                max_length = 14 # 12 digits + 2 spaces
            else:
                placeholder_text = "Enter Phone Number (10 digits)"
                max_length = 10
                
            # --- 2. THE FORM BLOCK (CONTAINS ONLY INPUT AND SUBMIT) ---
            # The form is defined ONCE here.
            with st.form("details_lookup_form", clear_on_submit=False):
                
                # Conditional Input Field
                st.text_input(
                    f"Enter {lookup_type} Number:",
                    placeholder=placeholder_text,
                    key='detail_input_value',
                    max_chars=max_length
                )
                
                # Submit Button
                st.form_submit_button(
                    label="Fetch Details",
                    on_click=handle_get_details_submit,
                    use_container_width=True,
                    type="primary",
                    disabled=st.session_state.details_submitted
                )
                
                st.markdown(f"""
                    <div class="not-linked-card">
                        <div class="uan-notlinked-icon"> ❌ </div>
                        <div style="flex-direction: column;">
                            <p class="uan-notlinked-text">UAN Not Linked</p>
                            <p style="font-size: 14px; color: #6b7280;">UAN is not linked to this Aadhaar number.</p>
                        </div>
                    </div>
                """, unsafe_allow_html=True)
                st.markdown("---")

        elif st.session_state.details_submitted and not st.session_state.mobile_api_failed and not st.session_state.uan_details :
            st.markdown(f"""
                <div class="data-not-available-card"> 
                    <div class="uan-notlinked-icon"> ❌ </div>
                    <div style="flex-direction: column;">
                        <p class="data-not-available-text">Data Not Availasble </p>
                        <p style="font-size: 14px; color: #e65100;">Data Not Available for this input/p>
                    </div>
                </div>
            """, unsafe_allow_html=True)
            st.markdown("---")

        elif st.session_state.mobile_api_failed:
            st.markdown(f"""
                <div class="data-not-available-card"> 
                    <div class="uan-notlinked-icon"> ❌ </div>
                    <div style="flex-direction: column;">
                        <p class="data-not-available-text">API Failed</p>
                        <p style="font-size: 14px; color: #e65100;">Service not available</p>
                    </div>
                </div>
            """, unsafe_allow_html=True)
            st.markdown("---")
            
        # UAN Details Display
        elif st.session_state.uan_details:
            details_data = st.session_state.uan_details
            print(details_data)
            history_list = details_data.get('data').get("employment_history", [])
            
            st.markdown('<h3 style="margin-top: 15px; font-size: 18px; font-weight: 600;">📄 Employment History</h3>', unsafe_allow_html=True)
            st.markdown("---")
            
            # Display the main UAN number first
            # st.markdown(f'<p class="detail-label">UAN Registered</p><p class="uan-number-value">{details_data.get('data')["uan"]}</p>', unsafe_allow_html=True)
            st.markdown(
                f'<p class="detail-label">UAN Registered</p>'
                f'<p class="uan-number-value">{details_data.get("data")["uan"]}</p>',
                unsafe_allow_html=True
            )

            st.markdown("---")
        
            if history_list:
                for i, record in enumerate(history_list):
                    # 1. Start the Expander Block
                    with st.expander(f"💼 **Record {i+1}: {record.get('establishment_name', 'N/A')}**", expanded=(i == 0)):
                        
                        # --- Row 1: Name and Guardian (CORRECTLY INDENTED) ---
                        col_a, col_b = st.columns(2)
                        display_detail(col_a, "Employee Name", record.get("name", "N/A"))
                        display_detail(col_b, "Father's/Guardian's Name", record.get("guardian_name", "N/A"))
                        
                        st.markdown("---")
            
                        # --- Row 2: Member ID ---
                        col_new, = st.columns(1)
                        display_detail(col_new, "Member ID", record.get("member_id", "N/A"))
                        
                        st.markdown("---") 
                        
                        # --- START OF STATUS/EXIT CALCULATION (MUST BE INSIDE EXPANDER) ---
                        date_of_exit = record.get("date_of_exit")
                        
                        # Check for the specific 'Placeholder Active' date or null
                        if date_of_exit == '1800-01-01' or date_of_exit is None:
                            display_exit = "Active" 
                            status_value = "Active"
                            badge_class = "status-badge"
                        else:
                            display_exit = date_of_exit
                            status_value = "Exited"
                            badge_class = "status-badge-exited"
                        
                        # --- Row 3: Joining and Exit Dates (MUST BE INDENTED) ---
                        col_c, col_d = st.columns(2)
                        display_detail(col_c, "Date of Joining", record.get("date_of_joining", "N/A"))
                        display_detail(col_d, "Date of Exit", display_exit)
                        
                        st.markdown("---") # Add a separator here to match the image spacing
            
                        # --- Row 4: Establishment Name and Status (MUST BE INDENTED) ---
                        col_e, col_f = st.columns([0.7, 0.3])
                        display_detail(col_e, "Establishment Name", record.get("establishment_name", "N/A"))
                        
                        # Status badge
                        with col_f:
                            st.markdown('<p class="detail-label">Status</p>', unsafe_allow_html=True)
                            st.markdown(f'<span class="{badge_class}">{"❌" if status_value == "Exited" else "✅"} {status_value}</span>', unsafe_allow_html=True)
            else:
                st.warning("No employment history records were found.")


if __name__ == "__main__":
    uan_verification_app()