"""
[단독 통합 버전 - 응답 속도 최적화] YOLOv8(ai_plant.pt) + Gemini VLM/LLM + Hands-Free 음성 대화 (아두이노 제외)
우선순위:
  1순위) 음성 대화 (상시 대기 -> 감지 후 최대 8초 청취, 이미지+텍스트 전송, STT~응답 중 YOLO 보류)
  2순위) YOLO 감지 (Grab, Release 필터 + 연속 프레임 확인 + 쿨타임, 텍스트만 전송으로 속도 최적화)
최적화 반영 사항:
- 제스처 감지 시 이미지 제외, 텍스트만 전송
- PAUSE_SEC = 0.8초 단축 (말 끝난 뒤 STT 진입 대기 단축)
- SYSTEM_PROMPT 대사 길이 20자 이내로 단축 (생성 및 TTS 재생 시간 단축)
- 마이크를 닫지 않고 유지하며 대기 + is_busy 폴링 0.05초 + 에코 방지 쿨다운 0.15초

사전 설치: pip install ultralytics google-genai opencv-python pillow SpeechRecognition pyaudio gTTS pygame
"""

# ================= 표준 및 외부 라이브러리 임포트 =================
import os
import json
import time
import threading
from datetime import datetime

# OpenMP 중복 로드/충돌 경고 방지
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

import cv2
from PIL import Image
import speech_recognition as sr
from gtts import gTTS
import pygame
from ultralytics import YOLO
from google import genai
from google.genai import types

# ================= 설정 구역 (환경에 맞게 수정) =================
CAM_INDEX = 0  # 내장 카메라: 0, 외장 USB 웹캠: 1(또는 해당 번호)
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

YOLO_MODEL_PATH = "ai_plant.pt"
TARGET_CLASSES = {"Grab", "Release"}

# 감지된 제스처별로 Gemini에게 전달할 상황 설명 (원하는 의미로 수정 가능)
EVENT_MAP = {
    "Grab": "주인이 손을 움켜쥐는(Grab) 동작을 했어! 주인에게 인사하거나 귀엽게 반응해줘.",
    "Release": "주인이 손을 활짝 펴는(Release) 동작을 했어! 기분 좋고 고맙다고 애교 있게 반응해줘.",
}

YOLO_CONF = 0.5               # 감지 신뢰도 기준 (잘 안 잡히면 0.35~0.4로 낮춰보세요)
GESTURE_CONFIRM_FRAMES = 4    # 연속 몇 프레임 이상 감지되어야 반응할지 (오인식 방지)
GESTURE_COOLDOWN_SEC = 10.0   # 연속 반응 방지 쿨타임(초)

MAX_SPEECH_SEC = 8.0          # 말을 듣는 최대 시간 (초)
PAUSE_SEC = 0.8               # 말하다가 이 시간(초) 이상 조용하면 말 끝난 것으로 판단 (1.5 -> 0.8)
# ===============================================================

client = genai.Client(api_key=GEMINI_API_KEY)
pygame.mixer.init()

# 스레드 공유 상태 변수 및 동기화 도구
latest_frame = None
latest_boxes = []  # [(x1, y1, x2, y2, label, conf), ...]

assistant_status = "CALIBRATING..."
last_gesture_text = "None"
last_expression = "idle"
is_busy = False
voice_active = False  # True일 때 YOLO 제스처 감지 보류 (음성 최우선)

frame_lock = threading.Lock()
boxes_lock = threading.Lock()
status_lock = threading.Lock()
busy_lock = threading.Lock()
stop_event = threading.Event()

SYSTEM_PROMPT = """
너는 귀여운 반려식물 AI '아르고'야.
현재 시각, 카메라로 본 모습(감지된 손 제스처 포함), 그리고 주인의 말을 종합해 반응해.
반드시 아래 JSON 형식으로만 답해:
{
  "expression": "idle, happy, sleepy, angry, surprised 중 하나",
  "speech": "주인에게 들려줄 짧은 한 문장의 귀여운 한국어 대사 (20자 이내)"
}
"""

def set_status(text):
    global assistant_status
    with status_lock:
        assistant_status = text

def try_acquire_busy():
    global is_busy
    with busy_lock:
        if is_busy:
            return False
        is_busy = True
        return True

def release_busy():
    global is_busy
    with busy_lock:
        is_busy = False

def speak_korean(text):
    """스피커로 한국어 TTS 출력"""
    print(f"🌱 아르고: {text}")
    filename = "plant_tts_no_arduino.mp3"
    gTTS(text=text, lang="ko").save(filename)
    pygame.mixer.music.load(filename)
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy() and not stop_event.is_set():
        time.sleep(0.05)
    pygame.mixer.music.unload()
    if os.path.exists(filename):
        os.remove(filename)

