# Lyra — Local Bilingual Voice & MacBook Assistant

**Lyra** is a lightweight, private, female personal AI assistant built for Apple Silicon Macs (M2, 16 GB RAM). She speaks and understands both **English** and **Indonesian**, and can automate your MacBook safely.

## Storage Footprint
| Component | Choice | Disk Space |
| :--- | :--- | :--- |
| **LLM** | `qwen3.5:9b` (default) or `qwen2.5:3b` (`--lite`) | **~7.6 GB** (or ~1.9 GB) |
| **Speech-to-Text** | `mlx-whisper` (`whisper-small-mlx`, EN + ID) | **~460 MB** |
| **Text-to-Speech** | Kokoro ONNX INT8 (EN) + Piper TTS (ID), `say` fallback | **~205 MB** |
| **App + Tools** | Python 3.12 + `ollama`, `sounddevice`, `rich` | **~200 MB** |

*(Offline Whisper STT and neural voices can be pre-downloaded via `lyra --download-stt` and `lyra --download-voices`.)*

## Quickstart

1. Install Ollama, pull the model, sync Python dependencies, and download offline neural voices:
   ```bash
   ./setup.sh           # Default: qwen3.5:9b (~7.6 GB)
   # or
   ./setup.sh --lite    # Smaller: qwen2.5:3b (~1.9 GB)
   ```
2. Launch Lyra from any terminal directory:
   ```bash
   lyra                 # Hybrid Voice + Text mode (default anime voice)
   lyra --text          # Text-only mode
   lyra --voice-style cute
   ```

## Usage & Slash Commands
- Press **Enter** on an empty line to start **Live Voice Conversation Mode** (keep talking hands-free until you press **Enter** again).
- Or type directly at the prompt in English or Indonesian.
- Commands:
  - `/voice` — Toggle microphone input
  - `/mute` / `/unmute` — Toggle spoken replies
  - `/voice-style anime | cute | natural | mac` — Switch voice preset (`anime` default)
  - `/permissions [auto | ask]` — Toggle session-wide auto-approval (or just say `"you can do without my permission"`)
  - `/lang auto | en | id` — Lock or auto-detect language
  - `/model <name>` — Switch Ollama model on the fly
  - `/think` — Toggle model thinking mode (`OFF` by default for fast voice)
  - `/agy <task>` — Hand off a complex task directly to Antigravity CLI (`agy`)
  - `/glow` — Toggle the glowing purple screen outline
  - `/memory` — View saved personal facts (`~/.lyra/memory.txt`)
  - `/clear` — Reset conversation history
  - `/quit` — Exit

## Architecture & Capabilities
- **Fast Local Chat (`qwen3.5:9b`, `think=False`):** Instant bilingual (English + Indonesian) voice answers for everyday questions without bulky tool bloat.
- **Live Voice Mode (`Enter` → `Enter`):** Press **Enter** once to start a continuous conversation; press **Enter** again anytime to interrupt or exit.
- **Antigravity CLI Delegation (`delegate_to_antigravity`):** For complex coding, file, app, or web tasks, Lyra asks your permission first, streams Antigravity's thinking/progress live in the CLI, and summarizes the result in her own voice.
- **Glowing Purple Screen Outline:** A native macOS overlay (`lyra-overlay`) lights up your screen edges in glowing purple whenever Antigravity takes control (and soft lavender while listening).
- **Persistent Memory (`remember_fact`):** Saves facts locally in `~/.lyra/memory.txt`.

## Optional: Even More Natural Voices (macOS Settings)
Lyra automatically upgrades to **Enhanced** or **Premium** Apple voices if installed:
1. Open **System Settings → Accessibility → Spoken Content → System Voice → Manage Voices…**
2. Download **Damayanti (Enhanced)** for Indonesian and **Samantha (Enhanced)** or **Zoe (Premium)** for English.
