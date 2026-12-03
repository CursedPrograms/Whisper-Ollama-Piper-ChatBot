#!/usr/bin/env python3
"""
ComCentre v2.3 - Jenny
Everything relative to this script's location.
Mic: plughw:1,0 | Speakers: plughw:2,0
"""

import os
import shutil
import sys
import time
import tempfile
import subprocess
import requests
import wave
import numpy as np
from rich.console import Console
from rich.panel import Panel

import json

console = Console()

# ==================== PATHS ====================
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
AUDIO_DIR  = os.path.join(BASE_DIR, "audio")
VOICES_DIR = os.path.join(BASE_DIR, "voices")
AUDIO_FILE = os.path.join(AUDIO_DIR, "stt.wav")

os.makedirs(AUDIO_DIR, exist_ok=True)

# ==================== CONFIG ====================
# config.json -> Config.Jenny: SystemPrompt, and optionally Model, MicDevice, SpeakerDevice,
# RecordSeconds (find your ALSA devices with `arecord -l` and `aplay -l`)
with open(os.path.join(BASE_DIR, "config.json")) as f:
    config = json.load(f).get("Config", {})
    jenny = config.get("Jenny") or config.get("Friday", {})     # older configs called her Friday

SYSTEM_PROMPT  = jenny.get("SystemPrompt", "You are Jenny, a helpful voice assistant. Keep answers short.")
MODEL          = jenny.get("Model", "phi3:mini")
MIC_DEVICE     = jenny.get("MicDevice", "plughw:1,0")
SPEAKER_DEVICE = jenny.get("SpeakerDevice", "plughw:2,0")
RECORD_SECONDS = int(jenny.get("RecordSeconds", 4))
# GpuLayers: how many of the model's layers Ollama puts on the GPU. Left out (or -1): Ollama decides,
# which uses the whole card on NVIDIA and AMD alike. Set a number only to keep VRAM free for something else.
GPU_LAYERS     = int(jenny.get("GpuLayers", -1))
OLLAMA_URL     = "http://localhost:11434/api/generate"
SAMPLE_RATE    = 16000
CHANNELS       = 1
RMS_THRESHOLD  = 200


