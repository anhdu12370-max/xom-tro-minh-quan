import streamlit as st
import pandas as pd
import os
import io
import time
import base64
import smtplib
from PIL import Image
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
from datetime import datetime, timezone, timedelta

def get_vn_now():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh"))
    except Exception:
        return datetime.now(timezone(timedelta(hours=7)))

st.set_page_config(page_title="Xóm Trọ Minh Quân", page_icon="🏠", layout="wide")
import streamlit.components.v1 as components
components.html("""<script>
(function() {
    const doc = window.parent.document;
    if (!doc._mqEnterHooked) {
        doc._mqEnterHooked = true;
        doc.addEventListener('keydown', function(e) {
            if (e.key === 'Enter' && !e.shiftKey) {
                const active = doc.activeElement;
                if (active && active.tagName === 'TEXTAREA') return;
                const dialog = doc.querySelector('[data-testid="stDialog"]');
                if (dialog) {
                    const primaryBtn = dialog.querySelector('button[kind="primary"], button[data-testid="baseButton-primary"]');
                    if (primaryBtn && !primaryBtn.disabled) {
                        e.preventDefault();
                        primaryBtn.click();
                    }
                }
            }
        }, true);
    }
})();
</script>""", height=0)

ROOMS_FILE = "rooms.csv"
HISTORY_FILE = "history.csv"
CONFIG_FILE = "config.csv"
FEEDBACK_FILE = "feedback.csv"

def _is_quota_429(err: Exception) -> bool:
    txt = str(err)
    return "429" in txt or "Quota exceeded" in txt or "RATE_LIMIT_EXCEEDED" in txt

def _cache_table_key(sheet_name: str) -> str:
    return f"_cached_df_{sheet_name}"

def backup_meter_photo(room_name, b64_img):
    try:
        df_p = read_table("meter_photos", "meter_photos.csv")
        if df_p is None:
            return
        if df_p.empty or "Phòng" not in df_p.columns or "Ảnh công tơ" not in df_p.columns:
            df_p = pd.DataFrame(columns=["Phòng", "Ảnh công tơ"])
        df_p = df_p[df_p["Phòng"].astype(str) != str(room_name)]
        if b64_img:
            df_p = pd.concat([df_p, pd.DataFrame([{"Phòng": str(room_name), "Ảnh công tơ": str(b64_img)}])], ignore_index=True)
        write_table(df_p, "meter_photos", "meter_photos.csv")
    except Exception:
        pass

def render_notification_bell_and_history(df_fb, is_admin=True, room_filter=None):
    if df_fb is None or df_fb.empty:
        st.markdown("""
        <div class="floating-bell-alert clean" title="Không có cảnh báo">
            <span class="floating-bell-icon idle">🔔</span>
            <span>Đã xử lý hết</span>
            <span class="floating-bell-badge clean">0</span>
        </div>
        """, unsafe_allow_html=True)
        return

    view_fb = df_fb.copy()
    if room_filter:
        view_fb = view_fb[view_fb["Phòng"].astype(str) == str(room_filter)]

    statuses = view_fb["Trạng thái"].astype(str).str.strip()
    if is_admin:
        red_items = view_fb[statuses == "Mới gửi"]
        yellow_items = view_fb[statuses == "Đang xử lý"]
    else:
        has_reply = view_fb["Phản hồi của chủ trọ"].astype(str).str.strip() != ""
        red_items = view_fb[(statuses == "Mới gửi") & (~has_reply)]
        yellow_items = view_fb[(statuses == "Đang xử lý") | ((statuses == "Mới gửi") & has_reply)]

    red_count = int(len(red_items))
    yellow_count = int(len(yellow_items))

    if red_count > 0:
        rooms_str = ", ".join(red_items["Phòng"].astype(str).unique().tolist()) if is_admin else (room_filter or "Phòng của bạn")
        label_txt = f"Phản hồi mới ({rooms_str})" if is_admin else "Cảnh báo mới"
        st.markdown(f"""
        <div class="floating-bell-alert red" title="Có cảnh báo phản hồi mới">
            <span class="floating-red-dot"></span>
            <span class="floating-bell-icon has-alert">🔔</span>
            <span>{label_txt}</span>
            <span class="floating-bell-badge red">{red_count}</span>
        </div>
        """, unsafe_allow_html=True)
    elif yellow_count > 0:
        rooms_str = ", ".join(yellow_items["Phòng"].astype(str).unique().tolist()) if is_admin else (room_filter or "Phòng của bạn")
        label_txt = f"Đang xử lý ({rooms_str})" if is_admin else "Đang xử lý"
        st.markdown(f"""
        <div class="floating-bell-alert yellow" title="Đang xử lý phản hồi">
            <span class="floating-yellow-dot"></span>
            <span class="floating-bell-icon has-alert">🔔</span>
            <span>{label_txt}</span>
            <span class="floating-bell-badge yellow">{yellow_count}</span>
        </div>
        """, unsafe_allow_html=True)
    else:
        st.markdown("""
        <div class="floating-bell-alert clean" title="Tất cả đã xử lý xong">
            <span class="floating-bell-icon idle">🔔</span>
            <span>Đã xử lý</span>
            <span class="floating-bell-badge clean">0</span>
        </div>
        """, unsafe_allow_html=True)

    if not view_fb.empty:
        if red_count > 0:
            status_summary = f" — 🔴 {red_count} mới gửi"
        elif yellow_count > 0:
            status_summary = f" — 🟡 {yellow_count} đang xử lý"
        else:
            status_summary = " — 🟢 Đã xử lý xong"

        exp_title = f"🔔 Lịch sử thông báo phản hồi đầy đủ thời gian ({len(view_fb)} mục){status_summary}"
        with st.expander(exp_title, expanded=(red_count > 0 or yellow_count > 0)):
            for _, r_item in view_fb.iterrows():
                tg = r_item.get("Thời gian", "")
                p_name = r_item.get("Phòng", "")
                k_name = r_item.get("Khách thuê", "")
                nd = r_item.get("Nội dung phản hồi", "")
                tt = str(r_item.get("Trạng thái", "")).strip()
                tl = str(r_item.get("Phản hồi của chủ trọ", "")).strip()
                if tt == "Mới gửi":
                    dot_prefix = "🔴 "
                    border_col = "#ef4444"
                    st_col = "#dc2626"
                elif tt == "Đang xử lý":
                    dot_prefix = "🟡 "
                    border_col = "#f59e0b"
                    st_col = "#d97706"
                else:
                    dot_prefix = "🟢 "
                    border_col = "#10b981"
                    st_col = "#059669"

                reply_line = f"<br/><span style='color:#047857;'>↳ <strong>Chủ trọ trả lời:</strong> {tl}</span>" if tl else ""
                st.markdown(f"""
                <div style="background:rgba(255,255,255,0.88); border-left:4px solid {border_col}; border-radius:10px; padding:10px 14px; margin-bottom:8px; font-size:13.5px; color:#0f172a;">
                    {dot_prefix}<strong>[{tg}]</strong> — <strong>{p_name}</strong> ({k_name}) • <span style="font-weight:700; color:{st_col};">{tt}</span>
                    <div style="margin-top:4px;">📝 {nd}{reply_line}</div>
                </div>
                """, unsafe_allow_html=True)

def load_feedback():
    expected_cols = ["Thời gian", "Phòng", "Khách thuê", "Nội dung phản hồi", "Trạng thái", "Phản hồi của chủ trọ"]
    if "last_good_fb" not in st.session_state:
        st.session_state.last_good_fb = None
    df_fb = read_table("feedback", FEEDBACK_FILE)
    if df_fb is None:
        if st.session_state.last_good_fb is not None:
            return st.session_state.last_good_fb.copy()
        return pd.DataFrame(columns=expected_cols)
    if not df_fb.empty:
        for c in expected_cols:
            if c not in df_fb.columns:
                df_fb[c] = ""
        cleaned = df_fb[expected_cols].fillna("").astype(str)
        st.session_state.last_good_fb = cleaned.copy()
        return cleaned
    if st.session_state.last_good_fb is not None and not st.session_state.last_good_fb.empty:
        return st.session_state.last_good_fb.copy()
    empty_df = pd.DataFrame(columns=expected_cols)
    st.session_state.last_good_fb = empty_df.copy()
    return empty_df

def save_feedback(df_fb):
    expected_cols = ["Thời gian", "Phòng", "Khách thuê", "Nội dung phản hồi", "Trạng thái", "Phản hồi của chủ trọ"]
    cleaned = df_fb.copy()
    for c in expected_cols:
        if c not in cleaned.columns:
            cleaned[c] = ""
    cleaned = cleaned[expected_cols].fillna("").astype(str)
    st.session_state.last_good_fb = cleaned.copy()
    write_table(cleaned, "feedback", FEEDBACK_FILE)

def send_admin_reply_email(to_email, room_name, tenant_name, issue_text, status_text, reply_text):
    sender_email, app_password = get_email_credentials()
    if not sender_email or not app_password:
        return False, "Chưa cấu hình [email] trong Secrets."
    if not to_email or "@" not in str(to_email):
        return False, "Phòng này chưa có địa chỉ Email khách."
    try:
        msg = MIMEMultipart()
        msg["From"] = f"Xóm Trọ Minh Quân <{sender_email}>"
        msg["To"] = str(to_email).strip()
        msg["Subject"] = f"💬 [Phản hồi từ Chủ trọ] {room_name} - Xóm Trọ Minh Quân"

        reply_section = reply_text.strip() if str(reply_text).strip() else "(Chủ trọ đã cập nhật trạng thái xử lý yêu cầu của bạn)"
        body = f"""📢 THÔNG BÁO PHẢN HỒI TỪ CHỦ TRỌ XÓM TRỌ MINH QUÂN
📍 Địa chỉ: Thôn Mẫn Xá - Xã Yên Phong - Tỉnh Bắc Ninh
🏠 Phòng: {room_name} ({tenant_name})
📌 Trạng thái xử lý: {status_text}
------------------------
📝 Nội dung bạn đã gửi:
{issue_text}

💬 Phản hồi của Chủ trọ:
{reply_section}
------------------------
🌐 Bạn có thể theo dõi trực tiếp tại: {DEFAULT_APP_URL}
Cảm ơn anh/chị đã thông báo cho Xóm Trọ Minh Quân!"""
        msg.attach(MIMEText(body, "plain", "utf-8"))

        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(sender_email, app_password)
            server.sendmail(sender_email, str(to_email).strip(), msg.as_string())
        return True, "Đã gửi email thông báo cho khách thành công!"
    except Exception as e:
        return False, str(e)

