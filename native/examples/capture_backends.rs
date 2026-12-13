//! Run with cargo run --release --example capture_backends on an interactive Windows desktop.
//! Paint only a disposable, non-activating test window. No input or saved screen data.
#[cfg(not(windows))]
fn main() {
    eprintln!("This benchmark requires Windows");
}

#[cfg(windows)]
fn main() -> windows::core::Result<()> {
    win::run()
}

#[cfg(windows)]
mod win {
    use std::time::{Duration, Instant};
    use windows::{
        core::{factory, w, Interface, Result},
        Graphics::{
            Capture::*,
            DirectX::{Direct3D11::IDirect3DDevice, DirectXPixelFormat},
        },
        Win32::{
            Foundation::{COLORREF, E_FAIL, HMODULE, HWND, RECT},
            Graphics::{
                Direct3D::D3D_DRIVER_TYPE_HARDWARE,
                Direct3D11::*,
                Dxgi::{Common::*, *},
                Gdi::*,
            },
            System::WinRT::{Direct3D11::*, Graphics::Capture::IGraphicsCaptureItemInterop, *},
            UI::WindowsAndMessaging::*,
        },
    };

    const WIDTH: i32 = 960;
    const HEIGHT: i32 = 540;
    const STRIDE: usize = WIDTH as usize * 4;
    const BYTES: usize = STRIDE * HEIGHT as usize;

    struct Window(HWND);
    impl Drop for Window {
        fn drop(&mut self) {
            unsafe {
                let _ = DestroyWindow(self.0);
            }
        }
    }

    // The same destination format and pitch for all three paths. Only the
    // rectangle occupied by our fixture is copied out of GPU memory.
    struct Readback {
        context: ID3D11DeviceContext,
        staging: ID3D11Texture2D,
        pixels: Vec<u8>,
    }
    impl Readback {
        unsafe fn copy(&mut self, frame: &ID3D11Texture2D, x: u32, y: u32) -> Result<u8> {
            let mut desc = D3D11_TEXTURE2D_DESC::default();
            frame.GetDesc(&mut desc);
            let rect = D3D11_BOX {
                left: x,
                top: y,
                right: x + WIDTH as u32,
                bottom: y + HEIGHT as u32,
                front: 0,
                back: 1,
            };
            if rect.right > desc.Width
                || rect.bottom > desc.Height
                || desc.Format != DXGI_FORMAT_B8G8R8A8_UNORM
            {
                return Err(E_FAIL.into());
            }
            self.context
                .CopySubresourceRegion(&self.staging, 0, 0, 0, 0, frame, 0, Some(&rect));
            let mut map = D3D11_MAPPED_SUBRESOURCE::default();
            self.context
                .Map(&self.staging, 0, D3D11_MAP_READ, 0, Some(&mut map))?;
            if map.pData.is_null() || (map.RowPitch as usize) < STRIDE {
                self.context.Unmap(&self.staging, 0);
                return Err(E_FAIL.into());
            }
            // Map owns height rows with RowPitch bytes until Unmap. Do not
            // read driver padding or keep a borrowed pointer across frames.
            for (i, row) in self
                .pixels
                .as_chunks_mut::<STRIDE>()
                .0
                .iter_mut()
                .enumerate()
            {
                let src = map.pData.cast::<u8>().add(i * map.RowPitch as usize);
                std::ptr::copy_nonoverlapping(src, row.as_mut_ptr(), STRIDE);
            }
            self.context.Unmap(&self.staging, 0);
            Ok(self.pixels[STRIDE * 32 + 32 * 4 + 2])
        }
    }

