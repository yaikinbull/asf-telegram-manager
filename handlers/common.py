def safe_edit(bot, chat_id, message_id, text, reply_markup=None):
    try:
        bot.edit_message_text(
            text=text, chat_id=chat_id, message_id=message_id, reply_markup=reply_markup
        )
    except Exception:
        pass
