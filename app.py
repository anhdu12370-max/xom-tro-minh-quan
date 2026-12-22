"""
Ứng dụng Quản lý Phòng trọ - Xóm Trọ Minh Quân
Địa chỉ: Thôn Mẫn Xá, Xã Yên Phong, Tỉnh Bắc Ninh
Chạy cục bộ: py -m streamlit run app.py
"""

from datetime import datetime
import os
import re
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pandas as pd
import streamlit as st

# ==============================================================================
# CẤU HÌNH TRANG & GIAO DIỆN
# ==============================================================================
st.set_page_config(
    page_title="Xóm Trọ Minh Quân - Quản lý phòng trọ",
    page_icon="🏠",
    layout="wide",
)

APP_TITLE = "Xóm Trọ Minh Quân"
APP_ADDRESS = "Thôn Mẫn Xá, Xã Yên Phong, Tỉnh Bắc Ninh"

ROOMS_CSV = "rooms.csv"
CONFIG_CSV = "config.csv"
FEEDBACK_CSV = "feedback.csv"
HISTORY_CSV = "history.csv"
METER_PHOTOS_CSV = "meter_photos.csv"

ROOM_COLUMNS = [
    "Phòng",
    "Khách thuê",
    "Mật khẩu phòng",
    "Giá phòng",
    "Chỉ số cũ",
    "Chỉ số mới",
    "Ảnh công tơ",
    "Mã công tơ",
    "Tiền nước",
    "Tiền rác",
    "An ninh",
    "Phí khác",
    "Ghi chú phí khác",
]

DEFAULT_CONFIG = {
    "unit_price": 3500.0,
    "admin_username": "admin",
    "admin_password": "123",
    "billing_month": datetime.now().strftime("%Y-%m"),
    "bg_image": "",
}

# ==============================================================================
# KẾT NỐI & ĐỌC / GHI GOOGLE SHEETS (CHỐNG NHẢY DATASHEET / QUOTA)
# ==============================================================================
@st.cache_resource(ttl=3600)
def get_gsheet_client():
    """Cache đối tượng Spreadsheet theo tiến trình để tránh gọi open_by_url lặp lại."""
    try:
        if "gcp_service_account" in st.secrets and "sheet_url" in st.secrets:
            import gspread
            from google.oauth2.service_account import Credentials

            scopes = [
                "https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive",
            ]
            creds = Credentials.from_service_account_info(
                dict(st.secrets["gcp_service_account"]), scopes=scopes
            )
            gc = gspread.authorize(creds)
            return gc.open_by_url(st.secrets["sheet_url"])
    except Exception:
        pass
    return None


@st.cache_data(ttl=60, show_spinner=False)
def _fetch_gsheet_records(sheet_name: str):
    """Đọc bản ghi từng tab với TTL 60s để giảm áp lực quota Google Sheets."""
    sh = get_gsheet_client()
    if sh is None:
        return None
    import gspread

    try:
        ws = sh.worksheet(sheet_name)
        return ws.get_all_records()
    except gspread.WorksheetNotFound:
        return []


def read_table(sheet_name: str, csv_file: str):
    """Đọc bảng từ Google Sheets, có fallback session_state và CSV."""
    sh = get_gsheet_client()
    cache_key = f"_local_backup_{sheet_name}"

    if sh is not None:
        try:
            records = _fetch_gsheet_records(sheet_name)
            if records is None:
                return None
            df = pd.DataFrame(records) if records else pd.DataFrame()
            st.session_state[cache_key] = df.copy()
            return df
        except Exception as e:
            if cache_key in st.session_state:
                return st.session_state[cache_key].copy()
            st.warning(f"⚠️ Đang đồng bộ lại kết nối Google Sheets ({sheet_name}): {e}")
            return None

    if os.path.exists(csv_file):
        df = pd.read_csv(csv_file)
        st.session_state[cache_key] = df.copy()
        return df
    return pd.DataFrame()


