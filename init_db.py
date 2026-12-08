import sqlite3

def init_database():
    conn = sqlite3.connect("zeroro.db")
    cur = conn.cursor()

    # 기존 테이블 초기화
    cur.execute("DROP TABLE IF EXISTS sales_log")
    cur.execute("DROP TABLE IF EXISTS yakgwa_stock")

    # 1. 카페별 몬드 약쿠 재고 테이블
    # (cafe_name, product_name) 두 개를 합쳐서 고유 키(PRIMARY KEY)로 지정!
    cur.execute("""
    CREATE TABLE yakgwa_stock (
        cafe_name TEXT NOT NULL,            -- 입점 카페명 (예: 정읍 차사랑 찻집)
        product_name TEXT NOT NULL,         -- 제품명 (몬드 약쿠)
        current_qty INTEGER NOT NULL,       -- 현재 남은 낱개 수량
        box_unit INTEGER NOT NULL,          -- 1박스당 개수 (10개)
        reorder_threshold INTEGER NOT NULL, -- 발주 알림 기준 (10개 = 1박스 미만)
        expiry_note TEXT,                   -- 소비기한 안내
        PRIMARY KEY (cafe_name, product_name)
    )
    """)

    # 2. 카페별 영수증 판매 기록 테이블
    cur.execute("""
    CREATE TABLE sales_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        cafe_name TEXT NOT NULL,            -- 어느 카페에서 팔렸는지 기록
        item_name TEXT NOT NULL,            -- 영수증에 찍힌 메뉴명
        sold_units INTEGER NOT NULL,        -- 낱개로 환산된 실제 판매 개수
        is_yakgwa BOOLEAN NOT NULL,         -- 몬드 약쿠 여부 (1: 재고차감 대상, 0: 일반 메뉴)
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # 시연용 초기 데이터: 카페 2곳 세팅
    # 차사랑 찻집은 12개(1박스+2개)로 세팅 -> 영수증에서 3개 팔리면 9개(1박스 미만)가 되어 즉시 발주 알림!
    initial_stocks = [
        ("정읍 차사랑 찻집", "몬드 약쿠 (3-ZERO)", 12, 10, 10, "소비기한 2주 (25℃ 이하 보관)"),
        ("쌍화샘 찻집", "몬드 약쿠 (3-ZERO)", 25, 10, 10, "소비기한 2주 (25℃ 이하 보관)"),
    ]
    cur.executemany("""
    INSERT INTO yakgwa_stock (cafe_name, product_name, current_qty, box_unit, reorder_threshold, expiry_note)
    VALUES (?, ?, ?, ?, ?, ?)
    """, initial_stocks)

    conn.commit()
    conn.close()
    print("✅ 카페별 몬드 약쿠 DB 세팅 완료! (차사랑: 12개, 쌍화샘: 25개)")

if __name__ == "__main__":
    init_database()