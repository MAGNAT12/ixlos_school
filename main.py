import telebot
import requests
from requests.auth import HTTPDigestAuth
from datetime import datetime, timedelta
import json
import pytz
import sqlite3
import time
import threading
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton
from dotenv import load_dotenv
import os

load_dotenv()

# языковые данные
with open("lang.json", "r", encoding="utf-8") as f:
    lang_data = json.load(f)

processed_events = set() 

token_base = os.getenv("TOKEN_BASE")
token_test = os.getenv("TOKEN_TEST")

auth_user = os.getenv("CAMERA_USER")
auth_pass = os.getenv("CAMERA_PASS")

# urls
in_dev = os.getenv("IN_DEV")
out_dev = os.getenv("OUT_DEV")

bot = telebot.TeleBot(token_base)

auth = HTTPDigestAuth(auth_user, auth_pass)
headers = {"Content-Type": "application/json"}

#time
tz_uz = pytz.timezone('Asia/Tashkent')

now = datetime.now(tz_uz).date()
start_day = tz_uz.localize(datetime.combine(now, datetime.min.time()))
end_day = tz_uz.localize(datetime.combine(now, datetime.max.time()))
step = timedelta(minutes=10)

# db
connect = sqlite3.connect('telebot.db', check_same_thread=False)
cursor = connect.cursor()

# создаём таблицу сразу
cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_event(
        name_user TEXT,
        id_user_get INTEGER
    )
""")

cursor.execute("""
    CREATE TABLE IF NOT EXISTS language(
        id_user_get INTEGER,
        lang TEXT
    )
""")

connect.commit()

def get_text(user_id, key, **kwargs):
    cursor.execute("SELECT lang FROM language WHERE id_user_get=?", (user_id,))
    row = cursor.fetchone()
    lang = row[0] if row else "ru" 
    text_template = lang_data.get(lang, {}).get(key, "")
    return text_template.format(**kwargs)


def chek_out():
    results = []
    current = start_day
    while current < end_day:
        chunk_end = min(current + step, end_day)

        start_time_str = current.isoformat()
        end_time_str = chunk_end.isoformat()

        data = {
            "AcsEventCond": {
                "searchID": "1",
                "searchResultPosition": 0,
                "maxResults": 100,
                "major": 5,
                "minor": 75,
                "startTime": start_time_str,
                "endTime": end_time_str
            }
        }

        r_out = requests.post(out_dev, auth=auth, json=data, timeout=30)
        results.append(r_out.text)

        current = chunk_end 

    return results


def chek_input():
    results = []
    current = start_day

    while current < end_day:
        chunk_end = min(current + step, end_day)


        start_time_str = current.isoformat()
        end_time_str = chunk_end.isoformat()

        data = {
            "AcsEventCond": {
                "searchID": "1",
                "searchResultPosition": 0,
                "maxResults": 100,
                "major": 5,
                "minor": 75,
                "startTime": start_time_str,
                "endTime": end_time_str
            }
        }

        r_in = requests.post(in_dev, auth=auth, json=data, timeout=30)
        results.append(r_in.text)

        current = chunk_end

    return results

def monitor_events():
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS events (
            name_user TEXT,
            time_event TEXT,
            event_type TEXT,
            UNIQUE(name_user, time_event, event_type)
        )
    """)
    connect.commit()

    def already_sent(name_user, time_event, event_type):
        cursor.execute(
            "SELECT 1 FROM events WHERE name_user=? AND time_event=? AND event_type=?",
            (name_user, time_event, event_type)
        )
        return cursor.fetchone() is not None

    def save_event(name_user, time_event, event_type):
        cursor.execute(
            "INSERT OR IGNORE INTO events (name_user, time_event, event_type) VALUES (?, ?, ?)",
            (name_user, time_event, event_type)
        )
        connect.commit()

    while True:
        try:
            # --- Выходы ---
            result_out = chek_out()
            info_list_out = []
            for chunk in result_out:
                try:
                    data_out = json.loads(chunk)
                    info_list_out.extend(data_out.get("AcsEvent", {}).get("InfoList", []))
                except Exception as e:
                    print(f"Ошибка при обработке чанка выхода: {e}")

            # --- Входы ---
            result_in = chek_input()
            info_list_in = []
            for chunk in result_in:
                try:
                    data_in = json.loads(chunk)
                    info_list_in.extend(data_in.get("AcsEvent", {}).get("InfoList", []))
                except Exception as e:
                    print(f"Ошибка при обработке чанка входа: {e}")

            # --- Выход ---
            for ev in info_list_out:
                name = ev.get("name", "Без имени")
                time_event = ev.get("time", "")
                time_event_clean = time_event.split("+")[0].replace("T", " ")
                event_type = "out"

                if already_sent(name, time_event_clean, event_type):
                    continue  # уже отправляли — пропускаем

                cursor.execute("SELECT id_user_get FROM user_event WHERE name_user=?", (name,))
                row = cursor.fetchone()

                if row:
                    parent_id = row[0]
                    text = get_text(parent_id, "out_of_event", name=name, time_event_clean=time_event_clean)
                    bot.send_message(parent_id, text)
                    save_event(name, time_event_clean, event_type)
                    print(f"[INFO] Уведомление: {name} вышел — {time_event_clean}")

            # --- Вход ---
            for ev in info_list_in:
                name = ev.get("name", "Без имени")
                time_event = ev.get("time", "")
                time_event_clean = time_event.split("+")[0].replace("T", " ")
                event_type = "in"

                if already_sent(name, time_event_clean, event_type):
                    continue 

                cursor.execute("SELECT id_user_get FROM user_event WHERE name_user=?", (name,))
                row = cursor.fetchone()

                if row:
                    parent_id = row[0]
                    text = get_text(parent_id, "in_of_event", name=name, time_event_clean=time_event_clean)
                    bot.send_message(parent_id, text)
                    save_event(name, time_event_clean, event_type)
                    print(f"[INFO] Уведомление: {name} вошёл — {time_event_clean}")

        except Exception as e:
            print(f"Ошибка в мониторинге: {e}")

        time.sleep(30)