def send_feedback_to_admin(room_name, tenant_name, feedback_text):
    sender_email, app_password = get_email_credentials()
    now_str = get_vn_now().strftime("%d/%m/%Y %H:%M")

    df_fb = load_feedback()
    new_fb = pd.DataFrame([{
        "Thời gian": now_str,
        "Phòng": room_name,
        "Khách thuê": tenant_name,
        "Nội dung phản hồi": feedback_text,
        "Trạng thái": "Mới gửi",
        "Phản hồi của chủ trọ": ""
    }])
    save_feedback(pd.concat([new_fb, df_fb], ignore_index=True))

    if not sender_email or not app_password:
        return True, "Đã lưu phản hồi lên hệ thống (chưa gửi email vì chưa cấu hình [email])."

    try:
        msg = MIMEMultipart()
        msg["From"] = f"Hệ Thống Xóm Trọ Minh Quân <{sender_email}>"
        msg["To"] = sender_email
        msg["Subject"] = f"🔔 [Phản hồi mới] {room_name} ({tenant_name}) - Xóm Trọ Minh Quân"

        body = f"""🔔 THÔNG BÁO PHẢN HỒI MỚI TỪ KHÁCH THUÊ
🏠 Phòng: {room_name}
👤 Khách thuê: {tenant_name}
🕒 Thời gian gửi: {now_str}
------------------------
📝 NỘI DUNG PHẢN HỒI / BÁO SỰ CỐ:
{feedback_text}
------------------------
🌐 Chủ trọ có thể xem và cập nhật trạng thái xử lý trực tiếp tại trang quản trị: {DEFAULT_APP_URL}
"""
        msg.attach(MIMEText(body, "plain", "utf-8"))

        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(sender_email, app_password)
            server.sendmail(sender_email, sender_email, msg.as_string())
        return True, "Đã gửi thông báo qua Email cho chủ trọ thành công!"
    except Exception as e:
        return True, f"Đã lưu phản hồi trên web nhưng gửi email gặp lỗi: {e}"

DEFAULT_ADMIN_USER = "admin"
DEFAULT_ADMIN_PASS = "minhquan2026"
DEFAULT_APP_URL = "https://xom-tro-minh-quan-pxg4pzand8apstxfa7aw66.streamlit.app"

INITIAL_DATA_RECORDS = [
    {"Phòng": "Phòng P101", "Khách thuê": "Hoàng Bách", "Email": "", "Seri": "16060311", "Pass": "101123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": 5736, "T6": 5862, "T7": 5953, "T8": 6044, "T9": 6132, "T10": 6235, "T11": 6305},
    {"Phòng": "Phòng P102", "Khách thuê": "Hoàng Cường", "Email": "", "Seri": "16060320", "Pass": "102123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": 5111, "T6": 5385, "T7": 5443, "T8": 5551, "T9": 5664, "T10": 5780, "T11": 5890},
    {"Phòng": "Phòng P103", "Khách thuê": "Mạnh Dũng", "Email": "", "Seri": "16060317", "Pass": "103123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": None, "T6": 2727, "T7": 2821, "T8": 2914, "T9": 3094, "T10": 3177, "T11": 3188},
    {"Phòng": "Phòng P104", "Khách thuê": "_", "Email": "", "Seri": "24341817", "Pass": "104123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": None, "T6": None, "T7": 0, "T8": 88, "T9": 115, "T10": 175, "T11": 192},
    {"Phòng": "Phòng P105", "Khách thuê": "Minh Quân", "Email": "", "Seri": "-", "Pass": "105123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": None, "T6": None, "T7": None, "T8": None, "T9": None, "T10": None, "T11": None},
    {"Phòng": "Phòng P106", "Khách thuê": "Quỳnh Anh", "Email": "", "Seri": "16060281", "Pass": "106123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": 4535, "T6": 4645, "T7": 4762, "T8": 4926, "T9": 5058, "T10": 5211, "T11": 5270},
    {"Phòng": "Phòng P107", "Khách thuê": "Mùi Thị Lệ", "Email": "", "Seri": "16060313", "Pass": "107123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": 2145, "T6": 2354, "T7": 2540, "T8": 2754, "T9": 2938, "T10": 3132, "T11": 3338},
    {"Phòng": "Phòng P108", "Khách thuê": "Nguyễn Huyền", "Email": "", "Seri": "16072426", "Pass": "108123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": None, "T6": None, "T7": None, "T8": None, "T9": None, "T10": None, "T11": 3394},
    {"Phòng": "Phòng P109", "Khách thuê": "Thanh Thư", "Email": "", "Seri": "16060328", "Pass": "109123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": 2781, "T6": 2808, "T7": 2828, "T8": 2848, "T9": 2879, "T10": 2902, "T11": 2929},
    {"Phòng": "Phòng P110", "Khách thuê": "Thanh Nhàn", "Email": "", "Seri": "15143276", "Pass": "110123", "Gia": 1000000, "Nuoc": 0, "Rac": 0, "AN": 0, "T5": None, "T6": None, "T7": None, "T8": None, "T9": None, "T10": 2075, "T11": 2179},
]

def build_seeded_tables(gia_dien=3500):
    rooms_rows = []
    hist_rows = []
    month_pairs = [
        ("T5", "T6", "06/2026"),
        ("T6", "T7", "07/2026"),
        ("T7", "T8", "08/2026"),
        ("T8", "T9", "09/2026"),
        ("T9", "T10", "10/2026"),
    ]
    for r in INITIAL_DATA_RECORDS:
        for m_prev, m_curr, ky_label in month_pairs:
            v_curr = r[m_curr]
            if v_curr is not None:
                v_prev = r[m_prev] if r[m_prev] is not None else v_curr
                kwh = max(0, int(v_curr - v_prev))
                t_dien = kwh * gia_dien
                t_dv = r["Nuoc"] + r["Rac"] + r["AN"]
                tong = r["Gia"] + t_dien + t_dv
                note_init = "Chỉ số đầu kỳ nhận phòng" if r[m_prev] is None else ""
                hist_rows.append({
                    "Kỳ thu": ky_label,
                    "Ngày chốt": "Đồng bộ từ sổ Excel",
                    "Phòng": r["Phòng"],
                    "Khách thuê": r["Khách thuê"],
                    "Email khách": r["Email"],
                    "Seri công tơ": r["Seri"],
                    "Tiền phòng": r["Gia"],
                    "Điện cũ": int(v_prev),
                    "Điện mới": int(v_curr),
                    "Tiền nước": r["Nuoc"],
                    "Tiền rác": r["Rac"],
                    "An ninh": r["AN"],
                    "Tiền khác": 0,
                    "Ghi chú": note_init,
                    "Đã thu": True,
                    "Số kWh": kwh,
                    "Tiền điện": t_dien,
                    "Dịch vụ (Nước+Rác+AN)": t_dv,
                    "Tổng cộng": tong,
                    "Đơn giá điện": gia_dien,
                })
        v11 = r["T11"]
        v10 = r["T10"]
        if v11 is not None:
            dien_cu_11 = int(v10) if v10 is not None else int(v11)
            dien_moi_11 = int(v11)
        else:
            dien_cu_11 = 0
            dien_moi_11 = 0
        rooms_rows.append({
            "Phòng": r["Phòng"],
            "Khách thuê": r["Khách thuê"],
            "Email khách": r["Email"],
            "Mật khẩu phòng": r["Pass"],
            "Seri công tơ": r["Seri"],
            "Tiền phòng": r["Gia"],
            "Điện cũ": dien_cu_11,
            "Điện mới": dien_moi_11,
            "Tiền nước": r["Nuoc"],
            "Tiền rác": r["Rac"],
            "An ninh": r["AN"],
            "Tiền khác": 0,
            "Ghi chú": "Mới vào kỳ 11/2026" if (v11 is not None and v10 is None) else "",
            "Đã thu": False,
            "Ảnh công tơ": "",
        })
    df_rooms_seeded = pd.DataFrame(rooms_rows)
    df_hist_seeded = pd.DataFrame(hist_rows)
    if not df_hist_seeded.empty:
        df_hist_seeded = df_hist_seeded.iloc[::-1].reset_index(drop=True)
    return df_rooms_seeded, df_hist_seeded

def get_admin_credentials():
    try:
        user = st.secrets["auth"]["admin_user"]
        pwd = str(st.secrets["auth"]["admin_pass"])
        return user, pwd
    except Exception:
        return DEFAULT_ADMIN_USER, DEFAULT_ADMIN_PASS

def get_email_credentials():
    try:
        sender = str(st.secrets["email"]["sender_email"]).strip()
        app_pwd = str(st.secrets["email"]["app_password"]).replace(" ", "").strip()
        if sender and app_pwd:
            return sender, app_pwd
    except Exception:
        pass
    return None, None

def compress_image_to_base64(uploaded_file, max_width=560, quality=52):
    try:
        img = Image.open(uploaded_file)
        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")
        w, h = img.size
        if w > max_width:
            new_h = int(h * (max_width / w))
            img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)
        for q_try in [quality, 42, 32, 24]:
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=q_try, optimize=True)
            b64_str = base64.b64encode(buf.getvalue()).decode("utf-8")
            if len(b64_str) <= 42000:
                return f"data:image/jpeg;base64,{b64_str}"
        img = img.resize((400, int(img.size[1] * (400 / img.size[0]))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=30, optimize=True)
        b64_str = base64.b64encode(buf.getvalue()).decode("utf-8")
        return f"data:image/jpeg;base64,{b64_str[:42000]}"
    except Exception as e:
        st.error(f"Lỗi xử lý ảnh: {e}")
        return ""

def send_invoice_email(to_email, subject, body_text, meter_img_b64="", old_meter_img_b64="", room_name="", ky_thu="", dien_cu="", dien_moi=""):
    sender_email, app_password = get_email_credentials()
    if not sender_email or not app_password:
        return False, "Chưa cấu hình [email] trong Secrets của Streamlit Cloud."
    try:
        msg = MIMEMultipart()
        msg["From"] = f"Xóm Trọ Minh Quân <{sender_email}>"
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(body_text, "plain", "utf-8"))
        def _attach_b64_image(b64_data, filename):
            if b64_data and str(b64_data).startswith("data:image"):
                try:
                    raw_b64 = str(b64_data).split(",", 1)[1]
                    img_bytes = base64.b64decode(raw_b64)
                    img_part = MIMEImage(img_bytes, _subtype="jpeg")
                    img_part.add_header("Content-Disposition", "attachment", filename=filename)
                    msg.attach(img_part)
                except Exception:
                    pass

        safe_room = "".join(c if c.isalnum() else "_" for c in str(room_name or "phong")).strip("_") or "phong"
        safe_ky = str(ky_thu or "").replace("/", "-")
        _attach_b64_image(old_meter_img_b64, f"dong_ho_cu_{safe_room}_{safe_ky}_chi_so_{dien_cu}.jpg")
        _attach_b64_image(meter_img_b64, f"dong_ho_moi_{safe_room}_{safe_ky}_chi_so_{dien_moi}.jpg")
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(sender_email, app_password)
            server.sendmail(sender_email, to_email, msg.as_string())
        return True, "Thành công"
    except Exception as e:
        return False, str(e)