def write_table(df: pd.DataFrame, sheet_name: str, csv_file: str):
    """Ghi đè an toàn (không ws.clear() trước khi ghi), cập nhật backup & xóa cache."""
    safe_df = df.copy()
    st.session_state[f"_local_backup_{sheet_name}"] = safe_df.copy()

    sh = get_gsheet_client()
    if sh is not None:
        try:
            try:
                ws = sh.worksheet(sheet_name)
            except Exception:
                ws = sh.add_worksheet(title=sheet_name, rows="1000", cols="25")

            data_to_write = [safe_df.columns.tolist()] + (
                safe_df.fillna("").astype(str).values.tolist()
            )
            rows_needed = max(len(data_to_write), 1)
            cols_needed = max(len(safe_df.columns), 1)

            if ws.row_count < rows_needed or ws.col_count < cols_needed:
                ws.resize(
                    rows=max(ws.row_count, rows_needed),
                    cols=max(ws.col_count, cols_needed),
                )

            ws.update(values=data_to_write, value_input_option="RAW")
            _fetch_gsheet_records.clear()
            return
        except Exception as e:
            st.error(f"Lỗi ghi Google Sheets ({sheet_name}): {e}")

    safe_df.to_csv(csv_file, index=False)


# ==============================================================================
# HÀM XỬ LÝ DỮ LIỆU
# ==============================================================================
def to_float(val, default=0.0):
    try:
        if val is None or str(val).strip() == "":
            return float(default)
        cleaned = re.sub(r"[^\d.-]", "", str(val).replace(",", ""))
        return float(cleaned) if cleaned not in ("", "-", ".") else float(default)
    except Exception:
        return float(default)


def format_vnd(amount):
    return f"{to_float(amount):,.0f} đ".replace(",", ".")


def load_config():
    cfg = DEFAULT_CONFIG.copy()
    df = read_table("config", CONFIG_CSV)
    if df is not None and not df.empty and {"key", "value"}.issubset(df.columns):
        for _, row in df.iterrows():
            k = str(row["key"]).strip()
            v = str(row["value"]).strip()
            if k == "unit_price":
                cfg["unit_price"] = to_float(v, DEFAULT_CONFIG["unit_price"])
            elif k in cfg:
                cfg[k] = v
    return cfg


def save_config(cfg: dict):
    rows = [{"key": k, "value": str(v)} for k, v in cfg.items()]
    write_table(pd.DataFrame(rows), "config", CONFIG_CSV)


def load_rooms():
    df = read_table("rooms", ROOMS_CSV)
    if df is None:
        return pd.DataFrame(columns=ROOM_COLUMNS)
    if df.empty:
        return pd.DataFrame(columns=ROOM_COLUMNS)

    for col in ROOM_COLUMNS:
        if col not in df.columns:
            df[col] = ""

    df["Ảnh công tơ"] = df["Ảnh công tơ"].fillna("").astype(str)
    changed = False

    # Chỉ khôi phục ảnh từ sheet dự phòng 1 lần mỗi phiên để tránh spam API
    if (
        not st.session_state.get("_meter_photos_restored", False)
        and (df["Ảnh công tơ"].str.strip() == "").any()
    ):
        df_p_bak = read_table("meter_photos", METER_PHOTOS_CSV)
        st.session_state["_meter_photos_restored"] = True
        if (
            df_p_bak is not None
            and not df_p_bak.empty
            and {"Phòng", "Ảnh công tơ"}.issubset(df_p_bak.columns)
        ):
            photo_map = {
                str(k).strip(): str(v).strip()
                for k, v in zip(df_p_bak["Phòng"], df_p_bak["Ảnh công tơ"])
                if str(v).strip().startswith("data:image")
            }
            for idx_row in df.index:
                if not str(df.at[idx_row, "Ảnh công tơ"]).strip().startswith("data:image"):
                    p_key = str(df.at[idx_row, "Phòng"]).strip()
                    if p_key in photo_map:
                        df.at[idx_row, "Ảnh công tơ"] = photo_map[p_key]
                        changed = True

    if changed:
        write_table(df[ROOM_COLUMNS], "rooms", ROOMS_CSV)

    return df[ROOM_COLUMNS]


def save_rooms(df: pd.DataFrame):
    out = df.copy()
    for col in ROOM_COLUMNS:
        if col not in out.columns:
            out[col] = ""
    write_table(out[ROOM_COLUMNS], "rooms", ROOMS_CSV)

    photo_rows = [
        {"Phòng": str(r["Phòng"]).strip(), "Ảnh công tơ": str(r["Ảnh công tơ"]).strip()}
        for _, r in out.iterrows()
        if str(r.get("Ảnh công tơ", "")).strip().startswith("data:image")
    ]
    if photo_rows:
        write_table(pd.DataFrame(photo_rows), "meter_photos", METER_PHOTOS_CSV)


def load_feedback():
    cols = [
        "ID",
        "Thời gian",
        "Phòng",
        "Khách thuê",
        "Nội dung",
        "Trạng thái",
        "Phản hồi Admin",
    ]
    df = read_table("feedback", FEEDBACK_CSV)
    if df is None or df.empty:
        return pd.DataFrame(columns=cols)
    for c in cols:
        if c not in df.columns:
            df[c] = ""
    return df[cols]