def find_piper():
    """piper from the running Python's environment, PATH, or a venv next to this script."""
    candidates = [
        os.path.join(os.path.dirname(sys.executable), "piper"),
        shutil.which("piper"),
        os.path.join(BASE_DIR, "venv", "bin", "piper"),
        os.path.join(BASE_DIR, "psdenv", "bin", "piper"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return candidates[0]


PIPER_BIN = find_piper()

# ==================== VOICE MODEL ====================

def find_voice_model():
    if not os.path.isdir(VOICES_DIR):
        return None
    for fname in sorted(os.listdir(VOICES_DIR)):
        if fname.endswith(".onnx"):
            return os.path.join(VOICES_DIR, fname)
    return None

VOICE_MODEL = find_voice_model()

# ==================== BANNER ====================

def startup_banner():
    piper_ok = os.path.exists(PIPER_BIN)
    voice_ok = VOICE_MODEL is not None

    console.print(Panel.fit(
        "[bold cyan]ComCentre v2.3[/bold cyan]\n"
        "[dim]Jenny — Local AI Voice Assistant[/dim]\n\n"
        f"[green]LLM:[/green]      {MODEL}\n"
        f"[green]STT:[/green]      Whisper {jenny.get('WhisperModel', 'tiny')} ({jenny.get('WhisperEngine', 'auto')})\n"
        f"[green]Piper:[/green]    {'[green]' + PIPER_BIN + '[/green]' if piper_ok else '[red]NOT FOUND — pip install piper-tts[/red]'}\n"
        f"[green]Voice:[/green]    {'[green]' + os.path.basename(VOICE_MODEL) + '[/green]' if voice_ok else '[red]NOT FOUND — add .onnx to voices/[/red]'}\n"
        f"[green]Mic:[/green]      {MIC_DEVICE}\n"
        f"[green]Speaker:[/green]  {SPEAKER_DEVICE}",
        border_style="cyan"
    ))

    if not piper_ok:
        console.print("[red]✗ Piper not found (looked next to this Python, on PATH, in venv/ and psdenv/)[/red]")
        console.print("  Run: pip install piper-tts")
        sys.exit(1)

    if not voice_ok:
        console.print(f"[red]✗ No .onnx voice model found in {VOICES_DIR}[/red]")
        sys.exit(1)

    console.print(f"[green]✓[/green] Piper: {PIPER_BIN}")
    console.print(f"[green]✓[/green] Voice: {VOICE_MODEL}")

# ==================== RECORD ====================

def record_audio():
    cmd = [
        "arecord", "-q",
        "-D", MIC_DEVICE,
        "-d", str(RECORD_SECONDS),
        "-r", str(SAMPLE_RATE),
        "-f", "S16_LE",
        "-c", str(CHANNELS),
        AUDIO_FILE,
    ]

    # start recording first, then count down while it runs (counting first lost what you said)
    recorder = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    console.print("\n[bold yellow]🎙  Speak now...[/bold yellow]")
    for i in range(RECORD_SECONDS):
        console.print(f"[dim]Recording... {i+1}/{RECORD_SECONDS} seconds[/dim]", end="\r")
        time.sleep(1)
    _, err = recorder.communicate()
    console.print("[dim]Recording... complete!     [/dim]")
    if recorder.returncode != 0:
        console.print(f"[red]Recording failed: {err.decode()}[/red]")
        return False

    size = os.path.getsize(AUDIO_FILE) if os.path.exists(AUDIO_FILE) else 0
    if size > 1000:
        console.print(f"[dim]✓ Saved ({size} bytes)[/dim]")
        return True

    console.print("[red]Recording too small[/red]")
    return False

# ==================== AUDIO LEVEL ====================

def check_audio_levels():
    if not os.path.exists(AUDIO_FILE):
        return False
    try:
        with wave.open(AUDIO_FILE, "rb") as wf:
            frames = wf.readframes(wf.getnframes())
            audio  = np.frombuffer(frames, dtype=np.int16)
        max_amp = int(np.max(np.abs(audio)))
        rms     = float(np.sqrt(np.mean(audio.astype(np.float32) ** 2)))
        console.print(f"[dim]Audio — Max: {max_amp}, RMS: {rms:.2f}[/dim]")
        return max_amp > RMS_THRESHOLD
    except Exception as e:
        console.print(f"[red]Audio check error: {e}[/red]")
        return False

# ==================== WHISPER ====================

_whisper_model = None

def get_whisper():
    """Whisper on NVIDIA, AMD or the processor: WhisperModel, WhisperEngine, WhisperDevice (scripts/stt.py)."""
    global _whisper_model
    if _whisper_model is None:
        console.print("[dim]Loading Whisper...[/dim]")
        sys.path.insert(0, os.path.join(BASE_DIR, "scripts"))
        import stt
        _whisper_model, desc = stt.load(jenny)
        console.print(f"[green]✓[/green] {desc}")
    return _whisper_model

def transcribe():
    if not os.path.exists(AUDIO_FILE):
        return None
    try:
        model  = get_whisper()
        result = model.transcribe(AUDIO_FILE, language="en", fp16=False)   # fp16 off: same answers on every card
        text   = result["text"].strip()
        return text if text else None
    except Exception as e:
        console.print(f"[red]STT error: {e}[/red]")
        return None

# ==================== LLM ====================

def ask_llm(prompt, history):
    with console.status("[dim]🧠 Thinking...[/dim]", spinner="dots"):
        context = ""
        for msg in history[-6:]:
            role = "You" if msg["role"] == "assistant" else "Human"
            context += f"{role}: {msg['content']}\n"

        full_prompt = f"System: {SYSTEM_PROMPT}\n\n{context}Human: {prompt}\nYou:"

        payload = {
            "model": MODEL,
            "prompt": full_prompt,
            "stream": False,
            "options": {
                "temperature": 0.7,
                "num_predict": 150,
            }
        }
        if GPU_LAYERS >= 0:
            payload["options"]["num_gpu"] = GPU_LAYERS

        try:
            r = requests.post(OLLAMA_URL, json=payload, timeout=120)
            if r.status_code != 200:
                console.print(f"[red]LLM Error {r.status_code}: {r.text[:200]}[/red]")
                return "Sorry, I encountered an error."

            response = r.json().get("response", "").strip()

            if "<think>" in response:
                end = response.find("</think>")
                if end != -1:
                    response = response[end + 8:].strip()

            if response.lower().startswith("jenny:"):
                response = response[7:].strip()

            return response if response else "I didn't catch that."

        except requests.exceptions.Timeout:
            return "That took too long. Please try again."
        except Exception as e:
            console.print(f"[red]LLM error: {e}[/red]")
            return f"Error: {e}"

# ==================== SPEAK ====================

def speak(text):
    if not text:
        return

    console.print(f"\n[bold cyan]Jenny:[/bold cyan] {text}\n")

    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False, dir=AUDIO_DIR)
    tmp.close()

    try:
        proc = subprocess.run(
            [PIPER_BIN, "-m", VOICE_MODEL, "-f", tmp.name],
            input=text.encode("utf-8"),
            capture_output=True,
            timeout=15,
        )

        if proc.returncode != 0:
            console.print(f"[red]Piper error: {proc.stderr.decode()}[/red]")
            return

        if not os.path.exists(tmp.name) or os.path.getsize(tmp.name) < 100:
            console.print("[red]Piper produced no audio[/red]")
            return

        play = subprocess.run(
            ["aplay", "-q", "-D", SPEAKER_DEVICE, tmp.name],
            capture_output=True,
            timeout=30,
        )
        if play.returncode != 0:
            console.print(f"[red]aplay error: {play.stderr.decode()}[/red]")

    except Exception as e:
        console.print(f"[red]TTS failed: {e}[/red]")
    finally:
        if os.path.exists(tmp.name):
            os.unlink(tmp.name)

# ==================== MAIN ====================

def main():
    startup_banner()

    try:
        r      = requests.get("http://localhost:11434/api/tags", timeout=3)
        models = [m["name"] for m in r.json().get("models", [])]
        console.print(f"[green]✓[/green] Ollama — {', '.join(models) or 'no models'}")
        if not any(MODEL in m for m in models):
            console.print(f"[yellow]⚠ '{MODEL}' not pulled. Run: ollama pull {MODEL}[/yellow]")
    except Exception:
        console.print("[red]✗ Ollama not running — start with: ollama serve[/red]")
        sys.exit(1)

    get_whisper()
    speak("ComCentre online. Jenny is ready.")

    history = []

    while True:
        try:
            if not record_audio():
                continue

            if not check_audio_levels():
                console.print("[dim]No sound — speak louder[/dim]")
                continue

            user_text = transcribe()
            if not user_text:
                console.print("[dim]Could not transcribe — try again[/dim]")
                continue

            console.print(f"\n[bold green]You:[/bold green] {user_text}")

            if any(w in user_text.lower() for w in ["goodbye", "exit", "quit", "bye", "shut down"]):
                speak("Goodbye.")
                break

            response = ask_llm(user_text, history)
            history.append({"role": "user",      "content": user_text})
            history.append({"role": "assistant",  "content": response})
            if len(history) > 12:
                history = history[-12:]

            speak(response)

        except KeyboardInterrupt:
            speak("Goodbye.")
            break
        except Exception as e:
            console.print(f"[red]Error: {e}[/red]")
            continue

if __name__ == "__main__":
    main()
