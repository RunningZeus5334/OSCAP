#include "platform/capture_interface.h"

#ifndef _WIN32

#ifdef OSCAP_HAVE_PIPEWIRE

#include <gio/gio.h>
#include <gio/gunixfdlist.h>
#include <pipewire/pipewire.h>
#include <spa/param/buffers.h>
#include <spa/param/video/format-utils.h>
#include <spa/param/video/type-info.h>
#include <spa/pod/builder.h>

#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

namespace {

constexpr const char* kPortalBusName = "org.freedesktop.portal.Desktop";
constexpr const char* kPortalObjPath = "/org/freedesktop/portal/desktop";
constexpr const char* kScreenCastIface = "org.freedesktop.portal.ScreenCast";
constexpr const char* kRequestIface = "org.freedesktop.portal.Request";
constexpr const char* kSessionIface = "org.freedesktop.portal.Session";

std::once_flag g_pw_init_once;

// Fast IEEE-754 half-precision (FP16) to single-precision float conversion (for HDR scRGB F16 streams)
inline float fp16_to_float(uint16_t h) {
    uint32_t sign = static_cast<uint32_t>(h & 0x8000u) << 16;
    uint32_t exp = (h >> 10) & 0x1Fu;
    uint32_t mant = h & 0x03FFu;
    uint32_t out_bits = 0;

    if (exp == 0) {
        if (mant != 0) {
            exp = 1;
            while ((mant & 0x0400u) == 0) {
                mant <<= 1;
                --exp;
            }
            mant &= 0x03FFu;
            out_bits = sign | ((exp + (127 - 15)) << 23) | (mant << 13);
        } else {
            out_bits = sign;
        }
    } else if (exp == 0x1Fu) {
        out_bits = sign | 0x7F800000u | (mant << 13);
    } else {
        out_bits = sign | ((exp + (127 - 15)) << 23) | (mant << 13);
    }

    float f = 0.0f;
    std::memcpy(&f, &out_bits, sizeof(float));
    return f;
}

inline uint8_t linear_hdr_to_srgb_u8(float v) {
    if (!(v > 0.0f)) return 0;
    // Gentle HDR highlight roll-off above SDR reference white (1.0)
    if (v > 1.0f) {
        v = 1.0f;
    }
    float srgb = (v <= 0.0031308f) ? (12.92f * v) : (1.055f * std::pow(v, 1.0f / 2.4f) - 0.055f);
    int iv = static_cast<int>(srgb * 255.0f + 0.5f);
    return static_cast<uint8_t>(std::clamp(iv, 0, 255));
}

std::string get_restore_token_path(int monitor_idx) {
    const char* xdg_cfg = std::getenv("XDG_CONFIG_HOME");
    std::string dir;
    if (xdg_cfg && xdg_cfg[0] != '\0') {
        dir = std::string(xdg_cfg) + "/oscap";
    } else {
        const char* home = std::getenv("HOME");
        if (!home || home[0] == '\0') return {};
        dir = std::string(home) + "/.config/oscap";
    }
    ::mkdir(dir.c_str(), 0700);
    return dir + "/wayland_restore_token_mon" + std::to_string(monitor_idx);
}

std::string load_restore_token(int monitor_idx) {
    std::string path = get_restore_token_path(monitor_idx);
    if (path.empty()) return {};
    std::ifstream ifs(path);
    std::string tok;
    if (ifs) {
        std::getline(ifs, tok);
    }
    return tok;
}

void save_restore_token(int monitor_idx, const std::string& token) {
    std::string path = get_restore_token_path(monitor_idx);
    if (path.empty() || token.empty()) return;
    std::ofstream ofs(path, std::ios::trunc);
    if (ofs) {
        ofs << token;
    }
}

void clear_restore_token(int monitor_idx) {
    std::string path = get_restore_token_path(monitor_idx);
    if (!path.empty()) {
        ::unlink(path.c_str());
    }
}

std::string sanitize_dbus_sender(const char* unique_name) {
    if (!unique_name) return {};
    std::string s(unique_name);
    if (!s.empty() && s[0] == ':') {
        s.erase(s.begin());
    }
    std::replace(s.begin(), s.end(), '.', '_');
    return s;
}

struct PortalResponseWaiter {
    GMainLoop* loop = nullptr;
    std::string expected_path;
    bool completed = false;
    uint32_t response_code = 2;
    GVariant* results = nullptr; // ref'd dictionary a{sv}