def get_previous_meter_photo_from_history(room_name, current_ky=""):
    try:
        hist_df = load_history()
        if hist_df is None or hist_df.empty:
            return ""
        if "Phòng" not in hist_df.columns or "Ảnh công tơ" not in hist_df.columns:
            return ""
        sub = hist_df[hist_df["Phòng"].astype(str).str.strip() == str(room_name).strip()]
        if sub.empty:
            return ""
        if current_ky and "Kỳ thu" in sub.columns:
            sub_other = sub[sub["Kỳ thu"].astype(str).str.strip() != str(current_ky).strip()]
            if not sub_other.empty:
                sub = sub_other
        for _, r_h in sub.iterrows():
            img_h = str(r_h.get("Ảnh công tơ", "")).strip()
            if img_h.startswith("data:image"):
                return img_h
    except Exception:
        pass
    return ""

def build_invoice_message(row_p, thang_ghi, gia_dien):
    seri_line = f" (Công tơ: {row_p['Seri công tơ']})" if str(row_p.get('Seri công tơ', '')).strip() else ""
    khac_line = ""
    if int(row_p.get('Tiền khác', 0)) != 0 or str(row_p.get('Ghi chú', '')).strip():
        note_txt = f" ({row_p['Ghi chú']})" if str(row_p.get('Ghi chú', '')).strip() else ""
        khac_line = f"\n• Khoản khác{note_txt}: {int(row_p.get('Tiền khác', 0)):,.0f} đ"
    trang_thai = "✅ Đã thanh toán" if row_p.get("Đã thu", False) else "⏳ Chưa thanh toán"
    has_new_photo = str(row_p.get("Ảnh công tơ", "")).strip().startswith("data:image")
    old_photo_b64 = get_previous_meter_photo_from_history(row_p.get("Phòng", ""), thang_ghi)
    has_old_photo = bool(old_photo_b64)
    photo_lines = []
    if has_old_photo:
        photo_lines.append(f"• Ảnh đồng hồ KỲ TRƯỚC (chỉ số cũ {int(row_p['Điện cũ']):,.0f}): đã đính kèm (dong_ho_cu_...)")
    else:
        photo_lines.append(f"• Ảnh đồng hồ KỲ TRƯỚC (chỉ số cũ {int(row_p['Điện cũ']):,.0f}): chưa có ảnh lưu trong lịch sử")
    if has_new_photo:
        photo_lines.append(f"• Ảnh đồng hồ KỲ NÀY (chỉ số mới {int(row_p['Điện mới']):,.0f}): đã đính kèm (dong_ho_moi_...)")
    else:
        photo_lines.append(f"• Ảnh đồng hồ KỲ NÀY (chỉ số mới {int(row_p['Điện mới']):,.0f}): chưa tải ảnh lên hệ thống")
    photo_note = "\n📸 ĐỐI CHIẾU ẢNH CÔNG TƠ ĐÍNH KÈM:\n" + "\n".join(photo_lines)
    return f"""📢 THÔNG BÁO TIỀN PHÒNG XÓM TRỌ MINH QUÂN - KỲ {thang_ghi}
📍 Địa chỉ: Thôn Mẫn Xá - Xã Yên Phong - Tỉnh Bắc Ninh
🏠 Phòng: {row_p['Phòng']} ({row_p['Khách thuê']}){seri_line}
📌 Trạng thái: {trang_thai}
------------------------
• Tiền thuê phòng: {int(row_p['Tiền phòng']):,.0f} đ
• Chỉ số điện: {int(row_p['Điện cũ']):,.0f} ➔ {int(row_p['Điện mới']):,.0f} ({int(row_p['Số kWh']):,.0f} kWh)
• Tiền điện ({gia_dien:,.0f}đ/kWh): {int(row_p['Tiền điện']):,.0f} đ
• Tiền nước: {int(row_p['Tiền nước']):,.0f} đ
• Tiền rác: {int(row_p['Tiền rác']):,.0f} đ
• Phí an ninh: {int(row_p['An ninh']):,.0f} đ{khac_line}
------------------------
💰 TỔNG CỘNG CẦN THANH TOÁN: {int(row_p['Tổng cộng']):,.0f} đ{photo_note}

🌐 Xem ảnh công tơ & tra cứu lịch sử online tại: {DEFAULT_APP_URL}
🔑 Mật khẩu phòng của bạn: {row_p['Mật khẩu phòng']}

Anh/chị vui lòng thanh toán sớm giúp Xóm Trọ Minh Quân nhé. Xin cảm ơn!"""

def advance_month_str(thang_ghi):
    try:
        parts = str(thang_ghi).strip().split("/")
        if len(parts) == 2:
            m = int(parts[0])
            y = int(parts[1])
            if m == 12:
                return f"01/{y + 1}"
            return f"{m + 1:02d}/{y}"
    except Exception:
        pass
    return thang_ghi

@st.cache_resource
def get_gspread_client_cached():
    try:
        if "gcp_service_account" in st.secrets and "sheet_url" in st.secrets:
            import gspread
            from google.oauth2.service_account import Credentials
            scopes = [
                "https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive"
            ]
            creds = Credentials.from_service_account_info(
                dict(st.secrets["gcp_service_account"]), scopes=scopes
            )
            return gspread.authorize(creds)
    except Exception:
        pass
    return None

def get_gsheet_client():
    try:
        gc = get_gspread_client_cached()
        if gc is not None and "sheet_url" in st.secrets:
            return gc.open_by_url(st.secrets["sheet_url"])
    except Exception:
        pass
    return None

@st.cache_data(ttl=120, show_spinner=False)
def _fetch_gsheet_records(sheet_name):
    sh = get_gsheet_client()
    if sh is None:
        return None
    import gspread
    for attempt in range(3):
        try:
            ws = sh.worksheet(sheet_name)
            return ws.get_all_records()
        except gspread.WorksheetNotFound:
            return []
        except Exception as e:
            if _is_quota_429(e) and attempt < 2:
                time.sleep(1.5 * (2 ** attempt))
                continue
            raise

def read_table(sheet_name, csv_file):
    cache_key = _cache_table_key(sheet_name)
    sh = get_gsheet_client()
    if sh is not None:
        try:
            records = _fetch_gsheet_records(sheet_name)
            if records is None:
                return st.session_state.get(cache_key)
            df_res = pd.DataFrame(records) if records else pd.DataFrame()
            st.session_state[cache_key] = df_res.copy()
            return df_res
        except Exception as e:
            cached = st.session_state.get(cache_key)
            if cached is not None:
                st.toast(f"Google Sheets tạm bận ({sheet_name}), đang dùng bản cache gần nhất.", icon="⏳")
                return cached.copy()
            if not _is_quota_429(e):
                st.warning(f"⚠️ Đang đồng bộ lại kết nối Google Sheets ({sheet_name}): {e}")
            return None
    else:
        if os.path.exists(csv_file):
            df_csv = pd.read_csv(csv_file)
            st.session_state[cache_key] = df_csv.copy()
            return df_csv
        return pd.DataFrame()

def write_table(df, sheet_name, csv_file):
    cache_key = _cache_table_key(sheet_name)
    st.session_state[cache_key] = df.copy()
    sh = get_gsheet_client()
    if sh is not None:
        for attempt in range(3):
            try:
                try:
                    ws = sh.worksheet(sheet_name)
                except Exception:
                    ws = sh.add_worksheet(title=sheet_name, rows="1000", cols="25")
                ws.clear()
                data_to_write = [df.columns.tolist()] + df.fillna("").astype(str).values.tolist()
                ws.update(values=data_to_write, value_input_option="RAW")
                _fetch_gsheet_records.clear()
                return
            except Exception as e:
                if _is_quota_429(e) and attempt < 2:
                    time.sleep(1.5 * (2 ** attempt))
                    continue
                st.error(f"Lỗi ghi Google Sheets: {e}")
                return
    df.to_csv(csv_file, index=False)

if "editor_key" not in st.session_state:
    st.session_state.editor_key = 0
if "role" not in st.session_state:
    st.session_state.role = None
if "customer_room" not in st.session_state:
    st.session_state.customer_room = None
if "fb_editor_key" not in st.session_state:
    st.session_state.fb_editor_key = 0

