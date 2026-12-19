#include <Arduino.h>
#include <NeoPixelBus.h>

// --- CONFIGURATION ---
#define MAX_LEDS_PER_BUS 300
#define BAUD_RATE 921600
#define FAILSAFE_TIMEOUT_MS 3000

// Status RGB LED & Push Button Pin Definitions (RP2040 / Pico)
#define PIN_LED_R 21
#define PIN_LED_G 20
#define PIN_LED_B 19
#define PIN_BUTTON 22

// Set to true if using a common-anode RGB LED, false for common-cathode
#define STATUS_LED_COMMON_ANODE false

// Protocol Command / Bus IDs
#define CMD_STATE_SYNC    0xFD
#define CMD_KEEPALIVE     0xFE
#define CMD_DISCOVERY     0xFF
#define EVT_BUTTON_TOGGLE 0x01

// Controller Operation States
enum ControllerState {
  STATE_NO_CONNECTION = 0, // Red
  STATE_READY         = 1, // Green
  STATE_ACTIVE        = 2  // White @ 50% brightness
};

// Board-specific LED bus assignments (4 independent hardware buses matching OSCAP-Box PCB)
#if defined(ESP32)
  #if defined(CONFIG_IDF_TARGET_ESP32C3)
    #define PIN_BUS_0 0
    #define PIN_BUS_1 1
    #define PIN_BUS_2 2
    #define PIN_BUS_3 3
    NeoPixelBus<NeoGrbFeature, NeoWs2812xMethod> strip0(MAX_LEDS_PER_BUS, PIN_BUS_0);
    NeoPixelBus<NeoGrbFeature, NeoWs2812xMethod> strip1(MAX_LEDS_PER_BUS, PIN_BUS_1);
    NeoPixelBus<NeoGrbFeature, NeoWs2812xMethod> strip2(MAX_LEDS_PER_BUS, PIN_BUS_2);
    NeoPixelBus<NeoGrbFeature, NeoWs2812xMethod> strip3(MAX_LEDS_PER_BUS, PIN_BUS_3);
  #else
    #define PIN_BUS_0 16
    #define PIN_BUS_1 17
    #define PIN_BUS_2 18
    #define PIN_BUS_3 19
    NeoPixelBus<NeoGrbFeature, NeoEsp32Rmt0Ws2812xMethod> strip0(MAX_LEDS_PER_BUS, PIN_BUS_0);
    NeoPixelBus<NeoGrbFeature, NeoEsp32Rmt1Ws2812xMethod> strip1(MAX_LEDS_PER_BUS, PIN_BUS_1);
    NeoPixelBus<NeoGrbFeature, NeoEsp32Rmt2Ws2812xMethod> strip2(MAX_LEDS_PER_BUS, PIN_BUS_2);
    NeoPixelBus<NeoGrbFeature, NeoEsp32Rmt3Ws2812xMethod> strip3(MAX_LEDS_PER_BUS, PIN_BUS_3);
  #endif
#elif defined(ARDUINO_ARCH_RP2040)
  #define PIN_BUS_0 2
  #define PIN_BUS_1 3
  #define PIN_BUS_2 4
  #define PIN_BUS_3 5
  NeoPixelBus<NeoGrbFeature, Rp2040x4Pio0Ws2812xMethod> strip0(MAX_LEDS_PER_BUS, PIN_BUS_0);
  NeoPixelBus<NeoGrbFeature, Rp2040x4Pio1Ws2812xMethod> strip1(MAX_LEDS_PER_BUS, PIN_BUS_1);
  NeoPixelBus<NeoGrbFeature, Rp2040x4Pio0Ws2812xMethod> strip2(MAX_LEDS_PER_BUS, PIN_BUS_2);
  NeoPixelBus<NeoGrbFeature, Rp2040x4Pio1Ws2812xMethod> strip3(MAX_LEDS_PER_BUS, PIN_BUS_3);
#endif

uint8_t buffer[MAX_LEDS_PER_BUS * 3];
unsigned long lastDataTime = 0;
bool isCleared = true;
ControllerState currentState = STATE_NO_CONNECTION;

// Button debounce state
bool lastButtonReading = HIGH;
bool stableButtonState = HIGH;
unsigned long lastDebounceTime = 0;
const unsigned long DEBOUNCE_DELAY_MS = 50;

void setStatusLedRaw(uint8_t r, uint8_t g, uint8_t b) {
  if (STATUS_LED_COMMON_ANODE) {
    r = 255 - r;
    g = 255 - g;
    b = 255 - b;
  }
  analogWrite(PIN_LED_R, r);
  analogWrite(PIN_LED_G, g);
  analogWrite(PIN_LED_B, b);
}

void updateStatusLed(ControllerState newState) {
  currentState = newState;
  switch (currentState) {
    case STATE_NO_CONNECTION:
      setStatusLedRaw(255, 0, 0);     // Red: No connection / Failsafe
      break;
    case STATE_READY:
      setStatusLedRaw(0, 255, 0);     // Green: Connected & ready to begin
      break;
    case STATE_ACTIVE:
      setStatusLedRaw(128, 128, 128); // White @ 0.5 brightness: Normal operation
      break;
  }
}

