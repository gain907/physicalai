// [서보모터 단독 테스트] 키보드(시리얼 모니터) 입력으로 각도 제어
// 배선: 신호선(주황) -> D3, 전원(빨강) -> 5V, 접지(갈색) -> GND

#include <Servo.h>

const int kServoPin = 3;
Servo arm;

int current_angle = 90; // 시작 기본 각도 (정중앙 90도)

void move_servo(int target_angle) {
  // 서보모터 손상 방지를 위한 안전 각도 제한 (0 ~ 160도)
  target_angle = constrain(target_angle, 0, 160);
  current_angle = target_angle;
  arm.write(current_angle);

  Serial.print("서보모터 이동 완료: ");
  Serial.print(current_angle);
  Serial.println("도");
}

void setup() {
  Serial.begin(115200);
  arm.attach(kServoPin);
  arm.write(current_angle);

  Serial.println("=== SG90 서보모터 각도 테스트 시작 (초기 위치: 90도) ===");
  Serial.println("아래 숫자 또는 각도를 입력하고 Enter를 누르세요:");
  Serial.println(" [1] 0도  |  [2] 45도  |  [3] 90도  |  [4] 120도  |  [5] 160도");
}

void loop() {
  if (Serial.available() > 0) {
    String input = Serial.readStringUntil('\n');
    input.trim(); // 공백 및 줄바꿈 제거

    if (input.length() == 0) return;

    // 1) 단축 번호(1~5) 또는 각도 직접 입력 처리
    if (input == "1" || input == "0") {
      move_servo(0);
    } else if (input == "2" || input == "45") {
      move_servo(45);
    } else if (input == "3" || input == "90") {
      move_servo(90);
    } else if (input == "4" || input == "120") {
      move_servo(120);
    } else if (input == "5" || input == "160") {
      move_servo(160);
    } else {
      Serial.println(" 잘못된 입력입니다. 1~5 또는 각도(0, 45, 90, 120, 160)를 입력하세요.");
    }
  }
}