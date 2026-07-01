from typing import List, Any, Optional, Union
import os, asyncio, httpx, io
from fastapi import APIRouter, HTTPException
from telethon import TelegramClient, events
from telethon.sessions import MemorySession 
from pydantic import BaseModel
from pathlib import Path

router = APIRouter(prefix="/telegram", tags=["Telegram Operations"])

# --- CONFIG ---
API_ID = int(os.getenv('TELEGRAM_API_ID', 37801))
API_HASH = os.getenv('TELEGRAM_API_HASH', 'e6c362149afcf16c1c10cb5')
APP_ENV = os.getenv('APP_ENV', 'development')

N8N_WEBHOOK_DEV = os.getenv('N8N_WEBHOOK_DEV', 'https://n8n.asuransijasindo.co.id/webhook/telegram')

N8N_WEBHOOK_PROD = os.getenv('N8N_WEBHOOK_PROD', 'https://n8n.asuransijasindo.co.id/webhook/telegram-prod')

N8N_WEBHOOK = N8N_WEBHOOK_PROD if APP_ENV == 'production' else N8N_WEBHOOK_DEV

print(f"🚀 Running in {APP_ENV} mode. Webhook: {N8N_WEBHOOK}")

user_client = TelegramClient(MemorySession(), API_ID, API_HASH)
http_client = httpx.AsyncClient(verify=False, timeout=30)

class LoginRequest(BaseModel):
    phone: str

class VerifyRequest(BaseModel):
    phone: str
    code: str

class ButtonItem(BaseModel):
    id: str
    text: str

class MessageContent(BaseModel):
    title: Optional[str] = ""
    text: str
    footer: Optional[str] = ""
    buttons: Optional[List[ButtonItem]] = []

class MessageRequest(BaseModel):
    chat_id: str
    message: Union[str, MessageContent, Any]

# --- HELPERS (Reply ID Dikembalikan) ---
async def get_reply_data(event):
    if event.is_reply:
        try:
            reply_msg = await event.get_reply_message()
            if reply_msg:
                return {
                    'reply_to_msg_id': str(reply_msg.id),
                    'reply_text': reply_msg.text or ""
                }
        except: pass
    return {'reply_to_msg_id': None, 'reply_text': None}

# --- HANDLER: PESAN MASUK ---
@user_client.on(events.NewMessage(incoming=True)) 
async def user_handler(event):
    if event.out: return 

    try:
        # Ambil data reply (Message ID yang dibalas)
        reply_data = await get_reply_data(event)
        sender = await event.get_sender()
        
        payload = {
            'chatId': str(event.chat_id),
            'messageId': str(event.id),
            'message': event.text or "",
            'sender_name': getattr(sender, 'first_name', 'User'),
            'type': 'user_private_chat' if event.is_private else 'group_chat',
            'has_media': "true" if event.media else "false",
            **reply_data  # Reply ID dan Reply Text masuk ke sini
        }

        if event.media:
            buffer = io.BytesIO()
            await event.download_media(file=buffer)
            buffer.seek(0)
            
            files = {'file': ('image.jpg', buffer, 'image/jpeg')}
            form_data = {k: str(v) for k, v in payload.items()}
            await http_client.post(N8N_WEBHOOK, data=form_data, files=files)
        else:
            await http_client.post(N8N_WEBHOOK, json=payload)
            
        print(f"✅ Pesan {event.id} diteruskan ke n8n (Reply: {payload['reply_to_msg_id']})")
    except Exception as e:
        print(f"❌ Error forward: {e}")

# --- ENDPOINTS ---

@router.post('/status')
async def check_status():
    connected = user_client.is_connected()
    authorized = await user_client.is_user_authorized() if connected else False
    return {
        'connected': connected,
        'authorized': authorized,
        'storage': 'memory'
    }

@router.post('/login')
async def login(req: LoginRequest):
    try:
        if not user_client.is_connected():
            await user_client.connect()
        await user_client.send_code_request(req.phone)
        return {'status': 'otp_sent'}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post('/verify')
async def verify(req: VerifyRequest):
    try:
        if not user_client.is_connected():
            await user_client.connect()
        await user_client.sign_in(req.phone, req.code)
        return {'status': 'login_success'}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post('/send-user')
async def send_via_user(req: MessageRequest):
    try:
        if not user_client.is_connected(): 
            await user_client.connect()
        
        if not await user_client.is_user_authorized():
            raise HTTPException(status_code=401, detail="Session Kosong")

        target = str(req.chat_id).replace(' ', '').replace('+', '')
        recipient = int(target) if target.replace('-', '').isdigit() else target
        
        if isinstance(req.message, dict):
            msg_text = req.message.get('text', '')
        else:
            msg_text = str(req.message)
        
        sent = await user_client.send_message(recipient, msg_text, parse_mode='md')
        return {'status': 'success', 'msg_id': sent.id}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

async def start_telegram_clients():
    try:
        await user_client.connect()
        print("👤 User Account Online (Memory Mode)")
    except Exception as e:
        print(f"❌ Koneksi Gagal: {e}")