st.markdown("""
<style>
    .stApp {
        background: linear-gradient(135deg, #f8fafc 0%, #f0f9ff 50%, #ecfdf5 100%);
    }
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #ffffff 0%, #eff6ff 60%, #ecfdf5 100%);
        border-right: 2px solid #bae6fd;
    }
    .hero-banner {
        background: linear-gradient(120deg, #2563eb 0%, #0ea5e9 50%, #10b981 100%);
        color: white;
        padding: 22px 28px;
        border-radius: 18px;
        box-shadow: 0 10px 25px rgba(37, 99, 235, 0.22);
        margin-bottom: 20px;
    }
    .hero-banner h1 { color: white !important; margin: 0; font-size: 28px; font-weight: 800; letter-spacing: -0.5px; }
    .hero-banner p { color: #e0f2fe !important; margin: 6px 0 0 0; font-size: 15px; }
    .metric-card {
        border-radius: 16px; padding: 18px 20px; border-left: 6px solid #3b82f6;
        box-shadow: 0 6px 18px rgba(15, 23, 42, 0.08); margin-bottom: 12px; transition: transform 0.2s ease;
    }
    .metric-card:hover { transform: translateY(-2px); }
    .metric-card.electric { border-left-color: #f59e0b; background: linear-gradient(135deg, #fffbeb 0%, #fde68a 100%); }
    .metric-card.service { border-left-color: #06b6d4; background: linear-gradient(135deg, #ecfeff 0%, #a5f3fc 100%); }
    .metric-card.room { border-left-color: #6366f1; background: linear-gradient(135deg, #eef2ff 0%, #c7d2fe 100%); }
    .metric-card.total { border-left-color: #10b981; background: linear-gradient(135deg, #ecfdf5 0%, #a7f3d0 100%); }
    .metric-title { font-size: 13px; font-weight: 800; color: #334155; text-transform: uppercase; margin-bottom: 6px; }
    .metric-value { font-size: 24px; font-weight: 900; color: #0f172a; }
    .metric-sub { font-size: 12px; font-weight: 600; color: #475569; margin-top: 4px; }
    .meter-card {
        background: rgba(255, 255, 255, 0.92); border: 1.5px solid #bae6fd;
        border-radius: 16px; padding: 14px; box-shadow: 0 4px 14px rgba(14, 165, 233, 0.1); margin-bottom: 14px;
    }
    .meter-badge {
        display: inline-block; background: linear-gradient(90deg, #0284c7, #0d9488);
        color: white; font-weight: 700; font-size: 12px; padding: 3px 10px; border-radius: 999px; margin-bottom: 6px;
    }
    @keyframes bell-shake-v12 {
        0%, 100% { transform: rotate(0deg); }
        15% { transform: rotate(15deg); }
        30% { transform: rotate(-15deg); }
        45% { transform: rotate(10deg); }
        60% { transform: rotate(-10deg); }
        75% { transform: rotate(5deg); }
    }
    @keyframes red-dot-pulse {
        0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(255, 255, 255, 0.85); }
        70% { transform: scale(1.12); box-shadow: 0 0 0 8px rgba(255, 255, 255, 0); }
        100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(255, 255, 255, 0); }
    }
    .floating-bell-alert {
        position: fixed; top: 58px; right: 20px; z-index: 999999;
        background: linear-gradient(135deg, #ef4444 0%, #b91c1c 100%); color: #ffffff;
        padding: 10px 16px; border-radius: 999px; box-shadow: 0 8px 22px rgba(185, 28, 28, 0.45);
        border: 2px solid #ffffff; display: flex; align-items: center; gap: 8px;
        font-weight: 800; font-size: 13.5px; cursor: default;
    }
    .floating-bell-alert.yellow { background: linear-gradient(135deg, #f59e0b 0%, #d97706 100%); color: #0f172a; box-shadow: 0 8px 22px rgba(217, 119, 6, 0.38); }
    .floating-bell-alert.clean { background: linear-gradient(135deg, #10b981 0%, #059669 100%); color: #ffffff; box-shadow: 0 8px 22px rgba(5, 150, 105, 0.35); }
    .floating-yellow-dot { width: 11px; height: 11px; background-color: #fef08a; border: 2px solid #0f172a; border-radius: 50%; display: inline-block; animation: red-dot-pulse 1.5s infinite; }
    .floating-bell-icon.has-alert { display: inline-block; font-size: 18px; animation: bell-shake-v12 1.3s infinite; }
    .floating-bell-icon.idle { display: inline-block; font-size: 17px; }
    .floating-bell-badge { background-color: #ffffff; color: #b91c1c; font-weight: 900; font-size: 12px; padding: 2px 8px; border-radius: 999px; }
    .floating-bell-badge.yellow { background-color: #ffffff; color: #b45309; }
    .floating-bell-badge.clean { background-color: #ffffff; color: #047857; }
    .floating-red-dot { width: 11px; height: 11px; background-color: #ff1e1e; border: 2px solid #ffffff; border-radius: 50%; display: inline-block; animation: red-dot-pulse 1.4s infinite; }
    .stTabs [data-baseweb="tab-list"] { gap: 8px; background-color: rgba(255, 255, 255, 0.7); padding: 6px; border-radius: 14px; }
    .stTabs [data-baseweb="tab"] { border-radius: 10px; font-weight: 700; padding: 8px 16px; }
</style>
""", unsafe_allow_html=True)

def load_config():
    df_cfg = read_table("config", CONFIG_FILE)
    if df_cfg is None:
        return 3500, "11/2026"
    if not df_cfg.empty and "gia_dien" in df_cfg.columns and "thang_ghi" in df_cfg.columns:
        return int(float(df_cfg.iloc[0]["gia_dien"])), str(df_cfg.iloc[0]["thang_ghi"])
    default_gia = 3500
    default_thang = "11/2026"
    save_config(default_gia, default_thang)
    return default_gia, default_thang

def save_config(gia_dien, thang_ghi):
    df_cfg = pd.DataFrame([{"gia_dien": int(gia_dien), "thang_ghi": str(thang_ghi)}])
    write_table(df_cfg, "config", CONFIG_FILE)

def restore_missing_photos_from_backup(df_rooms):
    df_p_bak = read_table("meter_photos", "meter_photos.csv")
    if df_p_bak is None or df_p_bak.empty or "Phòng" not in df_p_bak.columns or "Ảnh công tơ" not in df_p_bak.columns:
        return 0
    photo_map = {
        str(k).strip(): str(v).strip()
        for k, v in zip(df_p_bak["Phòng"], df_p_bak["Ảnh công tơ"])
        if str(v).strip().startswith("data:image")
    }
    restored = 0
    df_upd = df_rooms.copy()
    for idx_row in df_upd.index:
        if not str(df_upd.at[idx_row, "Ảnh công tơ"]).strip().startswith("data:image"):
            p_key = str(df_upd.at[idx_row, "Phòng"]).strip()
            if p_key in photo_map:
                df_upd.at[idx_row, "Ảnh công tơ"] = photo_map[p_key]
                restored += 1
    if restored > 0:
        write_table(df_upd, "rooms", ROOMS_FILE)
    return restored

def load_rooms():
    default_cols = {
        "Phòng": "Phòng mới", "Khách thuê": "", "Email khách": "", "Mật khẩu phòng": "123456",
        "Seri công tơ": "", "Tiền phòng": 1000000, "Điện cũ": 0, "Điện mới": 0,
        "Tiền nước": 0, "Tiền rác": 0, "An ninh": 0, "Tiền khác": 0,
        "Ghi chú": "", "Đã thu": False, "Ảnh công tơ": "",
    }
    ordered_cols = list(default_cols.keys())
    df = read_table("rooms", ROOMS_FILE)

    if df is None:
        st.error("⚠️ Tạm thời chưa tải được dữ liệu từ Google Sheets (vượt giới hạn truy vấn/phút). Vui lòng đợi vài giây rồi bấm F5 — dữ liệu của bạn vẫn an toàn.")
        st.stop()

    is_sample_only = (
        not df.empty and len(df) == 2 and set(df["Phòng"].astype(str).tolist()) == {"Phòng 101", "Phòng 102"}
    )
    if df.empty or is_sample_only:
        df_seeded, df_hist_seeded = build_seeded_tables(gia_dien=3500)
        write_table(df_seeded, "rooms", ROOMS_FILE)
        existing_hist = read_table("history", HISTORY_FILE)
        if existing_hist is not None and existing_hist.empty and not df_hist_seeded.empty:
            write_table(df_hist_seeded, "history", HISTORY_FILE)
        save_config(3500, "11/2026")
        return df_seeded[ordered_cols]

    changed = False
    for col, default_val in default_cols.items():
        if col not in df.columns:
            df[col] = default_val
            changed = True
    df = df[ordered_cols]
    df["Phòng"] = df["Phòng"].astype(str)
    df["Khách thuê"] = df["Khách thuê"].fillna("").astype(str)
    df["Email khách"] = df["Email khách"].fillna("").astype(str).str.strip()
    df["Mật khẩu phòng"] = df["Mật khẩu phòng"].fillna("123456").astype(str).str.replace(r"\.0$", "", regex=True).str.strip()
    df["Seri công tơ"] = df["Seri công tơ"].fillna("").astype(str).str.replace(r"\.0$", "", regex=True).str.strip()
    df["Ghi chú"] = df["Ghi chú"].fillna("").astype(str)
    df["Ảnh công tơ"] = df["Ảnh công tơ"].fillna("").astype(str)
    df["Điện cũ"] = pd.to_numeric(df["Điện cũ"], errors="coerce").fillna(0).astype(int)
    df["Điện mới"] = pd.to_numeric(df["Điện mới"], errors="coerce").astype("Int64")
    for num_col in ["Tiền phòng", "Tiền nước", "Tiền rác", "An ninh", "Tiền khác"]:
        df[num_col] = pd.to_numeric(df[num_col], errors="coerce").fillna(0).astype(int)
    df["Đã thu"] = df["Đã thu"].apply(lambda x: str(x).strip().lower() in ["true", "1", "yes"])
    if changed:
        write_table(df, "rooms", ROOMS_FILE)
    return df

def load_history():
    df_h = read_table("history", HISTORY_FILE)
    if df_h is None:
        return pd.DataFrame()
    if not df_h.empty:
        for num_col in ["Tiền phòng", "Điện cũ", "Điện mới", "Số kWh", "Tiền điện", "Tiền nước", "Tiền rác", "An ninh", "Tiền khác", "Dịch vụ (Nước+Rác+AN)", "Tổng cộng", "Đơn giá điện"]:
            if num_col in df_h.columns:
                df_h[num_col] = pd.to_numeric(df_h[num_col], errors="coerce").fillna(0)
        for str_col in ["Phòng", "Seri công tơ", "Ghi chú", "Email khách"]:
            if str_col in df_h.columns:
                df_h[str_col] = df_h[str_col].fillna("").astype(str).str.replace(r"\.0$", "", regex=True)
    return df_h

def save_history(df_h):
    write_table(df_h, "history", HISTORY_FILE)

def render_login_screen(df_rooms):
    col_left, col_mid, col_right = st.columns([1, 1.55, 1])
    with col_mid:
        st.markdown("""
        <div class="hero-banner" style="text-align: center;">
            <h1>🏠 Xóm Trọ Minh Quân</h1>
            <p style="font-weight: 700; color: #ffffff !important; font-size: 16px; margin-top: 4px;">📍 Thôn Mẫn Xá - Xã Yên Phong - Tỉnh Bắc Ninh</p>
            <p>Cổng thông tin tra cứu hóa đơn, ảnh công tơ điện & quản lý phòng trọ trực tuyến</p>
        </div>
        """, unsafe_allow_html=True)

        login_tab_cus, login_tab_adm = st.tabs(["👤 Khách thuê (Xem hóa đơn & Ảnh đồng hồ)", "🔑 Chủ trọ (Admin)"])
        with login_tab_cus:
            st.info("Chọn phòng của bạn và nhập **Mật khẩu phòng** do chủ trọ cung cấp.")
            if df_rooms.empty:
                st.warning("Chưa có danh sách phòng. Vui lòng liên hệ chủ trọ.")
            else:
                with st.form("customer_login_form", clear_on_submit=False):
                    room_list = df_rooms["Phòng"].tolist()
                    selected_room = st.selectbox("Chọn phòng của bạn:", room_list)
                    room_pass_input = st.text_input("Mật khẩu phòng:", type="password", placeholder="Nhập mật khẩu phòng rồi nhấn Enter...")
                    submit_cus = st.form_submit_button("🔓 Đăng nhập xem phòng", type="primary", use_container_width=True)
                if submit_cus:
                    matched_row = df_rooms[df_rooms["Phòng"] == selected_room].iloc[0]
                    if room_pass_input.strip() == str(matched_row["Mật khẩu phòng"]).strip():
                        st.session_state.role = "customer"
                        st.session_state.customer_room = selected_room
                        st.rerun()
                    else:
                        st.error("❌ Sai mật khẩu phòng! Vui lòng kiểm tra lại hoặc liên hệ chủ trọ.")

        with login_tab_adm:
            st.info("Khu vực dành riêng cho **Chủ trọ** quản lý.")
            with st.form("admin_login_form", clear_on_submit=False):
                admin_u_in = st.text_input("Tài khoản Admin:", placeholder="Nhập tài khoản...")
                admin_p_in = st.text_input("Mật khẩu Admin:", type="password", placeholder="Nhập mật khẩu rồi nhấn Enter...")
                submit_adm = st.form_submit_button("🔑 Đăng nhập Quản trị", type="primary", use_container_width=True)
            if submit_adm:
                adm_user, adm_pass = get_admin_credentials()
                if admin_u_in.strip() == adm_user and admin_p_in.strip() == adm_pass:
                    st.session_state.role = "admin"
                    st.session_state.customer_room = None
                    st.rerun()
                else:
                    st.error("❌ Tài khoản hoặc mật khẩu Admin không chính xác!")

