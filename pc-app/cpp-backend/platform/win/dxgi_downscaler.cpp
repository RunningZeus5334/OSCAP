#include "platform/win/dxgi_downscaler.h"
#include <d3dcompiler.h>
#include <cstdio>
#include <cstring>
#include <memory>
#include <string>
#include <vector>

namespace {

const char* kDownscaleHlsl = R"(
Texture2D screenTex : register(t0);
SamplerState linearSamp : register(s0);

cbuffer Params : register(b0) {
    float2 invOutSize;
    int rotation;
    float pad;
};

struct VSOut {
    float4 pos : SV_POSITION;
    float2 uv  : TEXCOORD0;
};

VSOut VSMain(uint id : SV_VertexID) {
    VSOut o;
    o.uv = float2((id << 1) & 2, id & 2);
    o.pos = float4(o.uv * float2(2.0f, -2.0f) + float2(-1.0f, 1.0f), 0.0f, 1.0f);
    return o;
}

float2 RotateUV(float2 uv) {
    if (rotation == 2) {          // DXGI_MODE_ROTATION_ROTATE90
        return float2(uv.y, 1.0f - uv.x);
    } else if (rotation == 3) {   // DXGI_MODE_ROTATION_ROTATE180
        return float2(1.0f - uv.x, 1.0f - uv.y);
    } else if (rotation == 4) {   // DXGI_MODE_ROTATION_ROTATE270
        return float2(1.0f - uv.y, uv.x);
    }
    return uv;
}

// 4-tap bilinear box filter (16 source pixels averaged per output pixel)
float4 PSMain(VSOut inp) : SV_TARGET {
    float2 d = invOutSize * 0.25f;
    float4 c0 = screenTex.Sample(linearSamp, RotateUV(inp.uv + float2(-d.x, -d.y)));
    float4 c1 = screenTex.Sample(linearSamp, RotateUV(inp.uv + float2( d.x, -d.y)));
    float4 c2 = screenTex.Sample(linearSamp, RotateUV(inp.uv + float2(-d.x,  d.y)));
    float4 c3 = screenTex.Sample(linearSamp, RotateUV(inp.uv + float2( d.x,  d.y)));
    return (c0 + c1 + c2 + c3) * 0.25f;
}
)";

struct alignas(16) ShaderParams {
    float inv_out_w;
    float inv_out_h;
    int32_t rotation;
    float pad1;
};

struct DxgiMatchedOutput {
    ComPtr<IDXGIAdapter1> adapter;
    ComPtr<IDXGIOutput> output;
};

bool find_global_dxgi_output(int requested_idx, DxgiMatchedOutput& out_match) {
    ComPtr<IDXGIFactory1> factory;
    if (FAILED(CreateDXGIFactory1(__uuidof(IDXGIFactory1), factory.put_void()))) {
        return false;
    }

    DxgiMatchedOutput first_valid;
    bool have_first = false;
    int global_idx = 0;

    for (UINT a = 0;; ++a) {
        ComPtr<IDXGIAdapter1> adapter;
        if (factory->EnumAdapters1(a, adapter.put()) == DXGI_ERROR_NOT_FOUND) {
            break;
        }
        DXGI_ADAPTER_DESC1 adesc{};
        adapter->GetDesc1(&adesc);
        if (adesc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) {
            continue;
        }

        for (UINT o = 0;; ++o) {
            ComPtr<IDXGIOutput> output;
            if (adapter->EnumOutputs(o, output.put()) == DXGI_ERROR_NOT_FOUND) {
                break;
            }
            DXGI_OUTPUT_DESC odesc{};
            if (FAILED(output->GetDesc(&odesc)) || !odesc.AttachedToDesktop) {
                continue;
            }

            if (!have_first) {
                // Re-query fresh ComPtr references for fallback 0
                factory->EnumAdapters1(a, first_valid.adapter.put());
                adapter->EnumOutputs(o, first_valid.output.put());
                have_first = true;
            }

            if (global_idx == requested_idx) {
                factory->EnumAdapters1(a, out_match.adapter.put());
                adapter->EnumOutputs(o, out_match.output.put());
                return true;
            }
            ++global_idx;
        }
    }

    if (have_first) {
        out_match.adapter.reset();
        out_match.output.reset();
        // Transfer fallback primary/first output
        if (first_valid.adapter && first_valid.output) {
            first_valid.adapter->QueryInterface(__uuidof(IDXGIAdapter1), out_match.adapter.put_void());
            first_valid.output->QueryInterface(__uuidof(IDXGIOutput), out_match.output.put_void());
            return true;
        }
    }
    return false;
}

} // namespace