    ~PortalResponseWaiter() {
        if (results) {
            g_variant_unref(results);
            results = nullptr;
        }
    }

    static void on_signal(
        GDBusConnection*,
        const gchar*,
        const gchar* object_path,
        const gchar*,
        const gchar*,
        GVariant* parameters,
        gpointer user_data
    ) {
        auto* self = static_cast<PortalResponseWaiter*>(user_data);
        if (!self || self->completed) return;
        if (!self->expected_path.empty() && object_path && self->expected_path != object_path) {
            return;
        }

        uint32_t resp = 2;
        GVariant* res_dict = nullptr;
        g_variant_get(parameters, "(u@a{sv})", &resp, &res_dict);

        self->response_code = resp;
        if (self->results) g_variant_unref(self->results);
        self->results = res_dict; // transfers ownership
        self->completed = true;

        if (self->loop && g_main_loop_is_running(self->loop)) {
            g_main_loop_quit(self->loop);
        }
    }

    static gboolean on_timeout(gpointer user_data) {
        auto* self = static_cast<PortalResponseWaiter*>(user_data);
        if (self && self->loop && g_main_loop_is_running(self->loop)) {
            g_main_loop_quit(self->loop);
        }
        return G_SOURCE_REMOVE;
    }
};

class WaylandPwCapturer final : public IScreenCapturer {
public:
    static constexpr int kTaps = 4; // 4x4 grid box filter per 160x90 tile

    WaylandPwCapturer() = default;

    ~WaylandPwCapturer() override {
        shutdown();
    }

    const char* backend_name() const override {
        return "C++ Wayland/PipeWire (160x90)";
    }

    int monitor_index() const override {
        return monitor_idx_;
    }

    void shutdown() override {
        if (pw_loop_) {
            pw_thread_loop_stop(pw_loop_);
        }
        if (pw_stream_) {
            pw_stream_disconnect(pw_stream_);
            pw_stream_destroy(pw_stream_);
            pw_stream_ = nullptr;
        }
        if (pw_core_) {
            pw_core_disconnect(pw_core_);
            pw_core_ = nullptr;
        }
        if (pw_context_) {
            pw_context_destroy(pw_context_);
            pw_context_ = nullptr;
        }
        if (pw_loop_) {
            pw_thread_loop_destroy(pw_loop_);
            pw_loop_ = nullptr;
        }
        if (pw_fd_ >= 0) {
            ::close(pw_fd_);
            pw_fd_ = -1;
        }
        if (dbus_conn_ && !session_handle_.empty()) {
            GError* err = nullptr;
            GVariant* res = g_dbus_connection_call_sync(
                dbus_conn_,
                kPortalBusName,
                session_handle_.c_str(),
                kSessionIface,
                "Close",
                nullptr,
                nullptr,
                G_DBUS_CALL_FLAGS_NONE,
                1000,
                nullptr,
                &err
            );
            if (res) g_variant_unref(res);
            if (err) g_error_free(err);
        }
        session_handle_.clear();
        if (dbus_conn_) {
            g_object_unref(dbus_conn_);
            dbus_conn_ = nullptr;
        }

        has_format_ = false;
        stream_error_.store(false);
        monitor_idx_ = -1;
    }

    bool initialize(int monitor_idx) override {
        shutdown();
        std::call_once(g_pw_init_once, []() { pw_init(nullptr, nullptr); });

        std::string saved_token = load_restore_token(monitor_idx);
        uint32_t node_id = 0;
        int pw_fd = -1;

        if (!open_portal_screencast(monitor_idx, saved_token, node_id, pw_fd)) {
            if (!saved_token.empty()) {
                // Saved restore token expired or was revoked — clear and prompt interactively once
                clear_restore_token(monitor_idx);
                if (!open_portal_screencast(monitor_idx, "", node_id, pw_fd)) {
                    shutdown();
                    return false;
                }
            } else {
                shutdown();
                return false;
            }
        }

        pw_fd_ = pw_fd;
        if (!start_pipewire_stream(node_id)) {
            shutdown();
            return false;
        }

        monitor_idx_ = monitor_idx;
        return true;
    }

