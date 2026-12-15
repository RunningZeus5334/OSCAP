#pragma once

#ifndef WIN32_LEAN_AND_MEAN
  #define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
  #define NOMINMAX
#endif

#include <windows.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <stdint.h>
#include <vector>

// Minimal RAII ComPtr so code compiles cleanly on both MinGW-w64 and MSVC
template <typename T>
class ComPtr {
public:
    ComPtr() : ptr_(nullptr) {}
    ~ComPtr() { reset(); }
    ComPtr(const ComPtr&) = delete;
    ComPtr& operator=(const ComPtr&) = delete;

    T* get() const { return ptr_; }
    T* operator->() const { return ptr_; }
    T** put() { reset(); return &ptr_; }
    void** put_void() { reset(); return reinterpret_cast<void**>(&ptr_); }
    explicit operator bool() const { return ptr_ != nullptr; }

    void reset() {
        if (ptr_) {
            ptr_->Release();
            ptr_ = nullptr;
        }
    }

private:
    T* ptr_;
};

enum class CaptureStatus {
    NewFrame,
    NoNewFrame,
    Error
};

class DxgiGpuDownscaler {
public:
    static constexpr int kOutWidth = 160;
    static constexpr int kOutHeight = 90;

    DxgiGpuDownscaler();
    ~DxgiGpuDownscaler();

    bool initialize(int monitor_idx);
    void shutdown();

    // Captures screen and downscales on GPU to 160x90 RGB float/uint8 buffer
    CaptureStatus grab_downscaled_frame(std::vector<uint8_t>& out_rgb, int timeout_ms = 2);

    int monitor_index() const { return monitor_idx_; }

private:
    bool create_d3d_resources();
    bool init_duplication(int monitor_idx);

    int monitor_idx_ = -1;
    ComPtr<ID3D11Device> device_;
    ComPtr<ID3D11DeviceContext> context_;
    ComPtr<IDXGIOutputDuplication> duplication_;

    ComPtr<ID3D11VertexShader> vs_;
    ComPtr<ID3D11PixelShader> ps_;
    ComPtr<ID3D11SamplerState> sampler_;
    ComPtr<ID3D11Buffer> cb_params_;

    ComPtr<ID3D11Texture2D> rt_tex_;
    ComPtr<ID3D11RenderTargetView> rtv_;
    ComPtr<ID3D11Texture2D> staging_tex_;
};