DxgiGpuDownscaler::DxgiGpuDownscaler() = default;

DxgiGpuDownscaler::~DxgiGpuDownscaler() {
    shutdown();
}

void DxgiGpuDownscaler::shutdown() {
    duplication_.reset();
    staging_tex_.reset();
    rtv_.reset();
    rt_tex_.reset();
    cb_params_.reset();
    sampler_.reset();
    ps_.reset();
    vs_.reset();
    context_.reset();
    device_.reset();
    monitor_idx_ = -1;
}

bool DxgiGpuDownscaler::initialize(int monitor_idx) {
    shutdown();

    DxgiMatchedOutput matched;
    bool found_specific = find_global_dxgi_output(monitor_idx, matched);

    D3D_FEATURE_LEVEL feature_levels[] = {
        D3D_FEATURE_LEVEL_11_1,
        D3D_FEATURE_LEVEL_11_0
    };
    D3D_FEATURE_LEVEL achieved{};

    IDXGIAdapter* target_adapter = found_specific ? matched.adapter.get() : nullptr;
    D3D_DRIVER_TYPE driver_type = target_adapter ? D3D_DRIVER_TYPE_UNKNOWN : D3D_DRIVER_TYPE_HARDWARE;

    HRESULT hr = D3D11CreateDevice(
        target_adapter,
        driver_type,
        nullptr,
        D3D11_CREATE_DEVICE_BGRA_SUPPORT,
        feature_levels,
        2,
        D3D11_SDK_VERSION,
        device_.put(),
        &achieved,
        context_.put()
    );
    if (FAILED(hr)) {
        return false;
    }

    if (!create_d3d_resources()) {
        shutdown();
        return false;
    }

    if (!init_duplication(monitor_idx)) {
        shutdown();
        return false;
    }

    monitor_idx_ = monitor_idx;
    return true;
}

