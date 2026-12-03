[![Twitter: @NorowaretaGemu](https://img.shields.io/badge/X-@NorowaretaGemu-blue.svg?style=flat)](https://x.com/NorowaretaGemu)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

<br>
<div align="center">
  <a href="https://ko-fi.com/cursedentertainment">
    <img src="https://ko-fi.com/img/githubbutton_sm.svg" alt="ko-fi" style="width: 20%;"/>
  </a>
</div>
<br>

<div align="center">
  <img alt="Python" src="https://img.shields.io/badge/python%20-%23323330.svg?&style=for-the-badge&logo=python&logoColor=white"/>
  <img alt="C++" src="https://img.shields.io/badge/c++%20-%23323330.svg?&style=for-the-badge&logo=c%2B%2B&logoColor=white"/>
</div>
<div align="center">
  <img alt="Git" src="https://img.shields.io/badge/git%20-%23323330.svg?&style=for-the-badge&logo=git&logoColor=white"/>
  <img alt="PowerShell" src="https://img.shields.io/badge/PowerShell-%23323330.svg?&style=for-the-badge&logo=powershell&logoColor=white"/>
  <img alt="Shell" src="https://img.shields.io/badge/Shell-%23323330.svg?&style=for-the-badge&logo=gnu-bash&logoColor=white"/>
  <img alt="Batch" src="https://img.shields.io/badge/Batch-%23323330.svg?&style=for-the-badge&logo=windows&logoColor=white"/>
</div>
<br>

# Jenny

> [!NOTE]
> **Jenny is a template, not an official robot.** She is a minimal starting point for building
> your own local voice assistant: copy her (**Use this template** on GitHub), rename her, give her
> a new system prompt and voice. She is **not** part of the
> [DREAM Robotics Ecosystem](https://github.com/CursedPrograms/DREAM): its official minds
> (DREAM, TINA, NINA, RIFT, LYCEA) and robots (NORA, MILA, WHIP, KIDA-00, KIDA-01, IDA, ARM)
> live in their own repos.

**Jenny**, a voice assistant that runs entirely on your own machine: you talk, **Whisper**
turns it into text, a local model in **Ollama** answers, and **Piper** says the answer out loud.
No cloud, no API keys. She comes two ways: `main.py` (Python) and `jenny.exe` (one C++ program, Whisper
built in). Both run on **NVIDIA and AMD** graphics cards, or on the processor.

**Website:** https://cursedprograms.github.io/Jenny/

[Farica☆Kimora](https://github.com/Farica-Kimora) © Cursed Entertainment

```
mic --> Whisper (GPU: NVIDIA or AMD, or CPU) --text--> Ollama (phi3:mini) --text--> Piper --> speakers
```

## What you need
- **`main.py`: Linux** with ALSA (`arecord` / `aplay`, from `alsa-utils`); written for a Raspberry Pi-style
  setup. **`jenny.exe`**: Windows or Linux.
- **Python 3.10+** and **ffmpeg** (Whisper uses it).
- **Ollama** running (`ollama serve`) with the model pulled: `ollama pull phi3:mini`.
- A **Piper voice**: an `.onnx` file and its `.onnx.json` in `voices/` (e.g. `en_US-amy-medium` from
  [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices)).

## How to run
```bash
pip install -r requirements.txt     # requests, numpy, rich, openai-whisper, piper-tts
python main.py
```
Or `./run.sh`, which makes a virtual environment (`psdenv/`) first. Speak when it says
**Speak now** (it records for 4 seconds), and say **goodbye** (or exit / quit / bye / shut down) to stop.

## NVIDIA and AMD

| | NVIDIA | AMD |
|---|---|---|
| Ollama (her thinking) | the GPU | the GPU (Ollama supports Radeon RX 6000 and newer) |
| Whisper in `main.py` | whisper.cpp on **Vulkan** (or PyTorch on CUDA) | whisper.cpp on **Vulkan** (or PyTorch's ROCm build on Linux) |
| Whisper in `jenny.exe` | Vulkan or CUDA, built in | Vulkan, built in |

`WhisperEngine: auto` picks for you: whisper.cpp's `whisper-server` when it's built (on the GPU through
Vulkan, NVIDIA and AMD alike: on an RTX 2060 about 4x faster than PyTorch on CUDA), otherwise PyTorch. Build `whisper-server`
(and download its model into `models/`) with:

```bash
build_whisper.bat           # Windows; or build_whisper.ps1 / ./build_whisper.sh. auto, vulkan, cuda or cpu
```

Vulkan needs the Vulkan SDK to build: `winget install --id KhronosGroup.VulkanSDK --interactive` on
Windows, `sudo apt install libvulkan-dev glslc` on Linux (Raspberry Pi 5 too). Ollama uses the whole
card unless you set `GpuLayers`. The first start after a build takes about 10 seconds longer: the graphics driver compiles whisper.cpp's GPU programs (Vulkan compute shaders) once and keeps them. Measured on an RTX 2060 through Vulkan, Whisper tiny: 0.06 s per clip, against 0.34 s on the processor. AMD on Linux with PyTorch: install its ROCm build first,
`pip install torch --index-url https://download.pytorch.org/whl/rocm7.2`, then `requirements.txt`.

## Jenny as one program (C++)

`jenny.exe` does what `main.py` does, with Whisper built in, so it needs no Python to run: just
Ollama, Piper and a voice. It reads the same `config.json`, `voices/` and `models/`.

```bash
build_exe.bat               # -> bin\jenny.exe (Windows; or build_exe.ps1 / ./build_exe.sh). auto, vulkan, cuda or cpu
bin\jenny.exe --selftest    # checks Whisper (and where it runs), Ollama, Piper and the voice
bin\jenny.exe               # talk to her
bin\jenny.exe --type        # type instead of talking; she still speaks
```

It needs Git, CMake and Visual Studio (C++) to build; the first build fetches whisper.cpp and takes a few
minutes. On Windows it uses the default microphone and speakers; on Linux, `MicDevice` and
`SpeakerDevice`. Piper: `pip install piper-tts`, or point `PiperPath` at `piper.exe`.

## Settings
Everything is in `config.json` under `Config.Jenny`:

| Key | Default | What it does |
|---|---|---|
| `SystemPrompt` | short, spoken answers | who Jenny is and how she talks |
| `Model` | `phi3:mini` | any model you've pulled into Ollama |
| `MicDevice` | `plughw:1,0` | your microphone; list them with `arecord -l` |
| `SpeakerDevice` | `plughw:2,0` | your speakers; list them with `aplay -l` |
| `RecordSeconds` | `4` | how long each turn listens |
| `WhisperModel` | `tiny` | `tiny` to `large-v3` and `turbo` (`.en` versions too): bigger hears better, slower |
| `WhisperEngine` | `auto` | `auto`, `torch` or `whispercpp` (see NVIDIA and AMD) |
| `WhisperDevice` | `auto` | `cpu` keeps Whisper on the processor |
| `GpuLayers` | `-1` | how much of the model Ollama puts on the GPU; `-1`: all it can |
| `PiperPath` | (found) | `piper` / `piper.exe`, if it isn't found by itself |

Jenny remembers the last six exchanges, so you can ask follow-up questions.

## License
MIT, see [LICENSE](LICENSE).

---

<br>
<div align="center">
© Cursed Entertainment 2026
</div>
<br>
<div align="center">
<a href="https://cursed-entertainment.itch.io/" target="_blank">
    <img src="https://github.com/CursedPrograms/cursedentertainment/raw/main/images/logos/logo-wide-grey.png"
        alt="CursedEntertainment Logo" style="width:250px;">
</a>
</div>
<br>
<div align="center">
  <a href="https://github.com/SynthWomb" target="_blank">
    <img src="https://github.com/SynthWomb/synth.womb/blob/main/logos/synthwomb07.png" alt="SynthWomb" style="width:200px;"/>
  </a>
</div>
