import sqlite3
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field
from google import genai
from google.genai import types

# 1. .env 파일에서 GEMINI_API_KEY 불러오기
load_dotenv()

# 2. AI 응답 데이터 규격(Schema) 정의
class ReceiptItem(BaseModel):
    menu_name: str = Field(description="영수증에 적힌 품목명")
    raw_qty: int = Field(description="영수증에 찍힌 주문 수량")
    is_yakgwa: bool = Field(description="제로로의 '몬드 약쿠' 제품이면 True, 쌍화차 등 일반 찻집 메뉴면 False")
    sold_units: int = Field(description="몬드 약쿠인 경우 실제 판매된 '낱개' 총 수량 (1박스는 10개로 환산). 일반 메뉴면 raw_qty와 동일")

class ReceiptResult(BaseModel):
    items: list[ReceiptItem]

# 3. 테스트용 영수증 이미지 자동 생성 함수
def create_sample_receipt(filename="sample_receipt.png"):
    img = Image.new("RGB", (420, 440), color="white")
    draw = ImageDraw.Draw(img)
    
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/malgun.ttf", 20)
    except:
        font = ImageFont.load_default()

    # 시연 시나리오: 차사랑 찻집 초기 재고 12개 -> 3개 판매 시 9개(1박스 미만)가 되어 발주 알림 발생!
    receipt_text = (
        "   [정읍 차사랑 찻집 영수증]   \n"
        "==============================\n"
        "품목명            수량    금액\n"
        "------------------------------\n"
        "전통 쌍화차         2   14,000\n"
        "몬드 약쿠(낱개)     3    5,400\n"
        "==============================\n"
        "합계 금액               19,400\n"
    )
    draw.text((25, 40), receipt_text, fill="black", font=font)
    img.save(filename)
    print(f"🧾 테스트용 영수증 생성 완료: {filename}")
    return filename

# 4. Gemini AI 영수증 분석 + DB 재고 업데이트 함수
def process_receipt(cafe_name: str, image_path: str):
    client = genai.Client()
    image = Image.open(image_path)

    prompt = """
    당신은 정읍 쌍화차 거리 찻집의 영수증을 분석하는 재고 관리 AI입니다.
    첨부된 영수증 이미지에서 판매된 모든 품목과 수량을 추출하세요.

    [규칙]
    1. 관리 대상 제품은 '몬드 약쿠'(또는 몬드약과, 약쿠)입니다.
    2. 몬드 약쿠가 '박스' 단위로 팔렸다면 1박스 = 10개로 계산해 sold_units에 넣으세요.
    3. 쌍화차 등 찻집 자체 메뉴는 is_yakgwa를 False로 표시하세요.
    """

    print(f"\n🤖 [{cafe_name}] 영수증을 AI가 분석하고 있습니다...")
   
    # 1순위 모델이 혼잡(503)하면 자동으로 2순위 모델로 전환
    models_to_try = ["gemini-2.5-flash", "gemini-2.5-flash-lite"]
    response = None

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
            print(f"✅ 사용된 모델: {model_name}")
            break
        except Exception as e:
            print(f"⚠️ {model_name} 응답 지연 ({e}) -> 예비 모델로 재시도합니다...")

    if response is None:
        print("❌ 모든 모델이 현재 혼잡합니다. 잠시 후 다시 시도해 주세요.")
        return

    result = ReceiptResult.model_validate_json(response.text)

    # DB 연결 및 판매 내역 반영
    conn = sqlite3.connect("zeroro.db")
    cur = conn.cursor()

    total_yakgwa_sold = 0
    print("\n📊 [영수증 판독 결과]")
    for item in result.items:
        tag = "✅ 재고차감 대상" if item.is_yakgwa else "➖ 일반 메뉴(매출 참고용)"
        print(f"- {item.menu_name} | 주문: {item.raw_qty} | 환산 낱개: {item.sold_units}개 ({tag})")

        # 모든 품목을 판매 로그(sales_log)에 기록
        cur.execute("""
        INSERT INTO sales_log (cafe_name, item_name, sold_units, is_yakgwa)
        VALUES (?, ?, ?, ?)
        """, (cafe_name, item.menu_name, item.sold_units, item.is_yakgwa))

        if item.is_yakgwa:
            total_yakgwa_sold += item.sold_units

    # 해당 카페의 몬드 약쿠 재고 차감
    if total_yakgwa_sold > 0:
        cur.execute("""
        UPDATE yakgwa_stock
        SET current_qty = current_qty - ?
        WHERE cafe_name = ?
        """, (total_yakgwa_sold, cafe_name))

    conn.commit()

    # 차감 후 현재 재고 조회 및 발주 알림 체크
    cur.execute("""
    SELECT current_qty, box_unit, reorder_threshold
    FROM yakgwa_stock
    WHERE cafe_name = ?
    """, (cafe_name,))
    row = cur.fetchone()
    conn.close()

    if row:
        current_qty, box_unit, threshold = row
        boxes = current_qty // box_unit
        pieces = current_qty % box_unit
        print(f"\n📦 [{cafe_name}] 업데이트된 몬드 약쿠 재고: 총 {current_qty}개 ({boxes}박스 {pieces}개)")

        if current_qty < threshold:
            print(f"🚨 [자동 발주 알림] 재고가 1박스({threshold}개) 미만입니다! 제로로 공방에 추가 발주가 필요합니다.")
        else:
            print("✅ 재고 여유가 충분합니다.")

if __name__ == "__main__":
    sample_file = create_sample_receipt()
    process_receipt("정읍 차사랑 찻집", sample_file)