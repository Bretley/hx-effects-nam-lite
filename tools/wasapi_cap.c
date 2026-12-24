/* wasapi_cap.c - record a capture endpoint in WASAPI exclusive mode, raw, no Windows mixer.
 *
 *   wasapi_cap.exe NAME_PART SECONDS OUT.raw [CHANNELS=8] [RATE=48000]
 *
 * Opens the first active capture endpoint whose friendly name contains NAME_PART (e.g. "HX Effects"), in exclusive
 * mode as CHANNELS x 32-bit containers (24 valid bits) PCM, and writes the interleaved int32 frames to OUT.raw.
 * Prints one line: frames written, glitch flags seen. Build (w64devkit):
 *   gcc -O2 -o wasapi_cap.exe wasapi_cap.c -lole32 -luuid -lwinmm
 */
#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <functiondiscoverykeys_devpkey.h>
#include <ksmedia.h>
DEFINE_GUID(SUBTYPE_PCM_, 0x00000001, 0x0000, 0x0010, 0x80, 0x00, 0x00, 0xaa, 0x00, 0x38, 0x9b, 0x71);
#include <stdio.h>
#include <wchar.h>
#include <timeapi.h>

#define BUF_HNS 2000000   /* 200 ms of buffer: the loop polls every few ms and must never fall a buffer behind */

static int die(const char *what, HRESULT hr) { fprintf(stderr, "%s failed: 0x%08lx\n", what, (unsigned long)hr); return 1; }

int main(int argc, char **argv)
{
    if (argc < 4) { fprintf(stderr, "usage: wasapi_cap NAME_PART SECONDS OUT.raw [CHANNELS] [RATE]\n"); return 2; }
    wchar_t want[256];
    MultiByteToWideChar(CP_UTF8, 0, argv[1], -1, want, 256);
    double secs = atof(argv[2]);
    int ch = argc > 4 ? atoi(argv[4]) : 8, rate = argc > 5 ? atoi(argv[5]) : 48000;
    HRESULT hr = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    IMMDeviceEnumerator *en = NULL;
    hr = CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&en);
    if (FAILED(hr)) return die("enumerator", hr);
    IMMDeviceCollection *col = NULL;
    hr = IMMDeviceEnumerator_EnumAudioEndpoints(en, eCapture, DEVICE_STATE_ACTIVE, &col);
    if (FAILED(hr)) return die("enum endpoints", hr);
    UINT n = 0; IMMDeviceCollection_GetCount(col, &n);
    IMMDevice *dev = NULL;
    for (UINT i = 0; i < n && !dev; i++) {
        IMMDevice *d; IPropertyStore *ps; PROPVARIANT v;
        IMMDeviceCollection_Item(col, i, &d);
        IMMDevice_OpenPropertyStore(d, STGM_READ, &ps);
        PropVariantInit(&v);
        IPropertyStore_GetValue(ps, &PKEY_Device_FriendlyName, &v);
        if (v.vt == VT_LPWSTR && wcsstr(v.pwszVal, want)) dev = d; else IMMDevice_Release(d);
        PropVariantClear(&v); IPropertyStore_Release(ps);
    }
    if (!dev) { fprintf(stderr, "no active capture endpoint matching\n"); return 1; }
    IAudioClient *ac = NULL;
    hr = IMMDevice_Activate(dev, &IID_IAudioClient, CLSCTX_ALL, NULL, (void **)&ac);
    if (FAILED(hr)) return die("activate", hr);
    WAVEFORMATEXTENSIBLE wf = {0};
    wf.Format.wFormatTag = WAVE_FORMAT_EXTENSIBLE;
    wf.Format.nChannels = (WORD)ch;
    wf.Format.nSamplesPerSec = rate;
    wf.Format.wBitsPerSample = 32;
    wf.Format.nBlockAlign = (WORD)(4 * ch);
    wf.Format.nAvgBytesPerSec = rate * 4 * ch;
    wf.Format.cbSize = 22;
    wf.Samples.wValidBitsPerSample = 24;
    wf.SubFormat = SUBTYPE_PCM_;
    REFERENCE_TIME per = 0;
    IAudioClient_GetDevicePeriod(ac, NULL, &per);
    /* The device's channel mask (usbaudio_patch.py: 0x3, front left/right) first, then none (older images). */
    static const DWORD masks[] = {0x3, 0};
    for (int m = 0; m < 2; m++) {
        wf.dwChannelMask = masks[m];
        hr = IAudioClient_Initialize(ac, AUDCLNT_SHAREMODE_EXCLUSIVE, 0, BUF_HNS, per, (WAVEFORMATEX *)&wf, NULL);
        if (SUCCEEDED(hr)) break;
    }
    if (FAILED(hr)) return die("initialize exclusive", hr);
    IAudioCaptureClient *cc = NULL;
    hr = IAudioClient_GetService(ac, &IID_IAudioCaptureClient, (void **)&cc);
    if (FAILED(hr)) return die("capture client", hr);
    FILE *f = fopen(argv[3], "wb");
    if (!f) { fprintf(stderr, "cannot open output\n"); return 1; }
    timeBeginPeriod(1);                       /* Sleep(2) is otherwise ~15.6 ms */
    hr = IAudioClient_Start(ac);
    if (FAILED(hr)) return die("start", hr);
    unsigned long long frames = 0, glitches = 0, silent = 0;
    DWORD t0 = GetTickCount();
    while (GetTickCount() - t0 < (DWORD)(secs * 1000)) {
        Sleep(2);
        UINT32 pk = 0;
        while (SUCCEEDED(IAudioCaptureClient_GetNextPacketSize(cc, &pk)) && pk) {
            BYTE *data; UINT32 nf; DWORD fl;
            if (FAILED(IAudioCaptureClient_GetBuffer(cc, &data, &nf, &fl, NULL, NULL))) break;
            if (fl & AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY) glitches++;
            if (fl & AUDCLNT_BUFFERFLAGS_SILENT) { silent += nf; static int z[64]; for (UINT32 k = 0; k < nf; k++) fwrite(z, 4, ch, f); }
            else fwrite(data, 4 * ch, nf, f);
            frames += nf;
            IAudioCaptureClient_ReleaseBuffer(cc, nf);
        }
    }
    IAudioClient_Stop(ac);
    timeEndPeriod(1);
    fclose(f);
    printf("frames %llu discontinuities %llu silent %llu\n", frames, glitches, silent);
    return 0;
}
