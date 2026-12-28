"""
[5단계] 한국어 음성 입출력(STT + TTS) Push-to-Talk 테스트
사전 설치: pip install SpeechRecognition pyaudio gTTS pygame keyboard
주의(Mac): keyboard 라이브러리 대신 input() 사용 권장 (Mac은 손쉬운 사용 권한 필요)
"""
import os
import time
import speech_recognition as sr
from gtts import gTTS
import pygame
# import keyboard  # Windows 기준 스페이스바 감지

# 오디오 출력 초기화
pygame.mixer.init()

def speak_korean(text):
    """텍스트를 한국어 음성(TTS)으로 변환해 USB 스피커로 출력"""
    print(f"🌱 식물 말하기: {text}")
    filename = "temp_voice.mp3"
    tts = gTTS(text=text, lang="ko")
    tts.save(filename)

    pygame.mixer.music.load(filename)
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        time.sleep(0.1)
    pygame.mixer.music.unload()
    if os.path.exists(filename):
        os.remove(filename)

def listen_korean(recognizer, mic):
    """마이크로 한국어 음성을 받아 텍스트(STT)로 변환"""
    with mic as source:
        recognizer.adjust_for_ambient_noise(source, duration=0.3)
        print("🎙️ 듣고 있습니다... 말씀해 주세요! (최대 8초)")
        try:
            audio = recognizer.listen(source, timeout=5, phrase_time_limit=8)
            text = recognizer.recognize_google(audio, language="ko-KR")
            print(f"🗣️ 인식된 음성: {text}")
            return text
        except sr.WaitTimeoutError:
            print("시간 초과: 말씀이 감지되지 않았습니다.")
        except sr.UnknownValueError:
            print("인식 실패: 무슨 말씀인지 잘 못 들었어요.")
        except sr.RequestError as e:
            print(f"구글 STT 서버 오류: {e}")
    return None

def main():
    recognizer = sr.Recognizer()
    mic = sr.Microphone()

    print("=== 5단계: 한국어 음성 대화(Push-to-Talk) 테스트 ===")
    print("[Space] 키를 누르면 녹음이 시작됩니다. (종료: Ctrl+C)")

    while True:
        # keyboard.wait("space")
        input("\n[Enter] 키를 누르면 녹음이 시작됩니다...")
        user_text = listen_korean(recognizer, mic)
        if user_text:
            # 5단계에서는 앵무새처럼 따라 말하며 스피커/마이크 정상 작동 확인
            reply = f"방금 {user_text} 라고 말씀하셨네요! 마이크와 스피커가 잘 작동해요."
            speak_korean(reply)
        time.sleep(0.5)

if __name__ == "__main__":
    main()
