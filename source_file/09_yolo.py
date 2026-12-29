"""
[단독 테스트] YOLOv8 커스텀 모델(ai_plant.pt) 웹캠 테스트
사전 설치: pip install ultralytics opencv-python
사용법: ai_plant.pt 파일을 이 파이썬 파일과 같은 폴더에 두고 실행 (종료: 영상 창에서 q 키)
"""
import os
# OpenMP 중복 로드/충돌 경고 방지 (필요 시 유지)
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

import cv2
from ultralytics import YOLO

# ================= 설정 구역 =================
CAM_INDEX = 0  # 내장 카메라: 0, 외장 USB 웹캠: 1(또는 해당 번호)
YOLO_MODEL_PATH = "ai_plant.pt"
TARGET_CLASSES = {"Grab", "Release"}
# YOLO_MODEL_PATH = "yolov8n.pt"
# TARGET_CLASSES = {"bottle", "cup", "cell phone"}
YOLO_CONF = 0.5  # 감지 신뢰도 기준 (잘 안 잡히면 0.35~0.4로 낮춰보세요)
# =============================================

def main():
    # 1. YOLO 모델 로드 및 모델 내부 클래스명 출력
    model = YOLO(YOLO_MODEL_PATH)
    print(f"✅ 모델 로드 완료: {YOLO_MODEL_PATH}")
    print(f"📌 모델에 포함된 클래스 목록: {model.names}")

    # 2. 웹캠 열기
    cap = cv2.VideoCapture(CAM_INDEX)
    if not cap.isOpened():
        print(f"❌ {CAM_INDEX}번 카메라를 열 수 없습니다. 카메라 번호 또는 권한을 확인하세요.")
        return

    print("🎥 웹캠 테스트 시작! (종료: 영상 창 클릭 후 [q] 키)")

    try:
        while True:
            ret, frame = cap.read()
            if not ret or frame is None:
                print("❌ 웹캠 프레임을 읽지 못했습니다.")
                break

            # 3. YOLOv8 추론 실행
            results = model(frame, conf=YOLO_CONF, imgsz=640, verbose=False)

            # 4. 감지된 박스 중 TARGET_CLASSES에 해당하는 것만 강조 표시
            for box in results[0].boxes:
                x1, y1, x2, y2 = map(int, box.xyxy[0].tolist())
                cls_id = int(box.cls[0])
                name = model.names[cls_id]
                conf = float(box.conf[0])

                if name in TARGET_CLASSES:
                    color = (0, 255, 0)  # 초록색 (대상 클래스)
                    print(f"감지됨: {name} (신뢰도: {conf:.2f})")
                else:
                    color = (180, 180, 180)  # 회색 (그 외 클래스)

                cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
                cv2.putText(
                    frame,
                    f"{name} {conf:.2f}",
                    (x1, max(y1 - 8, 20)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    color,
                    2,
                    cv2.LINE_AA,
                )

            cv2.imshow("YOLOv8 Webcam Test (q: Quit)", frame)

            # 영상 창에서 q 키를 누르면 종료
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()
        print("👋 테스트 종료")

if __name__ == "__main__":
    main()