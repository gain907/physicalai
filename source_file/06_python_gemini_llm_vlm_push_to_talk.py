"""
[6단계] 생성형 AI(Gemini VLM/LLM) + 아두이노 + 음성 대화 통합
- Push-to-Talk 토글 방식: Enter로 녹음 시작 -> 한 번 더 Enter로 녹음 종료
- 현재 날짜/요일/시각 + 실시간 센서값 + 웹캠 이미지를 함께 Gemini에 전달
- 실시간 웹캠 + 상단 아두이노 센서값/상태 오버레이 표시
"""
import os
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
from google import genai
from google.genai import types

# ================= 설정 구역 =================
# PORT = "COM3"  # Windows 예시
PORT = "/dev/cu.usbserial-14220"  # Mac 예시
BAUD_RATE = 115200
CAM_INDEX = 0  # USB 웹캠이 인식되면 1(또는 해당 번호)로 변경
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "개인키 복사해서 넣어주세요")

# 녹음 오디오 설정
AUDIO_FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000
CHUNK = 1024
# =============================================

client = genai.Client(api_key=GEMINI_API_KEY)
pygame.mixer.init()

# 공유 상태 변수
latest_sensors = {"temp": 0.0, "humi": 0.0, "soil": 0, "light": 0, "expr": "idle"}
latest_frame = None
ptt_status = "IDLE (Press Enter)"

sensor_lock = threading.Lock()
frame_lock = threading.Lock()
status_lock = threading.Lock()
stop_event = threading.Event()

SYSTEM_PROMPT = """
너는 화분 속에 사는 귀여운 반려식물 '아르고'야.
현재 시각, 센서 상태(토양수분, 온도, 습도, 조도), 카메라로 본 화분 주변 모습, 그리고 주인의 말을 종합해서 대답해.
반드시 아래 JSON 형식으로만 응답해야 해:
{
  "expression": "idle, happy, sleepy, angry, thirsty, sweating, freezing, too_wet, too_dark, too_bright 중 하나",
  "arm": "wave, nudge, slump, idle 중 하나",
  "speech": "주인에게 들려줄 1~2문장의 귀엽고 자연스러운 한국어 대사 (50자 이내)"
}
"""

def set_status(text):
    global ptt_status
    with status_lock:
        ptt_status = text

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

def speak_korean(text):
    print(f"🌱 아르고: {text}")
    filename = "reply.mp3"
    gTTS(text=text, lang="ko").save(filename)
    pygame.mixer.music.load(filename)
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy() and not stop_event.is_set():
        time.sleep(0.1)
    pygame.mixer.music.unload()
    if os.path.exists(filename):
        os.remove(filename)

def ask_gemini_multimodal(user_text, frame_bgr):
    """현재 시각 + 센서 JSON + 웹캠 이미지 + 사용자 질문을 동시에 Gemini VLM/LLM에 전달"""
    if frame_bgr is None or frame_bgr.size == 0:
        raise RuntimeError("웹캠 화면이 아직 준비되지 않았습니다.")

    with sensor_lock:
        s = latest_sensors.copy()

    # 현재 날짜, 요일, 시각 생성
    weekdays = ["월", "화", "수", "목", "금", "토", "일"]
    now = datetime.now()
    now_str = now.strftime(f"%Y년 %m월 %d일 ({weekdays[now.weekday()]}요일) %H시 %M분")

    rgb_frame = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb_frame).resize((640, 480))

    prompt = (
        f"[현재 시각] {now_str}\n"
        f"[현재 센서 데이터] 온도: {s.get('temp')}°C, "
        f"습도: {s.get('humi')}%, "
        f"토양수분: {s.get('soil')}%, "
        f"조도(높을수록 어두움): {s.get('light')}\n"
        f"[주인의 말] {user_text}\n"
        f"위 현재 시각과 이미지, 센서 데이터, 주인의 말을 종합해 JSON으로 답해줘."
    )

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=[pil_img, prompt],
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            response_mime_type="application/json",
        ),
    )
    return json.loads(response.text)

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
        wf.setsampwidth(2)  # 16-bit PCM
        wf.setframerate(RATE)
        wf.writeframes(b"".join(frames))
    wav_buf.seek(0)

    recognizer = sr.Recognizer()
    with sr.AudioFile(wav_buf) as source:
        return recognizer.record(source), recognizer