    unsafe fn samples(name: &str, hwnd: HWND, mut read: impl FnMut() -> Result<u8>) -> Result<()> {
        let mut latencies = Vec::new();
        let mut waits = 0;
        let mut misses = 0;
        let mut total = Instant::now();
        for i in 0..65 {
            if i == 5 {
                total = Instant::now();
            }
            let marker = (32 + i * 3) as u8;
            let dc = GetDC(Some(hwnd));
            let brush = CreateSolidBrush(COLORREF(0x996600 | marker as u32));
            let filled = FillRect(
                dc,
                &RECT {
                    left: 0,
                    top: 0,
                    right: WIDTH,
                    bottom: HEIGHT,
                },
                brush,
            );
            let _ = DeleteObject(brush.into());
            ReleaseDC(Some(hwnd), dc);
            GdiFlush().ok()?;
            if filled == 0 {
                return Err(E_FAIL.into());
            }
            let start = Instant::now();
            // Do not give a stale surface credit for a fast capture.
            loop {
                let value = read()?;
                if value == marker {
                    if i >= 5 {
                        latencies.push(start.elapsed().as_secs_f64() * 1000.0);
                    }
                    break;
                }
                waits += 1;
                if start.elapsed() >= Duration::from_millis(100) {
                    eprintln!("{name} marker {marker}, read {value}");
                    misses += 1;
                    break;
                }
                std::thread::sleep(Duration::from_millis(1));
            }
            if misses >= 4 {
                return Err(E_FAIL.into());
            }
        }
        let fps = latencies.len() as f64 / total.elapsed().as_secs_f64();
        latencies.sort_by(f64::total_cmp);
        let q = |pct: usize| latencies[(latencies.len() * pct).div_ceil(100) - 1];
        println!("{name} frames={} fps={fps:.1} p50={:.3} p95={:.3} p99={:.3} ms retries={waits} misses={misses}",latencies.len(),q(50),q(95),q(99));
        Ok(())
    }
    unsafe fn gdi(hwnd: HWND, r: RECT) -> Result<()> {
        let info = BITMAPINFO {
            bmiHeader: BITMAPINFOHEADER {
                biSize: std::mem::size_of::<BITMAPINFOHEADER>() as u32,
                biWidth: WIDTH,
                biHeight: -HEIGHT,
                biPlanes: 1,
                biBitCount: 32,
                ..Default::default()
            },
            ..Default::default()
        };
        let mut bits = std::ptr::null_mut();
        let bitmap = CreateDIBSection(None, &info, DIB_RGB_COLORS, &mut bits, None, 0)?;
        let dest = CreateCompatibleDC(None);
        let prev = SelectObject(dest, bitmap.into());
        if bits.is_null() || prev.is_invalid() {
            let _ = DeleteDC(dest);
            let _ = DeleteObject(bitmap.into());
            return Err(E_FAIL.into());
        }
        let result = samples("GDI", hwnd, || {
            // Reproduce the production clear, blit and flush.
            std::ptr::write_bytes(bits.cast::<u8>(), 0, BYTES);
            let src = GetDC(None);
            let ok = StretchBlt(
                dest,
                0,
                0,
                WIDTH,
                HEIGHT,
                Some(src),
                r.left,
                r.top,
                WIDTH,
                HEIGHT,
                SRCCOPY | CAPTUREBLT,
            );
            ReleaseDC(None, src);
            ok.ok()?;
            GdiFlush().ok()?;
            Ok(*bits.cast::<u8>().add(STRIDE * 32 + 32 * 4 + 2))
        });
        SelectObject(dest, prev);
        let _ = DeleteDC(dest);
        let _ = DeleteObject(bitmap.into());
        result
    }
    unsafe fn dxgi(
        hwnd: HWND,
        r: RECT,
        device: &ID3D11Device,
        readback: &mut Readback,
    ) -> Result<()> {
        let adapter = device.cast::<IDXGIDevice>()?.GetAdapter()?;
        let output = adapter.EnumOutputs(0)?.cast::<IDXGIOutput1>()?;
        let screen = output.GetDesc()?.DesktopCoordinates;
        if r.left < screen.left
            || r.top < screen.top
            || r.right > screen.right
            || r.bottom > screen.bottom
        {
            return Err(E_FAIL.into());
        }
        let duplication = output.DuplicateOutput(device)?;
        samples("DXGI", hwnd, || {
            let mut resource = None;
            let mut info = DXGI_OUTDUPL_FRAME_INFO::default();
            if let Err(e) = duplication.AcquireNextFrame(40, &mut info, &mut resource) {
                return if e.code() == DXGI_ERROR_WAIT_TIMEOUT {
                    Ok(0)
                } else {
                    Err(e)
                };
            }
            let result = resource
                .ok_or_else(|| windows::core::Error::from(E_FAIL))
                .and_then(|r| r.cast::<ID3D11Texture2D>())
                .and_then(|tex| {
                    readback.copy(
                        &tex,
                        (r.left - screen.left) as u32,
                        (r.top - screen.top) as u32,
                    )
                });
            duplication.ReleaseFrame()?;
            result
        })
    }
    unsafe fn wgc(hwnd: HWND, device: &ID3D11Device, readback: &mut Readback) -> Result<()> {
        let item: GraphicsCaptureItem =
            factory::<GraphicsCaptureItem, IGraphicsCaptureItemInterop>()?.CreateForWindow(hwnd)?;
        let dxgi = device.cast::<IDXGIDevice>()?;
        let winrt = CreateDirect3D11DeviceFromDXGIDevice(&dxgi)?.cast::<IDirect3DDevice>()?;
        let pool = Direct3D11CaptureFramePool::CreateFreeThreaded(
            &winrt,
            DirectXPixelFormat::B8G8R8A8UIntNormalized,
            2,
            item.Size()?,
        )?;
        let session = pool.CreateCaptureSession(&item)?;
        let _ = session.SetIsCursorCaptureEnabled(false);
        session.StartCapture()?;
        let result = samples("WGC", hwnd, || {
            let frame = match pool.TryGetNextFrame() {
                Ok(f) => f,
                Err(e) if e.code() == windows::core::HRESULT(0) => return Ok(0),
                Err(e) => return Err(e),
            };
            let tex = frame
                .Surface()?
                .cast::<IDirect3DDxgiInterfaceAccess>()?
                .GetInterface::<ID3D11Texture2D>()?;
            let value = readback.copy(&tex, 0, 0);
            frame.Close()?;
            value
        });
        session.Close()?;
        pool.Close()?;
        result
    }