    CaptureStatus grab_downscaled_frame(std::vector<uint8_t>& out_rgb, int timeout_ms) override {
        if (monitor_idx_ < 0 || stream_error_.load()) {
            return CaptureStatus::Error;
        }

        std::unique_lock<std::mutex> lock(frame_mutex_);
        if (latest_seq_ == consumed_seq_ && timeout_ms > 0) {
            frame_cv_.wait_for(lock, std::chrono::milliseconds(timeout_ms), [this]() {
                return latest_seq_ != consumed_seq_ || stream_error_.load();
            });
        }

        if (stream_error_.load()) {
            return CaptureStatus::Error;
        }
        if (latest_seq_ == consumed_seq_ || latest_rgb_.empty()) {
            return CaptureStatus::NoNewFrame;
        }

        out_rgb = latest_rgb_;
        consumed_seq_ = latest_seq_;
        return CaptureStatus::NewFrame;
    }

private:
    std::string next_token(const char* prefix) {
        static std::atomic<uint64_t> counter{1};
        uint64_t id = counter.fetch_add(1);
        return std::string(prefix) + "_" + std::to_string(::getpid()) + "_" + std::to_string(id);
    }

    bool call_portal_request(
        GMainContext* ctx,
        const char* method_name,
        GVariant* params,
        const std::string& req_token,
        int timeout_ms,
        PortalResponseWaiter& waiter
    ) {
        std::string sender = sanitize_dbus_sender(g_dbus_connection_get_unique_name(dbus_conn_));
        waiter.expected_path = "/org/freedesktop/portal/desktop/request/" + sender + "/" + req_token;
        waiter.loop = g_main_loop_new(ctx, FALSE);
        waiter.completed = false;
        waiter.response_code = 2;

        // Subscribe BEFORE making the D-Bus call to prevent fast-response race conditions
        guint sub_id = g_dbus_connection_signal_subscribe(
            dbus_conn_,
            kPortalBusName,
            kRequestIface,
            "Response",
            nullptr,
            nullptr,
            G_DBUS_SIGNAL_FLAGS_NONE,
            &PortalResponseWaiter::on_signal,
            &waiter,
            nullptr
        );

        GError* err = nullptr;
        GVariant* reply = g_dbus_connection_call_sync(
            dbus_conn_,
            kPortalBusName,
            kPortalObjPath,
            kScreenCastIface,
            method_name,
            params,
            G_VARIANT_TYPE("(o)"),
            G_DBUS_CALL_FLAGS_NONE,
            10000,
            nullptr,
            &err
        );

        if (err || !reply) {
            if (err) {
                std::fprintf(stderr, "[OSCAP Wayland] Portal %s failed: %s\n", method_name, err->message);
                g_error_free(err);
            }
            g_dbus_connection_signal_unsubscribe(dbus_conn_, sub_id);
            g_main_loop_unref(waiter.loop);
            waiter.loop = nullptr;
            return false;
        }

        const gchar* actual_req_path = nullptr;
        g_variant_get(reply, "(&o)", &actual_req_path);
        if (actual_req_path && actual_req_path[0] != '\0') {
            waiter.expected_path = actual_req_path;
        }
        g_variant_unref(reply);

        if (!waiter.completed) {
            GSource* timer = g_timeout_source_new(static_cast<guint>(timeout_ms));
            g_source_set_callback(timer, &PortalResponseWaiter::on_timeout, &waiter, nullptr);
            g_source_attach(timer, ctx);

            g_main_loop_run(waiter.loop);

            g_source_destroy(timer);
            g_source_unref(timer);
        }

        g_dbus_connection_signal_unsubscribe(dbus_conn_, sub_id);
        g_main_loop_unref(waiter.loop);
        waiter.loop = nullptr;

        return waiter.completed && (waiter.response_code == 0);
    }

