// jenny.cpp - Jenny as one program: Whisper hears you (whisper.cpp, built in), Ollama thinks, Piper speaks.
// The C++ twin of main.py, reading the same config.json, voices/ and models/.
//
// Whisper runs on the GPU it was built for - Vulkan (NVIDIA, AMD, Intel), CUDA (NVIDIA) - or the processor;
// WhisperDevice "cpu" in config.json keeps it on the processor. Ollama uses the whole GPU unless GpuLayers says.
//
//   jenny                 talk to her (Windows: default microphone and speakers; Linux: MicDevice/SpeakerDevice)
//   jenny --type          type instead of talking (she still speaks)
//   jenny --selftest [x.wav]   check Whisper (and transcribe x.wav), Ollama, Piper and the voice, then exit
//   jenny --help
#include <ggml-backend.h>
#include <httplib.h>
#include <nlohmann/json.hpp>
#include <whisper.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <mmsystem.h>
#pragma comment(lib, "winmm.lib")
#endif

namespace fs = std::filesystem;
using nlohmann::json;

namespace {

// ------------------------------------------------------------------ settings
struct Settings {
    fs::path base;                 // the folder with config.json, voices/ and models/
    std::string systemPrompt = "You are Jenny, a helpful voice assistant. Keep answers short.";
    std::string model = "phi3:mini";
    std::string micDevice = "plughw:1,0", speakerDevice = "plughw:2,0";   // Linux (ALSA)
    int recordSeconds = 4;
    std::string whisperModel = "tiny", whisperDevice = "auto";
    int gpuLayers = -1;
    std::string piperPath;
};

fs::path exeDir() {
#ifdef _WIN32
    wchar_t buf[MAX_PATH];
    GetModuleFileNameW(nullptr, buf, MAX_PATH);
    return fs::path(buf).parent_path();
#else
    std::error_code ec;
    auto p = fs::read_symlink("/proc/self/exe", ec);
    return ec ? fs::current_path() : p.parent_path();
#endif
}

// config.json next to the exe, or up to three folders up (cpp/build/Release/jenny.exe), or here
fs::path findBase() {
    fs::path d = exeDir();
    for (int i = 0; i < 4 && !d.empty(); ++i, d = d.parent_path())
        if (fs::exists(d / "config.json")) return d;
    return fs::current_path();
}

Settings loadSettings() {
    Settings s;
    s.base = findBase();
    std::ifstream in(s.base / "config.json");
    if (!in) return s;
    json j = json::parse(in, nullptr, false);
    if (j.is_discarded()) return s;
    const json c = j.value("Config", json::object());
    json jen = c.value("Jenny", json::object());
    if (jen.empty()) jen = c.value("Friday", json::object());   // older configs called her Friday
    s.systemPrompt = jen.value("SystemPrompt", s.systemPrompt);
    s.model = jen.value("Model", s.model);
    s.micDevice = jen.value("MicDevice", s.micDevice);
    s.speakerDevice = jen.value("SpeakerDevice", s.speakerDevice);
    s.recordSeconds = std::clamp(jen.value("RecordSeconds", s.recordSeconds), 1, 30);
    s.whisperModel = jen.value("WhisperModel", s.whisperModel);
    s.whisperDevice = jen.value("WhisperDevice", s.whisperDevice);
    s.gpuLayers = jen.value("GpuLayers", s.gpuLayers);
    s.piperPath = jen.value("PiperPath", s.piperPath);
    return s;
}

std::string ggmlFile(std::string m) {
    if (m == "large") m = "large-v3";
    if (m == "turbo") m = "large-v3-turbo";
    return "ggml-" + m + ".bin";
}

std::string trim(std::string t) {
    const char* ws = " \t\r\n";
    t.erase(0, t.find_first_not_of(ws));
    t.erase(t.find_last_not_of(ws) + 1);
    return t;
}

std::string lower(std::string t) {
    std::transform(t.begin(), t.end(), t.begin(), [](unsigned char c) { return char(std::tolower(c)); });
    return t;
}

// ------------------------------------------------------------------ WAV
bool writeWav(const fs::path& p, const std::vector<int16_t>& pcm, int rate) {
    std::ofstream f(p, std::ios::binary);
    if (!f) return false;
    auto u32 = [&](uint32_t v) { f.write(reinterpret_cast<const char*>(&v), 4); };
    auto u16 = [&](uint16_t v) { f.write(reinterpret_cast<const char*>(&v), 2); };
    const uint32_t bytes = uint32_t(pcm.size() * 2);
    f.write("RIFF", 4); u32(36 + bytes); f.write("WAVEfmt ", 8); u32(16); u16(1); u16(1);
    u32(uint32_t(rate)); u32(uint32_t(rate * 2)); u16(2); u16(16);
    f.write("data", 4); u32(bytes);
    f.write(reinterpret_cast<const char*>(pcm.data()), bytes);
    return bool(f);
}

// 16-bit PCM WAV -> mono float at 16 kHz (what Whisper wants)
bool readWav16k(const fs::path& p, std::vector<float>& out) {
    std::ifstream f(p, std::ios::binary);
    std::vector<char> b((std::istreambuf_iterator<char>(f)), {});
    if (b.size() < 44 || std::memcmp(b.data(), "RIFF", 4) || std::memcmp(b.data() + 8, "WAVE", 4)) return false;
    int channels = 1, rate = 16000, bits = 16;
    size_t i = 12;
    const int16_t* data = nullptr; size_t count = 0;
    while (i + 8 <= b.size()) {
        uint32_t len; std::memcpy(&len, b.data() + i + 4, 4);
        if (!std::memcmp(b.data() + i, "fmt ", 4) && len >= 16) {
            uint16_t ch, bp; uint32_t r;
            std::memcpy(&ch, b.data() + i + 10, 2); std::memcpy(&r, b.data() + i + 12, 4); std::memcpy(&bp, b.data() + i + 22, 2);
            channels = std::max<int>(ch, 1); rate = int(r); bits = bp;
        } else if (!std::memcmp(b.data() + i, "data", 4)) {
            data = reinterpret_cast<const int16_t*>(b.data() + i + 8);
            count = std::min<size_t>(len, b.size() - i - 8) / 2;
            break;
        }
        i += 8 + len + (len & 1);
    }
    if (!data || bits != 16 || rate <= 0) return false;
    const size_t frames = count / channels;
    std::vector<float> mono(frames);
    for (size_t k = 0; k < frames; ++k) {
        float s = 0;
        for (int c = 0; c < channels; ++c) s += data[k * channels + c];
        mono[k] = s / channels / 32768.0f;
    }
    if (rate == 16000) { out = std::move(mono); return true; }
    const size_t n = size_t(double(frames) * 16000 / rate);
    out.resize(n);
    for (size_t k = 0; k < n; ++k) {
        const double x = double(k) * rate / 16000; const size_t a = size_t(x);
        const float t = float(x - a), v0 = mono[std::min(a, frames - 1)], v1 = mono[std::min(a + 1, frames - 1)];
        out[k] = v0 + (v1 - v0) * t;
    }
    return true;
}

// ------------------------------------------------------------------ Whisper
std::string gpuName() {   // the GPU whisper.cpp runs on (NVIDIA or AMD, via Vulkan or CUDA); "" for the processor
    for (size_t i = 0; i < ggml_backend_dev_count(); ++i) {
        ggml_backend_dev_t d = ggml_backend_dev_get(i);
        const auto t = ggml_backend_dev_type(d);
        if (t == GGML_BACKEND_DEVICE_TYPE_GPU || t == GGML_BACKEND_DEVICE_TYPE_IGPU) {
            const char* desc = ggml_backend_dev_description(d);
            return std::string(desc && *desc ? desc : ggml_backend_dev_name(d)) + " (" + ggml_backend_dev_name(d) + ")";
        }
    }
    return "";
}

struct Ears {
    whisper_context* ctx = nullptr;
    std::string where;
    bool load(const Settings& s, std::string& err) {
        const fs::path model = s.base / "models" / ggmlFile(s.whisperModel);
        if (!fs::exists(model)) { err = "models/" + ggmlFile(s.whisperModel) + " is missing (build_whisper downloads it)"; return false; }
        const std::string gpu = s.whisperDevice == "cpu" ? "" : gpuName();
        whisper_context_params cp = whisper_context_default_params();
        cp.use_gpu = !gpu.empty();
        ctx = whisper_init_from_file_with_params(model.string().c_str(), cp);
        if (!ctx) { err = "couldn't load " + model.string(); return false; }
        where = gpu.empty() ? "the processor" : gpu;
        return true;
    }
    std::string hear(const std::vector<float>& in) {
        std::vector<float> pcm = in;
        if (pcm.size() < 16000 * 12 / 10) pcm.resize(16000 * 12 / 10, 0.0f);   // at least ~1 s
        whisper_full_params p = whisper_full_default_params(WHISPER_SAMPLING_GREEDY);
        p.language = "en";
        p.no_context = true;
        p.print_progress = p.print_realtime = p.print_timestamps = p.print_special = false;
        p.n_threads = int(std::clamp(std::thread::hardware_concurrency() / 2, 2u, 8u));
        if (whisper_full(ctx, p, pcm.data(), int(pcm.size())) != 0) return "";
        std::string t;
        for (int i = 0; i < whisper_full_n_segments(ctx); ++i) t += whisper_full_get_segment_text(ctx, i);
        t = trim(t);
        if (t.size() >= 2 && ((t.front() == '[' && t.back() == ']') || (t.front() == '(' && t.back() == ')'))) return "";   // [BLANK_AUDIO]
        return t;
    }
    ~Ears() { if (ctx) whisper_free(ctx); }
};

// ------------------------------------------------------------------ microphone and speakers
bool record(const Settings& s, const fs::path& wav) {
#ifdef _WIN32
    WAVEFORMATEX fmt{};
    fmt.wFormatTag = WAVE_FORMAT_PCM; fmt.nChannels = 1; fmt.nSamplesPerSec = 16000;
    fmt.wBitsPerSample = 16; fmt.nBlockAlign = 2; fmt.nAvgBytesPerSec = 32000;
    HWAVEIN h = nullptr;
    if (waveInOpen(&h, WAVE_MAPPER, &fmt, 0, 0, CALLBACK_NULL) != MMSYSERR_NOERROR) { std::cout << "No microphone.\n"; return false; }
    std::vector<int16_t> pcm(size_t(16000) * s.recordSeconds);
    WAVEHDR hdr{};
    hdr.lpData = reinterpret_cast<LPSTR>(pcm.data()); hdr.dwBufferLength = DWORD(pcm.size() * 2);
    waveInPrepareHeader(h, &hdr, sizeof hdr);
    waveInAddBuffer(h, &hdr, sizeof hdr);
    waveInStart(h);
    std::cout << "\nSpeak now... " << std::flush;
    while (!(hdr.dwFlags & WHDR_DONE)) Sleep(50);
    waveInStop(h); waveInUnprepareHeader(h, &hdr, sizeof hdr); waveInClose(h);
    std::cout << "done.\n";
    pcm.resize(hdr.dwBytesRecorded / 2);
    return writeWav(wav, pcm, 16000);
#else
    std::cout << "\nSpeak now... " << std::flush;
    const std::string cmd = "arecord -q -D " + s.micDevice + " -d " + std::to_string(s.recordSeconds) +
                            " -r 16000 -f S16_LE -c 1 '" + wav.string() + "'";
    const bool ok = std::system(cmd.c_str()) == 0;
    std::cout << "done.\n";
    return ok;
#endif
}

void play(const Settings& s, const fs::path& wav) {
#ifdef _WIN32
    (void)s;
    PlaySoundW(wav.wstring().c_str(), nullptr, SND_FILENAME | SND_SYNC | SND_NODEFAULT);
#else
    const std::string cmd = "aplay -q -D " + s.speakerDevice + " '" + wav.string() + "'";
    std::system(cmd.c_str());
#endif
}

bool loudEnough(const std::vector<float>& pcm) {
    float peak = 0;
    for (float v : pcm) peak = std::max(peak, std::fabs(v));
    return peak * 32768.0f > 200;   // main.py's RMS_THRESHOLD
}

// ------------------------------------------------------------------ Piper (her voice)
fs::path findPiper(const Settings& s) {
#ifdef _WIN32
    const char* names[] = {"piper.exe"};
    const char* venvs[] = {"venv/Scripts", "psdenv/Scripts", "piper"};
#else
    const char* names[] = {"piper"};
    const char* venvs[] = {"venv/bin", "psdenv/bin", "piper"};
#endif
    if (!s.piperPath.empty() && fs::exists(s.piperPath)) return s.piperPath;
    for (const char* v : venvs)
        for (const char* n : names)
            if (fs::exists(s.base / v / n)) return s.base / v / n;
    for (const char* n : names)
        if (fs::exists(exeDir() / n)) return exeDir() / n;
    if (const char* path = std::getenv("PATH")) {
        std::stringstream ss(path);
        std::string dir;
#ifdef _WIN32
        const char sep = ';';
#else
        const char sep = ':';
#endif
        while (std::getline(ss, dir, sep))
            for (const char* n : names)
                if (!dir.empty() && fs::exists(fs::path(dir) / n)) return fs::path(dir) / n;
    }
    return {};
}

fs::path findVoice(const Settings& s) {
    std::vector<fs::path> v;
    std::error_code ec;
    for (const auto& e : fs::directory_iterator(s.base / "voices", ec))
        if (e.path().extension() == ".onnx") v.push_back(e.path());
    std::sort(v.begin(), v.end());
    return v.empty() ? fs::path() : v.front();
}

bool speak(const Settings& s, const fs::path& piper, const fs::path& voice, const std::string& text) {
    if (text.empty()) return true;
    std::cout << "\nJenny: " << text << "\n";
    if (piper.empty() || voice.empty()) return false;
    const fs::path wav = s.base / "audio" / "say.wav";
    std::string line = text;
    std::replace(line.begin(), line.end(), '\n', ' ');
#ifdef _WIN32
    const std::string cmd = "\"\"" + piper.string() + "\" -m \"" + voice.string() + "\" -f \"" + wav.string() + "\" 2>nul\"";
    FILE* p = _popen(cmd.c_str(), "w");
#else
    const std::string cmd = "'" + piper.string() + "' -m '" + voice.string() + "' -f '" + wav.string() + "' 2>/dev/null";
    FILE* p = popen(cmd.c_str(), "w");
#endif
    if (!p) return false;
    std::fputs(line.c_str(), p);
    std::fputs("\n", p);
#ifdef _WIN32
    const int rc = _pclose(p);
#else
    const int rc = pclose(p);
#endif
    if (rc != 0 || !fs::exists(wav) || fs::file_size(wav) < 100) { std::cout << "(Piper made no audio)\n"; return false; }
    play(s, wav);
    return true;
}

// ------------------------------------------------------------------ Ollama
std::vector<std::string> ollamaModels(std::string& err) {
    httplib::Client c("127.0.0.1", 11434);
    c.set_connection_timeout(3);
    auto r = c.Get("/api/tags");
    if (!r || r->status != 200) { err = "Ollama isn't running (start it with: ollama serve)"; return {}; }
    std::vector<std::string> names;
    json j = json::parse(r->body, nullptr, false);
    if (!j.is_discarded())
        for (const auto& m : j.value("models", json::array())) names.push_back(m.value("name", ""));
    return names;
}

struct Turn { std::string role, content; };

std::string ask(const Settings& s, const std::string& prompt, const std::vector<Turn>& history) {
    std::string context;
    const size_t from = history.size() > 6 ? history.size() - 6 : 0;
    for (size_t i = from; i < history.size(); ++i)
        context += (history[i].role == "assistant" ? "You: " : "Human: ") + history[i].content + "\n";
    json body = {{"model", s.model}, {"stream", false},
                 {"prompt", "System: " + s.systemPrompt + "\n\n" + context + "Human: " + prompt + "\nYou:"},
                 {"options", {{"temperature", 0.7}, {"num_predict", 150}}}};
    if (s.gpuLayers >= 0) body["options"]["num_gpu"] = s.gpuLayers;   // left out: Ollama uses the whole GPU
    httplib::Client c("127.0.0.1", 11434);
    c.set_read_timeout(120);
    auto r = c.Post("/api/generate", body.dump(), "application/json");
    if (!r) return "That took too long. Please try again.";
    if (r->status != 200) return "Sorry, I encountered an error.";
    json j = json::parse(r->body, nullptr, false);
    std::string out = j.is_discarded() ? "" : trim(j.value("response", ""));
    if (const size_t e = out.find("</think>"); out.find("<think>") != std::string::npos && e != std::string::npos) out = trim(out.substr(e + 8));
    if (lower(out).rfind("jenny:", 0) == 0) out = trim(out.substr(6));
    return out.empty() ? "I didn't catch that." : out;
}

bool wantsToQuit(const std::string& t) {
    const std::string l = lower(t);
    for (const char* w : {"goodbye", "exit", "quit", "bye", "shut down"})
        if (l.find(w) != std::string::npos) return true;
    return false;
}

}  // namespace

