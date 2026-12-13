 Goblin Workspace

A Telegram bot inspired by Goblin.tools, built with Python, aiogram v3, and the Groq API. It helps users break down large tasks, rewrite messages in different tones, and analyze communication intent using text or voice messages.

Live Bot: @falsafa_loyihabot

 Features

1. Magic ToDo and Estimator: Splits complex tasks into small, actionable steps with realistic time estimates and adjustable detail levels from 1 to 5.
2. Formalizer: Rewrites raw text into three clear styles: formal, polite, and concise.
3. Judge: Analyzes the tone and intent of a message and suggests how to respond.
4. Voice Support: Transcribes voice messages using whisper-large-v3-turbo and processes the text in the active mode.
5. Interactive Controls: Includes keyboard mode selection and inline buttons to regenerate results or break tasks down further.

 Tech Stack

- Python 3.11+
- aiogram v3
- Groq API via OpenAI Python SDK (openai/gpt-oss-120b and whisper-large-v3-turbo)
- Railway for deployment

 Project Files

- bot.py: Main bot handlers, system prompts, and text processing
- requirements.txt: Python package dependencies
- Procfile: Worker process configuration for Railway

 Setup

1. Clone the repository and open the project folder.
2. Install dependencies:
   pip install -r requirements.txt
3. Create a .env file with your credentials:
   BOT_TOKEN=your_telegram_bot_token
   GROQ_API_KEY=your_groq_api_key
4. Start the bot:
   python bot.py

 Usage

1. Send /start to open the menu.
2. Choose Magic ToDo, Formalizer, or Judge from the keyboard.
3. Send a text message or a voice note to get a response.