    bool open_portal_screencast(
        int monitor_idx,
        const std::string& restore_token,
        uint32_t& out_node_id,
        int& out_pw_fd
    ) {
        GMainContext* ctx = g_main_context_new();
        g_main_context_push_thread_default(ctx);

        struct ContextGuard {
            GMainContext* c;
            ~ContextGuard() {
                g_main_context_pop_thread_default(c);
                g_main_context_unref(c);
            }
        } guard{ctx};

        if (dbus_conn_) {
            g_object_unref(dbus_conn_);
            dbus_conn_ = nullptr;
        }

        GError* err = nullptr;
        dbus_conn_ = g_bus_get_sync(G_BUS_TYPE_SESSION, nullptr, &err);
        if (err || !dbus_conn_) {
            if (err) {
                std::fprintf(stderr, "[OSCAP Wayland] Session D-Bus error: %s\n", err->message);
                g_error_free(err);
            }
            return false;
        }

        // 1. CreateSession
        std::string req1 = next_token("oscap_req");
        std::string sess_tok = next_token("oscap_sess");
        GVariantBuilder b1;
        g_variant_builder_init(&b1, G_VARIANT_TYPE_VARDICT);
        g_variant_builder_add(&b1, "{sv}", "handle_token", g_variant_new_string(req1.c_str()));
        g_variant_builder_add(&b1, "{sv}", "session_handle_token", g_variant_new_string(sess_tok.c_str()));

        PortalResponseWaiter w1;
        if (!call_portal_request(ctx, "CreateSession", g_variant_new("(a{sv})", &b1), req1, 10000, w1) || !w1.results) {
            return false;
        }

        const gchar* sess_path = nullptr;
        if (g_variant_lookup(w1.results, "session_handle", "&s", &sess_path) && sess_path) {
            session_handle_ = sess_path;
        } else {
            std::string sender = sanitize_dbus_sender(g_dbus_connection_get_unique_name(dbus_conn_));
            session_handle_ = "/org/freedesktop/portal/desktop/session/" + sender + "/" + sess_tok;
        }

        // 2. SelectSources (types=1 Monitor, cursor_mode=1 Hidden, persist_mode=2 Persistent)
        std::string req2 = next_token("oscap_req");
        GVariantBuilder b2;
        g_variant_builder_init(&b2, G_VARIANT_TYPE_VARDICT);
        g_variant_builder_add(&b2, "{sv}", "handle_token", g_variant_new_string(req2.c_str()));
        g_variant_builder_add(&b2, "{sv}", "types", g_variant_new_uint32(1)); // 1 = MONITOR
        g_variant_builder_add(&b2, "{sv}", "multiple", g_variant_new_boolean(FALSE));
        g_variant_builder_add(&b2, "{sv}", "cursor_mode", g_variant_new_uint32(1)); // 1 = Hidden cursor
        g_variant_builder_add(&b2, "{sv}", "persist_mode", g_variant_new_uint32(2)); // 2 = Persist until revoked
        if (!restore_token.empty()) {
            g_variant_builder_add(&b2, "{sv}", "restore_token", g_variant_new_string(restore_token.c_str()));
        }

        PortalResponseWaiter w2;
        if (!call_portal_request(
                ctx,
                "SelectSources",
                g_variant_new("(oa{sv})", session_handle_.c_str(), &b2),
                req2,
                10000,
                w2
            )) {
            return false;
        }

        // 3. Start (shows Ubuntu screen-picker dialog on first run, 60s timeout for user approval)
        if (restore_token.empty()) {
            std::fprintf(stderr, "[OSCAP Wayland] Approve the Ubuntu Screen Share prompt to start Ambilight capture...\n");
        }
        std::string req3 = next_token("oscap_req");
        GVariantBuilder b3;
        g_variant_builder_init(&b3, G_VARIANT_TYPE_VARDICT);
        g_variant_builder_add(&b3, "{sv}", "handle_token", g_variant_new_string(req3.c_str()));

        PortalResponseWaiter w3;
        if (!call_portal_request(
                ctx,
                "Start",
                g_variant_new("(osa{sv})", session_handle_.c_str(), "", &b3),
                req3,
                60000,
                w3
            ) || !w3.results) {
            return false;
        }

        const gchar* new_restore_tok = nullptr;
        if (g_variant_lookup(w3.results, "restore_token", "&s", &new_restore_tok) && new_restore_tok) {
            save_restore_token(monitor_idx, new_restore_tok);
        }

        GVariant* streams_var = g_variant_lookup_value(w3.results, "streams", G_VARIANT_TYPE("a(ua{sv})"));
        if (!streams_var) {
            return false;
        }

        GVariantIter iter;
        g_variant_iter_init(&iter, streams_var);
        uint32_t found_node = 0;
        bool got_node = false;
        GVariant* stream_props = nullptr;
        while (g_variant_iter_next(&iter, "(u@a{sv})", &found_node, &stream_props)) {
            if (stream_props) g_variant_unref(stream_props);
            out_node_id = found_node;
            got_node = true;
            break;
        }
        g_variant_unref(streams_var);
        if (!got_node) {
            return false;
        }

        // 4. OpenPipeWireRemote -> obtain authenticated PipeWire socket FD
        GVariantBuilder b4;
        g_variant_builder_init(&b4, G_VARIANT_TYPE_VARDICT);
        GUnixFDList* fd_list = nullptr;
        GVariant* fd_reply = g_dbus_connection_call_with_unix_fd_list_sync(
            dbus_conn_,
            kPortalBusName,
            kPortalObjPath,
            kScreenCastIface,
            "OpenPipeWireRemote",
            g_variant_new("(oa{sv})", session_handle_.c_str(), &b4),
            G_VARIANT_TYPE("(h)"),
            G_DBUS_CALL_FLAGS_NONE,
            10000,
            nullptr,
            &fd_list,
            nullptr,
            &err
        );

        if (err || !fd_reply || !fd_list) {
            if (err) {
                std::fprintf(stderr, "[OSCAP Wayland] OpenPipeWireRemote failed: %s\n", err->message);
                g_error_free(err);
            }
            if (fd_reply) g_variant_unref(fd_reply);
            if (fd_list) g_object_unref(fd_list);
            return false;
        }

        gint32 fd_index = 0;
        g_variant_get(fd_reply, "(h)", &fd_index);
        g_variant_unref(fd_reply);

        int fd = g_unix_fd_list_get(fd_list, fd_index, &err);
        g_object_unref(fd_list);
        if (err || fd < 0) {
            if (err) g_error_free(err);
            return false;
        }

        out_pw_fd = fd;
        return true;
    }