def trigger_ai_interaction(frame_bgr, event_description, from_voice=False):
    """시각(YOLO: 텍스트만 전송) 또는 청각(STT: 이미지+텍스트 전송) 이벤트 처리"""
    global voice_active, last_expression
    if not try_acquire_busy():
        return

    try:
        weekdays = ["월", "화", "수", "목", "금", "토", "일"]
        now = datetime.now()
        now_str = now.strftime(f"%Y년 %m월 %d일 ({weekdays[now.weekday()]}요일) %H시 %M분")

        prompt = (
            f"[현재 시각] {now_str}\n"
            f"[발생한 이벤트] {event_description}\n"
            f"위 현재 시각과 이벤트에 딱 맞는 감정(expression)과 한국어 대사(speech)를 JSON으로 생성해줘."
        )

        # 음성 질문일 때만 이미지 함께 전송, 제스처 감지는 텍스트만 전송(속도 최적화)
        if from_voice and frame_bgr is not None and frame_bgr.size > 0:
            rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            pil_img = Image.fromarray(rgb).resize((640, 480))
            contents = [pil_img, prompt]
        else:
            contents = [prompt]

        set_status("THINKING...")
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
            ),
        )
        ai_res = json.loads(response.text)
        print("🤖 AI 응답:", ai_res)

        last_expression = ai_res.get("expression", "happy")
        speech = ai_res.get("speech", "기분이 좋아요!")

        set_status("SPEAKING...")
        speak_korean(speech)

        time.sleep(0.15)  # 에코 방지 최소 대기 (0.5 -> 0.15)

    except Exception as e:
        print("AI 상호작용 오류:", e)
    finally:
        if from_voice:
            with busy_lock:
                voice_active = False
        set_status("LISTENING...")
        release_busy()

def yolo_worker(yolo_model):
    """백그라운드 스레드 1: 로컬 YOLO 감지 (좌표만 저장해 메인 영상 30fps 유지)"""
    global latest_boxes, last_gesture_text
    last_gesture_time = 0.0
    streak_label = None
    streak_count = 0

    while not stop_event.is_set():
        with frame_lock:
            frame = latest_frame.copy() if latest_frame is not None else None

        if frame is None:
            time.sleep(0.01)
            continue

        results = yolo_model(frame, conf=YOLO_CONF, imgsz=640, verbose=False)

        parsed_boxes = []
        detected_label = None
        best_conf = 0.0

        for box in results[0].boxes:
            x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
            cls_id = int(box.cls[0])
            name = yolo_model.names[cls_id]
            conf = float(box.conf[0])
            parsed_boxes.append((x1, y1, x2, y2, name, conf))

            if name in TARGET_CLASSES and conf > best_conf:
                detected_label = name
                best_conf = conf

        with boxes_lock:
            latest_boxes = parsed_boxes

        now = time.time()
        with busy_lock:
            skip_now = is_busy or voice_active

        if skip_now or (now - last_gesture_time <= GESTURE_COOLDOWN_SEC):
            streak_label = None
            streak_count = 0
            time.sleep(0.01)
            continue

        if detected_label is not None:
            if detected_label == streak_label:
                streak_count += 1
            else:
                streak_label = detected_label
                streak_count = 1

            if streak_count >= GESTURE_CONFIRM_FRAMES:
                last_gesture_text = detected_label
                print(f"\n👋 지정 대상 감지됨 ({streak_count}프레임 연속): {detected_label}")
                last_gesture_time = now
                streak_label = None
                streak_count = 0

                event_desc = EVENT_MAP.get(
                    detected_label,
                    f"카메라에 주인의 '{detected_label}' 손동작이 포착됨. 반갑게 반응해줘."
                )
                # 이미지 전송이 필요 없으므로 None 전달 (불필요한 프레임 복사 제거)
                threading.Thread(
                    target=trigger_ai_interaction,
                    args=(None, event_desc, False),
                    daemon=True,
                ).start()
        else:
            streak_label = None
            streak_count = 0

        time.sleep(0.01)

