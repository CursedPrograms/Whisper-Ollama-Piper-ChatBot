"""Jenny's Whisper on NVIDIA, AMD or the processor (scripts/stt.py).

The engine choice and the whisper-server client run against pretend ones, so they need no build
and no torch. The real whisper-server is tested too when build_whisper has built it: it transcribes
whisper.cpp's own sample (JFK)."""
import glob
import importlib.machinery
import importlib.util
import os
import socket
import sys
import textwrap

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import stt  # noqa: E402

FAKE_SERVER = textwrap.dedent("""
    import json, sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode("latin-1")
            said = "prompt" in body and "KIDA" in body
            out = json.dumps({"text": " heard" + (" with hint" if said else "")}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    print("ggml_vulkan: 0 = AMD Radeon RX 6800 (AMD proprietary driver)", flush=True)
    HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
""")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_server_client(tmp_path):
    script = tmp_path / "fake_server.py"
    script.write_text(FAKE_SERVER, encoding="utf-8")
    wav = tmp_path / "clip.wav"
    wav.write_bytes(b"RIFF....WAVE")
    port = free_port()
    m = stt.WhisperServer("", "", port=port, cmd=[sys.executable, str(script), str(port)])
    try:
        assert m.gpu and m.device == "AMD Radeon RX 6800 (Vulkan)"
        assert m.transcribe(str(wav), language="en")["text"] == " heard"
        assert m.transcribe(str(wav), language="en", initial_prompt="KIDA01")["text"] == " heard with hint"
    finally:
        m.close()


class Started:
    def __init__(self, exe, model, cpu=False, **kw):
        self.cpu, self.gpu, self.device = cpu, not cpu, "CPU" if cpu else "AMD Radeon RX 6800"


@pytest.mark.parametrize("engine,device,torch_gpu,built,want", [
    ("auto", "auto", True, True, "cpp-gpu"),        # NVIDIA: whisper.cpp on Vulkan, ~4x faster than PyTorch CUDA
    ("auto", "auto", False, True, "cpp-gpu"),       # AMD on Windows: whisper.cpp on Vulkan
    ("auto", "auto", True, False, "torch-cuda"),    # not built: PyTorch on the GPU (CUDA, or ROCm on Linux)
    ("auto", "auto", False, False, "torch-cpu"),    # not built, no GPU PyTorch
    ("auto", "cpu", False, True, "cpp-cpu"),
    ("whispercpp", "cpu", True, True, "cpp-cpu"),
    ("whispercpp", "auto", True, True, "cpp-gpu"),
    ("whispercpp", "auto", True, False, "torch-cuda"),
    ("torch", "auto", False, True, "torch-cpu"),
    ("torch", "gpu", True, True, "torch-cuda"),
])
def test_engine_choice(monkeypatch, engine, device, torch_gpu, built, want):
    monkeypatch.setattr(stt, "torch_gpu", lambda: torch_gpu)
    monkeypatch.setattr(stt, "server_exe", lambda: "whisper-server" if built else "")
    monkeypatch.setattr(stt.os.path, "isfile", lambda p: True)
    monkeypatch.setattr(stt, "WhisperServer", Started)
    fake = type(sys)("whisper")
    fake.load_model = lambda n, device: "torch-" + device
    fake.__spec__ = importlib.machinery.ModuleSpec("whisper", None)
    monkeypatch.setitem(sys.modules, "whisper", fake)
    m, desc = stt.load({"WhisperModel": "tiny", "WhisperEngine": engine, "WhisperDevice": device})
    got = m if isinstance(m, str) else ("cpp-cpu" if m.cpu else "cpp-gpu")
    assert got == want, desc


def test_auto_without_openai_whisper_uses_whisper_cpp(monkeypatch):
    """jenny.exe users may have no openai-whisper: auto then takes whisper.cpp even with CUDA PyTorch."""
    monkeypatch.setattr(stt, "torch_gpu", lambda: True)
    monkeypatch.setattr(stt, "server_exe", lambda: "whisper-server")
    monkeypatch.setattr(stt.os.path, "isfile", lambda p: True)
    monkeypatch.setattr(stt, "WhisperServer", Started)
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "whisper" else real(name, *a))
    m, desc = stt.load({"WhisperEngine": "auto"})
    assert not isinstance(m, str) and not m.cpu, desc


def test_bad_settings_fall_back(capsys):
    assert stt._pick({"WhisperEngine": "nope"}, "WhisperEngine", stt.ENGINES, "auto") == "auto"
    assert "isn't one of" in capsys.readouterr().out
    assert stt.ggml_file("turbo") == "ggml-large-v3-turbo.bin" and stt.ggml_file("tiny") == "ggml-tiny.bin"


def _real():
    exe = stt.server_exe()
    model = os.path.join(stt.MODELS_DIR, "ggml-tiny.bin")
    jfk = glob.glob(os.path.join(ROOT, "whisper.cpp", "samples", "jfk.wav"))
    return exe, model, jfk[0] if jfk else ""


@pytest.mark.skipif(not all(os.path.isfile(p) for p in _real() if p) or not all(_real()),
                    reason="build_whisper hasn't built whisper-server (or the model / JFK sample is missing)")
def test_real_whisper_server():
    exe, model, jfk = _real()
    m = stt.WhisperServer(exe, model, cpu=True, port=free_port())
    try:
        text = m.transcribe(jfk, language="en")["text"].lower()
        assert "ask not what your country can do for you" in text
    finally:
        m.close()
