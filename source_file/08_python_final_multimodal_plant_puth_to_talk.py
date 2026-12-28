"""
[8단계 - Push-to-Talk 버전] 멀티모달 AI 반려식물 '아르고'
우선순위:
  1순위) 음성 대화 (Enter 시작 -> Enter 종료, 진행 중 YOLO 제스처 보류)
  2순위) YOLO 감지 (TARGET_CLASSES 필터 + 연속 프레임 확인 + 쿨타임)
  3순위) 평상시 아두이노 센서 자동 표정 (API 비용 0원)
특징:
  - 메인 스레드는 원본 웹캠 영상(약 30fps)에 최근 YOLO 박스 좌표만 덧그려 부드럽게 출력
  - YOLO 스레드는 기본 해상도(640)로 백그라운드에서 인식률 유지

사전 설치: pip install ultralytics google-genai opencv-python pillow pyserial SpeechRecognition pyaudio gTTS pygame
"""
import os

# OpenMP(병렬 연산) 스레드 수를 1개로 제한해 멀티스레드 충돌·경고 완화
os.environ["OMP_NUM_THREADS"] = "1"
# 서로 다른 라이브러리가 OpenMP를 중복 로드해도 강제 종료되지 않도록 허용
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

import io
import json
import time
import threading
import wave
from datetime import datetime
import serial
import cv2
import pyaudio
from PIL import Image
import speech_recognition as sr
from gtts import gTTS
import pygame
from ultralytics import YOLO
from google import genai
from google.genai import types

# ================= 설정 구역 =================
# PORT = "COM3"  # Windows 예시
PORT = "/dev/cu.usbserial-14220"  # Mac 예시
BAUD_RATE = 115200
CAM_INDEX = 0  # USB 웹캠이 인식되면 1(또는 해당 번호)로 변경
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "개인키 복사해서 넣어주세요")

# ---------- YOLO 모델 & 감지 대상 선택 (둘 중 하나만 주석 해제) ----------
# [옵션 A] 기본 모델로 임시 테스트할 때 (person 등 배경 사물 무시)
YOLO_MODEL_PATH = "yolov8n.pt"
TARGET_CLASSES = {"bottle", "cup", "cell phone"}

# [옵션 B] Colab에서 직접 학습한 손 제스처 모델(best.pt) 적용할 때
# YOLO_MODEL_PATH = "best.pt"
# TARGET_CLASSES = {"watering_hand", "petting_hand"}  # Roboflow 학습 클래스명에 맞게 수정
# ------------------------------------------------------------------------

# 감지된 대상별로 Gemini에게 전달할 구체적인 상황 설명
# [옵션 A] yolov8n.pt 임시 테스트용
EVENT_MAP = {
    "bottle": "주인이 물병을 들고 물을 주려고 함! 고맙고 시원하다고 반갑게 반응해.",
    "cup": "주인이 컵을 들고 물을 주려고 함! 기뻐하며 고맙다고 말해.",
    "cell phone": "주인이 스마트폰을 보여줌! 사진 찍어주냐며 귀엽게 반응해.",
}

# [옵션 B] best.pt (직접 학습한 손 제스처 모델) 적용 시
# EVENT_MAP = {
#     "watering_hand": "주인이 손으로 물 주는 시늉을 해줌! 정말 고맙고 시원하다고 기쁘게 반응해.",
#     "petting_hand": "주인이 잎을 쓰다듬는 손동작을 해줌! 기분 좋고 행복하다고 애교 있게 반응해.",
# }

YOLO_CONF = 0.65              # 감지 신뢰도 기준 (0.0 ~ 1.0)
GESTURE_CONFIRM_FRAMES = 4    # 연속 몇 프레임 이상 감지되어야 반응할지 (오인식 방지)
GESTURE_COOLDOWN_SEC = 10.0   # 연속 반응 방지 쿨타임(초)

# 녹음 오디오 설정
AUDIO_FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000
CHUNK = 1024
# =============================================

client = genai.Client(api_key=GEMINI_API_KEY)
pygame.mixer.init()

# 스레드 공유 상태 변수 및 동기화 도구
latest_sensors = {"temp": 0.0, "humi": 0.0, "soil": 0, "light": 0, "expr": "idle"}
latest_frame = None
latest_boxes = []  # [(x1, y1, x2, y2, label, conf), ...]

assistant_status = "IDLE (Press Enter)"
last_gesture_text = "None"
is_busy = False
voice_active = False  # True일 때 YOLO 제스처 감지 보류 (음성 최우선)

sensor_lock = threading.Lock()
frame_lock = threading.Lock()
boxes_lock = threading.Lock()
status_lock = threading.Lock()
busy_lock = threading.Lock()
stop_event = threading.Event()

