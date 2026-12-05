import base64
from datetime import datetime, timedelta, timezone
import io
import json
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import streamlit as st
import streamlit.components.v1 as components

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    Image = None
    HAS_PIL = False

st.set_page_config(page_title="Ruang Chat", page_icon="💬", layout="centered")

# ==========================================
# ATUR KODE LOGIN, NAMA PENGGUNA & ADMIN
# ==========================================
LOGIN_USERS = {
    "321": "Rosyid",
    "123": "Ci Um",
}

ALLOWED_USERS = set(LOGIN_USERS.values())
ADMIN_USERS = {"Rosyid"}

WIB = timezone(timedelta(hours=7))

ONLINE_TIMEOUT_SEC = 180
SESSION_IDLE_TIMEOUT_SEC = 3600
AUTO_REFRESH_SEC = 5
MESSAGE_TTL_SEC = 6 * 3600
MAX_VISIBLE_CHATS = 20
MAX_COMPRESSED_BYTES = 1_500_000
MAX_HD_BYTES = 3_500_000

DEFAULT_DB = {
    "online_users": {},
    "messages": [],
}

try:
    GITHUB_REPO = st.secrets.get("GITHUB_REPO", "").strip()
    GITHUB_TOKEN = st.secrets.get("GITHUB_TOKEN", "").strip()
    GITHUB_BRANCH = st.secrets.get("GITHUB_BRANCH", "main").strip() or "main"
    DATA_PATH = st.secrets.get("DATA_PATH", "data/db.json").strip() or "data/db.json"
except Exception:
    GITHUB_REPO = ""
    GITHUB_TOKEN = ""
    GITHUB_BRANCH = "main"
    DATA_PATH = "data/db.json"

USE_GITHUB_DB = bool(GITHUB_REPO and GITHUB_TOKEN)

