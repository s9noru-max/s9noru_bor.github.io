import os
import logging
import asyncio
from starlette.applications import Starlette
from starlette.responses import Response, PlainTextResponse
from starlette.routing import Route
import uvicorn
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
import requests
from bs4 import BeautifulSoup

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Токен берется из переменных окружения (настройки Render)
TOKEN = os.environ.get("BOT_TOKEN")
if not TOKEN:
    raise ValueError("No BOT_TOKEN environment variable set")

# URL бота на Render (автоматически подставляется)
RENDER_URL = os.environ.get("RENDER_EXTERNAL_URL")
PORT = int(os.environ.get("PORT", 8000))

# Словарь с учебниками
SUBJECTS = {
    "Русский язык": {
        "author": "Ладыженская",
        "url_template": "https://reshak.ru/ru/7/russkiy/ladyzhenskaya/nomer_{}.html"
    },
    "Алгебра": {
        "author": "Мордкович",
        "url_template": "https://reshak.ru/ru/7/algebra/mordkovich/nomer_{}.html"
    },
    "Химия": {
        "author": "Габриелян",
        "url_template": "https://reshak.ru/ru/7/chemistry/gabrielyan/nomer_{}.html"
    },
    "Геометрия": {
        "author": "Атанасян",
        "url_template": "https://reshak.ru/ru/7/geometry/atanasyan/nomer_{}.html"
    },
    "География": {
        "author": "Климанова",
        "url_template": "https://reshak.ru/ru/7/geography/klimanova/nomer_{}.html"
    }
}

# Хранилище выбранных предметов (в памяти)
user_subjects = {}

def get_subjects_keyboard():
    from telegram import ReplyKeyboardMarkup
    keyboard = [[subject] for subject in SUBJECTS.keys()]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True, one_time_keyboard=True)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_name = update.effective_user.first_name
    await update.message.reply_text(
        f"👋 Привет, {user_name}!\n\nЯ бот с ГДЗ для 7 класса.\nВыбери предмет:",
        reply_markup=get_subjects_keyboard()
    )

async def handle_subject(update: Update, context: ContextTypes.DEFAULT_TYPE):
    subject = update.message.text
    if subject in SUBJECTS:
        user_id = update.effective_user.id
        user_subjects[user_id] = subject
        await update.message.reply_text(
            f"✅ Выбрано: {subject}\n📚 Учебник: {SUBJECTS[subject]['author']}\n\n🔢 Введи номер задания:"
        )
    else:
        await update.message.reply_text("Выбери предмет из списка:")

async def search_solution(url):
    try:
        headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            soup = BeautifulSoup(response.text, 'lxml')
            solution = (soup.find('div', class_='solution') or 
                       soup.find('div', class_='answer') or 
                       soup.find('div', class_='reshenie'))
            if solution:
                return solution.get_text(strip=True)[:4000]
        return "❌ Решение не найдено"
    except Exception as e:
        logger.error(f"Search error: {e}")
        return "⚠️ Ошибка поиска"

async def handle_number(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in user_subjects:
        await update.message.reply_text("Сначала выбери предмет!", reply_markup=get_subjects_keyboard())
        return
    
    task_num = update.message.text.strip()
    if not task_num.isdigit():
        await update.message.reply_text("❌ Введи только цифры!")
        return
    
    subject = user_subjects[user_id]
    url = SUBJECTS[subject]["url_template"].format(task_num)
    
    progress = await update.message.reply_text("🔍 Ищу решение...")
    solution = await search_solution(url)
    
    await progress.delete()
    await update.message.reply_text(
        f"📚 **{subject}**\n🔢 **Номер:** {task_num}\n\n{solution}\n\nВыбери предмет:",
        reply_markup=get_subjects_keyboard(),
        parse_mode='Markdown'
    )

async def main():
    # Создаем приложение бота
    bot_app = Application.builder().token(TOKEN).updater(None).build()
    
    # Добавляем обработчики
    bot_app.add_handler(CommandHandler("start", start))
    bot_app.add_handler(MessageHandler(filters.Text(SUBJECTS.keys()), handle_subject))
    bot_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_number))
    
    # Устанавливаем webhook
    webhook_url = f"{RENDER_URL}/webhook"
    await bot_app.bot.set_webhook(url=webhook_url, allowed_updates=Update.ALL_TYPES)
    logger.info(f"Webhook set to {webhook_url}")
    
    # Создаем Starlette приложение для приема webhook
    async def webhook(request):
        try:
            data = await request.json()
            update = Update.de_json(data, bot_app.bot)
            await bot_app.process_update(update)
            return Response()
        except Exception as e:
            logger.error(f"Webhook error: {e}")
            return Response(status_code=500)
    
    async def health(request):
        return PlainTextResponse("OK")
    
    starlette_app = Starlette(routes=[
        Route("/webhook", webhook, methods=["POST"]),
        Route("/health", health, methods=["GET"]),
        Route("/", health, methods=["GET"]),
    ])
    
    # Запускаем сервер
    config = uvicorn.Config(starlette_app, host="0.0.0.0", port=PORT)
    server = uvicorn.Server(config)
    await server.serve()

if __name__ == "__main__":
    asyncio.run(main())