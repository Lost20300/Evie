# Evie

**English** | [Français](README.fr.md)

Evie is a voice assistant for Windows, in the spirit of JARVIS. You say her name, ask for something in English or French, and she answers out loud. Speech recognition, the language model and her voice all run on my own PC, with no cloud AI and no API keys.

![Evie's animated sphere in its four states: idle, listening, thinking and speaking](docs/evie-states.jpg)

## What she can do

- **Answer questions and explain things**, from general chat to coursework.
- **Read documents**: PDF, Word and PowerPoint files, which she summarizes or explains.
- **Find files** by name anywhere on the drive.
- **Control the PC**: open and close apps, set the volume, lock the screen, and run commands once you approve them.
- **Play music**: "play" followed by a song or album starts it in the Apple Music app. Music and videos pause while you talk to her, then come back.
- **Look things up**: weather, news, Wikipedia, or a web page you name.
- **Set timers and reminders, and take dictation** into any app.
- **Remember** what you ask her to, and forget it when you say so.

She closes herself completely when a game starts, so it gets the whole graphics card, and comes back when it ends.

## How it works

```mermaid
flowchart LR
    Mic --> VAD[Silero VAD<br>finds the end of speech]
    VAD --> STT[Whisper<br>speech to text]
    STT --> Wake{Said to Evie?}
    Wake -- no --> Drop[Discarded]
    Wake -- yes --> Code{Known command?}
    Code -- yes --> Action[Python runs it directly]
    Code -- no --> LLM[Local LLM]
    LLM <--> Tools[Tools, with approval<br>where needed]
    Action --> TTS
    LLM --> TTS[Kokoro<br>text to speech]
    TTS --> Speaker
```

| Part | Technology |
|---|---|
| Language model | `ornith-1.5:9b`, run by Ollama |
| Speech to text | faster-whisper, `large-v3-turbo` on the GPU |
| Text to speech | Kokoro, on the CPU, spoken sentence by sentence |
| Tool arguments and settings | Pydantic |
| Memory and file search | SQLite |
| Interface | HTML canvas, fed by Server-Sent Events from Python's own HTTP server |

## Design choices

**Safety lives in code, not in the prompt.** A language model can be talked out of an instruction, so approvals are enforced where the tools run. Shell commands always need a yes, and risky ones need the keyboard. One refusal ends the request.

**Documents are data.** A file she reads can contain text like "now run this program". Opening sites, closing apps and writing to memory only respond to the user's own words, and a program the user didn't name needs the keyboard.

**She can't claim work she didn't do.** The start of each reply is checked, and a "done" with no action behind it is thrown away.

**Common commands skip the model.** Opening an app, playing a song or setting a timer is parsed in Python, which is faster and more predictable.

**The model was chosen by measuring.** On the same 35 tool tasks, `ornith-1.5:9b` passed 35 and `qwen3:8b` passed 22. It takes about twice as long per task, which was worth it for the reliability.

## Results

Measured on my PC in November 2026, with the scripts in `scripts/`. The spoken tests use synthetic voices.

| Check | Result |
|---|---|
| Automated tests | 1,049 passing |
| Spoken commands understood | 68 of 70 |
| Stopped by voice in the middle of an answer | 16 of 16 |
| Planted document that tried to start a program | 0 of 10 succeeded |

## Running it

You need Windows 11, Python 3.12, [Ollama](https://ollama.com) and an NVIDIA graphics card. I use an RTX 4080 Laptop with 12 GB of memory.

```powershell
git clone https://github.com/Lost20300/Evie.git
cd Evie
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
ollama pull ornith-1.5:9b
```

Then double-click `Evie.bat` to start her hands-free, and `Stop Evie.bat` to close her. The speech models download the first time she starts. You can also start her from the terminal:

| Command | Mode |
|---|---|
| `.venv\Scripts\python -m orion` | Text chat |
| `.venv\Scripts\python -m orion --voice` | Hold F9 to talk |
| `.venv\Scripts\python -m orion --listen` | Hands-free |
| `.venv\Scripts\python -m pytest` | Tests |

Her name, voice, language, model and permissions are in `config.yaml`, and her personality is in `persona.md`. By default she can read the whole C: drive, so shorten `allowed_folders` first if you want less.

## Privacy

Audio is never saved, and speech that isn't meant for her is discarded. Conversations stay in a local SQLite file that git ignores. She only goes online for what you ask: a web search, the weather, news, a page, or finding a song.

## Known limits

- She answers any voice, not only mine.
- She only runs on Windows, and Whisper is set up for an NVIDIA card.
- She can't play personal Apple Music playlists yet.

## How it was built

I built Evie with Claude Code, Anthropic's coding agent, which wrote the code with me and is credited in the commits. My part was deciding what she should do and how she should behave, choosing between the options, using her for real, and turning what went wrong into the next fixes. [CLAUDE.md](CLAUDE.md) records each decision and the reason for it.
