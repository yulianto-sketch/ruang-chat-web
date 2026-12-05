import base64
import json
import mimetypes
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="Ruang Chat Teman", page_icon="💬", layout="centered")

# ==========================================
# ATUR KODE LOGIN & NAMA PENGGUNA DI SINI
# ==========================================
LOGIN_USERS = {
    "321": "Lian",
    "123": "Tamara",
}

ONLINE_TIMEOUT_SEC = 180
AUTO_REFRESH_SEC = 2
MESSAGE_TTL_SEC = 10 * 3600  # Auto delete setelah 10 jam berlalu
MAX_VISIBLE_CHATS = 10  # Hanya tampilkan 10 chat terakhir di kotak tampilan
MAX_PHOTO_BYTES = 1_500_000  # ~1.5 MB agar payload JSON tetap ringan

DEFAULT_DB = {
    "online_users": {},
    "messages": [],
}

# Opsional: aktif otomatis jika GITHUB_REPO & GITHUB_TOKEN diisi di Streamlit Secrets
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


@st.cache_resource
def get_memory_store() -> dict:
    return {
        "online_users": {},
        "messages": [],
    }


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
        return json.loads(json.dumps(store)), None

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
        return db, res.get("sha")

    return json.loads(json.dumps(DEFAULT_DB)), None


def save_db(db: dict, sha: str | None, commit_message: str) -> bool:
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
            if now - last_seen <= ONLINE_TIMEOUT_SEC:
                active.append(info.get("user", uname))
    return sorted(set(active))


def encode_uploaded_photo(uploaded_file) -> tuple[str | None, str | None]:
    raw_bytes = uploaded_file.getvalue()
    if not raw_bytes:
        return None, "File foto kosong."
    if len(raw_bytes) > MAX_PHOTO_BYTES:
        return None, "Ukuran foto terlalu besar (maksimal 1,5 MB)."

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


# --- Session State ---
if "user" not in st.session_state:
    st.session_state.user = None
if "login_code" not in st.session_state:
    st.session_state.login_code = None
if "draft_text" not in st.session_state:
    st.session_state.draft_text = ""

# --- 1. Halaman Login Kode Buatan Sendiri ---
if not st.session_state.user:
    st.title("🔐 Login Ruang Chat")
    st.caption("Masukkan kode login Anda untuk masuk.")

    with st.form("login_form"):
        kode_input = st.text_input("Kode Login", type="password", placeholder="Contoh: 321 atau 123").strip()
        masuk = st.form_submit_button("Masuk", use_container_width=True)

    if masuk:
        if not kode_input:
            st.error("Kode login tidak boleh kosong.")
        elif kode_input in LOGIN_USERS:
            nama_user = LOGIN_USERS[kode_input]
            db, sha = load_db()
            purge_expired_messages(db)
            db.setdefault("online_users", {})[nama_user] = {
                "user": nama_user,
                "last_seen": int(time.time()),
            }
            save_db(db, sha, f"login: {nama_user}")
            st.session_state.user = nama_user
            st.session_state.login_code = kode_input
            st.rerun()
        else:
            st.error("Kode login salah.")
    st.stop()

# --- 2. Ruang Chat Utama ---
current_user = st.session_state.user
db, sha = load_db()

now_ts = int(time.time())
db.setdefault("online_users", {})[current_user] = {
    "user": current_user,
    "last_seen": now_ts,
}

messages, expired_deleted = purge_expired_messages(db, now=now_ts)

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

if expired_deleted or read_updated:
    reason = "auto-delete >10h" if expired_deleted and not read_updated else f"read by {current_user}"
    save_db(db, sha, reason)
    db, sha = load_db()
    messages, _ = purge_expired_messages(db)

col_title, col_logout = st.columns([4, 1])
with col_title:
    st.subheader(f"💬 Ruang Chat — {current_user}")
    st.caption(f"Menampilkan {MAX_VISIBLE_CHATS} chat terakhir • Auto-delete 10 jam")
with col_logout:
    if st.button("Keluar"):
        db_now, sha_now = load_db()
        purge_expired_messages(db_now)
        db_now.get("online_users", {}).pop(current_user, None)
        save_db(db_now, sha_now, f"logout: {current_user}")
        st.session_state.user = None
        st.session_state.login_code = None
        st.session_state.draft_text = ""
        st.rerun()

