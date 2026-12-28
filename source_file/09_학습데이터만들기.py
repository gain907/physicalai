import cv2
import os
import time

# 1. 저장할 클래스 이름 설정 (실행할 때마다 바꿔가며 수집)
# 예: "watering_hand" 먼저 찍고, 끝나면 "petting_hand"로 변경
LABEL = "watering_hand"
SAVE_DIR = f"dataset_raw/{LABEL}"
os.makedirs(SAVE_DIR, exist_ok=True)

cap = cv2.VideoCapture(0)  # USB 웹캠이면 해당 번호로 변경
count = len(os.listdir(SAVE_DIR))

print(f"수집 시작! [{LABEL}] 현재 {count}장")
print("▶ [s] 1장 저장 | [a] 자동 연속 저장 토글(0.3초 간격) | [q] 종료")

auto_capture = False
last_save = 0

while True:
    ret, frame = cap.read()
    if not ret:
        break

    now = time.time()
    if auto_capture and (now - last_save >= 0.3):
        filename = os.path.join(SAVE_DIR, f"{LABEL}_{count:04d}.jpg")
        cv2.imwrite(filename, frame)
        count += 1
        last_save = now

    status = "AUTO ON" if auto_capture else "MANUAL"
    cv2.putText(
        frame,
        f"{LABEL} | Count: {count} | {status} | s:Save a:Auto q:Quit",
        (10, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        (0, 255, 0) if auto_capture else (255, 255, 255),
        2,
    )
    cv2.imshow("Collect Gesture Images", frame)

    key = cv2.waitKey(1) & 0xFF
    if key == ord("q"):
        break
    elif key == ord("s"):
        filename = os.path.join(SAVE_DIR, f"{LABEL}_{count:04d}.jpg")
        cv2.imwrite(filename, frame)
        count += 1
    elif key == ord("a"):
        auto_capture = not auto_capture
        last_save = now

cap.release()
cv2.destroyAllWindows()
print(f"✅ 저장 완료: {SAVE_DIR} (총 {count}장)")