def handsfree_voice_worker():
    """백그라운드 스레드 2: 상시 대기 -> 감지 후 최대 8초 청취 -> 응답 (1순위)"""
    global voice_active
    recognizer = sr.Recognizer()
    mic = sr.Microphone()

    recognizer.pause_threshold = PAUSE_SEC
    recognizer.non_speaking_duration = 0.5
    recognizer.dynamic_energy_threshold = False

    with mic as source:
        set_status("CALIBRATING...")
        print("🔇 주변 소음 기준을 측정합니다. 1.5초만 조용히 해주세요...")
        recognizer.adjust_for_ambient_noise(source, duration=1.5)
        print(f"✅ 측정 완료 (energy_threshold={recognizer.energy_threshold:.1f})")
        print("🎙️ 이제 아무 때나 말을 걸어보세요! (종료: 영상 창에서 q 키)")

    while not stop_event.is_set():
        with busy_lock:
            if is_busy:
                time.sleep(0.05)  # 0.2 -> 0.05 (반응 끝나자마자 즉시 감지)
                continue

        try:
            # 마이크를 한 번 열어둔 채 대기해 재오픈 지연 방지
            with mic as source:
                while not stop_event.is_set():
                    with busy_lock:
                        if is_busy:
                            break
                    set_status("LISTENING...")
                    try:
                        audio = recognizer.listen(
                            source,
                            timeout=1.0,
                            phrase_time_limit=MAX_SPEECH_SEC,
                        )
                        break  # 소리 감지됨 -> STT로 이동
                    except sr.WaitTimeoutError:
                        continue  # 마이크를 닫지 않고 계속 대기
                else:
                    continue

            with busy_lock:
                if is_busy:
                    continue
                voice_active = True  # STT 진입 순간부터 YOLO 보류

            set_status("STT...")
            user_text = recognizer.recognize_google(audio, language="ko-KR").strip()
            if not user_text:
                with busy_lock:
                    voice_active = False
                set_status("LISTENING...")
                continue

            print(f"\n🗣️ 주인 질문: {user_text}")
            with frame_lock:
                snap = latest_frame.copy() if latest_frame is not None else None

            event_desc = f"주인이 마이크에 대고 '{user_text}'라고 말함"
            trigger_ai_interaction(snap, event_desc, from_voice=True)

        except sr.UnknownValueError:
            with busy_lock:
                voice_active = False
            set_status("LISTENING...")
            continue
        except Exception as e:
            print("음성 처리 오류:", e)
            with busy_lock:
                voice_active = False
            set_status("LISTENING...")
            time.sleep(0.3)

def draw_overlay(frame):
    """영상 상단에 반투명 바 + 현재 AI 상태/최근 제스처/감정 표시"""
    display = frame.copy()
    h, w = display.shape[:2]

    overlay = display.copy()
    cv2.rectangle(overlay, (0, 0), (w, 68), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.55, display, 0.45, 0, display)

    with status_lock:
        st = assistant_status

    if st == "SPEAKING...":
        status_color = (255, 200, 0)
    elif st in ("THINKING...", "STT..."):
        status_color = (0, 200, 255)
    elif st == "LISTENING...":
        status_color = (0, 255, 0)
    else:
        status_color = (200, 200, 200)

    cv2.putText(
        display,
        f"Model: {YOLO_MODEL_PATH}  |  Expr: {last_expression}  |  Last: {last_gesture_text}",
        (12, 26),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.56,
        (255, 255, 255),
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        display,
        f"STATUS: {st}  (q: Quit)",
        (12, 54),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        status_color,
        2,
        cv2.LINE_AA,
    )
    return display

def main():
    global latest_frame

    yolo_model = YOLO(YOLO_MODEL_PATH)
    print(f"✅ 모델 로드 완료: {YOLO_MODEL_PATH}")
    print(f"📌 모델에 포함된 클래스 목록: {yolo_model.names}")

    cap = cv2.VideoCapture(CAM_INDEX)
    if not cap.isOpened():
        print(f"❌ {CAM_INDEX}번 카메라를 열 수 없습니다. 카메라 번호 또는 권한을 확인하세요.")
        return

    threading.Thread(target=yolo_worker, args=(yolo_model,), daemon=True).start()
    threading.Thread(target=handsfree_voice_worker, daemon=True).start()

    print(f"=== 단독 통합(응답 속도 최적화): 모델={YOLO_MODEL_PATH}, 대상={TARGET_CLASSES} ===")
    print("- 아무 때나 말 걸거나 제스처(Grab/Release)를 취하면 Gemini가 대답합니다. (종료: q 키)")

    try:
        while not stop_event.is_set():
            ret, frame = cap.read()
            if ret and frame is not None:
                with frame_lock:
                    latest_frame = frame

                # 원본 프레임 위에 최근 YOLO 박스 좌표만 덧그리기
                display_frame = frame.copy()
                with boxes_lock:
                    boxes_snapshot = list(latest_boxes)

                for (x1, y1, x2, y2, name, conf) in boxes_snapshot:
                    color = (0, 255, 0) if name in TARGET_CLASSES else (180, 180, 180)
                    cv2.rectangle(display_frame, (x1, y1), (x2, y2), color, 2)
                    cv2.putText(
                        display_frame,
                        f"{name} {conf:.2f}",
                        (x1, max(y1 - 8, 20)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.6,
                        color,
                        2,
                        cv2.LINE_AA,
                    )

                cv2.imshow("YOLOv8 + Gemini Hands-Free (q: Quit)", draw_overlay(display_frame))

            if cv2.waitKey(1) & 0xFF == ord("q"):
                stop_event.set()
                break
    finally:
        stop_event.set()
        cap.release()
        cv2.destroyAllWindows()
        print("👋 프로그램 종료")

if __name__ == "__main__":
    main()