bool DxgiGpuDownscaler::create_d3d_resources() {
    ComPtr<ID3DBlob> vs_blob;
    ComPtr<ID3DBlob> ps_blob;
    ComPtr<ID3DBlob> err_blob;

    HRESULT hr = D3DCompile(
        kDownscaleHlsl, std::strlen(kDownscaleHlsl),
        nullptr, nullptr, nullptr,
        "VSMain", "vs_5_0", 0, 0,
        vs_blob.put(), err_blob.put()
    );
    if (FAILED(hr)) return false;

    hr = D3DCompile(
        kDownscaleHlsl, std::strlen(kDownscaleHlsl),
        nullptr, nullptr, nullptr,
        "PSMain", "ps_5_0", 0, 0,
        ps_blob.put(), err_blob.put()
    );
    if (FAILED(hr)) return false;

    if (FAILED(device_->CreateVertexShader(vs_blob->GetBufferPointer(), vs_blob->GetBufferSize(), nullptr, vs_.put()))) {
        return false;
    }
    if (FAILED(device_->CreatePixelShader(ps_blob->GetBufferPointer(), ps_blob->GetBufferSize(), nullptr, ps_.put()))) {
        return false;
    }

    D3D11_SAMPLER_DESC samp_desc{};
    samp_desc.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
    samp_desc.AddressU = D3D11_TEXTURE_ADDRESS_CLAMP;
    samp_desc.AddressV = D3D11_TEXTURE_ADDRESS_CLAMP;
    samp_desc.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
    samp_desc.ComparisonFunc = D3D11_COMPARISON_NEVER;
    samp_desc.MinLOD = 0.0f;
    samp_desc.MaxLOD = D3D11_FLOAT32_MAX;
    if (FAILED(device_->CreateSamplerState(&samp_desc, sampler_.put()))) {
        return false;
    }

    ShaderParams params{};
    params.inv_out_w = 1.0f / static_cast<float>(kOutWidth);
    params.inv_out_h = 1.0f / static_cast<float>(kOutHeight);
    params.rotation = static_cast<int32_t>(DXGI_MODE_ROTATION_IDENTITY);

    D3D11_BUFFER_DESC cb_desc{};
    cb_desc.ByteWidth = sizeof(ShaderParams);
    cb_desc.Usage = D3D11_USAGE_DEFAULT;
    cb_desc.BindFlags = D3D11_BIND_CONSTANT_BUFFER;

    D3D11_SUBRESOURCE_DATA cb_init{};
    cb_init.pSysMem = &params;
    if (FAILED(device_->CreateBuffer(&cb_desc, &cb_init, cb_params_.put()))) {
        return false;
    }

    // GPU RenderTarget texture (160x90)
    D3D11_TEXTURE2D_DESC rt_desc{};
    rt_desc.Width = kOutWidth;
    rt_desc.Height = kOutHeight;
    rt_desc.MipLevels = 1;
    rt_desc.ArraySize = 1;
    rt_desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
    rt_desc.SampleDesc.Count = 1;
    rt_desc.Usage = D3D11_USAGE_DEFAULT;
    rt_desc.BindFlags = D3D11_BIND_RENDER_TARGET;
    if (FAILED(device_->CreateTexture2D(&rt_desc, nullptr, rt_tex_.put()))) {
        return false;
    }
    if (FAILED(device_->CreateRenderTargetView(rt_tex_.get(), nullptr, rtv_.put()))) {
        return false;
    }

    // CPU-readable Staging texture (160x90 -> only 57.6 KB)
    D3D11_TEXTURE2D_DESC st_desc = rt_desc;
    st_desc.Usage = D3D11_USAGE_STAGING;
    st_desc.BindFlags = 0;
    st_desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    if (FAILED(device_->CreateTexture2D(&st_desc, nullptr, staging_tex_.put()))) {
        return false;
    }

    return true;
}

bool DxgiGpuDownscaler::init_duplication(int monitor_idx) {
    duplication_.reset();

    DxgiMatchedOutput matched;
    ComPtr<IDXGIOutput> output;

    if (find_global_dxgi_output(monitor_idx, matched) && matched.output) {
        matched.output->QueryInterface(__uuidof(IDXGIOutput), output.put_void());
    } else {
        ComPtr<IDXGIDevice> dxgi_device;
        if (FAILED(device_->QueryInterface(__uuidof(IDXGIDevice), dxgi_device.put_void()))) {
            return false;
        }
        ComPtr<IDXGIAdapter> adapter;
        if (FAILED(dxgi_device->GetAdapter(adapter.put()))) {
            return false;
        }
        if (FAILED(adapter->EnumOutputs(0, output.put()))) {
            return false;
        }
    }

    ComPtr<IDXGIOutput1> output1;
    if (FAILED(output->QueryInterface(__uuidof(IDXGIOutput1), output1.put_void()))) {
        return false;
    }

    HRESULT hr = output1->DuplicateOutput(device_.get(), duplication_.put());
    if (hr == E_ACCESSDENIED || hr == DXGI_ERROR_ACCESS_DENIED) {
        Sleep(50);
        return false;
    }
    if (FAILED(hr)) {
        return false;
    }

    DXGI_OUTDUPL_DESC dupl_desc{};
    duplication_->GetDesc(&dupl_desc);
    rotation_ = dupl_desc.Rotation;
    if (rotation_ < DXGI_MODE_ROTATION_IDENTITY || rotation_ > DXGI_MODE_ROTATION_ROTATE270) {
        DXGI_OUTPUT_DESC odesc{};
        if (SUCCEEDED(output->GetDesc(&odesc))) {
            rotation_ = odesc.Rotation;
        } else {
            rotation_ = DXGI_MODE_ROTATION_IDENTITY;
        }
    }

    if (cb_params_ && context_) {
        ShaderParams params{};
        params.inv_out_w = 1.0f / static_cast<float>(kOutWidth);
        params.inv_out_h = 1.0f / static_cast<float>(kOutHeight);
        params.rotation = static_cast<int32_t>(rotation_);
        context_->UpdateSubresource(cb_params_.get(), 0, nullptr, &params, 0, 0);
    }

    return true;
}

