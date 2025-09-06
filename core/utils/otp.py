# utils/otp.py

import requests
from django.conf import settings


def send_otp_via_2factor(phone_number):
    api_key = settings.TWOFACTOR_API_KEY
    url = f"https://2factor.in/API/V1/{api_key}/SMS/{phone_number}/AUTOGEN"
    response = requests.get(url)
    data = response.json()

    if data['Status'] == 'Success':
        return data['Details']  # session ID
    else:
        raise Exception(data.get("Details", "Failed to send OTP via 2Factor"))


def verify_otp_via_2factor(session_id, otp_input):
    api_key = settings.TWOFACTOR_API_KEY
    url = f"https://2factor.in/API/V1/{api_key}/SMS/VERIFY/{session_id}/{otp_input}"
    response = requests.get(url)
    return response.json()