    bool start_pipewire_stream(uint32_t node_id) {
        pw_loop_ = pw_thread_loop_new("oscap-pw", nullptr);
        if (!pw_loop_) return false;

        pw_context_ = pw_context_new(pw_thread_loop_get_loop(pw_loop_), nullptr, 0);
        if (!pw_context_) return false;

        if (pw_thread_loop_start(pw_loop_) < 0) {
            return false;
        }

        pw_thread_loop_lock(pw_loop_);

        // pw_context_connect_fd takes ownership of the passed file descriptor
        int fd_to_pass = pw_fd_;
        pw_fd_ = -1;
        pw_core_ = pw_context_connect_fd(pw_context_, fd_to_pass, nullptr, 0);
        if (!pw_core_) {
            pw_thread_loop_unlock(pw_loop_);
            return false;
        }

        pw_properties* props = pw_properties_new(
            PW_KEY_MEDIA_TYPE, "Video",
            PW_KEY_MEDIA_CATEGORY, "Capture",
            PW_KEY_MEDIA_ROLE, "Screen",
            nullptr
        );

        pw_stream_ = pw_stream_new(pw_core_, "OSCAP Ambilight Capture", props);
        if (!pw_stream_) {
            pw_thread_loop_unlock(pw_loop_);
            return false;
        }

        std::memset(&stream_events_, 0, sizeof(stream_events_));
        stream_events_.version = PW_VERSION_STREAM_EVENTS;
        stream_events_.state_changed = &WaylandPwCapturer::on_state_changed;
        stream_events_.param_changed = &WaylandPwCapturer::on_param_changed;
        stream_events_.process = &WaylandPwCapturer::on_process;

        pw_stream_add_listener(pw_stream_, &stream_listener_, &stream_events_, this);

        // Build SPA_PARAM_EnumFormat explicitly (strict ISO C++20 safe, no C99 compound-literal macros)
        uint8_t pod_buf[1024];
        spa_pod_builder b{};
        b.data = pod_buf;
        b.size = sizeof(pod_buf);

        spa_pod_frame f[2];
        spa_pod_builder_push_object(&b, &f[0], SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat);
        spa_pod_builder_prop(&b, SPA_FORMAT_mediaType, 0);
        spa_pod_builder_id(&b, SPA_MEDIA_TYPE_video);
        spa_pod_builder_prop(&b, SPA_FORMAT_mediaSubtype, 0);
        spa_pod_builder_id(&b, SPA_MEDIA_SUBTYPE_raw);

        // Supported SDR 8-bit & HDR 10-bit / F16 formats
        spa_pod_builder_prop(&b, SPA_FORMAT_VIDEO_format, 0);
        spa_pod_builder_push_choice(&b, &f[1], SPA_CHOICE_Enum, 0);
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_BGRx); // default
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_BGRx);
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_BGRA);
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_RGBx);
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_RGBA);
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_xRGB);
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_ARGB);
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_xBGR);
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_ABGR);
#ifdef SPA_VIDEO_FORMAT_BGR10A2_LE
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_BGR10A2_LE);
#endif
#ifdef SPA_VIDEO_FORMAT_RGB10A2_LE
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_RGB10A2_LE);
#endif
#ifdef SPA_VIDEO_FORMAT_RGBA_F16
        spa_pod_builder_id(&b, SPA_VIDEO_FORMAT_RGBA_F16);