def save_feedback(df: pd.DataFrame):
    write_table(df, "feedback", FEEDBACK_CSV)


def load_history():
    cols = [
        "Kỳ",
        "Phòng",
        "Khách thuê",
        "Chỉ số cũ",
        "Chỉ số mới",
        "Số kWh",
        "Tiền điện",
        "Giá phòng",
        "Phụ phí",
        "Tổng cộng",
    ]
    df = read_table("history", HISTORY_CSV)
    if df is None or df.empty:
        return pd.DataFrame(columns=cols)
    for c in cols:
        if c not in df.columns:
            df[c] = ""
    return df[cols]


def save_history(df: pd.DataFrame):
    write_table(df, "history", HISTORY_CSV)


def send_gmail_notification(subject: str, body: str):
    if "email_alerts" not in st.secrets:
        return
    cfg_mail = st.secrets["email_alerts"]
    sender = cfg_mail.get("sender")
    password = cfg_mail.get("app_password")
    receiver = cfg_mail.get("receiver")
    if not (sender and password and receiver):
        return
    try:
        msg = MIMEMultipart()
        msg["From"] = sender
        msg["To"] = receiver
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain", "utf-8"))
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as server:
            server.login(sender, password)
            server.send_message(msg)
    except Exception:
        pass


def compute_room_bill(row, unit_price: float):
    old_idx = to_float(row.get("Chỉ số cũ", 0))
    new_idx = to_float(row.get("Chỉ số mới", 0))
    kwh = max(0.0, new_idx - old_idx)
    elec_cost = kwh * unit_price
    room_rent = to_float(row.get("Giá phòng", 0))
    water = to_float(row.get("Tiền nước", 0))
    trash = to_float(row.get("Tiền rác", 0))
    security = to_float(row.get("An ninh", 0))
    other = to_float(row.get("Phí khác", 0))
    extra_fees = water + trash + security + other
    total = room_rent + elec_cost + extra_fees
    return {
        "kwh": kwh,
        "elec_cost": elec_cost,
        "room_rent": room_rent,
        "extra_fees": extra_fees,
        "total": total,
    }


def apply_background(bg_url: str):
    if bg_url and str(bg_url).strip().startswith(("http://", "https://", "data:image")):
        st.markdown(
            f"""
            <style>
            .stApp {{
                background-image: linear-gradient(rgba(255,255,255,0.88), rgba(255,255,255,0.92)), url("{bg_url.strip()}");
                background-size: cover;
                background-attachment: fixed;
            }}
            </style>
            """,
            unsafe_allow_html=True,
        )


# ==============================================================================
# GIAO DIỆN ĐĂNG NHẬP
# ==============================================================================
def render_login(cfg: dict):
    st.title(f"🏠 {APP_TITLE}")
    st.caption(APP_ADDRESS)

    mode = st.radio("Vai trò đăng nhập", ["Khách thuê (theo phòng)", "Quản trị viên"], horizontal=True)
    if mode == "Quản trị viên":
        with st.form("admin_login_form"):
            user = st.text_input("Tên đăng nhập")
            pwd = st.text_input("Mật khẩu", type="password")
            submitted = st.form_submit_button("Đăng nhập")
            if submitted:
                if user.strip() == cfg["admin_username"] and pwd == cfg["admin_password"]:
                    st.session_state["auth_role"] = "admin"
                    st.session_state["auth_room"] = ""
                    st.rerun()
                else:
                    st.error("Sai tài khoản hoặc mật khẩu quản trị.")
    else:
        df_rooms = load_rooms()
        room_list = df_rooms["Phòng"].astype(str).tolist() if not df_rooms.empty else []
        with st.form("tenant_login_form"):
            room_sel = st.selectbox("Chọn phòng", room_list if room_list else ["Chưa có phòng"])
            pwd = st.text_input("Mật khẩu phòng", type="password")
            submitted = st.form_submit_button("Xem phòng")
            if submitted and room_list:
                row = df_rooms[df_rooms["Phòng"].astype(str) == room_sel].iloc[0]
                if str(row.get("Mật khẩu phòng", "")).strip() == pwd.strip():
                    st.session_state["auth_role"] = "tenant"
                    st.session_state["auth_room"] = room_sel
                    st.rerun()
                else:
                    st.error("Sai mật khẩu phòng.")