    pub fn run() -> Result<()> {
        // All COM and GDI handles are created, used and released on this thread.
        unsafe {
            let _ = SetProcessDPIAware();
            RoInitialize(RO_INIT_MULTITHREADED)?;
            let result = run_inner();
            RoUninitialize();
            result
        }
    }
    unsafe fn run_inner() -> Result<()> {
        let mut device = None;
        let mut context = None;
        D3D11CreateDevice(
            None,
            D3D_DRIVER_TYPE_HARDWARE,
            HMODULE::default(),
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,
            None,
            D3D11_SDK_VERSION,
            Some(&mut device),
            None,
            Some(&mut context),
        )?;
        let device = device.unwrap();
        let desc = D3D11_TEXTURE2D_DESC {
            Width: WIDTH as _,
            Height: HEIGHT as _,
            MipLevels: 1,
            ArraySize: 1,
            Format: DXGI_FORMAT_B8G8R8A8_UNORM,
            SampleDesc: DXGI_SAMPLE_DESC {
                Count: 1,
                Quality: 0,
            },
            Usage: D3D11_USAGE_STAGING,
            CPUAccessFlags: D3D11_CPU_ACCESS_READ.0 as u32,
            ..Default::default()
        };
        let mut staging = None;
        device.CreateTexture2D(&desc, None, Some(&mut staging))?;
        let mut readback = Readback {
            context: context.unwrap(),
            staging: staging.unwrap(),
            pixels: vec![0; BYTES],
        };
        let window = Window(CreateWindowExW(
            WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT,
            w!("STATIC"),
            w!("UDB capture fixture"),
            WS_POPUP,
            24,
            24,
            WIDTH,
            HEIGHT,
            None,
            None,
            None,
            None,
        )?);
        let hwnd = window.0;
        let _ = ShowWindow(hwnd, SW_SHOWNOACTIVATE);
        let _ = UpdateWindow(hwnd);
        let mut r = RECT::default();
        GetWindowRect(hwnd, &mut r)?;
        if let Err(e) = gdi(hwnd, r) {
            eprintln!("GDI unavailable: {e}");
        }
        if let Err(e) = dxgi(hwnd, r, &device, &mut readback) {
            eprintln!("DXGI unavailable: {e}");
        }
        if let Err(e) = wgc(hwnd, &device, &mut readback) {
            eprintln!("WGC unavailable: {e}");
        }
        Ok(())
    }
}
