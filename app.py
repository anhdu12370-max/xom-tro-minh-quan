import random
import re
import smtplib
import time
from datetime import datetime
from email.message import EmailMessage
from typing import Any, Callable

import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials
from gspread.exceptions import APIError

# ==============================================================================
# 1. CẤU HÌNH TRANG & HẰNG SỐ
# ==============================================================================
st.set_page_config(
    page_title="Xóm Trọ Minh Quân",
    page_icon="🏠",
    layout="wide",
)

PROPERTY_NAME = "Xóm Trọ Minh Quân"
PROPERTY_ADDRESS = "Thôn Mẫn Xá, Xã Yên Phong, Tỉnh Bắc Ninh"

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]

ROOM_COLUMNS = [
    "room_id",
    "room_name",
    "password",
    "tenant_name",
    "phone",
    "rent",
    "water_fee",
    "trash_fee",
    "security_fee",
    "other_fee",
    "other_note",
    "elec_rate",
    "meter_serial",
    "elec_prev",
    "elec_curr",
    "billing_month",
    "status",
    "updated_at",
]

HISTORY_COLUMNS = [
    "billing_month",
    "room_id",
    "room_name",
    "tenant_name",
    "elec_prev",
    "elec_curr",
    "elec_used",
    "elec_amount",
    "rent",
    "water_fee",
    "trash_fee",
    "security_fee",
    "other_fee",
    "other_note",
    "total_amount",
    "saved_at",
]

FEEDBACK_COLUMNS = [
    "feedback_id",
    "room_id",
    "room_name",
    "tenant_name",
    "content",
    "status",
    "created_at",
    "updated_at",
]


# ==============================================================================
# 2. HÀM ĐỌC / GHI GOOGLE SHEETS (CACHE + SESSION_STATE + RETRY 429)
# ==============================================================================
def _is_429(exc: Exception) -> bool:
    if isinstance(exc, APIError):
        resp = getattr(exc, "response", None)
        code = getattr(resp, "status_code", None)
        if code == 429:
            return True
    msg = str(exc)
    return "429" in msg or "Quota exceeded" in msg or "Read requests per minute" in msg


def _call_with_retry(
    fn: Callable[[], Any],
    max_retries: int = 4,
    base_delay: float = 1.0,
) -> Any:
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as