#endif
        spa_pod_builder_pop(&b, &f[1]);

        spa_pod_builder_prop(&b, SPA_FORMAT_VIDEO_size, 0);
        spa_pod_builder_push_choice(&b, &f[1], SPA_CHOICE_Range, 0);
        spa_pod_builder_rectangle(&b, 1920, 1080);
        spa_pod_builder_rectangle(&b, 16, 16);
        spa_pod_builder_rectangle(&b, 8192, 8192);
        spa_pod_builder_pop(&b, &f[1]);

        spa_pod_builder_prop(&b, SPA_FORMAT_VIDEO_framerate, 0);
        spa_pod_builder_push_choice(&b, &f[1], SPA_CHOICE_Range, 0);
        spa_pod_builder_fraction(&b, 60, 1);
        spa_pod_builder_fraction(&b, 0, 1);
        spa_pod_builder_fraction(&b, 360, 1);
        spa_pod_builder_pop(&b, &f[1]);

        const spa_pod* params[1];
        params[0] = static_cast<const spa_pod*>(spa_pod_builder_pop(&b, &f[0]));

        int res = pw_stream_connect(
            pw_stream_,
            PW_DIRECTION_INPUT,
            node_id,
            static_cast<pw_stream_flags>(PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS),
            params,
            1
        );

        pw_thread_loop_unlock(pw_loop_);
        return res >= 0;
    }

    void build_sample_tables(int src_w, int src_h) {
        sample_x_.resize(kOutWidth * kTaps);
        sample_y_.resize(kOutHeight * kTaps);

        for (int ox = 0; ox < kOutWidth; ++ox) {
            for (int tx = 0; tx < kTaps; ++tx) {
                float u = (static_cast<float>(ox) + (static_cast<float>(tx) + 0.5f) / kTaps) / kOutWidth;
                sample_x_[ox * kTaps + tx] = std::clamp(static_cast<int>(u * src_w), 0, src_w - 1);
            }
        }
        for (int oy = 0; oy < kOutHeight; ++oy) {
            for (int ty = 0; ty < kTaps; ++ty) {
                float v = (static_cast<float>(oy) + (static_cast<float>(ty) + 0.5f) / kTaps) / kOutHeight;
                sample_y_[oy * kTaps + ty] = std::clamp(static_cast<int>(v * src_h), 0, src_h - 1);
            }
        }
    }

    static void on_state_changed(void* userdata, pw_stream_state /*old*/, pw_stream_state state, const char* error) {
        auto* self = static_cast<WaylandPwCapturer*>(userdata);
        if (!self) return;
        if (state == PW_STREAM_STATE_ERROR) {
            if (error) {
                std::fprintf(stderr, "[OSCAP PipeWire] Stream error: %s\n", error);
            }
            self->stream_error_.store(true);
            self->frame_cv_.notify_all();
        }
    }

    static void on_param_changed(void* userdata, uint32_t id, const spa_pod* param) {
        auto* self = static_cast<WaylandPwCapturer*>(userdata);
        if (!self || !param || id != SPA_PARAM_Format) return;

        spa_video_info_raw info{};
        if (spa_format_video_raw_parse(param, &info) < 0) {
            return;
        }
        if (info.size.width <= 0 || info.size.height <= 0) {
            return;
        }

        self->video_info_ = info;
        self->build_sample_tables(static_cast<int>(info.size.width), static_cast<int>(info.size.height));
        self->has_format_ = true;

        // Explicitly request CPU-mappable linear MemFd/MemPtr buffers (avoids tiled GPU DmaBuf on GNOME 46+)
        uint8_t params_buf[256];
        spa_pod_builder b{};
        b.data = params_buf;
        b.size = sizeof(params_buf);

        spa_pod_frame f;
        spa_pod_builder_push_object(&b, &f, SPA_TYPE_OBJECT_ParamBuffers, SPA_PARAM_Buffers);
        spa_pod_builder_prop(&b, SPA_PARAM_BUFFERS_dataType, 0);
        spa_pod_builder_int(&b, (1 << SPA_DATA_MemFd) | (1 << SPA_DATA_MemPtr));
        const spa_pod* buf_params[1];
        buf_params[0] = static_cast<const spa_pod*>(spa_pod_builder_pop(&b, &f));
        pw_stream_update_params(self->pw_stream_, buf_params, 1);
    }

    static inline void decode_pixel_rgb(spa_video_format fmt, const uint8_t* p, uint8_t& r, uint8_t& g, uint8_t& b) {
        switch (fmt) {
            case SPA_VIDEO_FORMAT_BGRx:
            case SPA_VIDEO_FORMAT_BGRA:
                b = p[0]; g = p[1]; r = p[2];
                return;
            case SPA_VIDEO_FORMAT_RGBx:
            case SPA_VIDEO_FORMAT_RGBA:
                r = p[0]; g = p[1]; b = p[2];
                return;
            case SPA_VIDEO_FORMAT_xRGB:
            case SPA_VIDEO_FORMAT_ARGB:
                r = p[1]; g = p[2]; b = p[3];
                return;
            case SPA_VIDEO_FORMAT_xBGR:
            case SPA_VIDEO_FORMAT_ABGR:
                b = p[1]; g = p[2]; r = p[3];
                return;
#ifdef SPA_VIDEO_FORMAT_BGR10A2_LE
            case SPA_VIDEO_FORMAT_BGR10A2_LE: {
                uint32_t px = 0;
                std::memcpy(&px, p, sizeof(uint32_t));
                b = static_cast<uint8_t>((px >> 2) & 0xFFu);
                g = static_cast<uint8_t>((px >> 12) & 0xFFu);
                r = static_cast<uint8_t>((px >> 22) & 0xFFu);
                return;
            }
#endif
#ifdef SPA_VIDEO_FORMAT_RGB10A2_LE
            case SPA_VIDEO_FORMAT_RGB10A2_LE: {
                uint32_t px = 0;
                std::memcpy(&px, p, sizeof(uint32_t));
                r = static_cast<uint8_t>((px >> 2) & 0xFFu);
                g = static_cast<uint8_t>((px >> 12) & 0xFFu);
                b = static_cast<uint8_t>((px >> 22) & 0xFFu);
                return;
            }
#endif
#ifdef SPA_VIDEO_FORMAT_RGBA_F16
            case SPA_VIDEO_FORMAT_RGBA_F16: {
                uint16_t hr = 0, hg = 0, hb = 0;
                std::memcpy(&hr, p + 0, sizeof(uint16_t));
                std::memcpy(&hg, p + 2, sizeof(uint16_t));
                std::memcpy(&hb, p + 4, sizeof(uint16_t));
                r = linear_hdr_to_srgb_u8(fp16_to_float(hr));
                g = linear_hdr_to_srgb_u8(fp16_to_float(hg));
                b = linear_hdr_to_srgb_u8(fp16_to_float(hb));
                return;
            }
#endif
            default:
                b = p[0]; g = p[1]; r = p[2];
                return;
        }
    }

    static int bytes_per_pixel_for(spa_video_format fmt) {
#ifdef SPA_VIDEO_FORMAT_RGBA_F16
        if (fmt == SPA_VIDEO_FORMAT_RGBA_F16) return 8;
#endif
        return 4;
    }

    static void on_process(void* userdata) {
        auto* self = static_cast<WaylandPwCapturer*>(userdata);
        if (!self || !self->pw_stream_) return;

        // Drain queue to always sample the freshest frame
        pw_buffer* latest_buf = nullptr;
        while (pw_buffer* b = pw_stream_dequeue_buffer(self->pw_stream_)) {
            if (latest_buf) {
                pw_stream_queue_buffer(self->pw_stream_, latest_buf);
            }
            latest_buf = b;
        }

        if (!latest_buf) return;

        struct BufferRequeuer {
            pw_stream* s;
            pw_buffer* b;
            ~BufferRequeuer() { pw_stream_queue_buffer(s, b); }
        } requeuer{self->pw_stream_, latest_buf};

        if (!self->has_format_ || !latest_buf->buffer || latest_buf->buffer->n_datas == 0) {
            return;
        }

        spa_data* d = &latest_buf->buffer->datas[0];
        if (!d->chunk || d->chunk->size == 0) {
            return;
        }

        const uint8_t* mapped_base = nullptr;
        void* temp_mmap = MAP_FAILED;
        size_t temp_mmap_len = 0;

        if (d->data != nullptr) {
            mapped_base = static_cast<const uint8_t*>(d->data);
        } else if (d->fd >= 0 && d->maxsize > 0) {
            temp_mmap_len = d->maxsize;
            temp_mmap = ::mmap(nullptr, temp_mmap_len, PROT_READ, MAP_SHARED, static_cast<int>(d->fd), d->mapoffset);
            if (temp_mmap != MAP_FAILED) {
                mapped_base = static_cast<const uint8_t*>(temp_mmap);
            }
        }

        if (!mapped_base) {
            return;
        }

        const int src_w = static_cast<int>(self->video_info_.size.width);
        const int src_h = static_cast<int>(self->video_info_.size.height);
        const spa_video_format fmt = self->video_info_.format;
        const int bpp = bytes_per_pixel_for(fmt);
        const int stride = (d->chunk->stride > 0) ? d->chunk->stride : (src_w * bpp);
        const uint8_t* pixels = mapped_base + d->chunk->offset;

        self->scratch_rgb_.resize(static_cast<size_t>(kOutWidth) * kOutHeight * 3);
        uint8_t* dst = self->scratch_rgb_.data();

        for (int oy = 0; oy < kOutHeight; ++oy) {
            const int* ys = &self->sample_y_[oy * kTaps];
            for (int ox = 0; ox < kOutWidth; ++ox) {
                const int* xs = &self->sample_x_[ox * kTaps];
                uint32_t sum_r = 0, sum_g = 0, sum_b = 0;

                for (int ty = 0; ty < kTaps; ++ty) {
                    const uint8_t* row = pixels + static_cast<size_t>(ys[ty]) * stride;
                    for (int tx = 0; tx < kTaps; ++tx) {
                        uint8_t r = 0, g = 0, b = 0;
                        decode_pixel_rgb(fmt, row + xs[tx] * bpp, r, g, b);
                        sum_r += r;
                        sum_g += g;
                        sum_b += b;
                    }
                }

                dst[0] = static_cast<uint8_t>((sum_r + 8u) >> 4);
                dst[1] = static_cast<uint8_t>((sum_g + 8u) >> 4);
                dst[2] = static_cast<uint8_t>((sum_b + 8u) >> 4);
                dst += 3;
            }
        }

        if (temp_mmap != MAP_FAILED) {
            ::munmap(temp_mmap, temp_mmap_len);
        }

        {
            std::lock_guard<std::mutex> lock(self->frame_mutex_);
            self->latest_rgb_ = self->scratch_rgb_;
            ++self->latest_seq_;
        }
        self->frame_cv_.notify_one();
    }

    int monitor_idx_ = -1;
    GDBusConnection* dbus_conn_ = nullptr;
    std::string session_handle_;
    int pw_fd_ = -1;

    pw_thread_loop* pw_loop_ = nullptr;
    pw_context* pw_context_ = nullptr;
    pw_core* pw_core_ = nullptr;
    pw_stream* pw_stream_ = nullptr;
    spa_hook stream_listener_{};
    pw_stream_events stream_events_{};

    bool has_format_ = false;
    spa_video_info_raw video_info_{};
    std::vector<int> sample_x_;
    std::vector<int> sample_y_;
    std::vector<uint8_t> scratch_rgb_;

    std::mutex frame_mutex_;
    std::condition_variable frame_cv_;
    std::vector<uint8_t> latest_rgb_;
    uint64_t latest_seq_ = 0;
    uint64_t consumed_seq_ = 0;
    std::atomic<bool> stream_error_{false};
};

} // namespace

std::unique_ptr<IScreenCapturer> create_wayland_pw_capturer() {
    return std::make_unique<WaylandPwCapturer>();
}

#else // !OSCAP_HAVE_PIPEWIRE

std::unique_ptr<IScreenCapturer> create_wayland_pw_capturer() {
    return nullptr;
}

#endif // OSCAP_HAVE_PIPEWIRE

#endif // !_WIN32
