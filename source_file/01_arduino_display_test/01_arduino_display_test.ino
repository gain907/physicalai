// [1단계] GC9A01 원형 디스플레이 단독 테스트 (아두이노 우노 단독)
// 배선: VCC->3.3V, GND->GND, SCL->13, SDA->11, DC->7, CS->10, RST->8

#include <SPI.h>
#include <Adafruit_GFX.h>
#include <Adafruit_GC9A01A.h>

const int kTftDC  = 7;
const int kTftCS  = 10;
const int kTftRST = 8;

Adafruit_GC9A01A tft(&SPI, kTftDC, kTftCS, kTftRST);

const uint16_t kBlack   = 0x0000, kWhite  = 0xFFFF, kCyan   = 0x07FF, kGreen = 0x07E0;
const uint16_t kAmber   = 0xFD20, kOrange = 0xFBE0, kIce    = 0xAEFF, kDim   = 0x03ED;
const uint16_t kDimBlu  = 0x4A49, kYellow = 0xFFE0, kWater  = 0x051F;
const uint16_t kRed     = 0xF800, kSoil   = 0xCB40;

bool gallery_mode = true; // true: 4초마다 10가지 표정 자동 순환
String current_expression = "idle";
bool   face_dirty = true;

const int kEyeW = 68, kEyeH = 84, kEyeR = 26, kEyeCY = 108, kLeftCX = 76, kRightCX = 164;
struct EyeP { uint16_t color; float h; float w; int yoff; };

EyeP eye_params(const String& e) {
  if (e == "happy")      return {kGreen,  0.55f, 1.00f, 0};
  if (e == "sleepy")     return {kDimBlu, 0.20f, 1.00f, 8};
  if (e == "angry")      return {kRed,    0.70f, 1.00f, 4};
  if (e == "thirsty")    return {kAmber,  0.50f, 0.90f, 4};
  if (e == "sweating")   return {kOrange, 1.00f, 1.00f, 0};
  if (e == "freezing")   return {kIce,    0.60f, 0.72f, 0};
  if (e == "too_wet")    return {kCyan,   0.90f, 1.00f, 0};
  if (e == "too_dark")   return {kDim,    0.13f, 1.00f, 0};
  if (e == "too_bright") return {kOrange, 0.30f, 0.95f, 0};
  return {kCyan, 1.00f, 1.00f, 0}; // idle
}

bool blink_allowed() {
  String& e = current_expression;
  return !(e == "sleepy" || e == "freezing" || e == "too_wet" || e == "too_dark" || e == "too_bright");
}

void thick_line(int x0, int y0, int x1, int y1, int t, uint16_t c) {
  for (int o = -t / 2; o <= t / 2; o++) {
    tft.drawLine(x0, y0 + o, x1, y1 + o, c);
    tft.drawLine(x0 + o, y0, x1 + o, y1, c);
  }
}

void fill_star(int cx, int cy, int R, uint16_t col) {
  int ox[5], oy[5], ix[5], iy[5];
  for (int k = 0; k < 5; k++) {
    float ao = -PI / 2 + k * (2 * PI / 5);
    float ai = ao + PI / 5;
    ox[k] = cx + (int)(R * cos(ao));         oy[k] = cy + (int)(R * sin(ao));
    ix[k] = cx + (int)(R * 0.40f * cos(ai)); iy[k] = cy + (int)(R * 0.40f * sin(ai));
  }
  for (int k = 1; k < 4; k++)
    tft.fillTriangle(ix[0], iy[0], ix[k], iy[k], ix[k + 1], iy[k + 1], col);
  for (int k = 0; k < 5; k++)
    tft.fillTriangle(ox[k], oy[k], ix[k], iy[k], ix[(k + 4) % 5], iy[(k + 4) % 5], col);
}

void draw_flake(int x, int y, uint16_t c) {
  tft.fillCircle(x, y, 3, c);
  tft.drawLine(x - 6, y, x + 6, y, c); tft.drawLine(x, y - 6, x, y + 6, c);
  tft.drawLine(x - 4, y - 4, x + 4, y + 4, c); tft.drawLine(x - 4, y + 4, x + 4, y - 4, c);
}

void overlay_angry() {
  const int yt = 83;
  tft.fillTriangle(110, yt, 110, yt + 30, 56, yt, kBlack);
  tft.fillTriangle(130, yt, 130, yt + 30, 184, yt, kBlack);
  for (int k = 0; k < 8; k++) {
    tft.drawLine(38, 62 + k, 112, 86 + k, kRed);
    tft.drawLine(202, 62 + k, 128, 86 + k, kRed);
  }
}

void draw_eyes(bool blinking) {
  EyeP p = eye_params(current_expression);
  float hf = blinking ? 0.05f : p.h;
  int w = (int)(kEyeW * p.w);
  int h = (int)(kEyeH * hf); if (h < 5) h = 5;
  int r = kEyeR; if (r > w / 2) r = w / 2; if (r > h / 2) r = h / 2;
  const int cxs[2] = {kLeftCX, kRightCX};
  for (int i = 0; i < 2; i++) {
    int cx = cxs[i];
    tft.fillRect(cx - 40, kEyeCY - 48, 80, 100, kBlack);
    tft.fillRoundRect(cx - w / 2, kEyeCY - h / 2 + p.yoff, w, h, r, p.color);
  }
  if (current_expression == "angry") overlay_angry();
}