@bot.message_handler(commands=['test'])
def test(message):
    parts = message.text.split(maxsplit=1)

    if len(parts) < 2:
        text = get_text(message.chat.id, "notification_er")
        bot.send_message(message.chat.id, text)
        return
    
    name_user = parts[1]

    found_out = False
    found_in = False

    # ========================
    # Выход
    # ========================
    result_out = chek_out()
    info_list_out = []

    for chunk in result_out:
        try:
            data_out = json.loads(chunk)
            info_list_out.extend(data_out.get("AcsEvent", {}).get("InfoList", []))
        except Exception as e:
            print(f"Ошибка при обработке чанка: {e}")

    out_texts = []
    for ev in info_list_out:
        time_event = ev.get("time", "Без времени")
        time_event_clean = time_event.split("+")[0].replace("T", " ")
        name = ev.get("name", "Без имени")

        if name.strip().lower() == name_user.strip().lower():
            out_texts.append(f"{name} вышел в {time_event_clean}")
            found_out = True

    # ========================
    # Вход
    # ========================
    result_in = chek_input()
    info_list_in = []

    for chunk in result_in:
        try:
            data_in = json.loads(chunk)
            info_list_in.extend(data_in.get("AcsEvent", {}).get("InfoList", []))
        except Exception as e:
            print(f"Ошибка при обработке чанка input: {e}")

    in_texts = []
    for ev in info_list_in:
        print("IN: ", ev)
        time_event = ev.get("time", "Без времени")
        time_event_clean = time_event.split("+")[0].replace("T", " ")
        name = ev.get("name", "Без имени")

        if name.strip().lower() == name_user.strip().lower():
            # Вместо get_text используем прямой вывод
            in_texts.append(f"{name} вошел в {time_event_clean}")
            found_in = True


    # ========================
    # Отправляем один раз
    # ========================
    final_text = ""
    if out_texts:
        final_text += "Выходы:\n" + "\n".join(out_texts) + "\n\n"
    if in_texts:
        final_text += "Входы:\n" + "\n".join(in_texts)

    if final_text:
        bot.send_message(message.chat.id, final_text)
    else:
        bot.send_message(message.chat.id, f"Пользователь {name_user} не найден.")
 