def render_customer_view(df_rooms, gia_dien, thang_ghi, df_fb_all):
    my_room_name = st.session_state.customer_room
    render_notification_bell_and_history(df_fb_all, is_admin=False, room_filter=my_room_name)
    matched = df_rooms[df_rooms["Phòng"] == my_room_name]
    if matched.empty:
        st.error("Không tìm thấy dữ liệu phòng của bạn. Vui lòng đăng nhập lại.")
        if st.button("Quay lại đăng nhập"):
            st.session_state.role = None
            st.rerun()
        return

    row = matched.iloc[0]
    dien_cu_val = int(pd.to_numeric(row["Điện cũ"], errors="coerce") or 0)
    dien_moi_val = None if pd.isna(row["Điện mới"]) else int(row["Điện mới"])
    so_kwh = max(0, dien_moi_val - dien_cu_val) if dien_moi_val is not None else 0
    dien_moi_text = f"{dien_moi_val}" if dien_moi_val is not None else "Chưa ghi"
    tien_dien = so_kwh * gia_dien
    tien_dv = int(row["Tiền nước"]) + int(row["Tiền rác"]) + int(row["An ninh"])
    tien_khac = int(row.get("Tiền khác", 0))
    ghi_chu = str(row.get("Ghi chú", "")).strip()
    seri_ct = str(row.get("Seri công tơ", "")).strip()
    anh_ct = str(row.get("Ảnh công tơ", "")).strip()
    tong_cong = int(row["Tiền phòng"]) + tien_dien + tien_dv + tien_khac

    with st.sidebar:
        st.header("👤 Tài khoản Khách thuê")
        seri_info = f"\n\n🔌 Seri công tơ: **{seri_ct}**" if seri_ct else ""
        st.success(f"Đang xem: **{my_room_name}**\n\nKhách thuê: **{row['Khách thuê']}**{seri_info}")
        st.caption("🔒 Chế độ chỉ xem (dữ liệu được đồng bộ trực tiếp từ chủ trọ).")
        if st.button("🚪 Đăng xuất", use_container_width=True):
            st.session_state.role = None
            st.session_state.customer_room = None
            st.rerun()

    trang_thai_text = "✅ ĐÃ THANH TOÁN" if row["Đã thu"] else "⏳ CHƯA THANH TOÁN"
    seri_badge = f" • 🔌 Công tơ: {seri_ct}" if seri_ct else ""
    st.markdown(f"""
    <div class="hero-banner">
        <h1>🏠 Xóm Trọ Minh Quân — {my_room_name} ({row['Khách thuê']})</h1>
        <p style="font-weight: 700; color: #ffffff !important; font-size: 15px; margin-top: 4px;">📍 Thôn Mẫn Xá - Xã Yên Phong - Tỉnh Bắc Ninh</p>
        <p>📋 Hóa đơn kỳ {thang_ghi}{seri_badge} | Trạng thái: <strong>{trang_thai_text}</strong></p>
    </div>
    """, unsafe_allow_html=True)

    col_back_cus, _ = st.columns([1.2, 8.8])
    with col_back_cus:
        if st.button("⬅️ Back", key="btn_back_customer", use_container_width=True):
            st.session_state.role = None
            st.session_state.customer_room = None
            st.rerun()

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(f"""<div class="metric-card room"><div class="metric-title">🏢 Tiền thuê phòng</div><div class="metric-value">{row['Tiền phòng']:,.0f} đ</div><div class="metric-sub">Giá cố định hàng tháng</div></div>""", unsafe_allow_html=True)
    with c2:
        st.markdown(f"""<div class="metric-card electric"><div class="metric-title">⚡ Tiền điện ({so_kwh} kWh)</div><div class="metric-value">{tien_dien:,.0f} đ</div><div class="metric-sub">Số cũ: {dien_cu_val} ➔ Mới: {dien_moi_text} ({gia_dien:,.0f}đ)</div></div>""", unsafe_allow_html=True)
    with c3:
        khac_sub = f" • Khác {tien_khac:,.0f}" if tien_khac != 0 else ""
        st.markdown(f"""<div class="metric-card service"><div class="metric-title">💧 Dịch vụ & Phí khác</div><div class="metric-value">{(tien_dv + tien_khac):,.0f} đ</div><div class="metric-sub">Nước {row['Tiền nước']:,.0f} • Rác {row['Tiền rác']:,.0f} • AN {row['An ninh']:,.0f}{khac_sub}</div></div>""", unsafe_allow_html=True)
    with c4:
        st.markdown(f"""<div class="metric-card total"><div class="metric-title">💰 Tổng cần thanh toán</div><div class="metric-value">{tong_cong:,.0f} đ</div><div class="metric-sub">{trang_thai_text}</div></div>""", unsafe_allow_html=True)

    if tien_khac != 0 or ghi_chu:
        st.info(f"📝 **Chi tiết khoản thu khác / Ghi chú:** {tien_khac:,.0f} đ — {ghi_chu or 'Không có ghi chú thêm'}")

    st.subheader(f"📸 Ảnh chụp đồng hồ công tơ điện kỳ {thang_ghi}")
    if anh_ct and anh_ct.startswith("data:image"):
        col_img, col_note = st.columns([1.2, 1])
        with col_img:
            st.image(anh_ct, caption=f"{my_room_name} | Seri: {seri_ct} | Chỉ số chốt: {row['Điện mới']} kWh", use_container_width=True)
        with col_note:
            st.success(f"""
            **Thông tin đối chiếu chỉ số điện:**
            - **Phòng:** {my_room_name} ({row['Khách thuê']})
            - **Số seri công tơ:** `{seri_ct or 'Chưa cập nhật'}`
            - **Chỉ số đầu kỳ (cũ):** `{row['Điện cũ']}`
            - **Chỉ số cuối kỳ (mới):** `{dien_moi_text}`
            - **Sản lượng tiêu thụ:** **{so_kwh} kWh** × `{gia_dien:,.0f} đ` = **{tien_dien:,.0f} đ**
            """)
    else:
        st.info("📷 Chủ trọ chưa tải ảnh chụp công tơ điện kỳ này lên hệ thống.")

    st.divider()
    st.subheader("💬 Gửi phản hồi / Báo sự cố tới Chủ trọ")
    with st.form(key=f"feedback_form_{my_room_name}", clear_on_submit=True):
        fb_content = st.text_area("Nội dung phản hồi / yêu cầu hỗ trợ:", placeholder="Ví dụ: Vòi nước bị rỉ, bóng đèn cháy...", height=110)
        submitted_fb = st.form_submit_button("📩 Gửi phản hồi ngay cho Chủ trọ", type="primary", use_container_width=True)
        if submitted_fb:
            if not fb_content.strip():
                st.warning("Vui lòng nhập nội dung phản hồi trước khi bấm gửi!")
            else:
                with st.spinner("Đang gửi phản hồi tới chủ trọ..."):
                    ok_fb, msg_fb = send_feedback_to_admin(my_room_name, row["Khách thuê"], fb_content.strip())
                if ok_fb:
                    st.success(f"✅ {msg_fb}")
                    st.toast("Đã gửi phản hồi tới chủ trọ!", icon="📩")

    if not df_fb_all.empty:
        my_fb = df_fb_all[df_fb_all["Phòng"] == my_room_name]
        if not my_fb.empty:
            has_admin_reply = (my_fb["Phản hồi của chủ trọ"].astype(str).str.strip() != "").any()
            with st.expander(f"📋 Lịch sử phản hồi & Trả lời từ Chủ trọ ({len(my_fb)})", expanded=has_admin_reply):
                st.dataframe(my_fb[["Thời gian", "Nội dung phản hồi", "Trạng thái", "Phản hồi của chủ trọ"]], use_container_width=True, hide_index=True)

    st.divider()
    st.subheader(f"🗂️ Lịch sử đóng tiền & tiêu thụ điện của riêng {my_room_name}")
    hist_df = load_history()
    if not hist_df.empty and "Phòng" in hist_df.columns:
        my_hist = hist_df[hist_df["Phòng"] == my_room_name].copy()
        if not my_hist.empty:
            cols_show = [c for c in ["Kỳ thu", "Ngày chốt", "Seri công tơ", "Điện cũ", "Điện mới", "Số kWh", "Tiền điện", "Tiền nước", "Tiền rác", "An ninh", "Tiền khác", "Ghi chú", "Tiền phòng", "Tổng cộng", "Đã thu"] if c in my_hist.columns]
            st.dataframe(my_hist[cols_show], use_container_width=True, hide_index=True)
            if "Ảnh công tơ" in my_hist.columns:
                hist_photos = my_hist[my_hist["Ảnh công tơ"].astype(str).str.startswith("data:image")]
                if not hist_photos.empty:
                    st.markdown("**📸 Kho ảnh công tơ các kỳ trước:**")
                    p_cols = st.columns(2)
                    for i_p, (_, r_p) in enumerate(hist_photos.iterrows()):
                        with p_cols[i_p % 2]:
                            st.image(r_p["Ảnh công tơ"], caption=f"Kỳ {r_p.get('Kỳ thu', '')} • {r_p.get('Điện cũ', '')} ➔ {r_p.get('Điện mới', '')}", use_container_width=True)
            if "Kỳ thu" in my_hist.columns and "Số kWh" in my_hist.columns:
                st.bar_chart(my_hist.iloc[::-1].set_index("Kỳ thu")[["Số kWh"]], color="#f59e0b")
        else:
            st.info(f"Chưa có lịch sử kỳ trước nào được chốt cho {my_room_name}.")
    else:
        st.info("Chưa có dữ liệu lịch sử các tháng trước.")