void deco_happy() { fill_star(52, 40, 18, kYellow); fill_star(120, 28, 15, kWhite); fill_star(188, 40, 18, kYellow); }
void deco_thirsty() {
  tft.fillRect(0, 172, 240, 68, kSoil);
  thick_line(30, 172, 70, 230, 5, kBlack);   thick_line(70, 230, 120, 188, 5, kBlack);
  thick_line(120, 188, 175, 232, 5, kBlack); thick_line(120, 188, 205, 180, 5, kBlack);
  thick_line(95, 202, 140, 216, 5, kBlack);
}
void deco_sun() {
  tft.fillCircle(240, -15, 100, kYellow);
  int ang[4] = {95, 120, 145, 170};
  for (int n = 0; n < 4; n++) {
    float r = ang[n] * PI / 180.0f;
    thick_line(240 + (int)(100 * cos(r)), -15 + (int)(100 * sin(r)),
               240 + (int)(124 * cos(r)), -15 + (int)(124 * sin(r)), 3, kYellow);
  }
}
void deco_text(const char* s, int x, int y, int sz, uint16_t c) {
  tft.setTextColor(c); tft.setTextSize(sz); tft.setCursor(x, y); tft.print(s);
}

void draw_static_decor(const String& e) {
  if (e == "happy")           deco_happy();
  else if (e == "thirsty")    deco_thirsty();
  else if (e == "too_bright") deco_sun();
  else if (e == "freezing")   deco_text("Brrr", 92, 198, 2, kIce);
}

void draw_label(const String& name) {
  tft.fillRect(0, 192, 240, 28, kBlack);
  tft.setTextColor(kWhite); tft.setTextSize(2);
  int x = 120 - (int)(name.length() * 6); if (x < 4) x = 4;
  tft.setCursor(x, 196); tft.print(name);
}

unsigned long expr_start_ms = 0, last_anim_ms = 0;
int sweat_y = 0, water_level = 0, zzz_n = 0;
int flake_x[3] = {26, 120, 214}, flake_y[3] = {-10, -50, -90};

void enter_expression() {
  tft.fillScreen(kBlack);
  draw_eyes(false);
  draw_static_decor(current_expression);
  if (gallery_mode && current_expression != "freezing") draw_label(current_expression);
  expr_start_ms = millis();
  sweat_y = 66; water_level = 0; zzz_n = 0;
  flake_y[0] = -10; flake_y[1] = -50; flake_y[2] = -90;
}

void animate(unsigned long now) {
  if (now - last_anim_ms < 90) return;
  last_anim_ms = now;
  const String& e = current_expression;

  if (e == "sweating") {
    tft.fillRect(206, sweat_y - 26, 34, 38, kBlack);
    sweat_y += 12; if (sweat_y > 156) sweat_y = 66;
    int dx = 218, dy = sweat_y;
    tft.fillCircle(dx, dy, 10, kWater);
    tft.fillTriangle(dx - 10, dy - 4, dx + 10, dy - 4, dx, dy - 24, kWater);
  } else if (e == "freezing") {
    for (int i = 0; i < 3; i++) {
      tft.fillRect(flake_x[i] - 8, flake_y[i] - 8, 17, 17, kBlack);
      flake_y[i] += 5 + i; if (flake_y[i] > 232) flake_y[i] = -6;
      draw_flake(flake_x[i], flake_y[i], kWhite);
    }
  } else if (e == "too_wet") {
    if (water_level < 150) { water_level += 5; tft.fillRect(0, 240 - water_level, 240, 6, kWater); }
    else if (now - expr_start_ms > 5000) enter_expression();
  } else if (e == "sleepy") {
    if (now - expr_start_ms > (unsigned long)(700 + zzz_n * 600)) {
      zzz_n = (zzz_n % 3) + 1;
      tft.fillRect(144, 22, 86, 74, kBlack);
      if (zzz_n >= 1) deco_text("z", 150, 78, 2, kIce);
      if (zzz_n >= 2) deco_text("z", 168, 54, 3, kIce);
      if (zzz_n >= 3) deco_text("Z", 182, 30, 4, kIce);
      if (zzz_n == 3) expr_start_ms = now;
    }
  }
}

bool set_expression(String name) {
  name.trim();
  static const char* kValid[] = {
    "thirsty", "sweating", "freezing", "too_wet", "too_dark",
    "too_bright", "happy", "sleepy", "angry", "idle"
  };
  for (auto v : kValid) {
    if (name == v) {
      if (name != current_expression) { current_expression = name; face_dirty = true; }
      return true;
    }
  }
  return false;
}

void setup() {
  Serial.begin(115200);
  tft.begin();
  tft.setRotation(0);
  tft.setTextWrap(false);
  tft.fillScreen(kBlack);
  Serial.println("1단계 GC9A01 준비 완료! 표정 이름(happy, angry 등) 또는 auto 입력");
}

void loop() {
  const unsigned long now = millis();

  if (Serial.available()) {
    String cmd = Serial.readStringUntil('\n');
    cmd.trim();
    if (cmd == "auto") {
      gallery_mode = true;
      face_dirty = true;
    } else if (set_expression(cmd)) {
      gallery_mode = false;
      Serial.print("표정 변경: "); Serial.println(cmd);
    }
  }

  if (gallery_mode) {
    static const char* kTour[] = {
      "idle", "happy", "sleepy", "angry", "thirsty",
      "sweating", "freezing", "too_wet", "too_dark", "too_bright"
    };
    static unsigned long next_tour_ms = 4000;
    static int ti = 0;
    if (now >= next_tour_ms) {
      ti = (ti + 1) % 10;
      current_expression = kTour[ti];
      face_dirty = true;
      next_tour_ms = now + 4000;
    }
  }

  if (face_dirty) { enter_expression(); face_dirty = false; }
  animate(now);

  static unsigned long next_blink_ms = 3000;
  if (now >= next_blink_ms) {
    if (blink_allowed()) { draw_eyes(true); delay(100); draw_eyes(false); }
    next_blink_ms = now + random(2600, 5200);
  }
}