st.markdown(
    """
    <style>
    .block-container {
        padding-top: 0.85rem;
        padding-bottom: 1.2rem;
        max-width: 640px;
    }
    html, body, [class*="css"] {
        font-size: 13px;
    }
    .wa-topbar {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 8px 12px;
        border-radius: 10px;
        background: rgba(18, 140, 126, 0.16);
        border: 1px solid rgba(18, 140, 126, 0.25);
        margin-bottom: 6px;
    }
    .wa-topbar-title {
        font-size: 14px;
        font-weight: 700;
        line-height: 1.25;
    }
    .wa-topbar-sub {
        font-size: 11px;
        opacity: 0.78;
        margin-top: 2px;
    }
    .wa-row-other {
        display: flex;
        justify-content: flex-start;
        margin-bottom: 6px;
    }
    .wa-row-mine {
        display: flex;
        justify-content: flex-end;
        margin-bottom: 4px;
    }
    .wa-bubble-other {
        max-width: 82%;
        padding: 7px 11px;
        border-radius: 4px 12px 12px 12px;
        background: rgba(128, 128, 128, 0.16);
        line-height: 1.38;
    }
    .wa-bubble-mine {
        max-width: 86%;
        padding: 7px 11px;
        border-radius: 12px 4px 12px 12px;
        background: rgba(37, 211, 102, 0.22);
        border: 1px solid rgba(37, 211, 102, 0.28);
        line-height: 1.38;
    }
    .wa-sender {
        font-size: 11px;
        font-weight: 600;
        opacity: 0.82;
        margin-bottom: 2px;
    }
    .wa-body {
        font-size: 13.5px;
        word-break: break-word;
        white-space: pre-wrap;
    }
    .wa-foot {
        display: flex;
        justify-content: flex-end;
        align-items: center;
        gap: 4px;
        font-size: 10.5px;
        opacity: 0.72;
        margin-top: 3px;
    }
    .wa-new-alert {
        font-size: 12px;
        padding: 5px 9px;
        border-radius: 8px;
        background-color: rgba(255, 193, 7, 0.22);
        margin-bottom: 6px;
    }
    #emoji-bar-marker {
        display: none;
    }
    div[data-testid="stElementContainer"]:has(#emoji-bar-marker) + div[data-testid="stElementContainer"] > div[data-testid="stHorizontalBlock"] {
        display: flex !important;
        flex-direction: row !important;
        flex-wrap: nowrap !important;
        align-items: center !important;
        justify-content: flex-start !important;
        gap: 5px !important;
        overflow-x: auto !important;
        overflow-y: hidden !important;
        padding: 2px 0 6px 0 !important;
        -webkit-overflow-scrolling: touch !important;
        scrollbar-width: none !important;
    }
    div[data-testid="stElementContainer"]:has(#emoji-bar-marker) + div[data-testid="stElementContainer"] > div[data-testid="stHorizontalBlock"]::-webkit-scrollbar {
        display: none !important;
    }
    div[data-testid="stElementContainer"]:has(#emoji-bar-marker) + div[data-testid="stElementContainer"] > div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {
        flex: 0 0 auto !important;
        width: auto !important;
        min-width: 36px !important;
        max-width: none !important;
    }
    div[data-testid="stElementContainer"]:has(#emoji-bar-marker) + div[data-testid="stElementContainer"] > div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] button {
        width: 36px !important;
        min-width: 36px !important;
        height: 32px !important;
        padding: 0 !important;
        font-size: 15px !important;
        line-height: 1 !important;
    }
    div[data-testid="stCaptionContainer"] p {
        font-size: 11px !important;
    }
    button[kind="secondary"], button[kind="primary"] {
        font-size: 12px !important;
        padding: 0.2rem 0.45rem !important;
        min-height: 1.75rem !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


def format_wib_time(ts) -> str:
    if not ts:
        return ""
    try:
        return datetime.fromtimestamp(int(ts), tz=WIB).strftime("%H:%M")
    except (TypeError, ValueError, OSError):
        return ""


@st.cache_resource
def get_memory_store() -> dict:
    return {
        "online_users": {},
        "messages": [],
    }


def sanitize_db_users(db: dict) -> bool:
    changed = False

    online = db.get("online_users")
    if not isinstance(online, dict):
        db["online_users"] = {}
        changed = True
    else:
        filtered_online = {}
        for uname, info in online.items():
            resolved_name = info.get("user", uname) if isinstance(info, dict) else uname
            if uname in ALLOWED_USERS and resolved_name in ALLOWED_USERS:
                filtered_online[uname] = info
            else:
                changed = True
        if changed:
            db["online_users"] = filtered_online

    msgs = db.get("messages")
    if not isinstance(msgs, list):
        db["messages"] = []
        changed = True
    else:
        filtered_msgs = []
        for msg in msgs:
            if not isinstance(msg, dict):
                changed = True
                continue
            sender = msg.get("sender")
            if sender not in ALLOWED_USERS:
                changed = True
                continue
            read_by = msg.get("read_by", [])
            if isinstance(read_by, list):
                clean_readers = [r for r in read_by if r in ALLOWED_USERS]
                if len(clean_readers) != len(read_by):
                    msg["read_by"] = clean_readers
                    changed = True
            filtered_msgs.append(msg)
        if changed:
            db["messages"] = filtered_msgs

    return changed


def gh_request(url: str, method: str = "GET", payload: dict | None = None):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "streamlit-chat-teman",
        "Authorization": f"Bearer {GITHUB_TOKEN}",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except (urllib.error.HTTPError, urllib.error.URLError):
        return 0, {}


def load_db() -> tuple[dict, str | None]:
    if not USE_GITHUB_DB:
        store = get_memory_store()
        db = json.loads(json.dumps(store))
        sanitize_db_users(db)
        return db, None

    encoded_path = urllib.parse.quote(DATA_PATH)
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{encoded_path}?ref={urllib.parse.quote(GITHUB_BRANCH)}"
    status, res = gh_request(url, method="GET")

    if status == 200 and "content" in res:
        decoded = base64.b64decode(res["content"]).decode("utf-8")
        try:
            db = json.loads(decoded)
        except json.JSONDecodeError:
            db = {}
        db.setdefault("online_users", {})
        db.setdefault("messages", [])
        sanitize_db_users(db)
        return db, res.get("sha")

    return json.loads(json.dumps(DEFAULT_DB)), None


def save_db(db: dict, sha: str | None, commit_message: str) -> bool:
    sanitize_db_users(db)
    clean_db = {
        "online_users": db.get("online_users", {}) if isinstance(db.get("online_users"), dict) else {},
        "messages": db.get("messages", []) if isinstance(db.get("messages"), list) else [],
    }

    if not USE_GITHUB_DB:
        store = get_memory_store()
        store["online_users"] = json.loads(json.dumps(clean_db["online_users"]))
        store["messages"] = json.loads(json.dumps(clean_db["messages"]))
        return True

    encoded_path = urllib.parse.quote(DATA_PATH)
    url = f"https://api.github.com/repos/{GITHUB_REPO}/contents/{encoded_path}"
    content_b64 = base64.b64encode(
        json.dumps(clean_db, indent=2, ensure_ascii=False).encode("utf-8")
    ).decode("utf-8")

    payload = {
        "message": commit_message,
        "content": content_b64,
        "branch": GITHUB_BRANCH,
    }
    if sha:
        payload["sha"] = sha

    status, _ = gh_request(url, method="PUT", payload=payload)
    if status in (200, 201):
        return True

    store = get_memory_store()
    store["online_users"] = json.loads(json.dumps(clean_db["online_users"]))
    store["messages"] = json.loads(json.dumps(clean_db["messages"]))
    return True


def purge_expired_messages(db: dict, now: int | None = None) -> tuple[list[dict], bool]:
    current_ts = now if now is not None else int(time.time())
    raw_msgs = db.get("messages", [])
    if not isinstance(raw_msgs, list):
        db["messages"] = []
        return [], False

    kept = []
    removed = False
    for msg in raw_msgs:
        if not isinstance(msg, dict):
            removed = True
            continue
        ts = msg.get("timestamp", 0)
        try:
            ts_int = int(ts)
        except (TypeError, ValueError):
            ts_int = 0

        if ts_int > 0 and (current_ts - ts_int) >= MESSAGE_TTL_SEC:
            removed = True
        else:
            kept.append(msg)

    db["messages"] = kept
    return kept, removed


def get_active_users(db: dict) -> list[str]:
    online = db.get("online_users", {})
    if not isinstance(online, dict):
        return []
    now = int(time.time())
    active = []
    for uname, info in online.items():
        if isinstance(info, dict):
            last_seen = info.get("last_seen", 0)
            resolved_name = info.get("user", uname)
            if resolved_name in ALLOWED_USERS and (now - last_seen <= ONLINE_TIMEOUT_SEC):
                active.append(resolved_name)
    return sorted(set(active))


def prepare_photo_payload(uploaded_file, mode: str) -> tuple[str | None, str | None]:
    raw_bytes = uploaded_file.getvalue()
    if not raw_bytes:
        return None, "File foto kosong."

    is_hd = mode == "HD"

    if not is_hd and HAS_PIL and Image is not None:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                if img.mode in ("RGBA", "LA", "P"):
                    bg = Image.new("RGB", img.size, (255, 255, 255))
                    if img.mode == "P":
                        img = img.convert("RGBA")
                    bg.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
                    img = bg
                elif img.mode != "RGB":
                    img = img.convert("RGB")

                max_dim = 960
                if max(img.size) > max_dim:
                    img.thumbnail((max_dim, max_dim))

                for quality in (68, 55, 42):
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG", quality=quality, optimize=True)
                    comp_bytes = buf.getvalue()
                    if len(comp_bytes) <= MAX_COMPRESSED_BYTES:
                        b64_data = base64.b64encode(comp_bytes).decode("utf-8")
                        return f"data:image/jpeg;base64,{b64_data}", None

                return None, "Foto tetap terlalu besar setelah dikompres. Pilih foto lebih kecil."
        except Exception:
            pass

    limit_bytes = MAX_HD_BYTES if is_hd else MAX_COMPRESSED_BYTES
    limit_label = "3,5 MB (HD)" if is_hd else "1,5 MB (Kompres)"
    if len(raw_bytes) > limit_bytes:
        return None, f"Ukuran foto melebihi batas {limit_label}."

    mime_type = uploaded_file.type
    if not mime_type:
        guessed, _ = mimetypes.guess_type(uploaded_file.name)
        mime_type = guessed or "image/jpeg"

    b64_data = base64.b64encode(raw_bytes).decode("utf-8")
    return f"data:{mime_type};base64,{b64_data}", None


def scroll_chat_to_bottom(trigger_key: str):
    components.html(
        f"""
        <script>
        <!-- trigger: {trigger_key} -->
        (function() {{
            const parentDoc = window.parent.document;
            function scrollDown() {{
                const anchor = parentDoc.getElementById("chat-bottom-anchor");
                if (anchor) {{
                    anchor.scrollIntoView({{ behavior: "smooth", block: "end" }});
                }}
                const containers = parentDoc.querySelectorAll('[data-testid="stVerticalBlockBorderWrapper"]');
                containers.forEach((el) => {{
                    if (el.querySelector("#chat-bottom-anchor")) {{
                        el.scrollTop = el.scrollHeight;
                    }}
                }});
            }}
            setTimeout(scrollDown, 80);
            setTimeout(scrollDown, 260);
        }})();
        </script>
        """,
        height=0,
    )


def trigger_browser_notification(title: str, body: str, trigger_id: str):
    safe_title = json.dumps(title)
    safe_body = json.dumps(body)
    components.html(
        f"""
        <script>
        <!-- notif: {trigger_id} -->
        (function() {{
            const t = {safe_title};
            const b = {safe_body};
            try {{
                if ("Notification" in window) {{
                    if (Notification.permission === "granted") {{
                        new Notification(t, {{ body: b }});
                    }} else if (Notification.permission !== "denied") {{
                        Notification.requestPermission().then(function(perm) {{
                            if (perm === "granted") {{
                                new Notification(t, {{ body: b }});
                            }}
                        }});
                    }}
                }}
            }} catch (e) {{}}
            try {{
                const AudioCtx = window.AudioContext || window.webkitAudioContext;
                if (AudioCtx) {{
                    const ctx = new AudioCtx();
                    const osc = ctx.createOscillator();
                    const gain = ctx.createGain();
                    osc.type = "sine";
                    osc.frequency.value = 780;
                    gain.gain.value = 0.04;
                    osc.connect(gain);
                    gain.connect(ctx.destination);
                    osc.start();
                    osc.stop(ctx.currentTime + 0.12);
                }}
            }} catch (e) {{}}
        }})();
        </script>
        """,
        height=0,
    )


def perform_logout(username: str | None, reason_msg: str | None = None):
    if username:
        db_now, sha_now = load_db()
        purge_expired_messages(db_now)
        db_now.get("online_users", {}).pop(username, None)
        save_db(db_now, sha_now, f"logout: {username}")
    st.session_state.user = None
    st.session_state.login_code = None
    st.session_state.draft_text = ""
    st.session_state.menu_msg_id = None
    st.session_state.editing_msg_id = None
    st.session_state.last_activity = 0
    st.session_state.last_seen_msg_id = None
    st.session_state.new_msg_banner = reason_msg


if "user" not in st.session_state:
    st.session_state.user = None
if "login_code" not in st.session_state:
    st.session_state.login_code = None
if "draft_text" not in st.session_state:
    st.session_state.draft_text = ""
if "uploader_key" not in st.session_state:
    st.session_state.uploader_key = 0
if "menu_msg_id" not in st.session_state:
    st.session_state.menu_msg_id = None
if "editing_msg_id" not in st.session_state:
    st.session_state.editing_msg_id = None
if "last_activity" not in st.session_state:
    st.session_state.last_activity = 0
if "last_seen_msg_id" not in st.session_state:
    st.session_state.last_seen_msg_id = None
if "new_msg_banner" not in st.session_state:
    st.session_state.new_msg_banner = None

if st.session_state.user and st.session_state.user not in ALLOWED_USERS:
    old_user = st.session_state.user
    perform_logout(old_user, None)
    st.rerun()

if st.session_state.user:
    now_check = int(time.time())
    last_act = st.session_state.get("last_activity", now_check)
    if (now_check - last_act) >= SESSION_IDLE_TIMEOUT_SEC:
        expired_user = st.session_state.user
        perform_logout(expired_user, "Sesi berakhir otomatis setelah 1 jam tidak aktif.")
        st.rerun()

# --- 1. Halaman Login ---
if not st.session_state.user:
    st.markdown("#### 💬 Masuk Ruang Chat")
    if st.session_state.new_msg_banner:
        st.caption(st.session_state.new_msg_banner)
    st.caption("Masukkan kode PIN untuk mulai mengobrol.")

    with st.form("login_form", clear_on_submit=False):
        kode_input = st.text_input("Kode PIN", type="password", placeholder="Masukkan kode PIN...").strip()
        masuk = st.form_submit_button("Masuk", use_container_width=True)

    if masuk:
        if not kode_input:
            st.error("Kode PIN tidak boleh kosong.")
        elif kode_input in LOGIN_USERS:
            nama_user = LOGIN_USERS[kode_input]
            now_login = int(time.time())
            db, sha = load_db()
            purge_expired_messages(db, now=now_login)
            db.setdefault("online_users", {})[nama_user] = {
                "user": nama_user,
                "last_seen": now_login,
            }
            msgs_init = db.get("messages", [])
            last_id = msgs_init[-1].get("id") if msgs_init and isinstance(msgs_init[-1], dict) else None

            save_db(db, sha, f"login: {nama_user}")
            st.session_state.user = nama_user
            st.session_state.login_code = kode_input
            st.session_state.last_activity = now_login
            st.session_state.last_seen_msg_id = last_id
            st.session_state.new_msg_banner = None
            st.rerun()
        else:
            st.error("Kode PIN salah.")
    st.stop()

# --- 2. Ruang Chat ---
current_user = st.session_state.user
is_admin = current_user in ADMIN_USERS
now_ts = int(time.time())
st.session_state.last_activity = now_ts

db, sha = load_db()
sanitized_now = sanitize_db_users(db)
db.setdefault("online_users", {})[current_user] = {
    "user": current_user,
    "last_seen": now_ts,
}

messages, expired_deleted = purge_expired_messages(db, now=now_ts)

newest_msg = messages[-1] if messages and isinstance(messages[-1], dict) else None
newest_id = newest_msg.get("id") if newest_msg else None
prev_seen_id = st.session_state.get("last_seen_msg_id")

if newest_id and newest_id != prev_seen_id:
    sender_baru = newest_msg.get("sender", "Teman")
    teks_baru = newest_msg.get("text", "") or ("[Foto]" if newest_msg.get("photo") else "Pesan baru")
    st.session_state.last_seen_msg_id = newest_id
    if sender_baru != current_user:
        st.session_state.new_msg_banner = f"🔔 {sender_baru}: {teks_baru[:60]}"
        trigger_browser_notification(
            f"Pesan baru dari {sender_baru}",
            teks_baru[:100],
            f"{newest_id}-{now_ts}",
        )
elif not newest_id:
    st.session_state.last_seen_msg_id = None

read_updated = False
for msg in messages:
    if isinstance(msg, dict) and msg.get("sender") != current_user:
        read_by = msg.get("read_by", [])
        if not isinstance(read_by, list):
            read_by = []
        if current_user not in read_by:
            read_by.append(current_user)
            msg["read_by"] = read_by
            read_updated = True

if sanitized_now or expired_deleted or read_updated:
    reason = "sanitize users" if sanitized_now else ("auto-delete >6h" if expired_deleted else f"read by {current_user}")
    save_db(db, sha, reason)
    db, sha = load_db()
    messages, _ = purge_expired_messages(db)

active_users = get_active_users(db)
status_online = "Online: " + ", ".join(active_users) if active_users else "Offline"

top_l, top_r = st.columns([5.2, 1.3])
with top_l:
    st.markdown(
        f"""
        <div class="wa-topbar">
            <div>
                <div class="wa-topbar-title">💬 {current_user}</div>
                <div class="wa-topbar-sub">🟢 {status_online} • Hapus otomatis 6j</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with top_r:
    if st.button("Keluar", key="btn_logout", use_container_width=True):
        perform_logout(current_user)
        st.rerun()

if st.session_state.new_msg_banner:
    st.markdown(
        f'<div class="wa-new-alert">{st.session_state.new_msg_banner}</div>',
        unsafe_allow_html=True,
    )

ctrl1, ctrl2, ctrl3 = st.columns([1.2, 2.2, 1.5])
with ctrl1:
    if st.button("🔄 Segar", key="btn_refresh", use_container_width=True):
        st.session_state.new_msg_banner = None
        st.rerun()
with ctrl2:
    auto_refresh = st.checkbox(f"Auto {AUTO_REFRESH_SEC}s", value=True, key="chk_auto_refresh")
with ctrl3:
    if is_admin:
        if st.button("🗑️ Bersihkan", key="btn_reset_chat", use_container_width=True):
            db_reset, sha_reset = load_db()
            db_reset["messages"] = []
            save_db(db_reset, sha_reset, f"reset all chat by {current_user}")
            st.session_state.menu_msg_id = None
            st.session_state.editing_msg_id = None
            st.session_state.last_seen_msg_id = None
            st.session_state.new_msg_banner = None
            st.rerun()

# --- 3. Daftar Chat Ala Bubble WA ---
visible_messages = messages[-MAX_VISIBLE_CHATS:]
last_msg_id = visible_messages[-1].get("id", "") if visible_messages else "empty"
scroll_sig = f"{len(visible_messages)}-{last_msg_id}-{st.session_state.editing_msg_id}"

chat_box = st.container(height=390)
with chat_box:
    if not visible_messages:
        st.caption("Belum ada obrolan. Mulai kirim pesan di bawah.")
    else:
        for msg in visible_messages:
            if not isinstance(msg, dict):
                continue
            msg_id = msg.get("id", "")
            sender = msg.get("sender", "?")
            text = msg.get("text", "")
            photo_data = msg.get("photo", "")
            photo_mode = msg.get("photo_mode", "")
            is_edited = bool(msg.get("edited", False))
            ts = msg.get("timestamp", 0)
            jam = format_wib_time(ts)
            read_by = msg.get("read_by", [])
            if not isinstance(read_by, list):
                read_by = []
            others_read = [r for r in read_by if r != sender]
            is_mine = sender == current_user

            mode_tag = f"{photo_mode} • " if photo_data and photo_mode else ""
            edited_tag = "diedit • " if is_edited else ""

            if is_mine:
                centang = "✓✓ Dibaca" if others_read else "✓ Terkirim"
                foot_html = f'<div class="wa-foot"><span>{edited_tag}{mode_tag}{jam} WIB</span><span>{centang}</span></div>'
                body_html = f'<div class="wa-body">{text}</div>' if text else ""

                b_col, m_col = st.columns([9.2, 0.8])
                with b_col:
                    st.markdown(
                        f"""
                        <div class="wa-row-mine">
                            <div class="wa-bubble-mine">
                                {body_html}
                                {foot_html}
                            </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    if photo_data:
                        st.image(photo_data, use_container_width=True)
                with m_col:
                    if msg_id and st.button("⋮", key=f"dots_{msg_id}", help="Edit / Hapus"):
                        st.session_state.menu_msg_id = None if st.session_state.menu_msg_id == msg_id else msg_id
                        st.rerun()

                if msg_id and st.session_state.menu_msg_id == msg_id:
                    opt1, opt2, opt3 = st.columns([1.1, 1.2, 0.9])
                    with opt1:
                        if st.button("✏️ Edit", key=f"edit_btn_{msg_id}", use_container_width=True):
                            st.session_state.editing_msg_id = msg_id
                            st.session_state.menu_msg_id = None
                            st.rerun()
                    with opt2:
                        if st.button("🗑️ Hapus", key=f"del_btn_{msg_id}", use_container_width=True):
                            db_del, sha_del = load_db()
                            purge_expired_messages(db_del, now=int(time.time()))
                            db_del["messages"] = [
                                m for m in db_del.get("messages", [])
                                if not (isinstance(m, dict) and m.get("id") == msg_id and m.get("sender") == current_user)
                            ]
                            save_db(db_del, sha_del, f"delete msg {msg_id} by {current_user}")
                            if st.session_state.menu_msg_id == msg_id:
                                st.session_state.menu_msg_id = None
                            if st.session_state.editing_msg_id == msg_id:
                                st.session_state.editing_msg_id = None
                            st.rerun()
                    with opt3:
                        if st.button("✖", key=f"close_menu_{msg_id}", use_container_width=True):
                            st.session_state.menu_msg_id = None
                            st.rerun()

                if msg_id and st.session_state.editing_msg_id == msg_id:
                    with st.form(f"edit_form_{msg_id}", clear_on_submit=False):
                        teks_edit = st.text_input(
                            "Edit pesan",
                            value=text,
                            placeholder="Ubah pesan...",
                            label_visibility="collapsed",
                            key=f"edit_input_{msg_id}",
                        )
                        s_col, c_col = st.columns([1, 1])
                        with s_col:
                            do_save_edit = st.form_submit_button("Simpan", use_container_width=True)
                        with c_col:
                            do_cancel_edit = st.form_submit_button("Batal", use_container_width=True)

                    if do_save_edit:
                        teks_bersih = teks_edit.strip()
                        if teks_bersih or photo_data:
                            db_ed, sha_ed = load_db()
                            purge_expired_messages(db_ed, now=int(time.time()))
                            for m in db_ed.get("messages", []):
                                if isinstance(m, dict) and m.get("id") == msg_id and m.get("sender") == current_user:
                                    if m.get("text", "") != teks_bersih:
                                        m["text"] = teks_bersih
                                        m["edited"] = True
                                    break
                            save_db(db_ed, sha_ed, f"edit msg {msg_id} by {current_user}")
                        st.session_state.editing_msg_id = None
                        st.session_state.menu_msg_id = None
                        st.rerun()

                    if do_cancel_edit:
                        st.session_state.editing_msg_id = None
                        st.rerun()
            else:
                foot_html = f'<div class="wa-foot"><span>{edited_tag}{mode_tag}{jam} WIB</span></div>'
                body_html = f'<div class="wa-body">{text}</div>' if text else ""
                st.markdown(
                    f"""
                    <div class="wa-row-other">
                        <div class="wa-bubble-other">
                            <div class="wa-sender">{sender}</div>
                            {body_html}
                            {foot_html}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                if photo_data:
                    st.image(photo_data, use_container_width=True)

    st.markdown('<div id="chat-bottom-anchor"></div>', unsafe_allow_html=True)

scroll_chat_to_bottom(scroll_sig)

# --- 4. Baris Emoji Datar Ke Samping di HP ---
emojis = ["👍", "😂", "❤️", "🔥", "🙏", "😎", "😅", "🎉"]
st.markdown('<span id="emoji-bar-marker"></span>', unsafe_allow_html=True)
emoji_cols = st.columns(len(emojis))
for idx, em in enumerate(emojis):
    if emoji_cols[idx].button(em, key=f"emoji_{idx}"):
        st.session_state.draft_text = (st.session_state.draft_text + " " + em).strip()
        st.session_state.last_activity = int(time.time())
        st.rerun()

uploader_widget_key = f"uploader_foto_baru_{st.session_state.uploader_key}"

with st.form("send_chat_form", clear_on_submit=True):
    pesan_baru = st.text_input(
        "Tulis pesan",
        value=st.session_state.draft_text,
        placeholder="Ketik pesan lalu tekan Enter...",
        label_visibility="collapsed",
        key="input_pesan_baru",
    )
    foto_baru = st.file_uploader(
        "Foto (JPG, PNG, WEBP)",
        type=["jpg", "jpeg", "png", "webp"],
        label_visibility="collapsed",
        key=uploader_widget_key,
    )
    kualitas_foto = st.radio(
        "Kualitas foto",
        options=["Kompres", "HD"],
        horizontal=True,
        index=0,
        key="radio_kualitas_foto",
    )
    kirim = st.form_submit_button("Kirim", use_container_width=True)

has_draft_or_file = bool(st.session_state.draft_text.strip()) or (foto_baru is not None)
if st.button("✖ Batal", key="btn_cancel_draft", use_container_width=True):
    st.session_state.draft_text = ""
    st.session_state.uploader_key += 1
    st.session_state.last_activity = int(time.time())
    st.rerun()

if kirim:
    isi = pesan_baru.strip()
    photo_uri = None
    photo_err = None

    if foto_baru is not None:
        photo_uri, photo_err = prepare_photo_payload(foto_baru, kualitas_foto)

    if photo_err:
        st.error(photo_err)
    elif isi or photo_uri:
        db_latest, sha_latest = load_db()
        send_ts = int(time.time())
        purge_expired_messages(db_latest, now=send_ts)
        db_latest.setdefault("online_users", {})[current_user] = {
            "user": current_user,
            "last_seen": send_ts,
        }
        msgs_latest = db_latest.setdefault("messages", [])
        new_id = str(uuid.uuid4())[:8]
        new_msg = {
            "id": new_id,
            "sender": current_user,
            "text": isi,
            "timestamp": send_ts,
            "read_by": [current_user],
        }
        if photo_uri:
            new_msg["photo"] = photo_uri
            new_msg["photo_mode"] = kualitas_foto

        msgs_latest.append(new_msg)
        if save_db(db_latest, sha_latest, f"chat from {current_user}"):
            st.session_state.draft_text = ""
            st.session_state.uploader_key += 1
            st.session_state.last_activity = send_ts
            st.session_state.last_seen_msg_id = new_id
            st.session_state.new_msg_banner = None
            st.rerun()

pause_for_compose = (
    (st.session_state.editing_msg_id is not None)
    or (st.session_state.menu_msg_id is not None)
    or has_draft_or_file
)
if auto_refresh and not pause_for_compose:
    time.sleep(AUTO_REFRESH_SEC)
    st.rerun()
