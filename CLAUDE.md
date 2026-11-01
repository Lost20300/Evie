# Project: Jean's Personal Voice Assistant (a JARVIS-style desktop agent)

## Who you're building this for
- **Jean**: CS student at the University of Regina and AI data analyst. Knows C++, Python, JS, SQL, PHP and is actively learning AI engineering (agents, tool use, RAG).
- **Bilingual**: English and French. The assistant must understand both and answer in whichever language Jean speaks.
- This is a **learning project as much as a product**. Explain each component's internals as you build it (why this model, how the audio pipeline works, what the agent loop does), step by step and with concrete examples. Don't just dump code.

## FIRST: ask Jean these before writing any code
Jean hasn't decided these yet. Ask them as short, closed questions, then record the answers in the "Decisions" section at the bottom of this file:
1. **Assistant name / wake word**: Jean wants his own name, not "Jarvis". Short and distinctive (2–3 syllables) works best for wake-word accuracy.
2. **OS and hardware**: Windows, Mac or Linux? GPU model and VRAM, plus RAM. This decides what can run locally.
3. **Brain location**: hybrid (recommended), fully local, or fully cloud (see "Architecture").
4. **v1 feature priority**: documents, coursework help, computer control, memory.

If Jean says "no preference", use the defaults below and say so.

## What it should do
Jean speaks naturally ("<Name>, analyse the PDF on my desktop, summarise it and explain the hard parts"). The assistant:
1. Hears the wake word.
2. Transcribes speech to text.
3. Decides which tools to use (read the file, list folders, open an app, and so on).
4. Reasons over the results with an LLM.
5. Answers **out loud**, and also as text in a small window.

## Architecture (the proven pipeline)
```
mic ─► Wake word ─► VAD ─► STT ─► LLM agent loop ─► TTS ─► speaker
                                       │      ▲
                                       ▼      │
                                 Tools (read_document, list_files,
                                 open_app, run_command, remember, ...)
```

### Default stack (when Jean has no preference)
| Stage | Default | Why |
|---|---|---|
| Language | Python 3.11+ | Every audio/ML library has bindings |
| Wake word | openWakeWord (custom name model); push-to-talk hotkey as fallback | Free and local; the hotkey works while the custom model is being trained |
| VAD | Silero VAD | Detects end of speech so we know when to stop recording |
| STT | faster-whisper (multilingual model) | Local, handles English **and** French, fast on CPU/GPU |
| LLM | Provider abstraction: **Claude API by default (hybrid)**, Ollama as local backend | Cloud models are far better at tool calling; the abstraction keeps fully local possible |
| TTS | Kokoro (local, has English + French voices) or Piper | Offline, natural; speak **sentence by sentence** for low latency |
| Documents | PyMuPDF (PDF), python-docx, python-pptx | Covers PDF/Word/PowerPoint |
| Memory | SQLite (conversation log + facts Jean asks it to remember) | Simple, inspectable |
| UI | Minimal: terminal first, small tray/overlay window later | Keep v1 small |

## Design rules
- **Agent loop**: the LLM gets tool schemas, returns tool calls, we execute and feed results back, and repeat until a final answer. Validate every tool call's arguments with **Pydantic** before running it.
- **Safety gates**: anything destructive or system-level (deleting or moving files, `run_command`, installing software) must be **confirmed by voice or keypress** before it runs. File tools only work inside folders Jean allowlists in a config file.
- **Latency**: stream LLM output and send each finished sentence to TTS immediately. Mute the mic while speaking (or use barge-in with a "stop" word) so it doesn't hear itself.
- **Config**: one `config.yaml` (name, wake word, model choices, allowed folders, voice, language). API keys go in `.env`, never committed.
- **Modularity**: one module per stage (`wake.py`, `vad.py`, `stt.py`, `llm/`, `tools/`, `tts.py`, `memory.py`), each testable alone.
- **Ask Jean before** adding or changing dependencies, restructuring the project, or writing anything that touches system settings.