void clearAllStrips() {
  strip0.ClearTo(RgbColor(0, 0, 0));
  strip1.ClearTo(RgbColor(0, 0, 0));
  strip2.ClearTo(RgbColor(0, 0, 0));
  strip3.ClearTo(RgbColor(0, 0, 0));
  strip0.Show();
  strip1.Show();
  strip2.Show();
  strip3.Show();
  isCleared = true;
}

void sendPacketToPc(uint8_t packetId, const uint8_t* payload, uint16_t len) {
  uint8_t header[5] = {
    0xAA,
    0x55,
    packetId,
    (uint8_t)((len >> 8) & 0xFF),
    (uint8_t)(len & 0xFF)
  };
  Serial.write(header, 5);
  if (len > 0 && payload != nullptr) {
    Serial.write(payload, len);
  }
}

void handleButton() {
  bool reading = digitalRead(PIN_BUTTON);
  if (reading != lastButtonReading) {
    lastDebounceTime = millis();
  }

  if ((millis() - lastDebounceTime) > DEBOUNCE_DELAY_MS) {
    if (reading != stableButtonState) {
      stableButtonState = reading;
      // Trigger on falling edge (button pressed to GND)
      if (stableButtonState == LOW) {
        sendPacketToPc(EVT_BUTTON_TOGGLE, nullptr, 0);
      }
    }
  }
  lastButtonReading = reading;
}

void setup() {
  Serial.begin(BAUD_RATE);
  Serial.setTimeout(20);

  #if defined(ARDUINO_ARCH_RP2040)
    analogWriteRange(255);
  #endif

  pinMode(PIN_LED_R, OUTPUT);
  pinMode(PIN_LED_G, OUTPUT);
  pinMode(PIN_LED_B, OUTPUT);
  pinMode(PIN_BUTTON, INPUT_PULLUP);

  updateStatusLed(STATE_NO_CONNECTION);

  strip0.Begin();
  strip1.Begin();
  strip2.Begin();
  strip3.Begin();
  clearAllStrips();
}

void loop() {
  handleButton();

  // Check failsafe timeout when connection or keepalive drops
  if (currentState != STATE_NO_CONNECTION && (millis() - lastDataTime > FAILSAFE_TIMEOUT_MS)) {
    clearAllStrips();
    updateStatusLed(STATE_NO_CONNECTION);
  }

  // Wait for 5-byte binary header: [0xAA, 0x55, CMD_OR_BUS, LEN_HIGH, LEN_LOW]
  while (Serial.available() >= 5) {
    if (Serial.read() != 0xAA) continue;
    if (Serial.peek() != 0x55) continue;
    Serial.read(); // Consume 0x55

    uint8_t cmdOrBus = Serial.read();
    uint16_t payloadLen = ((uint16_t)Serial.read() << 8) | Serial.read();

    if (payloadLen > sizeof(buffer)) {
      continue;
    }

    size_t bytesRead = 0;
    if (payloadLen > 0) {
      bytesRead = Serial.readBytes(buffer, payloadLen);
      if (bytesRead != payloadLen) {
        continue;
      }
    }

    lastDataTime = millis();

    // 1. Auto-Discovery Handshake
    if (cmdOrBus == CMD_DISCOVERY) {
      const char* signature = "OSCAP_V1";
      sendPacketToPc(CMD_DISCOVERY, (const uint8_t*)signature, 8);
      if (currentState == STATE_NO_CONNECTION) {
        updateStatusLed(STATE_READY);
      }
    }
    // 2. Keepalive Heartbeat (prevents timeout on static screen content)
    else if (cmdOrBus == CMD_KEEPALIVE) {
      if (currentState == STATE_NO_CONNECTION) {
        updateStatusLed(STATE_READY);
      }
    }
    // 3. Explicit State Control from PC App
    else if (cmdOrBus == CMD_STATE_SYNC && payloadLen >= 1) {
      if (buffer[0] == 1) {
        updateStatusLed(STATE_ACTIVE);
      } else {
        clearAllStrips();
        updateStatusLed(STATE_READY);
      }
    }
    // 4. LED Pixel Data for Bus 0..3
    else if (cmdOrBus <= 3) {
      uint16_t numLeds = payloadLen / 3;
      for (uint16_t i = 0; i < numLeds; i++) {
        RgbColor color(buffer[i * 3], buffer[i * 3 + 1], buffer[i * 3 + 2]);
        if (cmdOrBus == 0) strip0.SetPixelColor(i, color);
        else if (cmdOrBus == 1) strip1.SetPixelColor(i, color);
        else if (cmdOrBus == 2) strip2.SetPixelColor(i, color);
        else if (cmdOrBus == 3) strip3.SetPixelColor(i, color);
      }

      if (cmdOrBus == 0) strip0.Show();
      else if (cmdOrBus == 1) strip1.Show();
      else if (cmdOrBus == 2) strip2.Show();
      else if (cmdOrBus == 3) strip3.Show();

      isCleared = false;
      if (currentState != STATE_ACTIVE) {
        updateStatusLed(STATE_ACTIVE);
      }
    }
  }
}