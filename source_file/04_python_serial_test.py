"""
[4단계] 파이썬 - 아두이노 양방향 시리얼 통신 테스트
사전 설치: pip install pyserial
사용법: 아두이노 포트(PORT)를 본인 PC에 맞게 수정 후 실행 (예: COM3 또는 /dev/cu.usbmodem...)
"""
import serial
import json
import threading
import time

# Windows: 'COM3', 'COM4' 등 / Mac: '/dev/cu.usbmodem14140' 등
# PORT = "/dev/cu.usbmodem14140"
PORT = "/dev/cu.usbserial-14220"
BAUD_RATE = 115200

def read_from_arduino(ser):
    """아두이노가 1초마다 보내는 JSON 센서 데이터를 수신"""
    while True:
        try:
            if ser.in_waiting > 0:
                line = ser.readline().decode("utf-8", errors="ignore").strip()
                if line.startswith("{") and line.endswith("}"):
                    data = json.loads(line)
                    print(f"\n[수신 데이터] 온도:{data.get('temp')}°C | 습도:{data.get('humi')}% | "
                          f"토양:{data.get('soil')}% | 조도:{data.get('light')} | 표정:{data.get('expr')}")
        except Exception as e:
            print("수신 오류:", e)
        time.sleep(0.05)

def main():
    print(f"아두이노 연결 시도 중 ({PORT})...")
    ser = serial.Serial(PORT, BAUD_RATE, timeout=1)
    time.sleep(2)  # 아두이노 리셋 대기
    print("연결 성공! 명령어를 입력하세요.")
    print("표정 예시: happy, angry, sleepy, thirsty, idle, auto")
    print("모터 예시: wave, nudge, slump, idle (종료: quit)")

    # 백그라운드 스레드로 센서 수신 시작
    t = threading.Thread(target=read_from_arduino, args=(ser,), daemon=True)
    t.start()

    while True:
        cmd = input(">> 전송할 명령: ").strip()
        if cmd == "quit":
            break
        if cmd:
            ser.write((cmd + "\n").encode("utf-8"))
            print(f"[전송 완료] '{cmd}'")

    ser.close()

if __name__ == "__main__":
    main()
