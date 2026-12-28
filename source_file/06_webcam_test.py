import cv2
import time

def find_available_cameras(max_index=3):
    """연결된 카메라 번호 목록 탐색"""
    available = []
    for idx in range(max_index):
        cap = cv2.VideoCapture(idx)
        time.sleep(0.3)
        if cap.isOpened():
            ret, frame = cap.read()
            if ret and frame is not None:
                available.append(idx)
        cap.release()
    return available

def main():
    cams = find_available_cameras()
    if not cams:
        print("❌ 사용 가능한 카메라를 찾지 못했습니다.")
        print("   - USB 케이블 연결 상태를 확인하세요.")
        print("   - Mac: [시스템 설정 > 개인정보 보호 및 보안 > 카메라]에서 VS Code 허용")
        print("   - Windows: [설정 > 개인 정보 및 보안 > 카메라]에서 앱 액세스 허용")
        return

    print(f"✅ 감지된 카메라 번호: {cams}")
    pos = 0
    cap = cv2.VideoCapture(cams[pos])

    print("▶ 조작 안내: [n] 다음 카메라 전환 | [s] 사진 캡처 저장 | [q] 또는 [ESC] 종료")

    while True:
        ret, frame = cap.read()
        if not ret or frame is None:
            print(f"⚠️ {cams[pos]}번 카메라에서 프레임을 읽지 못했습니다.")
            break

        h, w = frame.shape[:2]
        cv2.putText(
            frame,
            f"CAM {cams[pos]} ({w}x{h})  |  n:Switch  s:Save  q:Quit",
            (10, 30),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.7,
            (0, 255, 0),
            2,
        )

        cv2.imshow("Webcam Test", frame)
        key = cv2.waitKey(1) & 0xFF

        if key == ord("q") or key == 27:  # q 또는 ESC
            break
        elif key == ord("s"):
            filename = f"webcam_test_cam{cams[pos]}.jpg"
            cv2.imwrite(filename, frame)
            print(f"📸 캡처 저장 완료: {filename}")
        elif key == ord("n") and len(cams) > 1:
            cap.release()
            pos = (pos + 1) % len(cams)
            cap = cv2.VideoCapture(cams[pos])
            print(f"🔄 {cams[pos]}번 카메라로 전환했습니다.")

    cap.release()
    cv2.destroyAllWindows()
    print("👋 테스트 종료")

if __name__ == "__main__":
    main()