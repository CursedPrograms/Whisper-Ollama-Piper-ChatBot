"""
Jenny's ears: Whisper on NVIDIA, AMD or the processor.

config.json -> Config.Jenny:
    WhisperModel   tiny, base, small, medium, large-v3, turbo (.en versions too)     default tiny
    WhisperEngine  auto        PyTorch on a GPU it can use (CUDA on NVIDIA; ROCm on AMD under Linux);
                               otherwise whisper.cpp's whisper-server when it's built - on the GPU
                               through Vulkan, so AMD and Intel on Windows too; otherwise PyTorch on
                               the processor
                   torch       always PyTorch (openai-whisper)
                   whispercpp  always whisper.cpp (Vulkan, CUDA or the processor, as it was built)
    WhisperDevice  auto | gpu | cpu                                                   default auto

Build whisper.cpp with build_whisper.bat / build_whisper.sh / build_whisper.ps1 (see the README).
"""

import os
import shutil
import socket
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(BASE_DIR, "models")
SERVER_PORT = 8179          # whisper-server, on this PC only

MODELS = ["tiny.en", "tiny", "base.en", "base", "small.en", "small", "medium.en", "medium",
          "large-v1", "large-v2", "large-v3", "large", "large-v3-turbo", "turbo"]
ENGINES = ["auto", "torch", "whispercpp"]
DEVICES = ["auto", "gpu", "cpu"]
_GGML_ALIASES = {"large": "large-v3", "turbo": "large-v3-turbo"}


def _pick(settings, key, allowed, default):
    v = settings.get(key, default)
    if v not in allowed:
        print(f"config.json: {key} '{v}' isn't one of {', '.join(allowed)} - using '{default}'")
        return default
    return v


def ggml_file(model):
    return f"ggml-{_GGML_ALIASES.get(model, model)}.bin"


def server_exe():
    """whisper-server from build_whisper ("" when it isn't built). WHISPER_SERVER overrides."""
    env = os.environ.get("WHISPER_SERVER", "")
    if env and os.path.isfile(env):
        return env
    name = "whisper-server.exe" if os.name == "nt" else "whisper-server"
    for p in (os.path.join(BASE_DIR, "bin", name),
              os.path.join(BASE_DIR, "whisper.cpp", "build", "bin", "Release", name),
              os.path.join(BASE_DIR, "whisper.cpp", "build", "bin", name)):
        if os.path.isfile(p):
            return p
    return ""


def torch_gpu():
    """True when PyTorch has a GPU: CUDA on NVIDIA, or ROCm on AMD (ROCm PyTorch answers torch.cuda too)."""
    try:
        import torch
        return torch.cuda.is_available()
    except ImportError:
        return False


class WhisperServer:
    """whisper.cpp's whisper-server, started once and asked per clip. Looks like openai-whisper's
    model: .transcribe(path, language=..., initial_prompt=...) -> {"text": ...}."""

    def __init__(self, exe, model, cpu=False, port=SERVER_PORT, cmd=None, wait=60.0):
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        args = cmd or [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port)] + (["-ng"] if cpu else [])
        self._log = open(os.path.join(BASE_DIR, "whisper-server.log"), "w", encoding="utf-8", errors="replace")
        self._p = subprocess.Popen(args, stdout=self._log, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.time() + wait
        while time.time() < deadline:
            if self._p.poll() is not None:
                raise RuntimeError(f"whisper-server stopped (see whisper-server.log)")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            self.close()
            raise RuntimeError("whisper-server didn't start in time")
        self.device = self._device_from_log() if not cpu else "CPU"
        self.gpu = self.device not in ("", "CPU")

    def _device_from_log(self):
        """What whisper.cpp says it runs on, from its start-up log ("" when it doesn't say)."""
        try:
            with open(self._log.name, encoding="utf-8", errors="replace") as f:
                log = f.read()
        except OSError:
            return ""
        import re
        m = re.search(r"ggml_vulkan: \d+ = (.+?) \(", log)                 # "ggml_vulkan: 0 = AMD Radeon RX 6800 (AMD ...)"
        if m:
            return m.group(1).strip() + " (Vulkan)"
        m = re.search(r"Device \d+: ([^,\n]+), compute capability", log)   # CUDA builds
        if m:
            return m.group(1).strip() + " (CUDA)"
        return "CPU"

    def transcribe(self, path, language="en", initial_prompt=None, **_ignored):
        import requests
        data = {"response_format": "json", "language": language or "en", "temperature": "0.0"}
        if initial_prompt:
            data["prompt"] = initial_prompt
        with open(path, "rb") as f:
            r = requests.post(self.url + "/inference", files={"file": (os.path.basename(path), f, "audio/wav")},
                              data=data, timeout=120)
        r.raise_for_status()
        return {"text": r.json().get("text", "")}

    def close(self):
        try:
            if self._p.poll() is None:
                self._p.terminate()
                self._p.wait(timeout=5)
        except Exception:
            self._p.kill()
        self._log.close()


def load(settings):
    """The Whisper model config.json asks for. Returns (model, description)."""
    model = _pick(settings, "WhisperModel", MODELS, "tiny")
    engine = _pick(settings, "WhisperEngine", ENGINES, "auto")
    device = _pick(settings, "WhisperDevice", DEVICES, "auto")
    cpu_only = device == "cpu"

    import importlib.util
    have_whisper = importlib.util.find_spec("whisper") is not None   # openai-whisper (jenny.exe users may not have it)
    gpu_torch = not cpu_only and have_whisper and torch_gpu()
    if engine == "whispercpp" or (engine == "auto" and (not have_whisper or (not cpu_only and not gpu_torch))):
        exe, weights = server_exe(), os.path.join(MODELS_DIR, ggml_file(model))
        if exe and os.path.isfile(weights):
            try:
                m = WhisperServer(exe, weights, cpu=cpu_only)
                return m, f"Whisper {model} (whisper.cpp) on {m.device if m.gpu else 'the processor'}"
            except Exception as e:
                print(f"whisper.cpp didn't start ({e}) - using PyTorch")
        elif engine == "whispercpp":
            print("WhisperEngine is 'whispercpp' but " + ("whisper-server isn't built (build_whisper)" if not exe
                  else f"models/{ggml_file(model)} is missing (build_whisper downloads it)") + " - using PyTorch")

    import whisper
    where = "cuda" if gpu_torch else "cpu"
    if device == "gpu" and not gpu_torch:
        print("WhisperDevice is 'gpu' but PyTorch has no GPU - using the processor")
    return whisper.load_model(model, device=where), f"Whisper {model} on {'GPU' if gpu_torch else 'the processor'}"


if __name__ == "__main__":
    import json
    with open(os.path.join(BASE_DIR, "config.json"), encoding="utf-8") as f:
        jenny = json.load(f).get("Config", {}).get("Jenny", {})
    if "--ggml" in sys.argv:
        print(ggml_file(_pick(jenny, "WhisperModel", MODELS, "tiny")))
    else:
        m, desc = load(jenny)
        print(desc)
        if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]):
            print(m.transcribe(sys.argv[1], language="en")["text"])
        if isinstance(m, WhisperServer):
            m.close()