def get_changes_summary(orig_df, new_df):
    changes = []
    min_len = min(len(orig_df), len(new_df))
    for i in range(min_len):
        row_diffs = []
        phong_name = new_df.iloc[i]["Phòng"] if pd.notna(new_df.iloc[i]["Phòng"]) else f"Dòng {i+1}"
        for col in orig_df.columns:
            if col == "Ảnh công tơ":
                continue
            v1 = orig_df.iloc[i][col]
            v2 = new_df.iloc[i][col]
            if pd.isna(v1) and pd.isna(v2):
                continue
            v1_cmp = "" if pd.isna(v1) else str(v1)
            v2_cmp = "" if pd.isna(v2) else str(v2)
            if v1_cmp != v2_cmp:
                row_diffs.append(f"**{col}**: `{v1}` ➔ `{v2}`")
        if row_diffs:
            changes.append(f"✏️ **{phong_name}** — " + ", ".join(row_diffs))
    return changes

@st.dialog("⚠️ Xác nhận thay đổi")
def confirm_instant_change_dialog(edited_df, changes_list):
    st.write("Bạn có muốn lưu thay đổi vừa nhập không?")
    for item in changes_list:
        st.info(item)
    c1, c2 = st.columns(2)
    with c1:
        if st.button("✅ Đồng ý & Lưu luôn", type="primary", use_container_width=True):
            write_table(edited_df, "rooms", ROOMS_FILE)
            st.session_state.editor_key += 1
            st.toast("Đã lưu thay đổi!", icon="✅")
            st.rerun()
    with c2:
        if st.button("❌ Hủy (Hoàn tác)", use_container_width=True):
            st.session_state.editor_key += 1
            st.toast("Đã hủy thay đổi!", icon="↩️")
            st.rerun()

@st.dialog("⚠️ Xác nhận thêm phòng mới")
def confirm_add_room_dialog(new_room_data):
    st.write("Bạn có chắc chắn muốn **thêm phòng mới** này vào danh sách không?")
    st.info(f"""**Phòng:** {new_room_data['Phòng']} | **Khách thuê:** {new_room_data['Khách thuê'] or 'Chưa có'} | **Email:** `{new_room_data['Email khách'] or 'Chưa nhập'}`

**Seri công tơ:** `{new_room_data['Seri công tơ'] or 'Chưa nhập'}` | **Mật khẩu phòng:** `{new_room_data['Mật khẩu phòng']}` | **Tiền phòng:** {new_room_data['Tiền phòng']:,.0f} đ""")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("✅ Đồng ý thêm", type="primary", use_container_width=True):
            df_curr = load_rooms()
            new_row = pd.DataFrame([new_room_data])
            write_table(pd.concat([df_curr, new_row], ignore_index=True), "rooms", ROOMS_FILE)
            st.session_state.editor_key += 1
            st.toast("Đã thêm phòng mới thành công!", icon="✅")
            st.rerun()
    with c2:
        if st.button("❌ Hủy bỏ", use_container_width=True):
            st.rerun()

@st.dialog("🗑️ Xác nhận xóa phòng / khách thuê")
def confirm_delete_room_dialog(room_idx, room_info):
    st.error(f"Bạn có chắc chắn muốn xóa **{room_info['Phòng']}** (Khách thuê: **{room_info['Khách thuê']}**) không?")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("🗑️ Đồng ý xóa", type="primary", use_container_width=True):
            df_curr = load_rooms().drop(index=room_idx).reset_index(drop=True)
            write_table(df_curr, "rooms", ROOMS_FILE)
            st.session_state.editor_key += 1
            st.toast(f"Đã xóa {room_info['Phòng']}!", icon="🗑️")
            st.rerun()
    with c2:
        if st.button("❌ Giữ lại", use_container_width=True):
            st.rerun()

@st.dialog("📧 Xác nhận gửi Email hóa đơn hàng loạt")
def confirm_batch_email_dialog(calc_df, thang_ghi, gia_dien):
    valid_rooms = calc_df[calc_df["Email khách"].astype(str).str.contains("@", na=False)]
    if valid_rooms.empty:
        st.warning("Chưa có phòng nào được nhập địa chỉ Email hợp lệ!")
        if st.button("Đóng", use_container_width=True):
            st.rerun()
        return
    st.write(f"Hệ thống sẽ gửi hóa đơn **kỳ {thang_ghi}** tới **{len(valid_rooms)} phòng**:")
    for _, r in valid_rooms.iterrows():
        st.info(f"🏠 **{r['Phòng']}** ({r['Khách thuê']}) ➔ `{r['Email khách']}` — **{int(r['Tổng cộng']):,.0f} đ**")
    c1, c2 = st.columns(2)
    with c1:
        if st.button("🚀 Gửi Email ngay", type="primary", use_container_width=True):
            ok_list, fail_list = [], []
            progress = st.progress(0)
            for idx_step, (_, r) in enumerate(valid_rooms.iterrows(), start=1):
                subj = f"[Xóm Trọ Minh Quân] Thông báo tiền phòng kỳ {thang_ghi} - {r['Phòng']}"
                body = build_invoice_message(r, thang_ghi, gia_dien)
                old_photo_b64 = get_previous_meter_photo_from_history(r.get("Phòng", ""), thang_ghi)
                success, err = send_invoice_email(
                    r["Email khách"],
                    subj,
                    body,
                    meter_img_b64=str(r.get("Ảnh công tơ", "")),
                    old_meter_img_b64=old_photo_b64,
                    room_name=r.get("Phòng", ""),
                    ky_thu=thang_ghi,
                    dien_cu=int(r.get("Điện cũ", 0)),
                    dien_moi=int(r.get("Điện mới", 0)),
                )
                (ok_list if success else fail_list).append(f"{r['Phòng']}: {err if not success else r['Email khách']}")
                progress.progress(idx_step / len(valid_rooms))
            if ok_list:
                st.success("✅ Đã gửi thành công:\n- " + "\n- ".join(ok_list))
            if fail_list:
                st.error("❌ Gửi lỗi:\n- " + "\n- ".join(fail_list))
    with c2:
        if st.button("❌ Hủy", use_container_width=True):
            st.rerun()

@st.dialog("🔒 Xác nhận chốt sổ & chuyển sang kỳ kế tiếp")
def confirm_close_month_dialog(df_rooms, calc_df, thang_ghi, gia_dien):
    next_thang = advance_month_str(thang_ghi)
    st.write(f"Chốt sổ kỳ **{thang_ghi}** và chuyển sang kỳ **{next_thang}**?")
    valid_emails = calc_df[calc_df["Email khách"].astype(str).str.contains("@", na=False)]
    auto_send_mail = st.checkbox(f"📧 Gửi hóa đơn kỳ {thang_ghi} qua Email cho {len(valid_emails)} phòng", value=True) if not valid_emails.empty else False
    c1, c2 = st.columns(2)
    with c1:
        if st.button("✅ Chốt sổ & Sang tháng mới", type="primary", use_container_width=True):
            if auto_send_mail:
                for _, r in valid_emails.iterrows():
                    subj = f"[Xóm Trọ Minh Quân] Thông báo tiền phòng kỳ {thang_ghi} - {r['Phòng']}"
                    old_photo_b64 = get_previous_meter_photo_from_history(r.get("Phòng", ""), thang_ghi)
                    send_invoice_email(
                        r["Email khách"],
                        subj,
                        build_invoice_message(r, thang_ghi, gia_dien),
                        meter_img_b64=str(r.get("Ảnh công tơ", "")),
                        old_meter_img_b64=old_photo_b64,
                        room_name=r.get("Phòng", ""),
                        ky_thu=thang_ghi,
                        dien_cu=int(r.get("Điện cũ", 0)),
                        dien_moi=int(r.get("Điện mới", 0)),
                    )
            record_df = calc_df.drop(columns=[c for c in ["Mật khẩu phòng"] if c in calc_df.columns]).copy()
            record_df.insert(0, "Kỳ thu", thang_ghi)
            record_df.insert(1, "Ngày chốt", get_vn_now().strftime("%d/%m/%Y %H:%M"))
            record_df["Đơn giá điện"] = gia_dien
            old_hist = load_history()
            save_history(pd.concat([record_df, old_hist], ignore_index=True) if not old_hist.empty else record_df)
            next_df = df_rooms.copy()
            dien_moi_thang_truoc = pd.to_numeric(next_df["Điện mới"], errors="coerce").fillna(0).astype(int)
            next_df["Điện cũ"] = dien_moi_thang_truoc
            next_df["Điện mới"] = pd.Series([pd.NA] * len(next_df), index=next_df.index, dtype="Int64")
            next_df["Tiền khác"] = 0
            next_df["Ghi chú"] = ""
            next_df["Đã thu"] = False
            next_df["Ảnh công tơ"] = ""
            write_table(next_df, "rooms", ROOMS_FILE)
            if next_thang != thang_ghi:
                save_config(gia_dien, next_thang)
            st.session_state.editor_key += 1
            st.toast(f"Đã chốt sổ {thang_ghi} và chuyển sang kỳ {next_thang}!", icon="🎉")
            st.rerun()
    with c2:
        if st.button("❌ Quay lại kiểm tra", use_container_width=True):
            st.rerun()

