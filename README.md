# NOVA AI
Telegram AI assistant powered by Google Gemini.
Run: TELEGRAM_BOT_TOKEN=... GEMINI_API_KEY=... python3 main.py
Docker: docker build -t nova-ai . && docker run -e TELEGRAM_BOT_TOKEN -e GEMINI_API_KEY nova-ai
Memory/history: SQLite (nova.db), per-user isolated.