def conversation_worker(ser):
    """백그라운드 스레드 2: Push-to-Talk 토글 + STT + Gemini + 아두이노 + TTS"""
    while not stop_event.is_set():
        set_status("IDLE (Press Enter)")
        cmd = input("\n[Enter] 녹음 시작 (종료: q 입력 후 Enter): ").strip()
        if cmd.lower() == "q":
            stop_event.set()
            break

        try:
            set_status("RECORDING...")
            audio, recognizer = record_ptt()

            set_status("STT...")
            user_text = recognizer.recognize_google(audio, language="ko-KR")
            print(f"🗣️ 주인: {user_text}")

            with frame_lock:
                snap = latest_frame.copy() if latest_frame is not None else None

            set_status("THINKING...")
            ai_res = ask_gemini_multimodal(user_text, snap)
            print("🤖 AI 판단 결과:", ai_res)

            expr = ai_res.get("expression", "idle")
            arm = ai_res.get("arm", "idle")
            ser.write((expr + "\n").encode("utf-8"))
            time.sleep(0.05)
            ser.write((arm + "\n").encode("utf-8"))

            set_status("SPEAKING...")
            speak_korean(ai_res.get("speech", "무슨 말인지 잘 이해했어요!"))

            time.sleep(2)
            ser.write(b"auto\n")

        except sr.UnknownValueError:
            print("목소리를 인식하지 못했습니다. 다시 Enter를 눌러 말씀해 주세요.")
        except Exception as e:
            print("대화 처리 중 오류:", e)

def draw_overlay(frame):
    """영상 상단에 반투명 바 + 실시간 센서값/PTT 상태 표시"""
    display = frame.copy()
    h, w = display.shape[:2]

    # 상단 반투명 배경 바
    overlay = display.copy()
    cv2.rectangle(overlay, (0, 0), (w, 68), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.55, display, 0.45, 0, display)

    with sensor_lock:
        s = latest_sensors.copy()
    with status_lock:
        st = ptt_status

    sensor_text = (
        f"Temp:{s.get('temp')}C  Humi:{s.get('humi')}%  "
        f"Soil:{s.get('soil')}%  Light:{s.get('light')}  Expr:{s.get('expr')}"
    )
    status_color = (0, 0, 255) if st == "RECORDING..." else (0, 255, 0)

    cv2.putText(display, sensor_text, (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(display, f"STATUS: {st}", (12, 54), cv2.FONT_HERSHEY_SIMPLEX, 0.62, status_color, 2, cv2.LINE_AA)
    return display

def main():
    global latest_frame

    ser = serial.Serial(PORT, BAUD_RATE, timeout=1)
    time.sleep(2)

    cap = cv2.VideoCapture(CAM_INDEX)
    if not cap.isOpened():
        print(f"❌ {CAM_INDEX}번 카메라를 열 수 없습니다. 카메라 번호 또는 권한을 확인하세요.")
        ser.close()
        return

    threading.Thread(target=serial_reader, args=(ser,), daemon=True).start()
    threading.Thread(target=conversation_worker, args=(ser,), daemon=True).start()

    print("=== 6단계: 멀티모달 AI 식물 집사 가동 (PTT + 실시간 센서 오버레이) ===")

    try:
        while not stop_event.is_set():
            ret, frame = cap.read()
            if ret and frame is not None:
                with frame_lock:
                    latest_frame = frame
                cv2.imshow("Plant Cam", draw_overlay(frame))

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