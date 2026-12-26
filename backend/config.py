import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    ENABLE_EVAL_HOOKS = os.getenv('ENABLE_EVAL_HOOKS', '').lower() == 'true'
    CONSOLE_PASSWORD = os.getenv('CONSOLE_PASSWORD', '')
    SECRET_KEY = os.getenv('SECRET_KEY', 'dev-only-change-me')
    DATABASE_PATH = os.getenv('DATABASE_PATH', './data/dellivery.db')
    TMS_BASE_URL = os.getenv('TMS_BASE_URL', 'https://d2fx6o52qv8n2b.cloudfront.net')
    TMS_API_KEY = os.getenv('TMS_API_KEY', '')
    GROQ_API_KEY = os.getenv('GROQ_API_KEY', '')
    GROQ_MODEL = os.getenv('GROQ_MODEL', 'llama-3.3-70b-versatile')
    FRONTEND_ORIGIN = os.getenv('FRONTEND_ORIGIN', 'http://localhost:5173')
    POLL_INTERVAL_SECONDS = int(os.getenv('POLL_INTERVAL_SECONDS', '60'))
    REMINDER_AFTER_MINUTES = int(os.getenv('REMINDER_AFTER_MINUTES', '10'))
    GROQ_INPUT_COST_PER_1M_INR = os.getenv('GROQ_INPUT_COST_PER_1M_INR', '')
    GROQ_OUTPUT_COST_PER_1M_INR = os.getenv('GROQ_OUTPUT_COST_PER_1M_INR', '')
