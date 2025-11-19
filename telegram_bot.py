import logging
import json
import requests
import os
import random
import time
from typing import List
from dotenv import load_dotenv

from telemetry.error_tracker import track_error
from settings import settings

TELEGRAM_BOT_TOKEN = settings.TELEGRAM_BOT_TOKEN
if not TELEGRAM_BOT_TOKEN:
    raise ValueError('TELEGRAM_BOT_TOKEN not found in environment')

BASE_URL = f'https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}'

MD_V2_SPECIALS = r"_*[]()~>#+-=|{}.!`"

def escape_markdown_v2(text: str) -> str:
    return ''.join(
        f'\\{c}' if c in MD_V2_SPECIALS else c 
        for c in text
    )

def split_message(text: str, chunk_size: int = 4096) -> List[str]:
    for i in range(0, len(text), chunk_size):
        yield text[i:i+chunk_size]

def send_markdown_safe(chat_id: int, text: str, max_retries: int = 3, base_delay: float = 1.0) -> int:
    url = f'{BASE_URL}/sendMessage'
    escaped_text = escape_markdown_v2(text)

    message_id = None

    for chunk in split_message(escaped_text):
        attempt = 0
        while attempt < max_retries:
            try:
                payload = {
                    'chat_id': chat_id,
                    'text': chunk,
                    'parse_mode': 'MarkdownV2',
                }
                response = requests.post(url, json=payload, timeout=5)
                if response.status_code == 200:
                    logging.info(f'Message sent to chat_id={chat_id}')
                    data = response.json()
                    message_id = data["result"]["message_id"]
                    break
                else:
                    logging.error(f'Failed to send message to chat_id={chat_id} after {max_retries} attempts')
            except Exception as exc:
                logging.exception(f'Error sending Telegram message (attempt {attempt+1}): {exc}')

            delay = base_delay * (2 ** attempt) + random.uniform(0, 0.5)
            time.sleep(delay)
            attempt += 1
    return message_id

def download_file(file_id: str) -> bytes:
    try:
        file_info = requests.get(f"{BASE_URL}/getFile", params={"file_id": file_id}).json()
        file_path = file_info["result"]["file_path"]
        file_url = f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}"

        response = requests.get(file_url, timeout=15)
        if response.status_code == 200:
            filename = os.path.basename(file_path)
            return (response.content, filename)
    except Exception as e:
        logging.exception(f"Error downloading file {file_id}: {e}")
    return None

def send_card(chat_id: int, card: dict, max_retries: int = 3, base_delay: float = 1.0) -> bool:
    url = f'{BASE_URL}/sendMessage'
    text = card.get("text", "")
    buttons = card.get("buttons", [])
    inline_keyboard = [[{"text": b["label"], "callback_data": b["callback_data"]}] for b in buttons]

    payload = {
        "chat_id": chat_id,
        "text": escape_markdown_v2(text),
        "parse_mode": "MarkdownV2",
        "reply_markup": {"inline_keyboard": inline_keyboard} if buttons else None
    }

    response = requests.post(url=url, json=payload, timeout=15)
    if response.status_code == 200:
        logging.info(f"Card successfully sent to chat_id={chat_id}")
        return True
    else:
        logging.error(
           f"Error sending card to chat_id={chat_id}. "
           f"Status: {response.status_code}, Response: {response.text}"
        )

    return False

def send_documents(chat_id: int, files: list[tuple[str, bytes]], max_retries: int = 3, base_delay: float = 1.0) -> None:
    """
    Отправляет медиа в Telegram.
    files — список кортежей: [(имя_файла, pdf_bytes), ...]
    """
    base_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
    attempt = 0

    while attempt < max_retries:
        if len(files) == 0:
            logging.warning("send_documents: empty file list")
            return
        try:
            #1 файл sendDocument
            if len(files) == 1:
                name, data = files[0]
                logging.info(f"Sending single document '{name}' to chat {chat_id}")
                response = requests.post(
                    f"{base_url}/sendDocument",
                    data={"chat_id": chat_id, "caption": name},
                    files={"document": (name, data, "application/pdf")}
                )

            #2+ файлов sendMediaGroup
            else:
                logging.info(f"Sending {len(files)} documents to chat {chat_id} as media group")
                media = []
                file_dict = {}
                for idx, (name, data) in enumerate(files):
                    file_id = f"file{idx}"
                    media.append({
                        "type": "document",
                        "media": f"attach://{file_id}",
                        "caption": name,
                    })
                    file_dict[file_id] = (name, data, "application/pdf")

                response = requests.post(
                    f"{base_url}/sendMediaGroup",
                    data={"chat_id": chat_id, "media": json.dumps(media)},
                    files=file_dict
                )
            
            if response.status_code == 200:
                logging.info(f"Document successfully sent to chat_id={chat_id}")
                return True
            else:
                logging.error(
                    f"Error sending document to chat_id={chat_id}. "
                    f"Status: {response.status_code}, Response: {response.text}"
                )

        except Exception as exc:
            logging.exception(
                f"Error sending document to chat_id={chat_id} (attempt {attempt+1}/{max_retries}): {exc}"
            )
        
        if attempt < max_retries - 1:
            delay = base_delay * (2 ** attempt) + random.uniform(0, 0.5)
            logging.info(f"Retry in {delay:.2f} seconds...")
            time.sleep(delay)

        attempt += 1

    if not response.ok:
        logging.error(f"Telegram API error: {response.text}")
        raise Exception(f"Failed to send documents: {response.text}")