CaptureStatus DxgiGpuDownscaler::grab_downscaled_frame(std::vector<uint8_t>& out_rgb, int timeout_ms) {
    if (!duplication_) {
        if (monitor_idx_ < 0 || !init_duplication(monitor_idx_)) {
            return CaptureStatus::Error;
        }
    }

    DXGI_OUTDUPL_FRAME_INFO frame_info{};
    ComPtr<IDXGIResource> desktop_res;
    HRESULT hr = duplication_->AcquireNextFrame(static_cast<UINT>(timeout_ms), &frame_info, desktop_res.put());

    if (hr == DXGI_ERROR_WAIT_TIMEOUT) {
        return CaptureStatus::NoNewFrame;
    }
    if (hr == DXGI_ERROR_ACCESS_LOST || hr == DXGI_ERROR_ACCESS_DENIED ||
        hr == E_ACCESSDENIED || hr == DXGI_ERROR_INVALID_CALL) {
        duplication_.reset();
        return CaptureStatus::Error;
    }
    if (FAILED(hr)) {
        return CaptureStatus::Error;
    }

    struct FrameReleaser {
        IDXGIOutputDuplication* dup;
        ~FrameReleaser() { if (dup) dup->ReleaseFrame(); }
    } releaser{duplication_.get()};

    if (frame_info.LastPresentTime.QuadPart == 0) {
        return CaptureStatus::NoNewFrame;
    }

    ComPtr<ID3D11Texture2D> desktop_tex;
    if (FAILED(desktop_res->QueryInterface(__uuidof(ID3D11Texture2D), desktop_tex.put_void()))) {
        return CaptureStatus::Error;
    }

    ComPtr<ID3D11ShaderResourceView> srv;
    if (FAILED(device_->CreateShaderResourceView(desktop_tex.get(), nullptr, srv.put()))) {
        return CaptureStatus::Error;
    }

    D3D11_VIEWPORT vp{};
    vp.Width = static_cast<float>(kOutWidth);
    vp.Height = static_cast<float>(kOutHeight);
    vp.MinDepth = 0.0f;
    vp.MaxDepth = 1.0f;

    ID3D11RenderTargetView* rtv_ptr = rtv_.get();
    ID3D11ShaderResourceView* srv_ptr = srv.get();
    ID3D11SamplerState* samp_ptr = sampler_.get();
    ID3D11Buffer* cb_ptr = cb_params_.get();

    context_->IASetInputLayout(nullptr);
    context_->IASetPrimitiveTopology(D3D11_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    context_->VSSetShader(vs_.get(), nullptr, 0);
    context_->PSSetShader(ps_.get(), nullptr, 0);
    context_->PSSetConstantBuffers(0, 1, &cb_ptr);
    context_->PSSetShaderResources(0, 1, &srv_ptr);
    context_->PSSetSamplers(0, 1, &samp_ptr);
    context_->RSSetViewports(1, &vp);
    context_->OMSetRenderTargets(1, &rtv_ptr, nullptr);

    context_->Draw(3, 0);

    ID3D11ShaderResourceView* null_srv = nullptr;
    context_->PSSetShaderResources(0, 1, &null_srv);

    context_->CopyResource(staging_tex_.get(), rt_tex_.get());

    D3D11_MAPPED_SUBRESOURCE mapped{};
    if (FAILED(context_->Map(staging_tex_.get(), 0, D3D11_MAP_READ, 0, &mapped))) {
        return CaptureStatus::Error;
    }

    out_rgb.resize(static_cast<size_t>(kOutWidth) * kOutHeight * 3);
    const uint8_t* src_base = static_cast<const uint8_t*>(mapped.pData);
    uint8_t* dst = out_rgb.data();

    for (int y = 0; y < kOutHeight; ++y) {
        const uint8_t* row = src_base + static_cast<size_t>(y) * mapped.RowPitch;
        for (int x = 0; x < kOutWidth; ++x) {
            dst[0] = row[x * 4 + 2];
            dst[1] = row[x * 4 + 1];
            dst[2] = row[x * 4 + 0];
            dst += 3;
        }
    }

    context_->Unmap(staging_tex_.get(), 0);
    return CaptureStatus::NewFrame;
}

std::unique_ptr<IScreenCapturer> create_platform_capturer() {
    return std::make_unique<DxgiGpuDownscaler>();
}

std::vector<PlatformMonitorInfo> enumerate_platform_monitors() {
    std::vector<PlatformMonitorInfo> result;
    ComPtr<IDXGIFactory1> factory;
    if (FAILED(CreateDXGIFactory1(__uuidof(IDXGIFactory1), factory.put_void()))) {
        return result;
    }

    int global_idx = 0;
    for (UINT a = 0;; ++a) {
        ComPtr<IDXGIAdapter1> adapter;
        if (factory->EnumAdapters1(a, adapter.put()) == DXGI_ERROR_NOT_FOUND) {
            break;
        }
        DXGI_ADAPTER_DESC1 adesc{};
        adapter->GetDesc1(&adesc);
        if (adesc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) {
            continue;
        }

        for (UINT o = 0;; ++o) {
            ComPtr<IDXGIOutput> output;
            if (adapter->EnumOutputs(o, output.put()) == DXGI_ERROR_NOT_FOUND) {
                break;
            }
            DXGI_OUTPUT_DESC odesc{};
            if (FAILED(output->GetDesc(&odesc)) || !odesc.AttachedToDesktop) {
                continue;
            }

            PlatformMonitorInfo info{};
            info.index = global_idx;
            info.width = static_cast<int>(odesc.DesktopCoordinates.right - odesc.DesktopCoordinates.left);
            info.height = static_cast<int>(odesc.DesktopCoordinates.bottom - odesc.DesktopCoordinates.top);

            MONITORINFOEXA mi{};
            mi.cbSize = sizeof(mi);
            if (odesc.Monitor && GetMonitorInfoA(odesc.Monitor, &mi)) {
                info.is_primary = (mi.dwFlags & MONITORINFOF_PRIMARY) != 0;

                // Query true physical unscaled pixel resolution (ignores DPI scaling without shrinking GUI)
                DEVMODEA dm{};
                dm.dmSize = sizeof(dm);
                if (EnumDisplaySettingsA(mi.szDevice, ENUM_CURRENT_SETTINGS, &dm)) {
                    if (dm.dmPelsWidth > 0 && dm.dmPelsHeight > 0) {
                        info.width = static_cast<int>(dm.dmPelsWidth);
                        info.height = static_cast<int>(dm.dmPelsHeight);
                    }
                }

                // Friendly monitor name if available via EnumDisplayDevicesA
                DISPLAY_DEVICEA dd{};
                dd.cb = sizeof(dd);
                if (EnumDisplayDevicesA(mi.szDevice, 0, &dd, 0) && dd.DeviceString[0] != '\0') {
                    info.name = dd.DeviceString;
                } else {
                    const char* slash = std::strrchr(mi.szDevice, '\\');
                    info.name = slash ? (slash + 1) : mi.szDevice;
                }
            } else {
                info.is_primary = (global_idx == 0);
                info.name = "Display " + std::to_string(global_idx + 1);
            }

            result.push_back(info);
            ++global_idx;
        }
    }
    return result;
}