# Deteksi siapa saja yang masuk / aktif
active_users = get_active_users(db)
if active_users:
    st.info("🟢 **Sedang masuk:** " + ", ".join(active_users))
else:
    st.caption("Belum ada pengguna lain yang terdeteksi masuk.")

col_ref, col_auto = st.columns([1, 2])
with col_ref:
    if st.button("🔄 Refresh"):
        st.rerun()
with col_auto:
    auto_refresh = st.checkbox(f"Auto-refresh tiap {AUTO_REFRESH_SEC} detik", value=True)

st.divider()

# --- 3. Daftar 10 Pesan Terakhir, Foto & Tanda Sudah Terbaca ---
visible_messages = messages[-MAX_VISIBLE_CHATS:]
last_msg_id = visible_messages[-1].get("id", "") if visible_messages else "empty"
scroll_sig = f"{len(visible_messages)}-{last_msg_id}"

chat_box = st.container(height=360)
with chat_box:
    if not visible_messages:
        st.caption("Belum ada pesan. Kirim pesan atau foto pertama di bawah.")
    else:
        for msg in visible_messages:
            if not isinstance(msg, dict):
                continue
            sender = msg.get("sender", "?")
            text = msg.get("text", "")
            photo_data = msg.get("photo", "")
            ts = msg.get("timestamp", 0)
            jam = time.strftime("%H:%M", time.localtime(ts)) if ts else ""
            read_by = msg.get("read_by", [])
            if not isinstance(read_by, list):
                read_by = []
            others_read = [r for r in read_by if r != sender]

            with st.chat_message("user" if sender == current_user else "assistant"):
                st.markdown(
                    f"**{sender}** <span style='color:gray;font-size:0.8em;'>{jam}</span>",
                    unsafe_allow_html=True,
                )
                if text:
                    st.write(text)
                if photo_data:
                    st.image(photo_data, use_container_width=True)
                if others_read:
                    st.caption(f"✓✓ Sudah terbaca oleh: {', '.join(others_read)}")
                elif sender == current_user:
                    st.caption("✓ Terkirim")

    st.markdown('<div id="chat-bottom-anchor"></div>', unsafe_allow_html=True)

scroll_chat_to_bottom(scroll_sig)

# --- 4. Emoji Sederhana + Upload Foto + Kotak Pengetikan (Enter = Send) ---
emojis = ["👍", "😂", "❤️", "🔥", "🙏", "😎", "😅", "🎉"]
emoji_cols = st.columns(len(emojis))
for idx, em in enumerate(emojis):
    if emoji_cols[idx].button(em, key=f"emoji_{em}"):
        st.session_state.draft_text = (st.session_state.draft_text + " " + em).strip()
        st.rerun()

with st.form("send_chat_form", clear_on_submit=True):
    pesan_baru = st.text_input(
        "Tulis pesan",
        value=st.session_state.draft_text,
        placeholder="Ketik pesan lalu tekan Enter atau Send...",
        label_visibility="collapsed",
    )
    foto_baru = st.file_uploader(
        "Kirim foto (JPG, PNG, WEBP)",
        type=["jpg", "jpeg", "png", "webp"],
        label_visibility="collapsed",
    )
    kirim = st.form_submit_button("Send", use_container_width=True)

if kirim:
    isi = pesan_baru.strip()
    photo_uri = None
    photo_err = None

    if foto_baru is not None:
        photo_uri, photo_err = encode_uploaded_photo(foto_baru)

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
        new_msg = {
            "id": str(uuid.uuid4())[:8],
            "sender": current_user,
            "text": isi,
            "timestamp": send_ts,
            "read_by": [current_user],
        }
        if photo_uri:
            new_msg["photo"] = photo_uri

        msgs_latest.append(new_msg)
        if save_db(db_latest, sha_latest, f"chat from {current_user}"):
            st.session_state.draft_text = ""
            st.rerun()

if auto_refresh:
    time.sleep(AUTO_REFRESH_SEC)
    st.rerun()
