import sqlite3
import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from PIL import Image
from pydantic import BaseModel, Field
from google import genai
from google.genai import types

# 1. 환경변수(.env) 로드 및 페이지 기본 설정
load_dotenv()
st.set_page_config(page_title="제로로(ZERORO) 찻집 재고관제", page_icon="🥮", layout="centered")

# 2. AI 응답 규격(Schema) 정의
class ReceiptItem(BaseModel):
    menu_name: str = Field(description="영수증에 적힌 품목명")
    raw_qty: int = Field(description="영수증에 찍힌 주문 수량")
    is_yakgwa: bool = Field(description="제로로의 '몬드 약쿠' 제품이면 True, 쌍화차 등 일반 찻집 메뉴면 False")
    sold_units: int = Field(description="몬드 약쿠인 경우 실제 판매된 '낱개' 총 수량 (1박스는 10개로 환산). 일반 메뉴면 raw_qty와 동일")

class ReceiptResult(BaseModel):
    items: list[ReceiptItem]

# 3. DB 헬퍼 함수들
def get_connection():
    return sqlite3.connect("zeroro.db")

def get_cafe_list():
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT cafe_name FROM yakgwa_stock")
    cafes = [row[0] for row in cur.fetchall()]
    conn.close()
    return cafes

def get_stock_info(cafe_name: str):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT product_name, current_qty, box_unit, reorder_threshold, expiry_note
        FROM yakgwa_stock WHERE cafe_name = ?
    """, (cafe_name,))
    row = cur.fetchone()
    conn.close()
    return row

def apply_sales_to_db(cafe_name: str, items: list[ReceiptItem]):
    conn = get_connection()
    cur = conn.cursor()
    total_yakgwa_sold = 0

    for item in items:
        cur.execute("""
            INSERT INTO sales_log (cafe_name, item_name, sold_units, is_yakgwa)
            VALUES (?, ?, ?, ?)
        """, (cafe_name, item.menu_name, item.sold_units, item.is_yakgwa))
        if item.is_yakgwa:
            total_yakgwa_sold += item.sold_units

    if total_yakgwa_sold > 0:
        cur.execute("""
            UPDATE yakgwa_stock
            SET current_qty = MAX(0, current_qty - ?)
            WHERE cafe_name = ?
        """, (total_yakgwa_sold, cafe_name))

    conn.commit()
    conn.close()
    return total_yakgwa_sold

def restock_box(cafe_name: str, boxes: int = 1):
    conn = get_connection()
    cur = conn.cursor()
    cur.execute("""
        UPDATE yakgwa_stock
        SET current_qty = current_qty + (box_unit * ?)
        WHERE cafe_name = ?
    """, (boxes, cafe_name))
    conn.commit()
    conn.close()

# 4. Gemini Vision 영수증 분석 함수 (모델 자동 탐색 및 에러 상세 표시)
def analyze_receipt_image(image: Image.Image) -> ReceiptResult:
    client = genai.Client()
    prompt = """
    당신은 정읍 쌍화차 거리 찻집의 영수증을 분석하는 재고 관리 AI입니다.
    첨부된 영수증 이미지에서 판매된 모든 품목과 수량을 추출하세요.

    [규칙]
    1. 관리 대상 제품은 '몬드 약쿠'(또는 몬드약과, 약쿠)입니다.
    2. 몬드 약쿠가 '박스' 단위로 팔렸다면 1박스 = 10개로 계산해 sold_units에 넣으세요.
    3. 쌍화차 등 찻집 자체 메뉴는 is_yakgwa를 False로 표시하세요.
    """
    # 1순위: 현재 계정에서 작동 확인된 모델
    models_to_try = ["gemini-3.5-flash-lite"]

    # 예비용: 현재 API 키에서 실제 지원하는 flash 모델 목록 자동 추가
    try:
        for m in client.models.list():
            name = getattr(m, "name", "")
            if "flash" in name.lower() and "tts" not in name.lower() and "image" not in name.lower():
                if name not in models_to_try and name.replace("models/", "") not in models_to_try:
                    models_to_try.append(name)
    except Exception:
        pass

    errors = []
    for model_name in models_to_try:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=[image, prompt],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=ReceiptResult,
                    temperature=0.0,
                ),
            )
            return ReceiptResult.model_validate_json(response.text)
        except Exception as e:
            errors.append(f"[{model_name}] {e}")
            continue

    raise RuntimeError("AI 분석 실패 상세:\n" + "\n".join(errors))

# ================= 화면 UI 구성 =================
st.title("🥮 제로로(ZERORO) B2B 재고·발주 관제")
st.caption("정읍 쌍화차 거리 입점 찻집 맞춤형 AI 영수증 인식 & 자동 재발주 시스템")

cafes = get_cafe_list()
selected_cafe = st.selectbox("🏪 관리할 입점 찻집 선택", cafes)

stock_info = get_stock_info(selected_cafe)
if stock_info:
    product_name, current_qty, box_unit, threshold, expiry_note = stock_info
    boxes = current_qty // box_unit
    pieces = current_qty % box_unit

    st.divider()
    col1, col2 = st.columns([2, 1])
    with col1:
        st.subheader(f"📦 {product_name}")
        st.metric(
            label="현재 보유 재고 (1박스 = 10개)",
            value=f"총 {current_qty}개",
            delta=f"{boxes}박스 + {pieces}개 ({expiry_note})",
            delta_color="off"
        )
    with col2:
        st.write("")
        st.write("")
        if current_qty < threshold:
            st.error(f"🚨 재고 부족!\n({threshold}개 미만)")
            if st.button("🚚 1박스(10개) 즉시 입고", use_container_width=True, type="primary"):
                restock_box(selected_cafe, 1)
                st.toast("✅ 제로로 공방에서 1박스(10개) 입고 처리되었습니다!")
                st.rerun()
        else:
            st.success("✅ 재고 여유 충분")
            if st.button("➕ 1박스 추가 입고", use_container_width=True):
                restock_box(selected_cafe, 1)
                st.rerun()

st.divider()

# 탭 구성: 영수증 인식 vs 판매 내역 장부
tab1, tab2 = st.tabs(["📸 영수증 AI 판독 및 재고 차감", "📊 판매 이력 장부"])

with tab1:
    st.info("💡 찻집 사장님이 마감 후 영수증을 촬영하거나 사진을 올리면 AI가 '몬드 약쿠' 판매량만 자동 차감합니다.")
    
    # 입력 방식 선택 (카메라 직접 촬영 vs 갤러리/파일 업로드)
    input_method = st.radio(
        "영수증 입력 방식 선택",
        ["📸 카메라로 직접 촬영 (현장용)", "📁 이미지 파일 업로드 (테스트용)"],
        horizontal=True
    )

    receipt_source = None
    if input_method == "📸 카메라로 직접 촬영 (현장용)":
        receipt_source = st.camera_input("영수증이 잘 보이도록 사각형 안에 맞추고 촬영 버튼을 누르세요")
    else:
        receipt_source = st.file_uploader("영수증 이미지 업로드 (PNG, JPG)", type=["png", "jpg", "jpeg"])

    if receipt_source is not None:
        image = Image.open(receipt_source)
        # 파일 업로드일 때만 미리보기 이미지 출력 (카메라는 찍힌 화면이 이미 표시됨)
        if input_method == "📁 이미지 파일 업로드 (테스트용)":
            st.image(image, caption="업로드된 영수증", width=300)

        if st.button("🤖 AI 영수증 분석 및 재고 반영하기", type="primary"):
            with st.spinner("Gemini AI가 영수증 품목과 박스/낱개 단위를 판독 중입니다..."):
                try:
                    result = analyze_receipt_image(image)
                    sold_count = apply_sales_to_db(selected_cafe, result.items)
                    st.session_state["last_result"] = result.items
                    st.session_state["last_sold"] = sold_count
                    st.rerun()
                except Exception as e:
                    st.error(str(e))

    # 직전 분석 결과 보여주기
    if "last_result" in st.session_state:
        st.success(f"🎉 처리 완료! 몬드 약쿠 총 **{st.session_state['last_sold']}개**가 재고에서 차감되었습니다.")
        for item in st.session_state["last_result"]:
            badge = "✅ 차감 대상" if item.is_yakgwa else "➖ 일반 메뉴"
            st.write(f"- **{item.menu_name}** : 주문 {item.raw_qty}건 → 환산 **{item.sold_units}개** ({badge})")

with tab2:
    conn = get_connection()
    df = pd.read_sql_query("""
        SELECT created_at AS '판매시각', item_name AS '품목명', sold_units AS '환산수량(개)',
               CASE WHEN is_yakgwa = 1 THEN '몬드 약쿠' ELSE '찻집 메뉴' END AS '구분'
        FROM sales_log
        WHERE cafe_name = ?
        ORDER BY id DESC
    """, conn, params=(selected_cafe,))
    conn.close()

    if df.empty:
        st.write("아직 기록된 판매 내역이 없습니다.")
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)