def render_admin_view(df, gia_dien_saved, thang_ghi_saved, df_fb_admin):
    new_fb_count = int((df_fb_admin["Trạng thái"] == "Mới gửi").sum()) if not df_fb_admin.empty else 0
    render_notification_bell_and_history(df_fb_admin, is_admin=True)

    storage_mode = "☁️ Google Sheets (Cloud)" if get_gsheet_client() is not None else "💻 File CSV trên máy tính"
    sender_mail, _ = get_email_credentials()
    mail_status = f"📧 Gmail tự động: **{sender_mail}**" if sender_mail else "⚠️ Chưa cấu hình Gmail tự động"

    st.markdown(f"""
    <div class="hero-banner">
        <h1>🏠 Xóm Trọ Minh Quân — Bảng Điều Khiển Chủ Trọ</h1>
        <p style="font-weight: 700; color: #ffffff !important; font-size: 15px; margin-top: 4px;">📍 Thôn Mẫn Xá - Xã Yên Phong - Tỉnh Bắc Ninh</p>
        <p>📅 Kỳ thu hiện tại: <strong>{thang_ghi_saved}</strong>  |  ⚡ Đơn giá điện: <strong>{gia_dien_saved:,.0f} đ/kWh</strong>  |  🏘️ Quy mô: <strong>{len(df)} phòng</strong></p>
    </div>
    """, unsafe_allow_html=True)

    col_back_left, _ = st.columns([1.2, 8.8])
    with col_back_left:
        if st.button("⬅️ Back", key="btn_back_admin", use_container_width=True):
            st.session_state.role = None
            st.rerun()

    with st.sidebar:
        st.success(f"🔑 Quyền: **Chủ trọ (Admin)**\n\nLưu trữ: {storage_mode}\n\n{mail_status}")
        if st.button("🚪 Đăng xuất", use_container_width=True):
            st.session_state.role = None
            st.rerun()
        st.divider()
        st.header("⚙️ Cấu hình chung")
        gia_dien = st.number_input("Đơn giá điện (VNĐ/kWh)", min_value=0, value=gia_dien_saved, step=100)
        thang_ghi = st.text_input("Kỳ thu tiền", value=thang_ghi_saved)
        if gia_dien != gia_dien_saved or thang_ghi != thang_ghi_saved:
            if st.button("💾 Lưu cấu hình kỳ & giá điện", type="primary", use_container_width=True):
                save_config(gia_dien, thang_ghi)
                st.toast("Đã lưu cấu hình chung!", icon="⚙️")
                st.rerun()

        st.divider()
        st.subheader("➕ Thêm phòng mới")
        ten_phong = st.text_input("Tên phòng (VD: Phòng P111)")
        khach_thue = st.text_input("Tên khách thuê")
        email_khach_moi = st.text_input("Email khách thuê")
        seri_cong_to_moi = st.text_input("Số seri công tơ điện")
        mk_phong_moi = st.text_input("Mật khẩu xem phòng", value="123456")
        gia_phong_moi = st.number_input("Giá thuê phòng (VNĐ)", min_value=0, value=1000000, step=100000)
        so_dien_dau = st.number_input("Chỉ số điện ban đầu", min_value=0, value=0)
        c_s1, c_s2, c_s3 = st.columns(3)
        with c_s1:
            gia_nuoc_moi = st.number_input("Nước", min_value=0, value=0, step=10000)
        with c_s2:
            gia_rac_moi = st.number_input("Rác", min_value=0, value=0, step=5000)
        with c_s3:
            gia_an_ninh_moi = st.number_input("An ninh", min_value=0, value=0, step=5000)
        gia_khac_moi = st.number_input("Tiền khác (VNĐ)", value=0, step=10000)
        ghi_chu_moi = st.text_input("Ghi chú khoản tiền khác")
        if st.button("Thêm phòng", use_container_width=True):
            if not ten_phong.strip():
                st.warning("Vui lòng nhập Tên phòng!")
            else:
                confirm_add_room_dialog({
                    "Phòng": ten_phong.strip(), "Khách thuê": khach_thue.strip(),
                    "Email khách": email_khach_moi.strip(), "Mật khẩu phòng": mk_phong_moi.strip() or "123456",
                    "Seri công tơ": seri_cong_to_moi.strip(), "Tiền phòng": gia_phong_moi,
                    "Điện cũ": so_dien_dau, "Điện mới": so_dien_dau,
                    "Tiền nước": gia_nuoc_moi, "Tiền rác": gia_rac_moi, "An ninh": gia_an_ninh_moi,
                    "Tiền khác": gia_khac_moi, "Ghi chú": ghi_chu_moi.strip(), "Đã thu": False, "Ảnh công tơ": "",
                })

        st.divider()
        st.subheader("🗑️ Xóa phòng khỏi danh sách")
        if not df.empty:
            room_options = {f"{row['Phòng']} ({row['Khách thuê']})": idx for idx, row in df.iterrows()}
            selected_del_label = st.selectbox("Chọn phòng cần xóa:", list(room_options.keys()))
            if st.button("Xóa phòng đã chọn", use_container_width=True):
                del_idx = room_options[selected_del_label]
                confirm_delete_room_dialog(del_idx, df.iloc[del_idx])

    processing_fb_count = int((df_fb_admin["Trạng thái"].astype(str).str.strip() == "Đang xử lý").sum()) if not df_fb_admin.empty else 0
    if new_fb_count > 0:
        fb_tab_label = f"💬 Phản hồi khách (🔴 {new_fb_count} mới)"
    elif processing_fb_count > 0:
        fb_tab_label = f"💬 Phản hồi khách (🟡 {processing_fb_count} đang xử lý)"
    else:
        fb_tab_label = "💬 Phản hồi khách (🟢 Đã xử lý)"

    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "📋 Nhập số điện & Thu tiền",
        "📸 Ảnh đồng hồ từng phòng",
        "📊 Biểu đồ & Gửi Zalo / Email",
        "🗂️ Lịch sử các tháng trước",
        fb_tab_label
    ])

    with tab1:
        st.info("💡 Nhập hết các phòng rồi mới bấm **💾 Lưu toàn bộ bảng** (không tự lưu từng ô để tránh lỗi 429 & reset bảng).")
        display_edit_cols = [c for c in df.columns if c != "Ảnh công tơ"]
        base_editor_df = st.session_state.get("draft_rooms_df")
        if base_editor_df is None or list(base_editor_df.columns) != display_edit_cols or len(base_editor_df) != len(df):
            base_editor_df = df[display_edit_cols].copy()

        edited_sub_df = st.data_editor(
            base_editor_df,
            key=f"room_editor_{st.session_state.editor_key}",
            num_rows="fixed",
            use_container_width=True,
            column_config={
                "Email khách": st.column_config.TextColumn(help="Địa chỉ Gmail của khách"),
                "Mật khẩu phòng": st.column_config.TextColumn(help="Mật khẩu riêng cho khách"),
                "Seri công tơ": st.column_config.TextColumn(help="Số seri công tơ điện"),
                "Tiền phòng": st.column_config.NumberColumn(format="%d đ"),
                "Điện cũ": st.column_config.NumberColumn(min_value=0, step=1),
                "Điện mới": st.column_config.NumberColumn(min_value=0, step=1),
                "Tiền nước": st.column_config.NumberColumn(format="%d đ", min_value=0, step=10000),
                "Tiền rác": st.column_config.NumberColumn(format="%d đ", min_value=0, step=5000),
                "An ninh": st.column_config.NumberColumn(format="%d đ", min_value=0, step=5000),
                "Tiền khác": st.column_config.NumberColumn(format="%d đ", min_value=0, step=10000),
                "Ghi chú": st.column_config.TextColumn(width="medium"),
            }
        )
        st.session_state["draft_rooms_df"] = edited_sub_df.copy()

        col_save, col_discard = st.columns([2, 1])
        with col_save:
            if st.button("💾 Lưu toàn bộ bảng lên Google Sheets", type="primary", use_container_width=True):
                edited_full_df = edited_sub_df.copy()
                edited_full_df["Ảnh công tơ"] = df["Ảnh công tơ"].values
                write_table(edited_full_df, "rooms", ROOMS_FILE)
                st.session_state.pop("draft_rooms_df", None)
                st.session_state.editor_key += 1
                st.toast("Đã lưu toàn bộ bảng!", icon="✅")
                st.rerun()
        with col_discard:
            if st.button("↩️ Hủy bản nháp", use_container_width=True):
                st.session_state.pop("draft_rooms_df", None)
                st.session_state.editor_key += 1
                st.rerun()

        calc_df = df.copy()
        dien_cu_s = pd.to_numeric(calc_df["Điện cũ"], errors="coerce").fillna(0)
        dien_moi_s = pd.to_numeric(calc_df["Điện mới"], errors="coerce")
        calc_df["Số kWh"] = (dien_moi_s - dien_cu_s).where(dien_moi_s.notna(), 0).astype(int)
        calc_df["Tiền điện"] = calc_df["Số kWh"].apply(lambda x: x * gia_dien if x >= 0 else 0)
        calc_df["Dịch vụ (Nước+Rác+AN)"] = calc_df["Tiền nước"] + calc_df["Tiền rác"] + calc_df["An ninh"]
        calc_df["Tổng cộng"] = calc_df["Tiền phòng"] + calc_df["Tiền điện"] + calc_df["Dịch vụ (Nước+Rác+AN)"] + calc_df["Tiền khác"]

        if (calc_df["Số kWh"] < 0).any():
            st.error("⚠️ Cảnh báo: Có phòng đang có Số điện mới nhỏ hơn Số điện cũ!")

        c1, c2, c3, c4 = st.columns(4)
        with c1:
            st.markdown(f"""<div class="metric-card electric"><div class="metric-title">⚡ Tổng tiền điện</div><div class="metric-value">{calc_df['Tiền điện'].sum():,.0f} đ</div><div class="metric-sub">{calc_df['Số kWh'].clip(lower=0).sum():,.0f} kWh</div></div>""", unsafe_allow_html=True)
        with c2:
            st.markdown(f"""<div class="metric-card service"><div class="metric-title">💧 Dịch vụ & Tiền khác</div><div class="metric-value">{(calc_df['Dịch vụ (Nước+Rác+AN)'].sum() + calc_df['Tiền khác'].sum()):,.0f} đ</div><div class="metric-sub">Tổng phí dịch vụ các phòng</div></div>""", unsafe_allow_html=True)
        with c3:
            st.markdown(f"""<div class="metric-card room"><div class="metric-title">🏢 Tổng tiền phòng</div><div class="metric-value">{calc_df['Tiền phòng'].sum():,.0f} đ</div><div class="metric-sub">{len(calc_df)} phòng đang quản lý</div></div>""", unsafe_allow_html=True)
        with c4:
            st.markdown(f"""<div class="metric-card total"><div class="metric-title">💰 Tổng doanh thu</div><div class="metric-value">{calc_df['Tổng cộng'].sum():,.0f} đ</div><div class="metric-sub">Đã thu: {int(calc_df['Đã thu'].sum())}/{len(calc_df)} phòng</div></div>""", unsafe_allow_html=True)

        display_cols = ["Phòng", "Khách thuê", "Seri công tơ", "Điện cũ", "Điện mới", "Số kWh", "Tiền điện", "Tiền nước", "Tiền rác", "An ninh", "Tiền khác", "Ghi chú", "Tiền phòng", "Tổng cộng", "Đã thu"]
        st.dataframe(calc_df[display_cols].style.format({
            "Điện cũ": "{:,.0f}", "Điện mới": "{:,.0f}", "Số kWh": "{:,.0f}", "Tiền điện": "{:,.0f} đ",
            "Tiền nước": "{:,.0f} đ", "Tiền rác": "{:,.0f} đ", "An ninh": "{:,.0f} đ",
            "Tiền khác": "{:,.0f} đ", "Tiền phòng": "{:,.0f} đ", "Tổng cộng": "{:,.0f} đ"
        }), use_container_width=True, hide_index=True)

        st.divider()
        col_btn1, col_btn2 = st.columns(2)
        with col_btn1:
            if st.button("📧 Gửi hóa đơn Email cho tất cả phòng", use_container_width=True):
                if (calc_df["Số kWh"] < 0).any():
                    st.error("Không thể gửi hóa đơn vì đang có phòng bị âm số điện!")
                else:
                    confirm_batch_email_dialog(calc_df, thang_ghi, gia_dien)
        with col_btn2:
            if st.button(f"✅ Chốt sổ kỳ {thang_ghi} & Chuyển sang {advance_month_str(thang_ghi)}", type="primary", use_container_width=True):
                if (calc_df["Số kWh"] < 0).any():
                    st.error("Không thể chốt sổ vì đang có phòng bị âm số điện!")
                else:
                    confirm_close_month_dialog(df, calc_df, thang_ghi, gia_dien)

    with tab2:
        st.subheader(f"📸 Bảng ảnh chụp đồng hồ công tơ điện — Kỳ {thang_ghi}")
        col_info, col_restore = st.columns([3, 1.3])
        with col_info:
            st.info("Tải ảnh chụp mặt đồng hồ điện của từng phòng lên đây.")
        with col_restore:
            if st.button("🔄 Khôi phục ảnh dự phòng", use_container_width=True, help="Chỉ gọi sheet meter_photos khi bạn bấm nút này để tiết kiệm quota API"):
                restored_cnt = restore_missing_photos_from_backup(df)
                if restored_cnt > 0:
                    st.success(f"Đã khôi phục {restored_cnt} ảnh!")
                    st.rerun()
                else:
                    st.info("Không có ảnh mới cần khôi phục.")

        for idx_start in range(0, len(df), 2):
            cols_grid = st.columns(2)
            for offset in range(2):
                idx_r = idx_start + offset
                if idx_r >= len(df):
                    break
                row_r = df.iloc[idx_r]
                phong_r = row_r["Phòng"]
                anh_r = str(row_r.get("Ảnh công tơ", "")).strip()
                with cols_grid[offset]:
                    st.markdown(f"""<div class="meter-card"><span class="meter-badge">🏠 {phong_r} — {row_r['Khách thuê']}</span><br/><span style="font-size:13px; color:#334155;">🔌 Seri: <strong>{str(row_r['Seri công tơ']).strip() or 'Chưa có'}</strong> | ⚡ Cũ: <strong>{row_r['Điện cũ']}</strong> ➔ Mới: <strong>{row_r['Điện mới']}</strong></span></div>""", unsafe_allow_html=True)
                    if anh_r and anh_r.startswith("data:image"):
                        st.image(anh_r, caption=f"Ảnh đồng hồ {phong_r}", use_container_width=True)
                        if st.button(f"🗑️ Xóa ảnh của {phong_r}", key=f"del_img_{idx_r}"):
                            df_upd = df.copy()
                            df_upd.at[idx_r, "Ảnh công tơ"] = ""
                            write_table(df_upd, "rooms", ROOMS_FILE)
                            backup_meter_photo(phong_r, "")
                            st.rerun()
                    up_file = st.file_uploader(f"Tải ảnh {phong_r}", type=["jpg", "jpeg", "png", "webp"], key=f"up_meter_{idx_r}", label_visibility="collapsed")
                    if up_file is not None and st.button(f"💾 Lưu ảnh đồng hồ cho {phong_r}", key=f"save_img_{idx_r}", type="primary", use_container_width=True):
                        b64_img = compress_image_to_base64(up_file)
                        if b64_img:
                            df_upd = df.copy()
                            df_upd.at[idx_r, "Ảnh công tơ"] = b64_img
                            write_table(df_upd, "rooms", ROOMS_FILE)
                            backup_meter_photo(phong_r, b64_img)
                            st.rerun()

    with tab3:
        col_chart, col_zalo = st.columns([1.2, 1])
        with col_chart:
            st.subheader("📊 Biểu đồ chi phí & doanh thu theo phòng")
            if not calc_df.empty:
                chart_df = calc_df.copy()
                chart_df["Dịch vụ & Khác"] = chart_df["Dịch vụ (Nước+Rác+AN)"] + chart_df["Tiền khác"]
                st.bar_chart(chart_df.set_index("Phòng")[["Tiền phòng", "Tiền điện", "Dịch vụ & Khác"]], color=["#6366f1", "#f59e0b", "#06b6d4"])
                st.bar_chart(calc_df.set_index("Phòng")[["Số kWh"]], color="#10b981")
        with col_zalo:
            st.subheader("💬 Gửi hóa đơn qua Zalo hoặc Email")
            if not calc_df.empty:
                phong_chon = st.selectbox("Chọn phòng cần gửi hóa đơn:", calc_df["Phòng"].tolist())
                row_p = calc_df[calc_df["Phòng"] == phong_chon].iloc[0]
                msg = build_invoice_message(row_p, thang_ghi, gia_dien)
                email_hien_tai = str(row_p.get("Email khách", "")).strip()
                if email_hien_tai and st.button(f"📧 Gửi ngay qua Email tới {email_hien_tai}", type="primary", use_container_width=True):
                    old_photo_b64 = get_previous_meter_photo_from_history(row_p.get("Phòng", ""), thang_ghi)
                    ok, err = send_invoice_email(
                        email_hien_tai,
                        f"[Xóm Trọ Minh Quân] Thông báo tiền phòng kỳ {thang_ghi} - {row_p['Phòng']}",
                        msg,
                        meter_img_b64=str(row_p.get("Ảnh công tơ", "")),
                        old_meter_img_b64=old_photo_b64,
                        room_name=row_p.get("Phòng", ""),
                        ky_thu=thang_ghi,
                        dien_cu=int(row_p.get("Điện cũ", 0)),
                        dien_moi=int(row_p.get("Điện mới", 0)),
                    )
                    st.success(f"✅ Đã gửi hóa đơn cho {row_p['Phòng']}!") if ok else st.error(f"❌ Lỗi: {err}")
                st.code(msg, language="text")

    with tab4:
        hist_df = load_history()
        if not hist_df.empty:
            cols_to_plot = [c for c in ["Tiền phòng", "Tiền điện", "Dịch vụ (Nước+Rác+AN)", "Tiền khác"] if c in hist_df.columns]
            if cols_to_plot and "Kỳ thu" in hist_df.columns:
                st.bar_chart(hist_df.groupby("Kỳ thu", sort=False)[cols_to_plot].sum().iloc[::-1])
            col_f1, col_f2 = st.columns(2)
            with col_f1:
                chon_ky = st.selectbox("Lọc theo kỳ thu tiền:", ["Tất cả"] + (list(hist_df["Kỳ thu"].unique()) if "Kỳ thu" in hist_df.columns else []))
            with col_f2:
                chon_phong = st.selectbox("Lọc theo phòng:", ["Tất cả"] + (list(hist_df["Phòng"].unique()) if "Phòng" in hist_df.columns else []))
            view_df = hist_df.copy()
            if chon_ky != "Tất cả":
                view_df = view_df[view_df["Kỳ thu"] == chon_ky]
            if chon_phong != "Tất cả":
                view_df = view_df[view_df["Phòng"] == chon_phong]
            hist_cols_show = [c for c in view_df.columns if c != "Ảnh công tơ"]
            st.dataframe(view_df[hist_cols_show], use_container_width=True, hide_index=True)
            if "Ảnh công tơ" in view_df.columns:
                photos_view = view_df[view_df["Ảnh công tơ"].astype(str).str.startswith("data:image")]
                if not photos_view.empty:
                    st.markdown(f"**📸 Ảnh công tơ đã lưu trong lịch sử ({len(photos_view)} ảnh):**")
                    g_cols = st.columns(3)
                    for i_g, (_, r_g) in enumerate(photos_view.iterrows()):
                        with g_cols[i_g % 3]:
                            st.image(
                                r_g["Ảnh công tơ"],
                                caption=f"{r_g.get('Phòng', '')} • Kỳ {r_g.get('Kỳ thu', '')} • {r_g.get('Điện cũ', '')} ➔ {r_g.get('Điện mới', '')}",
                                use_container_width=True
                            )
            st.download_button("📥 Tải lịch sử (.csv)", data=view_df.to_csv(index=False).encode("utf-8-sig"), file_name=f"lich_su_xom_tro_minh_quan_{chon_ky.replace('/', '-')}.csv", mime="text/csv")
        else:
            st.info("Chưa có dữ liệu lịch sử.")

    with tab5:
        st.subheader("💬 Danh sách phản hồi & Trả lời khách thuê")
        df_fb_view = df_fb_admin
        if df_fb_view.empty:
            st.info("Chưa có phản hồi nào từ các phòng.")
        else:
            edited_fb = st.data_editor(
                df_fb_view,
                key=f"fb_editor_{st.session_state.fb_editor_key}",
                num_rows="fixed",
                use_container_width=True,
                column_config={
                    "Thời gian": st.column_config.TextColumn(disabled=True),
                    "Phòng": st.column_config.TextColumn(disabled=True),
                    "Khách thuê": st.column_config.TextColumn(disabled=True),
                    "Nội dung phản hồi": st.column_config.TextColumn(width="medium", disabled=True),
                    "Trạng thái": st.column_config.SelectboxColumn(options=["Mới gửi", "Đang xử lý", "Đã xử lý xong"], required=True),
                    "Phản hồi của chủ trọ": st.column_config.TextColumn(width="large")
                }
            )
            if not edited_fb.equals(df_fb_view):
                save_feedback(edited_fb)
                st.session_state.fb_editor_key += 1
                st.toast("Đã lưu phản hồi của chủ trọ!", icon="✅")
                st.rerun()

# ===== KHỞI CHẠY (MỖI SHEET CHỈ ĐỌC 1 LẦN MỖI LƯỢT RENDER) =====
df_rooms_all = load_rooms()
gia_dien_cfg, thang_ghi_cfg = load_config()
df_fb_global = load_feedback() if st.session_state.role in ("customer", "admin") else pd.DataFrame()

if st.session_state.role is None:
    render_login_screen(df_rooms_all)
elif st.session_state.role == "customer":
    render_customer_view(df_rooms_all, gia_dien_cfg, thang_ghi_cfg, df_fb_global)
elif st.session_state.role == "admin":
    render_admin_view(df_rooms_all, gia_dien_cfg, thang_ghi_cfg, df_fb_global)