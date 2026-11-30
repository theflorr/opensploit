# OpenSploit

A terminal-based Roblox script executor, controlled by agents. 

![OpenSploit Preview](preview.png)

Opensploit features a clean terminal dashboard with dual Luau code editors and two AI assistants that hook into your live Roblox game.
It does what normal executors can't: it reverse engineers game instances in real time, spots vulnerable
remotes, and writes and runs working scripts/exploits straight from your terminal. No key, source available.   
   
This project uses Rosemary in the background as the executor, all credits to them for the executor parts. Our software automatically updates rosemary, and if it fails you can manually run `update_engine.bat` to do so. 

---

## What does it do?

- **Execute Luau scripts** directly in your Roblox client.
- **Inspect the game**: Read instances, search the GUI tree, dump remotes, check player stats, and fire events.
- **The AI actually sees your game**: The AI doesn't just guess code, it inspects your game live, finds real object paths and remotes, writes the script directly into your editor, and runs it.
  - **Scripter**: Writes scripts, HUDs, menus, and features using real instance paths.
  - **Exploit**: Scans games for remotes, security flaws, client-side checks, and vulnerable endpoints.   
  *both agents can also read eachothers messages*

---

## Getting Started

### 1. Install
```bash
pip install -e ".[syntax]"
```

### 2. Run
```bash
tui.bat
```
*(or run `python -m opensploit`)*

---

## How to Use

1. Open Roblox and join a game.
2. Launch OpenSploit.
3. Hit `attach` to attach to Roblox.
4. Pick an AI model or start writing Luau in the editor.
-> Note: AI isnt free, you will need to have your own subscription or supply a api key. 
         Opensploit automatically detects instances of opencode/claude code etc so you can use existing subscriptions. 
5. Start prompting!

---

## AI Providers

Hit the `model` button (or `ctrl+p`) to open the Provider & Model Manager:

- **API Keys**: OpenAI, Anthropic, Gemini, DeepSeek, Groq, OpenRouter, etc. Set keys, pick models, configure custom base URLs, and test connections with live feedback.
- **Free / Local**: Ollama, LM Studio, or local llama.cpp endpoints.
- **CLI Tools**: If you already have tools like Claude Code, OpenCode, Aider, or Gemini CLI installed on your PC, OpenSploit will auto-detect them without needing extra keys.

---

## Shortcuts

| Key | What it does |
|---|---|
| `ctrl+r` / `F5` | Execute code in Roblox |
| `ctrl+a` | Attach to Roblox |
| `ctrl+s` | Save current script |
| `ctrl+o` | Open saved script |
| `ctrl+t` | Select Roblox client (multi-account) |
| `ctrl+p` | Select AI provider & model |
| `ctrl+b` | Switch between top & bottom editor |
| `ctrl+n` | New chat |
| `ctrl+g` | Chat history |
| `ctrl+,` | Settings |
| `ctrl+l` | Toggle log window |
| `esc esc` | Stop AI generation |
| `ctrl+q` | Quit |

---

## Building Standalone EXE

If you want a single `.exe` file without needing Python installed:

```powershell
powershell -ExecutionPolicy Bypass -File tools\build_pyapp.ps1
```

---

## Disclaimer

OpenSploit is provided as-is for research and development purposes. The authors and maintainers assume no liability or responsibility for any account bans, moderation actions, suspensions, or damages incurred through the use of this software. You are solely responsible for how you use OpenSploit and for any scripts, tools, or actions created or executed with it.

