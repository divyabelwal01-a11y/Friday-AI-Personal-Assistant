# Friday AI – Personal Assistant

Friday AI is a Python-based personal assistant designed to simplify everyday tasks through an interactive web interface. It combines AI assistance, task management, memory, voice interaction, and automation features in one application.

## Features

- AI-powered chat assistant
- Task management
- Notes management
- Calendar and event management
- Reminders
- Personal memory system
- Voice interaction
- Browser automation using Playwright
- Windows automation
- Admin dashboard
- User authentication and security

## Technologies Used

**Backend:**
- Python
- Flask
- Flask-SQLAlchemy
- Flask-Login
- Flask-WTF

**Frontend:**
- HTML
- CSS
- JavaScript

**AI and Automation:**
- Ollama
- OpenAI API integration
- Playwright
- Speech Recognition
- Text-to-Speech

**Database:**
- SQLAlchemy
- SQLite

## Installation

### 1. Clone the Repository

```bash
git clone https://github.com/divyabelwal01-a11y/Friday-AI-Personal-Assistant.git
```

### 2. Open Project Directory

```bash
cd Friday-AI-Personal-Assistant
```

### 3. Create Virtual Environment

```bash
python -m venv .venv
```

### 4. Activate Virtual Environment

```powershell
.venv\Scripts\Activate.ps1
```

### 5. Install Dependencies

```bash
pip install -r requirements.txt
```

### 6. Configure Environment Variables

Create a `.env` file in the project directory and add the required API keys and configuration settings.

Never share your API keys or upload your `.env` file to GitHub.

### 7. Run the Application

```bash
python run.py
```

Open your browser and visit:

http://127.0.0.1:5000

## Project Structure

```text
Friday-AI-Personal-Assistant/
│
├── jarvis/
│   ├── routes/
│   ├── services/
│   ├── static/
│   ├── templates/
│   ├── models.py
│   ├── security.py
│   └── extensions.py
│
├── tests/
├── run.py
├── config.py
├── requirements.txt
├── .gitignore
└── README.md
```

## Future Improvements

- Enhanced AI capabilities
- Improved voice interaction
- Additional automation features
- More productivity integrations
- Improved user experience

## Project Objective

The objective of Friday AI is to develop an intelligent personal assistant that combines AI-powered interaction, productivity management, and computer automation in a single platform.

## Author

Developed as a personal project to explore Python, Flask, AI integration, and automation.