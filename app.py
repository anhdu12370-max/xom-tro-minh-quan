import base64
import os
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
    "meter_photo",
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

UPLOAD_PHOTO_DIR = "meter_photos"


# ==============================================================================
# 2. ĐỌC SECRETS AN TOÀN (TRÁNH KeyError & SAI PASS DO KHOẢNG TRẮNG)
# ==============================================================================
def _extract_sheet_id(raw: Any) -> str:
    if not raw:
        return ""
    s = str(raw).strip()
    match = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", s)
    return match.group(1) if match else s


def get_spreadsheet_id() -> str:
    candidates: list[Any] = [
        st.secrets.get("spreadsheet_id"),
        st.secrets.get("sheet_id"),
        st.secrets.get("spreadsheet_url"),
        st.secrets.get("sheet_url"),
    ]
    for section in ("sheets", "google_sheets", "gsheets", "connections"):
        sec = st.secrets.get(section)
        if isinstance(sec, dict):
            candidates.extend([
                sec.get("spreadsheet_id"),
                sec.get("sheet_id"),
                sec.get("spreadsheet_url"),
                sec.get("sheet_url"),
                sec.get("url"),
                sec.get("spreadsheet"),
            ])
    for val in candidates:
        sheet_id = _extract_sheet_id(val)
        if sheet_id:
            return sheet_id
    raise KeyError("Thiếu spreadsheet_id trong st.secrets.")


def get_admin_password() -> str:
    candidates: list[Any] = [
        st.secrets.get("admin_password"),
        st.secrets.get("ADMIN_PASSWORD"),
        st.secrets.get("admin_pass"),
    ]
    for section in ("auth", "admin", "secrets"):
        sec = st.secrets.get(section)
        if isinstance(sec, dict):
            candidates.extend([
                sec.get("admin_password"),
                sec.get("password"),
            ])
    for val in candidates:
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def get_bg_image_source() -> str:
    candidates: list[Any] = [
        st.secrets.get("bg_image_url"),
        st.secrets.get("background_image"),
        st.secrets.get("bg_image"),
    ]
    for section in ("app", "ui", "theme"):
        sec = st.secrets.get(section)
        if isinstance(sec, dict):
            candidates.extend([
                sec.get("bg_image_url"),
                sec.get("background_image"),
                sec.get("bg_image"),
            ])
    for val in candidates:
        if val and str(val).strip():
            return str(val).strip()
    for local_candidate in ("background.jpg", "background.png", "bg.jpg", "bg.png"):
        if os.path.exists(local_candidate):
            return local_candidate
    return ""