@bot.message_handler(commands=['sub'])
def subscribe_test(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:

        text = get_text(message.chat.id, "notification_er")
        bot.send_message(message.chat.id, text)
        return
    
    name_user = parts[1]
    cursor.execute("INSERT INTO user_event (name_user, id_user_get) VALUES (?, ?)", (name_user, message.chat.id))
    connect.commit()

    text = get_text(message.chat.id, "subscribe_success", name_user=name_user)
    bot.send_message(message.chat.id, text)

@bot.message_handler(commands=['unsub'])
def unsubscribe(message):

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:

        text = get_text(message.chat.id, "notification_er")
        bot.send_message(message.chat.id, text)
        return
    
    name_user = parts[1]
    cursor.execute("SELECT * FROM user_event WHERE name_user = ? AND id_user_get = ?", (name_user, message.chat.id))
    
    if cursor.fetchone():

        cursor.execute("DELETE FROM user_event WHERE name_user = ? AND id_user_get = ?", (name_user, message.chat.id))
        connect.commit()

        text = get_text(message.chat.id, "unsubscribe_success", name_user=name_user)
        bot.send_message(message.chat.id, text)

    else:

        text = get_text(message.chat.id, "unsubscribe_success_error", name_user=name_user)
        bot.send_message(message.chat.id, text)

@bot.message_handler(commands=['history'])
def history(message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:

        text = get_text(message.chat.id, "notification_er")
        bot.send_message(message.chat.id, text)
        return
    
    name_user = parts[1]
    cursor.execute("SELECT time_event, event_type FROM events WHERE name_user = ? ORDER BY time_event DESC", (name_user,))
    rows = cursor.fetchall()
    if rows:
        history_messages = []
        for time_event, event_type in rows:
            if event_type == "in":
                event_text = get_text(message.chat.id, "in", time_event_clean=time_event)
            else:
                event_text = get_text(message.chat.id, "out", time_event_clean=time_event)
            history_messages.append(event_text)
        full_history = "\n".join(history_messages)
        bot.send_message(message.chat.id, full_history)
    else:
        text = get_text(message.chat.id, "not_user", name_user=name_user)
        bot.send_message(message.chat.id, text)


@bot.message_handler(commands=['start'])
def start(message):
    cursor.execute("SELECT lang FROM language WHERE id_user_get = ?", (message.chat.id,))
    row = cursor.fetchone()

    markup = InlineKeyboardMarkup()
    markup.row(
        InlineKeyboardButton("Ru 🇷🇺", callback_data="ru"),
        InlineKeyboardButton("Uz 🇺🇿", callback_data="uz")
    )

    if row:
        lang = row[0]
        if lang == "uz":
            bot.send_message(message.chat.id, "Til tanlangan: O'zbek 🇺🇿\nBuyruqlar: /sub, /unsub, /history")
        else:
            bot.send_message(message.chat.id, "Выбран язык: Русский 🇷🇺\nДоступные команды: /sub, /unsub, /history")

        bot.send_message(message.chat.id, "Выберите язык / Tilni tanlang:", reply_markup=markup)

    else:
        bot.send_message(
            message.chat.id,
            "Salom! / Привет! 👋\nIltimos, tilni tanlang / Пожалуйста, выберите язык:",
            reply_markup=markup
        )

@bot.callback_query_handler(func=lambda call:call.data in ["ru", "uz"])
def callback(call):
    cursor.execute("SELECT lang FROM language WHERE id_user_get = ?", (call.message.chat.id,))
    row = cursor.fetchone()

    if row:
        cursor.execute("UPDATE language SET lang = ? WHERE id_user_get = ?", (call.data, call.message.chat.id))
    else:
        cursor.execute("INSERT INTO language (id_user_get, lang) VALUES (?, ?)", (call.message.chat.id, call.data))

    connect.commit()

    text = get_text(call.message.chat.id, "language_selected")
    bot.send_message(call.message.chat.id, text)

    bot.edit_message_reply_markup(
        chat_id=call.message.chat.id,
        message_id=call.message.message_id,
        reply_markup=None
    )
  


if __name__ == '__main__':
    threading.Thread(target=monitor_events, daemon=True).start()
    bot.polling(none_stop=True)