int main(int argc, char** argv) {
    bool typeMode = false, selftest = false;
    std::string testWav;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--type") typeMode = true;
        else if (a == "--selftest") { selftest = true; if (i + 1 < argc && argv[i + 1][0] != '-') testWav = argv[++i]; }
        else if (a == "--help" || a == "-h") {
            std::cout << "jenny [--type] [--selftest [clip.wav]]\n"
                         "  Whisper hears you (on the GPU: NVIDIA or AMD), Ollama thinks, Piper speaks.\n"
                         "  Settings: config.json -> Config.Jenny (Model, WhisperModel, WhisperDevice, GpuLayers,\n"
                         "  RecordSeconds, PiperPath; MicDevice/SpeakerDevice on Linux).\n";
            return 0;
        }
    }
    whisper_log_set([](ggml_log_level, const char*, void*) {}, nullptr);   // whisper.cpp's own log stays quiet

    const Settings s = loadSettings();
    std::error_code ec;
    fs::create_directories(s.base / "audio", ec);
    std::cout << "ComCentre - Jenny (C++)\n"
              << "  LLM:    " << s.model << "\n"
              << "  Whisper " << s.whisperModel << "\n";

    int failures = 0;
    Ears ears;
    std::string err;
    if (!ears.load(s, err)) { std::cout << "  x Whisper: " << err << "\n"; return 1; }
    std::cout << "  ok Whisper on " << ears.where << "\n";

    std::vector<std::string> models = ollamaModels(err);
    const bool ollamaUp = err.empty();
    if (!ollamaUp) { std::cout << "  x " << err << "\n"; ++failures; }
    else {
        std::cout << "  ok Ollama (" << models.size() << " models)\n";
        if (std::none_of(models.begin(), models.end(), [&](const std::string& m) { return m.find(s.model) != std::string::npos; }))
            std::cout << "  ! '" << s.model << "' isn't pulled: ollama pull " << s.model << "\n";
    }
    const fs::path piper = findPiper(s), voice = findVoice(s);
    std::cout << (piper.empty() ? "  x Piper not found (pip install piper-tts, or set PiperPath)\n" : "  ok Piper: " + piper.string() + "\n");
    std::cout << (voice.empty() ? "  x No .onnx voice in voices/\n" : "  ok Voice: " + voice.filename().string() + "\n");
    if (piper.empty() || voice.empty()) ++failures;

    if (selftest) {
        if (!testWav.empty()) {
            std::vector<float> pcm;
            if (!readWav16k(testWav, pcm)) { std::cout << "  x can't read " << testWav << "\n"; return 1; }
            const auto t0 = std::chrono::steady_clock::now();
            const std::string text = ears.hear(pcm);
            const double sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
            std::cout << "  heard (" << std::fixed << std::setprecision(2) << sec << " s): " << text << "\n";
            if (text.empty()) ++failures;
        }
        std::cout << (failures ? "selftest: problems above\n" : "selftest: all good\n");
        return failures ? 1 : 0;
    }
    if (!ollamaUp) return 1;

    speak(s, piper, voice, "ComCentre online. Jenny is ready.");
    std::vector<Turn> history;
    const fs::path clip = s.base / "audio" / "stt.wav";
    for (;;) {
        std::string said;
        if (typeMode) {
            std::cout << "\nYou: " << std::flush;
            if (!std::getline(std::cin, said)) break;
            said = trim(said);
            if (said.empty()) continue;
        } else {
            if (!record(s, clip)) continue;
            std::vector<float> pcm;
            if (!readWav16k(clip, pcm)) continue;
            if (!loudEnough(pcm)) { std::cout << "No sound - speak louder\n"; continue; }
            said = ears.hear(pcm);
            if (said.empty()) { std::cout << "Could not transcribe - try again\n"; continue; }
            std::cout << "\nYou: " << said << "\n";
        }
        if (wantsToQuit(said)) { speak(s, piper, voice, "Goodbye."); break; }
        const std::string answer = ask(s, said, history);
        history.push_back({"user", said});
        history.push_back({"assistant", answer});
        if (history.size() > 12) history.erase(history.begin(), history.end() - 12);
        speak(s, piper, voice, answer);
    }
    return 0;
}