def apply_post_login_background() -> None:
    if st.session_state.get("auth_role") is None:
        return
    src = get_bg_image_source()
    if not src:
        return

    if os.path.exists(src):
        with open(src, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        ext = os.path.splitext(src)[1].lower().lstrip(".") or "jpeg"
        mime = "image/jpeg" if ext == "jpg" else f"image/{ext}"
        css_url = f"data:{mime};base64,{b64}"
    else:
        css_url = src

    st.markdown(
        f"""
        <style>
        .stApp {{
            background-image: linear-gradient(rgba(255,255,255,0.86), rgba(255,255,255,0.86)), url("{css_url}");
            background-size: cover;
            background-position: center;
            background-attachment: fixed;
        }}
        .block-container {{
            background: rgba(255, 255, 255, 0.78);
            border-radius: 12px;
            padding-top: 1.5rem;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


# ==============================================================================
# 3. ĐỌC / GHI GOOGLE SHEETS (CACHE + SESSION_STATE + RETRY 429)
# ==============================================================================
def _is_429(exc: Exception) -> bool:
    if isinstance(exc, APIError):
        resp = getattr(exc, "response", None)
        if getattr(resp, "status_code", None) == 429:
            return True
    msg = str(exc)
    return "429" in msg or "Quota exceeded" in msg or "Read requests per minute" in msg


def _call_with_retry(fn: Callable[[], Any], max_retries: int = 4, base_delay: float = 1.0) -> Any:
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            if not _is_429(exc) or attempt == max_retries:
                raise
            time.sleep(base_delay * (2**attempt) + random.uniform(0.2, 0.7))
    raise last_exc  # pragma: no cover


@st.cache_resource
def get_gspread_client() -> gspread.Client:
    gcp_info = st.secrets.get("gcp_service_account") or st.secrets.get("service_account")
    if not gcp_info:
        raise KeyError("Thiếu [gcp_service_account] trong st.secrets.")
    creds = Credentials.from_service_account_info(dict(gcp_info), scopes=SCOPES)
    return gspread.authorize(creds)


@st.cache_data(ttl=60, show_spinner=False)
def _fetch_records_cached(sheet_name: str, _cache_bust: int = 0) -> list[dict[str, Any]]:
    def _op() -> list[dict[str, Any]]:
        client = get_gspread_client()
        sh = client.open_by_key(get_spreadsheet_id())
        try:
            ws = sh.worksheet(sheet_name)
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(title=sheet_name, rows=200, cols=25)
        return ws.get_all_records()

    return _call_with_retry(_op)


def load_sheet_df(sheet_name: str, columns: list[str], force_refresh: bool = False) -> pd.DataFrame:
    state_key = f"df_{sheet_name}"
    bust_key = f"bust_{sheet_name}"
    warn_key = f"warn_{sheet_name}"
    st.session_state.setdefault(bust_key, 0)

    if force_refresh:
        st.session_state[bust_key] += 1
        _fetch_records_cached.clear()

    try:
        rows = _fetch_records_cached(sheet_name, st.session_state[bust_key])
        df = pd.DataFrame(rows)
        if df.empty:
            df = pd.DataFrame(columns=columns)
        else:
            for col in columns:
                if col not in df.columns:
                    df[col] = ""
            df = df[columns]
        st.session_state[state_key] = df.copy()
        st.session_state[warn_key] = None
        return df.copy()
    except Exception as exc:
        if _is_429(exc):
            st.session_state[warn_key] = (
                f"Tạm chạm giới hạn 429 khi đọc tab '{sheet_name}'. "
                "Đang giữ dữ liệu phiên hiện tại để tránh reset."
            )
            if state_key in st.session_state and isinstance(st.session_state[state_key], pd.DataFrame):
                return st.session_state[state_key].copy()
            return pd.DataFrame(columns=columns)
        raise


def upsert_row_by_key(
    sheet_name: str,
    key_col: str,
    payload: dict[str, Any],
    columns: list[str],
) -> tuple[bool, str]:
    key_val = str(payload.get(key_col, "")).strip()
    if not key_val:
        return False, f"Thiếu khóa '{key_col}'."

    def _op() -> None:
        client = get_gspread_client()
        sh = client.open_by_key(get_spreadsheet_id())
        try:
            ws = sh.worksheet(sheet_name)
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(title=sheet_name, rows=200, cols=max(25, len(columns) + 2))

        values = ws.get_all_values()
        if not values:
            ws.append_row(columns, value_input_option="USER_ENTERED")
            ws.append_row([payload.get(c, "") for c in columns], value_input_option="USER_ENTERED")
            return

        headers = values[0]
        if key_col not in headers:
            headers = list(dict.fromkeys(headers + [c for c in columns if c not in headers]))
            end_col = gspread.utils.rowcol_to_a1(1, len(headers)).rstrip("1")
            ws.update(f"A1:{end_col}1", [headers], value_input_option="USER_ENTERED")

        key_idx = headers.index(key_col)
        target_row: int | None = None
        for idx in range(1, len(values)):
            row = values[idx]
            cell = row[key_idx].strip() if key_idx < len(row) else ""
            if cell == key_val:
                target_row = idx + 1
                break

        merged = {h: "" for h in headers}
        if target_row is not None:
            old_row = values[target_row - 1]
            for i, h in enumerate(headers):
                merged[h] = old_row[i] if i < len(old_row) else ""

        for k, v in payload.items():
            if k in merged:
                merged[k] = "" if v is None else v

        row_values = [merged[h] for h in headers]
        end_col = gspread.utils.rowcol_to_a1(1, len(headers)).rstrip("1")
        if target_row is not None:
            ws.update(f"A{target_row}:{end_col}{target_row}", [row_values], value_input_option="USER_ENTERED")
        else:
            ws.append_row(row_values, value_input_option="USER_ENTERED")

    try:
        _call_with_retry(_op)
    except Exception as exc:
        if _is_429(exc):
            return False, "Vượt hạn mức 429 khi lưu Google Sheets. Đợi vài giây rồi bấm Lưu lại."
        return False, f"Lỗi ghi Google Sheets: {exc}"

    state_key = f"df_{sheet_name}"
    cur_df = st.session_state.get(state_key, pd.DataFrame(columns=columns)).copy()
    if not cur_df.empty and key_col in cur_df.columns:
        mask = cur_df[key_col].astype(str).str.strip() == key_val
        if mask.any():
            for k, v in payload.items():
                if k in cur_df.columns:
                    cur_df.loc[mask, k] = v
        else:
            cur_df = pd.concat([cur_df, pd.DataFrame([{c: payload.get(c, "") for c in columns}])], ignore_index=True)
    else:
        cur_df = pd.DataFrame([{c: payload.get(c, "") for c in columns}])

    st.session_state[state_key] = cur_df
    st.session_state[f"bust_{sheet_name}"] = st.session_state.get(f"bust_{sheet_name}", 0) + 1
    _fetch_records_cached.clear()
    st.session_state[f"warn_{sheet_name}"] = None
    return True, "Đã lưu thay đổi!"


def append_history_row(payload: dict[str, Any]) -> tuple[bool, str]:
    def _op() -> None:
        client = get_gspread_client()
        sh = client.open_by_key(get_spreadsheet_id())
        try:
            ws = sh.worksheet("history")
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(title="history", rows=500, cols=20)
        values = ws.get_all_values()
        if not values:
            ws.append_row(HISTORY_COLUMNS, value_input_option="USER_ENTERED")
        ws.append_row([payload.get(c, "") for c in HISTORY_COLUMNS], value_input_option="USER_ENTERED")

    try:
        _call_with_retry(_op)
    except Exception as exc:
        return False, f"Lỗi ghi lịch sử: {exc}"

    st.session_state["bust_history"] = st.session_state.get("bust_history", 0) + 1
    _fetch_records_cached.clear()
    return True, "Đã lưu lịch sử tháng."


# ==============================================================================
# 4. TIỆN ÍCH TÍNH TOÁN, ẢNH CÔNG TƠ & GMAIL
# ==============================================================================
def to_int(val: Any, default: int = 0) -> int:
    try:
        s = str(val).replace(",", "").replace(".", "").strip()
        return int(float(s)) if s else default
    except Exception:
        return default


def calc_invoice(row: dict[str, Any]) -> dict[str, int]:
    elec_prev = to_int(row.get("elec_prev"))
    elec_curr = to_int(row.get("elec_curr"))
    elec_used = max(0, elec_curr - elec_prev)
    elec_rate = to_int(row.get("elec_rate"), 3500)
    elec_amount = elec_used * elec_rate
    total = (
        elec_amount
        + to_int(row.get("rent"))
        + to_int(row.get("water_fee"))
        + to_int(row.get("trash_fee"))
        + to_int(row.get("security_fee"))
        + to_int(row.get("other_fee"))
    )
    return {"elec_used": elec_used, "elec_amount": elec_amount, "total_amount": total}


def save_meter_photo(uploaded_file: Any, room_id: str, billing_month: str) -> str:
    if uploaded_file is None:
        return ""
    os.makedirs(UPLOAD_PHOTO_DIR, exist_ok=True)
    ext = os.path.splitext(uploaded_file.name)[1].lower() or ".jpg"
    safe_month = re.sub(r"[^0-9-]", "", billing_month) or datetime.now().strftime("%Y-%m")
    filename = f"{room_id}_{safe_month}_{datetime.now().strftime('%H%M%S')}{ext}"
    out_path = os.path.join(UPLOAD_PHOTO_DIR, filename)
    with open(out_path, "wb") as f:
        f.write(uploaded_file.getbuffer())
    return out_path


def send_feedback_email(subject: str, body: str) -> None:
    if "smtp" not in st.secrets:
        return
    cfg = st.secrets["smtp"]
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["sender"]
    msg["To"] = cfg["receiver"]
    msg.set_content(body)
    with smtplib.SMTP_SSL(cfg["host"], int(cfg.get("port", 465)), timeout=15) as server:
        server.login(cfg["sender"], cfg["app_password"])
        server.send_message(msg)


# ==============================================================================
# 5. ĐĂNG NHẬP, CHUÔNG PHẢN ÁNH & ĐIỀU HƯỚNG
# ==============================================================================
st.session_state.setdefault("auth_role", None)
st.session_state.setdefault("auth_room_id", None)
st.session_state.setdefault("page", "overview")

apply_post_login_background()

st.title(f"🏠 {PROPERTY_NAME}")
st.caption(PROPERTY_ADDRESS)

df_rooms = load_sheet_df("rooms", ROOM_COLUMNS, force_refresh=False)
df_feedback = load_sheet_df("feedback", FEEDBACK_COLUMNS, force_refresh=False)

for warn_key in ("warn_rooms", "warn_feedback"):
    if st.session_state.get(warn_key):
        st.warning(st.session_state[warn_key])

new_count = int((df_feedback["status"] == "Mới gửi").sum()) if not df_feedback.empty else 0
proc_count = int((df_feedback["status"] == "Đang xử lý").sum()) if not df_feedback.empty else 0

with st.sidebar:
    st.subheader("Phiên đăng nhập")
    if st.session_state["auth_role"] is None:
        role_choice = st.radio("Vai trò", ["Khách xem phòng", "Admin"])
        with st.form("login_form", clear_on_submit=False):
            if role_choice == "Admin":
                pwd = st.text_input("Mật khẩu Admin", type="password")
                if st.form_submit_button("Đăng nhập"):
                    expected = get_admin_password()
                    if expected and pwd.strip() == expected:
                        st.session_state["auth_role"] = "admin"
                        st.session_state["auth_room_id"] = None
                        st.rerun()
                    else:
                        st.error("Sai mật khẩu Admin (kiểm tra lại Secrets).")
            else:
                room_opts = df_rooms["room_id"].astype(str).tolist() if not df_rooms.empty else []
                sel_room = st.selectbox("Chọn phòng", room_opts) if room_opts else ""
                room_pwd = st.text_input("Mật khẩu phòng", type="password")
                if st.form_submit_button("Đăng nhập") and sel_room:
                    row_match = df_rooms[df_rooms["room_id"].astype(str) == str(sel_room)]
                    expected_pwd = str(row_match.iloc[0]["password"]).strip() if not row_match.empty else ""
                    if room_pwd.strip() == expected_pwd:
                        st.session_state["auth_role"] = "tenant"
                        st.session_state["auth_room_id"] = str(sel_room)
                        st.rerun()
                    else:
                        st.error("Sai mật khẩu phòng.")
    else:
        st.success(f"Đang đăng nhập: {st.session_state['auth_role'].upper()}")
        if st.button("🔄 Làm mới từ Sheet"):
            load_sheet_df("rooms", ROOM_COLUMNS, force_refresh=True)
            load_sheet_df("feedback", FEEDBACK_COLUMNS, force_refresh=True)
            st.rerun()
        if st.button("Đăng xuất"):
            st.session_state["auth_role"] = None
            st.session_state["auth_room_id"] = None
            st.rerun()

    st.divider()
    if st.session_state["auth_role"] == "admin":
        if new_count > 0:
            st.error(f"🔴 Chuông: {new_count} phản ánh mới gửi | {proc_count} đang xử lý")
        elif proc_count > 0:
            st.warning(f"🟡 Chuông: {proc_count} phản ánh đang xử lý")
        else:
            st.caption("🔔 Không có phản ánh chờ xử lý")

        st.session_state["page"] = st.radio(
            "Điều hướng",
            ["overview", "edit_room", "history", "feedback"],
            format_func=lambda x: {
                "overview": "Tổng quan & Biểu đồ",
                "edit_room": "Nhập công tơ / Sửa phòng",
                "history": "Lịch sử các tháng",
                "feedback": "Xử lý phản ánh",
            }[x],
        )
    elif st.session_state["auth_role"] == "tenant":
        st.session_state["page"] = st.radio(
            "Điều hướng",
            ["tenant_bill", "send_feedback"],
            format_func=lambda x: {"tenant_bill": "Hóa đơn phòng tôi", "send_feedback": "Gửi phản ánh"}[x],
        )

if st.session_state["auth_role"] is None:
    st.info("Vui lòng đăng nhập ở thanh bên trái để xem hóa đơn hoặc quản lý phòng.")
    st.stop()

if st.button("⬅️ Back"):
    st.session_state["page"] = "overview" if st.session_state["auth_role"] == "admin" else "tenant_bill"
    st.rerun()


# ==============================================================================
# 6. GIAO DIỆN ADMIN
# ==============================================================================
if st.session_state["auth_role"] == "admin":
    page = st.session_state["page"]

    if page == "overview":
        st.subheader("Bảng tổng quan phòng & hóa đơn")
        if df_rooms.empty:
            st.warning("Chưa có dữ liệu phòng trong tab `rooms`.")
        else:
            rows_ui = []
            for _, r in df_rooms.iterrows():
                calc = calc_invoice(r.to_dict())
                rows_ui.append({
                    "Mã phòng": r["room_id"],
                    "Phòng": r["room_name"],
                    "Khách": r["tenant_name"],
                    "Tháng": r["billing_month"],
                    "Điện cũ": r["elec_prev"],
                    "Điện mới": r["elec_curr"],
                    "Tiền điện": calc["elec_amount"],
                    "Tiền phòng": to_int(r["rent"]),
                    "Tổng cộng": calc["total_amount"],
                    "Trạng thái": r["status"],
                })
            df_ui = pd.DataFrame(rows_ui)
            st.dataframe(df_ui, use_container_width=True, hide_index=True)
            st.subheader("Biểu đồ doanh thu theo phòng")
            st.bar_chart(df_ui.set_index("Mã phòng")["Tổng cộng"])

    elif page == "edit_room":
        st.subheader("Cập nhật công tơ & thông tin phòng")
        existing_ids = df_rooms["room_id"].astype(str).tolist() if not df_rooms.empty else []
        mode = st.radio("Chế độ", ["Sửa phòng hiện có", "Thêm phòng mới"], horizontal=True)

        if mode == "Sửa phòng hiện có" and existing_ids:
            selected_id = st.selectbox("Chọn mã phòng", existing_ids)
            cur = df_rooms[df_rooms["room_id"].astype(str) == selected_id].iloc[0].to_dict()
        else:
            selected_id = ""
            cur = {c: "" for c in ROOM_COLUMNS}
            cur.update({"elec_rate": 3500, "billing_month": datetime.now().strftime("%Y-%m"), "status": "Chưa thu"})

        with st.form("room_form"):
            c1, c2, c3 = st.columns(3)
            room_id = c1.text_input("Mã phòng (khóa)", value=str(cur.get("room_id", "")), disabled=(mode == "Sửa phòng hiện có"))
            room_name = c2.text_input("Tên phòng", value=str(cur.get("room_name", "")))
            password = c3.text_input("Mật khẩu phòng", value=str(cur.get("password", "")))

            c4, c5, c6 = st.columns(3)
            tenant_name = c4.text_input("Tên khách", value=str(cur.get("tenant_name", "")))
            phone = c5.text_input("SĐT", value=str(cur.get("phone", "")))
            billing_month = c6.text_input("Tháng chốt (YYYY-MM)", value=str(cur.get("billing_month", datetime.now().strftime("%Y-%m"))))

            c7, c8, c9 = st.columns(3)
            rent = c7.number_input("Tiền phòng", min_value=0, value=to_int(cur.get("rent")), step=50000)
            water_fee = c8.number_input("Tiền nước", min_value=0, value=to_int(cur.get("water_fee")), step=10000)
            trash_fee = c9.number_input("Tiền rác", min_value=0, value=to_int(cur.get("trash_fee")), step=5000)

            c10, c11, c12 = st.columns(3)
            security_fee = c10.number_input("An ninh", min_value=0, value=to_int(cur.get("security_fee")), step=5000)
            other_fee = c11.number_input("Phụ phí", min_value=0, value=to_int(cur.get("other_fee")), step=10000)
            elec_rate = c12.number_input("Đơn giá điện", min_value=0, value=to_int(cur.get("elec_rate"), 3500), step=100)

            c13, c14, c15 = st.columns(3)
            meter_serial = c13.text_input("Số công tơ", value=str(cur.get("meter_serial", "")))
            elec_prev = c14.number_input("Chỉ số điện cũ", min_value=0, value=to_int(cur.get("elec_prev")), step=1)
            elec_curr = c15.number_input("Chỉ số điện mới", min_value=0, value=to_int(cur.get("elec_curr")), step=1)

            meter_photo_file = st.file_uploader("Ảnh công tơ (tùy chọn)", type=["jpg", "jpeg", "png"])
            other_note = st.text_input("Ghi chú phụ phí", value=str(cur.get("other_note", "")))
            status = st.selectbox("Trạng thái thanh toán", ["Chưa thu", "Đã thu"], index=0 if cur.get("status") != "Đã thu" else 1)
            save_history = st.checkbox("Ghi thêm bản sao vào tab `history`", value=True)
            confirm_save = st.checkbox("Xác nhận lưu thay đổi này")
            submitted = st.form_submit_button("💾 Lưu phòng")

        if submitted:
            if not confirm_save:
                st.warning("Vui lòng tích 'Xác nhận lưu thay đổi này' trước khi lưu.")
            elif elec_curr < elec_prev:
                st.error("Chỉ số điện mới không được nhỏ hơn chỉ số cũ.")
            else:
                final_id = selected_id if mode == "Sửa phòng hiện có" else room_id.strip()
                photo_path = str(cur.get("meter_photo", ""))
                if meter_photo_file is not None:
                    photo_path = save_meter_photo(meter_photo_file, final_id, billing_month)

                payload = {
                    "room_id": final_id,
                    "room_name": room_name.strip(),
                    "password": password.strip(),
                    "tenant_name": tenant_name.strip(),
                    "phone": phone.strip(),
                    "rent": int(rent),
                    "water_fee": int(water_fee),
                    "trash_fee": int(trash_fee),
                    "security_fee": int(security_fee),
                    "other_fee": int(other_fee),
                    "other_note": other_note.strip(),
                    "elec_rate": int(elec_rate),
                    "meter_serial": meter_serial.strip(),
                    "meter_photo": photo_path,
                    "elec_prev": int(elec_prev),
                    "elec_curr": int(elec_curr),
                    "billing_month": billing_month.strip(),
                    "status": status,
                    "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                ok, msg = upsert_row_by_key("rooms", "room_id", payload, ROOM_COLUMNS)
                if ok:
                    st.success(msg)
                    if save_history:
                        calc = calc_invoice(payload)
                        append_history_row({
                            "billing_month": payload["billing_month"],
                            "room_id": payload["room_id"],
                            "room_name": payload["room_name"],
                            "tenant_name": payload["tenant_name"],
                            "elec_prev": payload["elec_prev"],
                            "elec_curr": payload["elec_curr"],
                            "elec_used": calc["elec_used"],
                            "elec_amount": calc["elec_amount"],
                            "rent": payload["rent"],
                            "water_fee": payload["water_fee"],
                            "trash_fee": payload["trash_fee"],
                            "security_fee": payload["security_fee"],
                            "other_fee": payload["other_fee"],
                            "other_note": payload["other_note"],
                            "total_amount": calc["total_amount"],
                            "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        })
                else:
                    st.error(msg)

    elif page == "history":
        st.subheader("Lịch sử hóa đơn theo tháng")
        df_hist = load_sheet_df("history", HISTORY_COLUMNS, force_refresh=False)
        if df_hist.empty:
            st.info("Chưa có dữ liệu ở tab `history`.")
        else:
            months = ["Tất cả"] + sorted(df_hist["billing_month"].astype(str).unique().tolist(), reverse=True)
            sel_m = st.selectbox("Lọc theo tháng", months)
            view_df = df_hist if sel_m == "Tất cả" else df_hist[df_hist["billing_month"].astype(str) == sel_m]
            st.dataframe(view_df, use_container_width=True, hide_index=True)

    elif page == "feedback":
        st.subheader("Quản lý phản ánh của khách")
        if df_feedback.empty:
            st.info("Chưa có phản ánh nào.")
        else:
            st.dataframe(df_feedback, use_container_width=True, hide_index=True)
            fb_ids = df_feedback["feedback_id"].astype(str).tolist()
            sel_fb = st.selectbox("Chọn mã phản ánh", fb_ids)
            cur_fb = df_feedback[df_feedback["feedback_id"].astype(str) == sel_fb].iloc[0].to_dict()
            opts = ["Mới gửi", "Đang xử lý", "Đã xử lý"]
            new_status = st.selectbox("Trạng thái xử lý", opts, index=opts.index(cur_fb.get("status", "Mới gửi")) if cur_fb.get("status") in opts else 0)
            if st.button("Cập nhật trạng thái"):
                cur_fb["status"] = new_status
                cur_fb["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                ok, msg = upsert_row_by_key("feedback", "feedback_id", cur_fb, FEEDBACK_COLUMNS)
                st.success(msg) if ok else st.error(msg)


# ==============================================================================
# 7. GIAO DIỆN KHÁCH THUÊ
# ==============================================================================
else:
    room_id = str(st.session_state["auth_room_id"])
    matched = df_rooms[df_rooms["room_id"].astype(str) == room_id]
    if matched.empty:
        st.error("Không tìm thấy dữ liệu phòng.")
        st.stop()

    row = matched.iloc[0].to_dict()
    calc = calc_invoice(row)

    if st.session_state["page"] == "tenant_bill":
        st.subheader(f"Hóa đơn phòng {row.get('room_name', room_id)}")
        c1, c2, c3 = st.columns(3)
        c1.metric("Tiền điện", f"{calc['elec_amount']:,} đ", f"{calc['elec_used']} kWh")
        c2.metric("Tiền phòng", f"{to_int(row.get('rent')):,} đ")
        c3.metric("Tổng thanh toán", f"{calc['total_amount']:,} đ")
        st.write(
            f"- Công tơ: `{row.get('meter_serial', '')}` | Cũ: `{row.get('elec_prev', '')}` -> Mới: `{row.get('elec_curr', '')}`\n"
            f"- Nước: `{to_int(row.get('water_fee')):,} đ` | Rác: `{to_int(row.get('trash_fee')):,} đ` | An ninh: `{to_int(row.get('security_fee')):,} đ`\n"
            f"- Phụ phí: `{to_int(row.get('other_fee')):,} đ` ({row.get('other_note', '')})\n"
            f"- Trạng thái: **{row.get('status', 'Chưa thu')}**"
        )
        photo_path = str(row.get("meter_photo", "")).strip()
        if photo_path and os.path.exists(photo_path):
            st.image(photo_path, caption="Ảnh công tơ gần nhất", width=360)
    else:
        st.subheader("Gửi phản ánh tới ban quản lý")
        with st.form("fb_form"):
            content = st.text_area("Nội dung phản ánh")
            sent = st.form_submit_button("Gửi phản ánh")
        if sent and content.strip():
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            fb_payload = {
                "feedback_id": f"FB-{datetime.now().strftime('%Y%m%d%H%M%S')}",
                "room_id": room_id,
                "room_name": row.get("room_name", ""),
                "tenant_name": row.get("tenant_name", ""),
                "content": content.strip(),
                "status": "Mới gửi",
                "created_at": now_str,
                "updated_at": now_str,
            }
            ok, msg = upsert_row_by_key("feedback", "feedback_id", fb_payload, FEEDBACK_COLUMNS)
            if ok:
                try:
                    send_feedback_email(
                        subject=f"[{PROPERTY_NAME}] Phản ánh mới từ {row.get('room_name', room_id)}",
                        body=f"Phòng: {room_id}\nKhách: {row.get('tenant_name', '')}\nNội dung: {content.strip()}",
                    )
                except Exception:
                    pass
                st.success("Đã gửi phản ánh!")
            else:
                st.error(msg)