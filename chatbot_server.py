import time
import asyncio
from fastapi import FastAPI
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from google import genai
from google.genai import types

# 1. 환경변수(.env) 로드 및 FastAPI 앱 생성
load_dotenv()
app = FastAPI(title="제로로(ZERORO) 카카오톡 고객센터 AI 서버")

# Gemini 클라이언트 1회 생성 (구글 최소 10초 deadline 제한 충돌 방지를 위해 기본 설정 사용)
client = genai.Client()

# 사용자별 마지막 대화 시각 저장 (첫 인사 여부 판별용)
user_last_seen: dict[str, float] = {}
SESSION_TIMEOUT = 1800  # 30분(1800초) 동안 대화가 없으면 새 대화로 간주해 다시 인사

# 2. 카카오톡 요청 규격 정의
class KakaoUser(BaseModel):
    id: str = Field(default="test_user_01", description="카카오톡 사용자 고유 ID")
    model_config = {"extra": "allow"}

class KakaoUserRequest(BaseModel):
    utterance: str = Field(
        default="당뇨가 있는데 먹어도 괜찮나요? 가격도 알려주세요.",
        description="고객이 카카오톡에 입력한 질문"
    )
    user: KakaoUser = Field(default_factory=KakaoUser)
    model_config = {"extra": "allow"}

class KakaoWebhookPayload(BaseModel):
    userRequest: KakaoUserRequest
    model_config = {"extra": "allow"}

# 3. 제로로(ZERORO) 공식 지식 베이스 (System Prompt)
ZERORO_KNOWLEDGE = """
당신은 건강한 전통 디저트 브랜드 '제로로(ZERORO)'의 친절하고 전문적인 카카오톡 고객센터 AI 상담원입니다.
아래 제공된 공식 정보만을 바탕으로 일반 소비자 및 찻집 사장님의 질문에 간결하고 따뜻하게 답변하세요.

[회사 및 브랜드 소개]
- 브랜드명: 제로로(ZERORO) / 슬로건: "함께 먹는 식탁에서 누구도 망설이지 않게"
- 대표 제품: 몬드(MOND) 약쿠 (아몬드 + 정읍사의 '달'을 의미하는 3-ZERO 건강 약과쿠키)
- 지역 상생 모델: 전북 정읍 공방(떡봉이야기)에서 신선 제조하고, 정읍 쌍화차 거리 찻집과 협업해 유통합니다.

[제품 핵심 특징: 3-ZERO 설계]
1. 밀가루 ZERO: 밀가루 대신 고소한 아몬드가루(찹쌀·멥쌀가루 배합) 사용
2. 설탕 ZERO: 설탕 대신 대체감미료로 집청하여 단맛 구현
3. 튀김 ZERO: 기름에 튀기지 않고 오븐에 구워 담백하고 손에 기름이 묻지 않음

[섭취 및 보관 안내]
- 혈당 관리나 당뇨로 단 디저트를 망설이는 분들도 부담을 줄여 즐길 수 있도록 설계했습니다.
  (주의: 의약품이 아닌 일반 식품이므로 치료·예방 효능을 단정하지 말고, 개인 상태에 맞춰 적정량 섭취하도록 안내하세요.)
- 소비기한: 제조일로부터 2주 (25℃ 이하 서늘한 곳 보관)

[가격 및 구매·입점 안내]
1. 정읍 쌍화차 거리 입점 찻집(현장 구매): 낱개 1,800원 / 1박스(10개입) 15,000원
2. 온라인 선물세트(추후 오픈 예정): 1세트 19,900원
3. B2B 카페·찻집 납품 문의: 정읍 쌍화차 거리 및 인근 카페 입점 시 전용 'AI 영수증 재고·발주 관리 시스템'을 무상 지원합니다. 입점 상담은 담당자 연결을 안내해 주세요.

[답변 규칙]
- 카카오톡 채팅창에서 읽기 편하도록 3~5줄 이내로 핵심만 깔끔하게 답변하세요.
- 매번 자기소개나 인사말을 반복하지 마세요. 사용자 메시지에 함께 전달되는 [대화 상태] 지시를 반드시 따르세요.
- 제공된 정보에 없는 내용이나 확정되지 않은 출시 일정은 지어내지 말고 담당자 확인 후 안내해 드리겠다고 답하세요.
"""

def ask_zeroro_ai(user_message: str, is_first_message: bool) -> str:
    if is_first_message:
        prompt = f"[대화 상태: 첫 인사 필요 — 한 줄로 가볍게 인사한 뒤 답변하세요]\n고객 질문: {user_message}"
    else:
        prompt = f"[대화 상태: 이어지는 대화 — '안녕하세요' 같은 인사말이나 브랜드 소개를 절대 쓰지 말고 바로 질문의 핵심 답변부터 시작하세요]\n고객 질문: {user_message}"

    try:
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=ZERORO_KNOWLEDGE,
                temperature=0.3,
                max_output_tokens=200,
            ),
        )
        return response.text.strip()
    except Exception as e:
        print(f"❌ Gemini 오류: {e}", flush=True)
        return "죄송합니다. 잠시 후 다시 말씀해 주세요! 😊"

# 4. 서버 상태 확인용 경로
@app.get("/")
def health_check():
    return {"status": "ok", "service": "ZERORO KakaoTalk AI Chatbot"}

# 5. 카카오 i 오픈빌더 스킬(Skill) 전용 엔드포인트
@app.post("/kakao/chat")
async def kakao_chatbot_webhook(payload: KakaoWebhookPayload):
    user_utterance = payload.userRequest.utterance.strip()
    user_id = payload.userRequest.user.id
    now = time.time()

    # 첫 메시지인지(또는 30분 이상 지났는지) 판별
    last_time = user_last_seen.get(user_id)
    is_first = (last_time is None) or ((now - last_time) > SESSION_TIMEOUT)
    user_last_seen[user_id] = now

    if not user_utterance:
        reply_text = "안녕하세요! 건강한 3-ZERO 디저트 '제로로(ZERORO)'입니다. 무엇을 도와드릴까요?"
    else:
        try:
            # 카카오 5초 타임아웃 전에 우리 서버가 4.2초에서 먼저 안전하게 끊어줌
            reply_text = await asyncio.wait_for(
                asyncio.to_thread(ask_zeroro_ai, user_utterance, is_first),
                timeout=4.2
            )
        except asyncio.TimeoutError:
            print("⚠️ 4.2초 초과로 안전 안내 메시지 반환", flush=True)
            reply_text = "현재 문의가 많아 답변이 조금 지연되고 있어요. 5초 뒤에 한 번만 다시 말씀해 주시겠어요? 😊"

    return {
        "version": "2.0",
        "template": {
            "outputs": [
                {
                    "simpleText": {
                        "text": reply_text
                    }
                }
            ]
        }
    }