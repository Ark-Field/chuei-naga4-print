import io
import os
from datetime import datetime
from pathlib import Path

import pandas as pd
import requests
import streamlit as st
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

st.set_page_config(
    page_title="封筒 宛名印刷（DB連携）",
    layout="wide",
)

# 封筒サイズ別の設定定義（縦使い・横書き）
ENVELOPE_CONFIGS = {
    "長4封筒（90×205mm）": {
        "code": "choke4",
        "short_name": "長4封筒",
        "width_mm": 90.0,
        "height_mm": 205.0,
        "margin_x_mm": 8.0,
        "top_offset_mm": 58.0,
        "zip_max_pt": 11.0,
        "zip_min_pt": 8.5,
        "zip_gap_mm": 8.0,
        "addr_pt": 9.5,
        "addr_line_gap_mm": 4.6,
        "addr_to_name_gap_mm": 6.0,
        "name_max_pt": 13.0,
        "name_min_pt": 8.5,
    },
    "長3封筒（120×235mm）": {
        "code": "choke3",
        "short_name": "長3封筒",
        "width_mm": 120.0,
        "height_mm": 235.0,
        "margin_x_mm": 12.0,
        "top_offset_mm": 68.0,
        "zip_max_pt": 12.5,
        "zip_min_pt": 9.5,
        "zip_gap_mm": 9.5,
        "addr_pt": 11.0,
        "addr_line_gap_mm": 5.4,
        "addr_to_name_gap_mm": 8.0,
        "name_max_pt": 15.5,
        "name_min_pt": 10.0,
    },
}

FONT_NAME = "NotoSansJP-Bold"
HONORIFIC = "御中"
APP_ID = 4


@st.cache_resource
def load_font() -> str:
    candidates = [
        Path("NotoSansJP-Bold.ttf"),
        Path(os.environ.get("SystemRoot", "C:\\Windows")) / "Fonts" / "NotoSansJP-Bold.ttf",
    ]
    for p in candidates:
        if p.exists():
            pdfmetrics.registerFont(TTFont(FONT_NAME, str(p)))
            return FONT_NAME
    raise FileNotFoundError(
        "NotoSansJP-Bold.ttf が見つかりません。app.py と同じフォルダに配置してください。"
    )


def get_pocket_config() -> tuple[str, str, float, float]:
    pocket_sec = st.secrets.get("pocket", {})
    env_sec = st.secrets.get("envelope", {})
    api_key = str(pocket_sec.get("api_key", "")).strip()
    base_url = str(pocket_sec.get("base_url", "https://app070.at-pocket.com/arkf05_bb")).strip().rstrip("/")
    offset_x = float(env_sec.get("offset_x_mm", 0.0))
    offset_y = float(env_sec.get("offset_y_mm", 0.0))
    return api_key, base_url, offset_x, offset_y


def clean_val(val) -> str:
    if val is None or isinstance(val, (list, dict)):
        return ""
    s = str(val).strip()
    return "" if s.lower() in ["none", "nan", "nat", "null"] else s


@st.cache_data(ttl=60, show_spinner=False)
def fetch_customers(base_url: str, api_key: str) -> list[dict]:
    if not api_key:
        raise ValueError("Streamlit Secrets の [pocket] api_key を設定してください。")

    url = f"{base_url}/api/apps/{APP_ID}/records"
    headers = {
        "X-At-Pocket-API-Key": api_key,
        "Accept": "application/json",
    }
    res = requests.get(url, headers=headers, timeout=20)
    res.raise_for_status()
    result = res.json()
    raw_items = result.get("records", result.get("Data", result.get("Records", [])))

    customers = []
    for item in raw_items or []:
        if not isinstance(item, dict):
            continue
        rec_body = item.get("record", {})
        if not isinstance(rec_body, dict):
            rec_body = {}
        merged = {**item, **rec_body}

        customers.append({
            "得意先正式名称": clean_val(merged.get("field-3", "")),
            "郵便番号": clean_val(merged.get("field-6", "")),
            "都道府県": clean_val(merged.get("field-5", "")),
            "住所1_1": clean_val(merged.get("field-7", "")),
            "住所1_2": clean_val(merged.get("field-8", "")),
        })
    return customers


def fit_font_size(text: str, font_name: str, max_width: float, max_size: float, min_size: float) -> float:
    size = max_size
    while size > min_size:
        if pdfmetrics.stringWidth(text, font_name, size) <= max_width:
            return size
        size -= 0.5
    return min_size


def wrap_by_width(text: str, font_name: str, font_size: float, max_width: float) -> list[str]:
    if not text:
        return []
    lines = []
    current = ""
    for ch in text:
        if pdfmetrics.stringWidth(current + ch, font_name, font_size) <= max_width:
            current += ch
        else:
            lines.append(current)
            current = ch
    if current:
        lines.append(current)
    return lines