## Build order (milestones; demo each one before moving on)
1. **Text-only agent**: CLI chat with the LLM and 2 tools (`read_document`, `list_files`). Proves the agent loop.
2. **Ears**: push-to-talk → faster-whisper → agent. Test with English and French.
3. **Mouth**: TTS with sentence streaming.
4. **Wake word + VAD**: hands-free "<Name>, ..." with end-of-speech detection.
5. **More tools**: `open_app`, `run_command` (with confirmation), web lookup (optional).
6. **Memory**: SQLite conversation history + a "remember this" tool.
7. **Polish**: tray/overlay UI, personality prompt, startup on boot.

## Personality
A capable, concise assistant with Jean's chosen name. It explains technical things clearly and step by step, gives direct answers, and switches between English and French to match Jean.

## Decisions (fill in after asking Jean)
- Name / wake word: Evie (renamed from Orion). The folder and Python package keep the name `orion`.
- OS & hardware: Windows 11, NVIDIA RTX 4080 Laptop GPU (12 GB VRAM), Intel i9-13900HX, 32 GB RAM
- Brain location: Fully local (Ollama). No cloud LLM.
- v1 features: Documents, coursework help, computer control and memory, all in v1. Evie should act as Jean's own general AI agent with access to the whole computer.
- File access: `allowed_folders` covers the whole computer, as Jean requested. The safety gates stay on: destructive or system-level actions still need confirmation by voice or keypress.
- Personalization: Jean wants to fully personalize Evie. Personality, name, wake word, voice, language, model and tool behaviour must all be editable by Jean in plain files (`config.yaml` plus a persona prompt file), with no code changes needed. Treat this as a core requirement from milestone 1.
- Logo: an animated glowing orb of blue, violet and pink ribbons (`ui/orb.html`), based on the reference image Jean supplied. It has idle, listening, thinking and speaking states and replaces the six flat logo concepts.
- LLM model: `ornith-1.5:9b` (5.7 GB VRAM). It replaced `qwen3:8b`, which skipped steps once the prompt grew: 35/35 against 22/35 on the same tool tasks, at about twice the time per task.
- Safety: approval lives in `ToolRegistry`, never in the prompt. One refusal ends the request in code, with a fixed reply, so the model cannot retry or claim it happened. High risk commands (regex in `tools/system.py`) need the keyboard. Tool output ends with a data marker (`as_data`). Python supplies the current time in every message, because models invent it.
- Prompt tuning: guarantee facts and safety in code first. Always rerun `scripts/measure_tools.py` and `scripts/compare_models.py` after changing the prompt or persona.
- STT: Whisper `large-v3-turbo` on the GPU, borrowing Ollama's `cublas64_12.dll` (see `orion/stt.py`). Whisper and `qwen3:8b` together fit in about 10.2 GB of VRAM.
- Microphone: `input_device: auto` hears through every real mic at once and keeps the loudest, 32 ms at a time (`LoudestMic` in `orion/mic.py`), so a headset on the jack needs no setting. In a real test with Jean's headset on ("External Microphone"), Whisper heard him through it, the built-in array heard nothing, and adding the two mics together made Whisper hear nonsense. A USB or Bluetooth headset connected after she starts is only found at her next start.
- Voice: British husky and French husky, original blends of stock Kokoro voices (`bf_emma:0.7+af_nicole:0.3` and `ff_siwis:0.75+af_nicole:0.25`, en-gb, speed 1.12), set in `config.yaml`. Runs on the CPU, and the model files are in `models/kokoro`. Do not clone voices from films or shows, including the E.V. character clip Jean supplied. `rose_vocals_only.mp3` was not used, because its source is unknown. Cloning needs the speaker's consent.
- Wake word: no openWakeWord. Hands-free mode (`--listen`) uses the Silero VAD bundled with faster-whisper, then Whisper transcribes each utterance and `orion/wake.py` checks if it is addressed to Evie. No new dependency, and bilingual by default. Speech not meant for her is never shown or stored.
- Names: Evie calls him Jean in English and Jean-Baptiste in French (`user_name_fr` in `config.yaml`).
- Personality: Evie acts as Jean's friend, casual and short, using "tu" in French. This overrides the "Personality" section above. He stays honest and open about being an AI. Edit `persona.md` to change it. In `persona.md`, avoid French examples and words for things he shouldn't do: the model copies them.
- Memory: `memory.sqlite`, local only. Python does all the writing ("retiens que", "oublie"), using Jean's own words, and the LLM has no memory tools, so a document cannot poison it. Older messages reach her through keyword retrieval before each reply. In her prompt, memory says "User", never his name.
- Language: Jean wants English first (`assistant.main_language: en`). Python detects the language of each message from its words and adds a note with the language and name to use (`language_notes`), because a memory full of French pulled her into French. Clear French gets French, and anything short or unclear gets English, even mid-conversation in French. Whisper's own language choice is left alone: on English with a French accent it often says French but still writes the English words, and forcing English made it miss her name.
- Window: `orion/ui.py` serves `ui/orb.html` on 127.0.0.1 and streams state, audio level, captions and approvals to it with Server-Sent Events. Chrome opens it in app mode (Edge if Chrome is missing), so no dependency. Only the pages, `/events`, `/hide` and `/show` exist, other Host headers are refused, so is anything a browser marks as coming from another site (`Sec-Fetch-Site`), and the page uses textContent only. `Evie.bat` starts hands-free mode.
- Captions: off, as Jean asked (`ui.captions: false`), so the sphere sits alone in the centre of the screen. This replaces the "also as text in a small window" part above. With captions off she speaks the whole reply, since `tts.max_spoken_chars` would otherwise cut it off with nowhere to read the rest. F9 stops her.
- Approval box: off, as Jean asked (`ui.approval_box: false`). Approvals still happen. With no box she must say what the yes is for, so she reads the action aloud (`ASK_READ_OUT` in `orion/confirm.py`), and anything over `MAX_READ_OUT_CHARS` can't be approved by voice. `scripts/measure_conversation.py` runs a whole spoken conversation through her real loop.
- Forgetting: "oublie" also deletes past messages mentioning the fact and clears it from the running chat. `/wipe` erases everything.
- Direct actions: "ouvre X" and "open X" run in code (`parse_open`), and the LLM only confirms. Speech stops after `tts.max_spoken_chars`, and the full reply stays on screen.
- Web: Chrome is her browser and Google her search engine (`orion/web.py`). "cherche X" and "va sur X" run in code from Jean's own words, and the LLM has no web tool, so a document cannot open a site. Site shortcuts are in `system.websites`.
- Waking her: "Evie" alone gets an instant "Oui ?" with no LLM, and she stays awake for `follow_up_seconds`, with the orb in listening mode. Mishearings in `near_names` and `heard_names.txt` only count on a short clip. `python -m orion --calibrate` learns them from Jean's voice. Forcing her name into Whisper's prompt is rejected: it wakes on half of unrelated words.
- Full screen: Jean chose the sphere (`ui/orb.html`), which opens full screen in Chrome at login (`ui.fullscreen`). The pink ring design in `ui/hud.html` is unused and only remains as `ui.style: hud`. She minimizes herself when she opens anything, and never comes back on her own, so she cannot cover a game. Ways out: Esc, Alt+Tab, "Evie, cache-toi"; "Evie, reviens" brings her back (`orion/window.py`).
- Games: Jean wants all his power on the game, so Evie closes completely during any game and comes back after it. `orion/game.py` checks every 5 seconds: Steam's `RunningAppID` (anti-cheat can hide a process, not this), processes in game folders, `system.games`, and exclusive full screen. She exits with code 42, which frees the GPU, mic and keyboard hook, and `Evie.bat` then runs `python -m orion.game`, a tiny stdlib-and-PyYAML wait that must never import her heavy modules. After 20 quiet seconds she restarts with `--after-game`, with no window so she can't cover his desktop, and "Evie, reviens" opens it. Timers ring late, not during the game. Steam games are `steam://` links in the Start menu, and starting one by voice skips the LLM and unloads it first. Several apps can be opened in one sentence.
- Staying alive: `MicStream.keep_alive` reopens the mics when no audio arrives or Windows' mic count changes (sleep, plugging in a headset), and `voice.output_device` is the Sound Mapper so her voice follows the Windows default. `Evie.bat` restarts her after a crash, up to 10 times, and errors go to `evie.log`, which holds no conversation so "oublie" and `/wipe` stay true.
- Stopping her: "stop", "arrête" and similar work while she talks (`orion/stop_word.py`). The mic stays muted for the conversation: only a short phrase that is nothing but a stop word counts.
- Locked PC: she ignores voices while Windows is locked (`voice.listen_when_locked`), because opening apps no longer asks first. Timers still ring.
- Backups: the code is in a private GitHub repository, `Lost20300/Evie`, with memory and other private data left out. `scripts/backup.bat` runs at every start of `Evie.bat` and copies everything to `%USERPROFILE%\Evie Backup`, memory included, on the same disk, kept out of OneDrive. It never deletes, but memory is overwritten, so "oublie" and `/wipe` reach it too. Never edit `Evie.bat` while it's running, because Windows reads a batch file as it goes.
- Model loading: not preloaded at login. Loading takes only about 3 seconds, and holding about 6 GB of VRAM would hurt a game he starts by hand.
- Opening apps: `discover_apps` merges the Start menu, Desktop shortcuts, registered programs, and Steam and Epic libraries, and rescans on a miss so new installs are found. Everyday names go in `system.app_aliases`, because Windows names are English on this PC. Other games go in `system.games`, so the GPU is freed for them too.
- Action claims: the first words of each reply are held back, and a claim like "c'est fait" with no tool behind it is discarded (`CLAIM` in `orion/agent.py`). She then gets one retry, and a second claim becomes a fixed honest reply. Test stubs must fail for uninstalled apps, or honesty checks prove nothing.
- Knowing every file: `orion/file_index.py` indexes names and locations (never contents) of all of C: into `file_index.sqlite`, rebuilt in the background every `files.index_hours`. `find_file` searches it, his own folders first and AppData last.
- Asking first: Jean turned this off. `system.confirm_before_opening` is false and documents just open. A program or script runs unasked when every word of its name is in his own request (`unless_said` in `ToolRegistry`). One he didn't name still needs the keyboard, so a document can't start a program. `run_command`, deleting and closing an app still ask, and silence means no.
- Hey Jev: `github.com/henryklunaris/hey-jev` is Mac only, needs three paid cloud services and has no license, so none of its code is used. Its ideas are rebuilt here locally, with no API keys and no new dependency. Sleep and dark mode were left out: one can't be tested without putting the laptop to sleep, the other writes a system setting.
- Timers: `orion/timers.py` parses timers and reminders in both languages, with no model. They ring in the listen loop, are saved in `timers.json` so a reminder survives a restart, and only exist in voice modes, since text chat has no voice to ring with.
- Controls: `orion/controls.py` handles music (media keys, so play and pause are one toggle), exact volume (Windows' audio API through ctypes), locking and closing apps. Closing is the same as clicking X, and finds apps by program first, because Spotify's title is the song.
- Dictation: `orion/dictation.py` uses Whisper only, so no audio leaves the PC. Dictated text goes to the clipboard and the cursor, never to the agent or memory, so a command inside a dictation is only text.
- Admin: Evie is NOT run as administrator, and Claude must not set that up or weaken UAC. `run_command` with `admin: true` asks on the keyboard, then goes through the Windows prompt for that one command. Permanent elevation is only for Jean to set up himself.
- Web reading: `orion/reader.py` uses only sources meant for programs: Wikipedia, Open-Meteo, RSS news feeds, plus a page whose address Jean gives. Google results are never scraped, and its search API is closed to new customers and ends on 2027-01-01. During a web turn she has no tools, and the web text never reaches memory or later turns. Private addresses are refused, including through redirects. `web.read_results: false` turns it off.
- Startup with Windows: on, approved by Jean. `Evie.lnk` in his Startup folder runs `Evie.bat` minimized. Delete that shortcut to turn it off. A second Evie refuses to start, because the window port is exclusive.
- No console: Jean's Evie stopped when her black console window was closed, so she now has none. `Evie.bat` runs `orion/start.py` with pythonw, which runs `Evie.bat hidden` with `CREATE_NO_WINDOW`. Starting her while she's running asks her to show herself (`/show`), so a double-click always finds her, and it opens her window after a game. The check is in `start.py`, not in a second copy of the loop, because `cmd` can't append to `evie.log` while she holds it. `Stop Evie.bat` closes everything, even during a game. Use full paths in `start.py`: `cmd` won't search the current folder when `NoDefaultCurrentDirectoryInExePath` is set, as it is in Claude's shell. She only appears in Task Manager now, and restarts for Claude start with the `Evie.bat hidden` process.
- Corner sphere: Jean wants her everywhere on the PC, so saying her name shows a small sphere over any app (`orion/corner.py`, `ui.corner` in `config.yaml`). It only appears once `attention.hears` accepts the speech (`ui.called`), because Whisper runs on everything and "thinking" alone doesn't mean it was for her. It isn't shown while her big sphere is in front, takes over if she steps aside mid-conversation, and leaves by itself after she has been idle for a second. It's a native layered window, not a Chrome window: true transparency, clicks go through it, and it can never take the keyboard. It has no title so "close" can't find it, and it only exists during a conversation, so it costs nothing otherwise. It redraws the orb in numpy, about 6 ms per frame, with a copy of `STATES` and `RIBBONS` from `ui/orb.html` that a test keeps equal. Her name can't start her from fully closed, since something must be running to hear it.
- Apple Music: "play X", "joue X" and "mets X" start songs and albums in the Apple Music app (`orion/music.py`, `orion/apple_music.ps1`, `music` in `config.yaml`). It runs in code with no model. Apple has no way to control its Windows app, and MusicKit needs a paid developer account, so Apple's public search finds the song with no key (about 20 requests a minute), `best_match` picks by his words because Apple often ranks remixes first, and the script presses the app's real buttons through Windows' accessibility system. Windows' media session then confirms title and artist, and she only says it worked if it did. Hard-won facts: minimized or fully covered, the app stops loading pages, so it stays on top for a moment without taking the keyboard, and is minimized again afterwards if it was before. The song menu's "Play" entry really does start the track before it on many albums, which the app's own display confirms, so she uses "Play Next", waits 800 ms, then Next. Pressed sooner, Next skips to what was queued before. With nothing played yet "Play Next" has nothing to follow, so the first song uses "Play" and corrects from there. Just after opening, the app can't play yet, so `start` gets a second try. Never send keys or move the mouse: three Enter presses went to the wrong window in testing. Menu entries are pressed only by name (`$PLAY_NEXT`), because that menu can also change his library. Titles reach the script as environment variables, never as code, and links are built from numbers only. Titles are spoken but never kept in the chat or memory (`kept_reply`). "Play Apex" stays a game, using whole words from the start of an app's name, so a song called "Rain" can't start Rainbow Six. His own playlists aren't supported: many have emoji names that can't be said.
- Pausing for her: music and videos in any app pause once she's addressed and come back `music.resume_after_seconds` after she finishes (`orion/media.py`, `orion/media.ps1`). It uses Windows' media sessions, through a small PowerShell helper that stays open, because starting one costs a second and it answers in about 15 ms. It ends when her input closes, so it can't outlive her. Only what she paused comes back. After just her name it waits `follow_up_seconds` for the rest of the sentence. "Pause" while she's holding the music must press nothing, because that key is a toggle and would restart it, so `Controls` calls `held.forget()`. A song she has just started is held while she says its name. A game gets the music back first. `scripts/measure_conversation.py` turns this off so it can run beside the real Evie.
- Going to sleep: "Evie, go to sleep", "you can leave", "va dormir" and similar (`wants_sleep` in `orion/window.py`, built from Jean's own words) close her window completely, so her taskbar icon goes too, and free its memory. Minimizing would leave her in the taskbar. She keeps running and listening: her name still works, with the corner sphere, and "Evie, reviens" or `Evie.bat` opens the window in under a second. "Cache-toi", Esc and stepping aside for an app still only minimize. Added because he tried to send her away and she said she couldn't. The phrase must end the sentence and not be a question, so "shut down Chrome" and "how do I go to sleep faster?" aren't this.
- Open question: in testing, songs sometimes went to Paused about 10 seconds in, with nothing asking for it. In the last case she stayed idle and logged nothing, so it isn't `MusicHold`. It never happened with Evie stopped (two songs, 25 seconds each), but it also didn't happen in two runs with her on, so that proves little, and Jean may have paused them himself. If it comes back, compare the app's play button with what Windows reports.
- Project location: `Desktop\Orion`. Python 3.12 in a project venv (not the system 3.14). Ollama for the LLM.