SYSTEM_PROMPT = """
너는 화분 속에 사는 귀여운 반려식물 '아르고'야.
현재 시각, 센서 상태(토양수분, 온도, 습도, 조도), 카메라로 본 모습(감지된 손 제스처 포함), 그리고 주인의 말을 종합해 반응해.
반드시 아래 JSON 형식으로만 답해:
{
  "expression": "idle, happy, sleepy, angry, thirsty, sweating, freezing, too_wet, too_dark, too_bright 중 하나",
  "arm": "wave, nudge, slump, idle 중 하나",
  "speech": "주인에게 들려줄 1~2문장의 자연스럽고 애교 있는 한국어 대사 (50자 이내)"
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

def serial_reader(ser):
    """백그라운드 스레드 1: 아두이노 센서 JSON 지속 수신"""
    global latest_sensors
    while not stop_event.is_set():
        try:
            if ser.in_waiting > 0:
                line = ser.readline().decode("utf-8", errors="ignore").strip()
                if line.startswith("{") and line.endswith("}"):
                    data = json.loads(line)
                    with sensor_lock:
                        latest_sensors = data
        except Exception:
            pass
        time.sleep(0.05)

def send_arduino_cmd(ser, expr, arm):
    """아두이노로 표정과 서보모터 명령 전송"""
    ser.write((expr + "\n").encode("utf-8"))
    time.sleep(0.05)
    ser.write((arm + "\n").encode("utf-8"))

def speak_korean(text):
    """스피커로 한국어 TTS 출력"""
    print(f"🌱 아르고: {text}")
    filename = "plant_tts_ptt.mp3"
    gTTS(text=text, lang="ko").save(filename)
    pygame.mixer.music.load(filename)
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy() and not stop_event.is_set():
        time.sleep(0.1)
    pygame.mixer.music.unload()
    if os.path.exists(filename):
        os.remove(filename)

def trigger_ai_interaction(ser, frame_bgr, event_description, from_voice=False):
    """시각(YOLO) 또는 청각(STT) 이벤트 발생 시 멀티모달 AI 호출 및 피지컬 실행"""
    global voice_active
    if not try_acquire_busy():
        return

    try:
        if frame_bgr is None or frame_bgr.size == 0:
            raise RuntimeError("웹캠 화면이 아직 준비되지 않았습니다.")

        with sensor_lock:
            s = latest_sensors.copy()

        weekdays = ["월", "화", "수", "목", "금", "토", "일"]
        now = datetime.now()
        now_str = now.strftime(f"%Y년 %m월 %d일 ({weekdays[now.weekday()]}요일) %H시 %M분")

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb).resize((640, 480))

        prompt = (
            f"[현재 시각] {now_str}\n"
            f"[센서 상태] 온도: {s.get('temp')}°C, 습도: {s.get('humi')}%, "
            f"토양수분: {s.get('soil')}%, 조도(높을수록 어두움): {s.get('light')}\n"
            f"[발생한 이벤트] {event_description}\n"
            f"위 현재 시각과 이미지, 센서 상태, 이벤트에 딱 맞는 표정, 서보 동작, 한국어 대사를 JSON으로 생성해줘."
        )

        set_status("THINKING...")
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[pil_img, prompt],
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
            ),
        )
        ai_res = json.loads(response.text)
        print("🤖 AI 응답:", ai_res)

        expr = ai_res.get("expression", "happy")
        arm = ai_res.get("arm", "wave")
        speech = ai_res.get("speech", "기분이 좋아요!")

        send_arduino_cmd(ser, expr, arm)
        set_status("SPEAKING...")
        speak_korean(speech)

        time.sleep(2.5)
        ser.write(b"auto\n")

    except Exception as e:
        print("AI 상호작용 오류:", e)
        try:
            ser.write(b"auto\n")
        except Exception:
            pass
    finally:
        if from_voice:
            with busy_lock:
                voice_active = False
        set_status("IDLE (Press Enter)")
        release_busy()

def yolo_worker(ser, yolo_model):
    """백그라운드 스레드 2: 로컬 YOLO 감지 (좌표만 저장해 메인 영상 30fps 유지)"""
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

        # 기본 해상도(640)로 인식률 유지
        results = yolo_model(frame, conf=YOLO_CONF, imgsz=640, verbose=False)

        # 박스 좌표만 파싱해 공유 리스트에 저장 (plot() 호출 제거로 부하 감소)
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
                    f"카메라에 주인의 '{detected_label}' 손동작이 포착됨. 반드시 그 행동에 대해 고맙다고 반응해."
                )
                threading.Thread(
                    target=trigger_ai_interaction,
                    args=(ser, frame.copy(), event_desc, False),
                    daemon=True,
                ).start()
        else:
            streak_label = None
            streak_count = 0

        time.sleep(0.01)

def record_ptt():
    """Enter를 한 번 더 누를 때까지 녹음 후 AudioData 반환"""
    pa = pyaudio.PyAudio()
    stream = pa.open(
        format=AUDIO_FORMAT,
        channels=CHANNELS,
        rate=RATE,
        input=True,
        frames_per_buffer=CHUNK,
    )

    frames = []
    rec_stop = threading.Event()

    def _reader():
        while not rec_stop.is_set() and not stop_event.is_set():
            data = stream.read(CHUNK, exception_on_overflow=False)
            frames.append(data)

    t = threading.Thread(target=_reader, daemon=True)
    t.start()

    input("🎙️ 녹음 중... 말을 마치면 [Enter] 키를 다시 누르세요! ")
    rec_stop.set()
    t.join(timeout=1.0)

    stream.stop_stream()
    stream.close()
    pa.terminate()

    wav_buf = io.BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(b"".join(frames))
    wav_buf.seek(0)

    recognizer = sr.Recognizer()
    with sr.AudioFile(wav_buf) as source:
        return recognizer.record(source), recognizer

def voice_listener_thread(ser):
    """백그라운드 스레드 3: [Enter] 시작 -> [Enter] 종료 Push-to-Talk (1순위)"""
    global voice_active
    while not stop_event.is_set():
        cmd = input("\n[Enter] 녹음 시작 (종료: q 입력 후 Enter): ").strip()
        if cmd.lower() == "q":
            stop_event.set()
            break

        with busy_lock:
            if is_busy:
                print("⏳ 아르고가 방금 반응을 처리 중입니다. 잠시 후 다시 눌러주세요.")
                continue
            voice_active = True  # 녹음 시작 순간부터 YOLO 보류

        try:
            set_status("RECORDING...")
            audio, recognizer = record_ptt()

            set_status("STT...")
            user_text = recognizer.recognize_google(audio, language="ko-KR")
            print(f"🗣️ 주인 질문: {user_text}")

            with frame_lock:
                snap = latest_frame.copy() if latest_frame is not None else None

            event_desc = f"주인이 마이크에 대고 '{user_text}'라고 말함"
            threading.Thread(
                target=trigger_ai_interaction,
                args=(ser, snap, event_desc, True),
                daemon=True,
            ).start()
        except sr.UnknownValueError:
            print("음성을 인식하지 못했습니다. 다시 Enter를 눌러 말씀해 주세요.")
            with busy_lock:
                voice_active = False
            set_status("IDLE (Press Enter)")
        except Exception as e:
            print("음성 처리 오류:", e)
            with busy_lock:
                voice_active = False
            set_status("IDLE (Press Enter)")

def draw_overlay(frame):
    """영상 상단에 반투명 바 + 실시간 센서값/제스처/상태 표시"""
    display = frame.copy()
    h, w = display.shape[:2]

    overlay = display.copy()
    cv2.rectangle(overlay, (0, 0), (w, 68), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.55, display, 0.45, 0, display)

    with sensor_lock:
        s = latest_sensors.copy()
    with status_lock:
        st = assistant_status

    sensor_text = (
        f"Temp:{s.get('temp')}C  Humi:{s.get('humi')}%  "
        f"Soil:{s.get('soil')}%  Light:{s.get('light')}  Expr:{s.get('expr')}"
    )

    if st == "RECORDING...":
        status_color = (0, 0, 255)
    elif st in ("STT...", "THINKING..."):
        status_color = (0, 200, 255)
    elif st == "SPEAKING...":
        status_color = (255, 200, 0)
    else:
        status_color = (0, 255, 0)

    cv2.putText(display, sensor_text, (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(display, f"STATUS: {st}  |  Last: {last_gesture_text}", (12, 54), cv2.FONT_HERSHEY_SIMPLEX, 0.58, status_color, 2, cv2.LINE_AA)
    return display

def main():
    global latest_frame

    ser = serial.Serial(PORT, BAUD_RATE, timeout=1)
    time.sleep(2)

    yolo_model = YOLO(YOLO_MODEL_PATH)
    cap = cv2.VideoCapture(CAM_INDEX)
    if not cap.isOpened():
        print(f"❌ {CAM_INDEX}번 카메라를 열 수 없습니다. 카메라 번호 또는 권한을 확인하세요.")
        ser.close()
        return

    threading.Thread(target=serial_reader, args=(ser,), daemon=True).start()
    threading.Thread(target=yolo_worker, args=(ser, yolo_model), daemon=True).start()
    threading.Thread(target=voice_listener_thread, args=(ser,), daemon=True).start()

    print(f"=== 8단계(PTT / 30fps 최적화): 모델={YOLO_MODEL_PATH}, 대상={TARGET_CLASSES} ===")
    print("- [Enter] 녹음 시작 -> [Enter] 종료 (종료: 영상 창에서 q 키)")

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
                        0.55,
                        color,
                        2,
                        cv2.LINE_AA,
                    )

                cv2.imshow("Argo PTT (Press 'q' to quit)", draw_overlay(display_frame))

            if cv2.waitKey(1) & 0xFF == ord("q"):
                stop_event.set()
                break
    finally:
        stop_event.set()
        cap.release()
        cv2.destroyAllWindows()
        ser.close()
        print("👋 프로그램 종료")

if __name__ == "__main__":
    main()