# ==============================================================================
# GIAO DIỆN KHÁCH THUÊ
# ==============================================================================
def render_tenant_view(cfg: dict):
    room_name = st.session_state.get("auth_room", "")
    col_t1, col_t2 = st.columns([6, 1])
    with col_t1:
        st.title(f"🏠 {APP_TITLE} — Phòng {room_name}")
        st.caption(APP_ADDRESS)
    with col_t2:
        if st.button("Đăng xuất"):
            st.session_state.clear()
            st.rerun()

    df_rooms = load_rooms()
    matches = df_rooms[df_rooms["Phòng"].astype(str) == str(room_name)]
    if matches.empty:
        st.warning("Không tìm thấy dữ liệu phòng.")
        return

    row = matches.iloc[0]
    bill = compute_room_bill(row, cfg["unit_price"])

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Tiền phòng", format_vnd(bill["room_rent"]))
    c2.metric(f"Tiền điện ({bill['kwh']:.0f} kWh)", format_vnd(bill["elec_cost"]))
    c3.metric("Phụ phí", format_vnd(bill["extra_fees"]))
    c4.metric("Tổng thanh toán", format_vnd(bill["total"]))

    photo = str(row.get("Ảnh công tơ", "")).strip()
    if photo.startswith("data:image") or photo.startswith("http"):
        st.image(photo, caption=f"Ảnh công tơ phòng {room_name}", width=360)

    st.subheader("📩 Gửi phản hồi / Báo sửa chữa")
    with st.form("tenant_feedback_form", clear_on_submit=True):
        content = st.text_area("Nội dung cần hỗ trợ")
        ok = st.form_submit_button("Gửi phản hồi")
        if ok and content.strip():
            df_fb = load_feedback()
            new_id = f"FB{len(df_fb) + 1:04d}"
            new_row = {
                "ID": new_id,
                "Thời gian": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "Phòng": room_name,
                "Khách thuê": str(row.get("Khách thuê", "")),
                "Nội dung": content.strip(),
                "Trạng thái": "Mới gửi",
                "Phản hồi Admin": "",
            }
            df_fb = pd.concat([df_fb, pd.DataFrame([new_row])], ignore_index=True)
            save_feedback(df_fb)
            send_gmail_notification(
                f"[{APP_TITLE}] Phản hồi mới từ phòng {room_name}",
                f"Thời gian: {new_row['Thời gian']}\nKhách thuê: {new_row['Khách thuê']}\nNội dung: {new_row['Nội dung']}",
            )
            st.success("Đã gửi phản hồi thành công.")


