import os
import time
from dotenv import load_dotenv
load_dotenv()
from collections import defaultdict
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from telegram.error import TelegramError

BOT_TOKEN = os.getenv("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

# Порог сообщений перед баном
MSG_LIMIT = int(os.getenv("MSG_LIMIT", "3"))

# chat_id -> { user_id -> count }
msg_count: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))

# chat_id -> set of whitelisted user_ids (не трогать)
whitelist: dict[int, set] = defaultdict(set)

# Статистика
bot_start_time = time.time()
total_banned = 0
groups: dict[int, str] = {}  # chat_id -> title


async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global total_banned

    msg = update.effective_message
    chat = update.effective_chat
    user = update.effective_user

    if not msg or not user or not chat:
        return
    if chat.type not in ("group", "supergroup"):
        return
    if user.is_bot:
        return

    chat_id = chat.id
    groups[chat_id] = chat.title or str(chat_id)

    # Не трогаем вайтлист
    if user.id in whitelist[chat_id]:
        return

    # Не трогаем администраторов
    try:
        member = await chat.get_member(user.id)
        if member.status in ("administrator", "creator"):
            whitelist[chat_id].add(user.id)
            return
    except TelegramError:
        return

    msg_count[chat_id][user.id] += 1
    count = msg_count[chat_id][user.id]

    if count >= MSG_LIMIT:
        label = f"@{user.username}" if user.username else user.full_name or str(user.id)
        try:
            await chat.ban_member(user.id)
            del msg_count[chat_id][user.id]
            total_banned += 1
            await msg.reply_text(
                f"🚫 {label} забанен — отправил {count} сообщения подряд.",
            )
        except TelegramError as e:
            await msg.reply_text(f"❌ Не могу забанить {label}: {e}")


async def status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if ADMIN_ID and user.id != ADMIN_ID:
        await update.effective_message.reply_text("❌ Нет доступа.")
        return

    uptime = int(time.time() - bot_start_time)
    h, m, s = uptime // 3600, (uptime % 3600) // 60, uptime % 60

    lines = [
        "✅ *Бот работает*\n",
        f"⏱ Аптайм: {h}ч {m}м {s}с",
        f"🚫 Забанено всего: {total_banned}",
        f"⚙️ Лимит сообщений: {MSG_LIMIT}",
        f"",
        f"📊 *Группы ({len(groups)}):*",
    ]
    for cid, title in groups.items():
        active = len(msg_count[cid])
        lines.append(f"• {title} — отслеживается {active} пользователей")

    if not groups:
        lines.append("  Бот ещё не добавлен ни в одну группу")

    await update.effective_message.reply_text("\n".join(lines), parse_mode="Markdown")


async def counts_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Показать счётчики сообщений в текущей группе"""
    msg = update.effective_message
    chat = update.effective_chat

    if chat.type not in ("group", "supergroup"):
        await msg.reply_text("❌ Только в группах.")
        return

    counts = msg_count[chat.id]
    if not counts:
        await msg.reply_text("✅ Нет отслеживаемых пользователей.")
        return

    lines = [f"📋 *Счётчики сообщений* (лимит: {MSG_LIMIT})\n"]
    for user_id, count in sorted(counts.items(), key=lambda x: -x[1]):
        bar = "█" * count + "░" * (MSG_LIMIT - count)
        lines.append(f"`{user_id}` — {count}/{MSG_LIMIT} {bar}")

    await msg.reply_text("\n".join(lines), parse_mode="Markdown")


async def reset_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Сбросить все счётчики в группе"""
    msg = update.effective_message
    chat = update.effective_chat

    if chat.type not in ("group", "supergroup"):
        await msg.reply_text("❌ Только в группах.")
        return

    # Проверяем что вызвавший — админ
    caller = await chat.get_member(update.effective_user.id)
    if caller.status not in ("administrator", "creator"):
        await msg.reply_text("❌ Только для администраторов.")
        return

    count = len(msg_count[chat.id])
    msg_count[chat.id].clear()
    await msg.reply_text(f"✅ Сброшено {count} счётчиков.")


async def whitelist_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Добавить пользователя в вайтлист: ответь на его сообщение /whitelist"""
    msg = update.effective_message
    chat = update.effective_chat

    caller = await chat.get_member(update.effective_user.id)
    if caller.status not in ("administrator", "creator"):
        await msg.reply_text("❌ Только для администраторов.")
        return

    if not msg.reply_to_message:
        await msg.reply_text("Ответь на сообщение пользователя командой /whitelist")
        return

    target = msg.reply_to_message.from_user
    whitelist[chat.id].add(target.id)
    if target.id in msg_count[chat.id]:
        del msg_count[chat.id][target.id]

    label = f"@{target.username}" if target.username else target.full_name
    await msg.reply_text(f"✅ {label} добавлен в вайтлист — бот его не тронет.")


async def myid_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await update.effective_message.reply_text(f"Твой ID: `{user.id}`", parse_mode="Markdown")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "🤖 *UserBot Checker*\n\n"
        f"Бот автоматически банит пользователей после *{MSG_LIMIT} сообщений* подряд.\n"
        "Администраторов не трогает.\n\n"
        "Команды (в группе):\n"
        "• `/counts` — счётчики сообщений участников\n"
        "• `/reset` — сбросить все счётчики\n"
        "• `/whitelist` — ответь на сообщение, пользователь не будет забанен\n\n"
        "Команды (в личке):\n"
        "• `/status` — статус бота и статистика\n"
        "• `/myid` — узнать свой Telegram ID"
    )
    await update.effective_message.reply_text(text, parse_mode="Markdown")


def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", help_cmd))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("myid", myid_cmd))
    app.add_handler(CommandHandler("status", status_cmd))
    app.add_handler(CommandHandler("counts", counts_cmd))
    app.add_handler(CommandHandler("reset", reset_cmd))
    app.add_handler(CommandHandler("whitelist", whitelist_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))
    print(f"Bot started. Limit: {MSG_LIMIT} messages per user.")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