def draw_single_page(
    c: canvas.Canvas,
    customer: dict,
    font_name: str,
    env_cfg: dict,
    offset_x: float,
    offset_y: float,
):
    page_w = env_cfg["width_mm"] * mm
    page_h = env_cfg["height_mm"] * mm
    margin_x = env_cfg["margin_x_mm"] * mm
    printable_w = page_w - (margin_x * 2)

    x_left = margin_x + (offset_x * mm)
    y = page_h - (env_cfg["top_offset_mm"] * mm) + (offset_y * mm)

    zip_val = customer.get("郵便番号", "")
    pref = customer.get("都道府県", "")
    addr1 = customer.get("住所1_1", "")
    addr2 = customer.get("住所1_2", "")
    name_val = customer.get("得意先正式名称", "")

    # 1. 郵便番号（field-6）
    if zip_val:
        zip_text = f"〒{zip_val}"
        zip_size = fit_font_size(
            zip_text,
            font_name,
            printable_w,
            max_size=env_cfg["zip_max_pt"],
            min_size=env_cfg["zip_min_pt"],
        )
        c.setFont(font_name, zip_size)
        c.drawString(x_left, y, zip_text)
        y -= env_cfg["zip_gap_mm"] * mm

    # 2. 住所（field-5 + field-7、および field-8）
    main_addr = f"{pref}{addr1}"
    addr_font_size = env_cfg["addr_pt"]
    c.setFont(font_name, addr_font_size)

    for raw_line in [main_addr, addr2]:
        for line in wrap_by_width(raw_line, font_name, addr_font_size, printable_w):
            c.drawString(x_left, y, line)
            y -= env_cfg["addr_line_gap_mm"] * mm

    y -= env_cfg["addr_to_name_gap_mm"] * mm

    # 3. 宛名（field-3 ＋ 御中）
    if name_val:
        recipient = f"{name_val} {HONORIFIC}"
        rec_size = fit_font_size(
            recipient,
            font_name,
            printable_w,
            max_size=env_cfg["name_max_pt"],
            min_size=env_cfg["name_min_pt"],
        )
        c.setFont(font_name, rec_size)
        for line in wrap_by_width(recipient, font_name, rec_size, printable_w):
            c.drawString(x_left, y, line)
            y -= (rec_size * 0.52) * mm


def build_merged_pdf_bytes(
    customers: list[dict],
    font_name: str,
    env_cfg: dict,
    offset_x: float,
    offset_y: float,
) -> bytes:
    page_w = env_cfg["width_mm"] * mm
    page_h = env_cfg["height_mm"] * mm
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))
    for cust in customers:
        draw_single_page(c, cust, font_name, env_cfg, offset_x, offset_y)
        c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()


st.title("✉️ 封筒 宛名印刷（DB連携）")

# 封筒サイズの選択UI
selected_env_label = st.radio(
    "📄 封筒サイズを選択",
    options=list(ENVELOPE_CONFIGS.keys()),
    horizontal=True,
)
env_cfg = ENVELOPE_CONFIGS[selected_env_label]

st.caption(
    f"用紙：{selected_env_label}・縦使い・横書き ／ 敬称：{HONORIFIC} ／ フォント：{FONT_NAME} ／ "
    f"印字開始：上端から{int(env_cfg['top_offset_mm'])}mm（左右余白{int(env_cfg['margin_x_mm'])}mm）"
)

try:
    font_name = load_font()
    api_key, base_url, offset_x, offset_y = get_pocket_config()
except Exception as e:
    st.error(f"初期設定エラー: {e}")
    st.stop()

col_reload, col_search = st.columns([1, 3])
with col_reload:
    if st.button("🔄 顧客一覧を再取得", use_container_width=True):
        fetch_customers.clear()
        st.rerun()
with col_search:
    keyword = st.text_input("🔍 得意先名・住所・郵便番号で絞り込み", placeholder="")

try:
    all_customers = fetch_customers(base_url, api_key)
except Exception as e:
    st.error(f"＠pocket APIからの取得に失敗しました: {e}")
    st.stop()

kw_lower = keyword.strip().lower()
filtered = []
for idx, c in enumerate(all_customers):
    full_addr = f"{c['都道府県']}{c['住所1_1']} {c['住所1_2']}".strip()
    if (
        not kw_lower
        or kw_lower in c["得意先正式名称"].lower()
        or kw_lower in full_addr.lower()
        or kw_lower in c["郵便番号"].lower()
    ):
        filtered.append({
            "選択": False,
            "_idx": idx,
            "得意先正式名称": c["得意先正式名称"],
            "郵便番号": c["郵便番号"],
            "住所": full_addr,
        })

if not filtered:
    st.info("該当する顧客データがありません。")
    st.stop()

table_df = pd.DataFrame(filtered)
edited_df = st.data_editor(
    table_df[["選択", "得意先正式名称", "郵便番号", "住所"]],
    hide_index=True,
    use_container_width=True,
    column_config={
        "選択": st.column_config.CheckboxColumn("印刷", default=False),
        "得意先正式名称": st.column_config.TextColumn("得意先正式名称", disabled=True),
        "郵便番号": st.column_config.TextColumn("郵便番号", disabled=True),
        "住所": st.column_config.TextColumn("住所", disabled=True),
    },
)

selected_indices = edited_df.index[edited_df["選択"] == True].tolist()
selected_customers = [all_customers[filtered[i]["_idx"]] for i in selected_indices]

st.write(f"選択中：**{len(selected_customers)} 件**")

if selected_customers:
    pdf_bytes = build_merged_pdf_bytes(selected_customers, font_name, env_cfg, offset_x, offset_y)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    prefix = env_cfg["code"]
    fname = (
        f"{prefix}_{selected_customers[0]['得意先正式名称'] or 'atena'}_{stamp}.pdf"
        if len(selected_customers) == 1
        else f"{prefix}_{len(selected_customers)}件まとめ_{stamp}.pdf"
    )
    st.download_button(
        label=f"📥 {env_cfg['short_name']}PDFをダウンロード（{len(selected_customers)}件）",
        data=pdf_bytes,
        file_name=fname,
        mime="application/pdf",
        type="primary",
    )