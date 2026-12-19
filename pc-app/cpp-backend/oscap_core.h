#pragma once

#include <stdint.h>

#ifdef _WIN32
  #ifdef OSCAP_BUILD_DLL
    #define OSCAP_API __declspec(dllexport)
  #else
    #define OSCAP_API __declspec(dllimport)
  #endif
#else
  #if defined(__GNUC__) || defined(__clang__)
    #define OSCAP_API __attribute__((visibility("default")))
  #else
    #define OSCAP_API
  #endif
#endif

#ifdef __cplusplus
extern "C" {
#endif

enum OscapColorOrder {
    OSCAP_ORDER_RGB = 0,
    OSCAP_ORDER_RBG = 1,
    OSCAP_ORDER_GRB = 2,
    OSCAP_ORDER_GBR = 3,
    OSCAP_ORDER_BRG = 4,
    OSCAP_ORDER_BGR = 5
};

typedef struct {
    int32_t bus_id;
    int32_t start_led;
    int32_t end_led;
    int32_t color_order;
    int32_t reversed;
    float x1;
    float y1;
    float x2;
    float y2;
} OscapStripConfig;

typedef struct {
    float gain_r;
    float gain_g;
    float gain_b;
    float gamma_r;
    float gamma_g;
    float gamma_b;
    float hue_shift_warm;
    float hue_shift_cyan;
    float hue_shift_purple;
    float black_cutoff;
} OscapColorCalibration;

typedef struct {
    int32_t baud_rate;
    int32_t target_fps;
    int32_t monitor_idx;
    float brightness;
    float smoothing;
    float hdr_saturation;
    float sample_depth;
    OscapColorCalibration calibration;
} OscapEngineConfig;

typedef struct {
    double current_fps;
    double cpu_percent;
    double ram_mb;
    double frame_time_ms;
    double usb_kbps;
    int32_t connected;
    int32_t sync_active;
} OscapTelemetry;

typedef struct {
    int32_t index;
    int32_t width;
    int32_t height;
    int32_t is_primary;
    char name[64];
} OscapMonitorInfo;

typedef struct OscapEngineHandle OscapEngineHandle;

OSCAP_API OscapEngineHandle* oscap_create(void);
OSCAP_API void oscap_destroy(OscapEngineHandle* engine);

OSCAP_API void oscap_set_config(OscapEngineHandle* engine, const OscapEngineConfig* cfg);
OSCAP_API void oscap_set_strips(OscapEngineHandle* engine, const OscapStripConfig* strips, int32_t count);

OSCAP_API int32_t oscap_connect(OscapEngineHandle* engine, const char* port);
OSCAP_API void oscap_disconnect(OscapEngineHandle* engine);
OSCAP_API int32_t oscap_get_connected_port(OscapEngineHandle* engine, char* out_buf, int32_t max_len);

OSCAP_API int32_t oscap_start_sync(OscapEngineHandle* engine);
OSCAP_API void oscap_stop_sync(OscapEngineHandle* engine);
OSCAP_API int32_t oscap_is_sync_active(OscapEngineHandle* engine);

OSCAP_API void oscap_set_test_override(
    OscapEngineHandle* engine,
    int32_t bus_id,
    const uint8_t* rgb_data,
    int32_t led_count,
    int32_t raw,
    int32_t color_order
);
OSCAP_API void oscap_clear_test_override(OscapEngineHandle* engine);

OSCAP_API void oscap_get_telemetry(OscapEngineHandle* engine, OscapTelemetry* out_telemetry);
OSCAP_API int32_t oscap_get_preview(OscapEngineHandle* engine, int32_t bus_id, uint8_t* out_rgb, int32_t max_leds);
OSCAP_API const char* oscap_get_backend_name(OscapEngineHandle* engine);
OSCAP_API int32_t oscap_get_monitors(OscapMonitorInfo* out_monitors, int32_t max_count);

#ifdef __cplusplus
}
#endif