# ==============================================================================
# GIAO DIỆN QUẢN TRỊ VIÊN
# ==============================================================================
def render_admin_view(cfg: dict):
    df_fb_admin = load_feedback()
    new_count = (
        int((df_fb_admin["Trạng thái"] == "Mới gửi").sum())
        if not df_fb_admin.empty and "Trạng thái" in df_fb_admin.columns
        else 0
    )
    proc_count = (
        int((df_fb_admin["Trạng thái"] == "Đang xử lý").sum())
        if not df_fb_admin.empty and "Trạng thái" in df_fb_admin.columns
        else 0
    )

    col_h1, col_h2, col_h3 = st.columns([5, 2, 1])
    with col_h1:
        st.title(f"🛠️ {APP_TITLE} — Quản trị")
        st.caption(APP_ADDRESS)
    with col_h2:
        if new_count > 0:
            st.markdown(f"🔴 **Chuông: {new_count} phản hồi mới**")
        elif proc_count > 0:
            st.markdown(f"🟡 **Chuông: {proc_count} đang xử lý**")
        else:
            st.markdown("🔔 Không có phản hồi mới")
    with col_h3:
        if st.button("Đăng xuất"):
            st.session_state.clear()
            st.rerun()

    df_rooms = load_rooms()
    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        ["📊 Tổng quan", "🏢 Phòng & Chỉ số", "🧾 Chốt sổ kỳ", "⚙️ Cấu hình", "💬 Phản hồi"]
    )

    with tab1:
        if df_rooms.empty:
            st.info("Chưa có phòng nào.")
        else:
            bills = [compute_room_bill(r, cfg["unit_price"]) for _, r in df_rooms.iterrows()]
            total_rev = sum(b["total"] for b in bills)
            total_kwh = sum(b["kwh"] for b in bills)
            m1, m2, m3 = st.columns(3)
            m1.metric("Số phòng", len(df_rooms))
            m2.metric("Tổng điện tiêu thụ", f"{total_kwh:.0f} kWh")
            m3.metric("Tổng doanh thu dự kiến", format_vnd(total_rev))

            rows_disp = []
            for (_, r), b in zip(df_rooms.iterrows(), bills):
                rows_disp.append(
                    {
                        "Phòng": r["Phòng"],
                        "Khách thuê": r["Khách thuê"],
                        "Số kWh": b["kwh"],
                        "Tiền điện": format_vnd(b["elec_cost"]),
                        "Giá phòng": format_vnd(b["room_rent"]),
                        "Phụ phí": format_vnd(b["extra_fees"]),
                        "Tổng cộng": format_vnd(b["total"]),
                    }
                )
            st.dataframe(pd.DataFrame(rows_disp), use_container_width=True)

    with tab2:
        st.subheader("Chỉnh sửa danh sách phòng & chỉ số")
        edited = st.data_editor(
            df_rooms,
            num_rows="dynamic",
            use_container_width=True,
            key="rooms_editor",
        )
        if st.button("💾 Lưu thay đổi phòng", type="primary"):
            save_rooms(edited)
            st.success("Đã lưu danh sách phòng lên Google Sheets / CSV.")
            st.rerun()

    with tab3:
        st.subheader(f"Chốt sổ kỳ {cfg['billing_month']}")
        if st.button("📌 Chốt & lưu lịch sử kỳ này"):
            df_hist = load_history()
            period = cfg["billing_month"]
            df_hist = df_hist[df_hist["Kỳ"].astype(str) != period]
            new_entries = []
            for _, r in df_rooms.iterrows():
                b = compute_room_bill(r, cfg["unit_price"])
                new_entries.append(
                    {
                        "Kỳ": period,
                        "Phòng": r["Phòng"],
                        "Khách thuê": r["Khách thuê"],
                        "Chỉ số cũ": r["Chỉ số cũ"],
                        "Chỉ số mới": r["Chỉ số mới"],
                        "Số kWh": b["kwh"],
                        "Tiền điện": b["elec_cost"],
                        "Giá phòng": b["room_rent"],
                        "Phụ phí": b["extra_fees"],
                        "Tổng cộng": b["total"],
                    }
                )
            df_hist = pd.concat([df_hist, pd.DataFrame(new_entries)], ignore_index=True)
            save_history(df_hist)
            st.success(f"Đã chốt sổ kỳ {period}.")

        df_hist_view = load_history()
        if not df_hist_view.empty:
            st.dataframe(df_hist_view, use_container_width=True)

    with tab4:
        st.subheader("Cấu hình hệ thống")
        with st.form("config_form"):
            unit_price = st.number_input(
                "Đơn giá điện (VNĐ/kWh)",
                min_value=0.0,
                value=float(cfg["unit_price"]),
                step=100.0,
            )
            billing_month = st.text_input("Kỳ thanh toán (YYYY-MM)", value=str(cfg["billing_month"]))
            admin_user = st.text_input("Tài khoản Admin", value=str(cfg["admin_username"]))
            admin_pass = st.text_input("Mật khẩu Admin", value=str(cfg["admin_password"]))
            bg_image = st.text_input("URL ảnh nền sau đăng nhập", value=str(cfg["bg_image"]))
            if st.form_submit_button("Lưu cấu hình"):
                save_config(
                    {
                        "unit_price": unit_price,
                        "billing_month": billing_month.strip(),
                        "admin_username": admin_user.strip(),
                        "admin_password": admin_pass.strip(),
                        "bg_image": bg_image.strip(),
                    }
                )
                st.success("Đã lưu cấu hình.")
                st.rerun()

    with tab5:
        st.subheader("💬 Danh sách phản hồi & Trả lời khách thuê")
        df_fb_view = df_fb_admin.copy()
        if df_fb_view.empty:
            st.info("Chưa có phản hồi nào.")
        else:
            edited_fb = st.data_editor(
                df_fb_view,
                use_container_width=True,
                key="feedback_editor",
            )
            if st.button("💾 Cập nhật trạng thái phản hồi"):
                save_feedback(edited_fb)
                st.success("Đã cập nhật phản hồi.")
                st.rerun()


# ==============================================================================
# ĐIỂM KHỞI CHẠY
# ==============================================================================
def main():
    cfg = load_config()
    role = st.session_state.get("auth_role", "")
    if role:
        apply_background(cfg.get("bg_image", ""))

    if role == "admin":
        render_admin_view(cfg)
    elif role == "tenant":
        render_tenant_view(cfg)
    else:
        render_login(cfg)


if __name__ == "__main__":
    main()