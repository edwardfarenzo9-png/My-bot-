import asyncio
import logging
import time
import random
import aiosqlite
from aiogram import Bot, Dispatcher, types, F, Router
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

# --- КОНФИГУРАЦИЯ ---
TOKEN = "8294463495:AAEGqgr1C2_tNpF0KmfmDiKYOstCMWesbYA"
ADMIN_ID = 5155531101
DB_PATH = "life_rpg_master.db"
USD_RUB = 76.65  
BANK_NAME = "Сбер"

# Настройки работ с описаниями
JOBS_CONFIG = {
    "taxi": {"name": "Такси", "pay": (2000, 3000), "duration": 120, "hunger": 15, "xp": 40, "desc": "Перевозка людей по городу."},
    "bus": {"name": "Автобус", "pay": (1000, 1500), "duration": 60, "hunger": 10, "xp": 25, "desc": "Рейсовые поездки по расписанию."},
    "glovo": {"name": "Glovo", "pay": (300, 700), "duration": 30, "hunger": 5, "xp": 15, "desc": "Доставка еды и посылок."}
}

class Database:
    def __init__(self, path): self.path = path
    async def setup(self):
        async with aiosqlite.connect(self.path) as db:
            await db.execute('''CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY, username TEXT, nickname TEXT,
                cash_rub INTEGER DEFAULT 5000, bank_rub INTEGER DEFAULT NULL,
                bank_usd INTEGER DEFAULT NULL, hp INTEGER DEFAULT 100,
                hunger INTEGER DEFAULT 100, lvl INTEGER DEFAULT 1, xp INTEGER DEFAULT 0,
                last_action_time INTEGER DEFAULT 0,
                taxi_count INTEGER DEFAULT 0, bus_count INTEGER DEFAULT 0, glovo_count INTEGER DEFAULT 0
            )''')
            await db.execute('''CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY, value TEXT
            )''')
            btns = [('btn_stats', '👤 Состояние'), ('btn_bank', '🏦 Банк'), 
                    ('btn_jobs', '🚕 Работа'), ('btn_shop', '🛒 Магазин')]
            for k, v in btns:
                await db.execute('INSERT OR IGNORE INTO settings VALUES (?, ?)', (k, v))
            await db.commit()

    async def get_user(self, user_id):
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as c:
                return await c.fetchone()

    async def update_user(self, user_id, **kwargs):
        set_str = ", ".join([f"{k} = ?" for k in kwargs.keys()])
        async with aiosqlite.connect(self.path) as db:
            await db.execute(f"UPDATE users SET {set_str} WHERE user_id = ?", (*kwargs.values(), user_id))
            await db.commit()

    async def get_setting(self, key):
        async with aiosqlite.connect(self.path) as db:
            async with db.execute("SELECT value FROM settings WHERE key = ?", (key,)) as c:
                res = await c.fetchone()
                return res[0] if res else "Error"

db_m = Database(DB_PATH)
router = Router()

def get_next_lvl_xp(lvl): return int(100 * (1.2 ** (lvl - 1)))

async def main_kb():
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text=await db_m.get_setting('btn_stats'), callback_data="stats"), 
           InlineKeyboardButton(text=await db_m.get_setting('btn_bank'), callback_data="bank"))
    kb.row(InlineKeyboardButton(text=await db_m.get_setting('btn_jobs'), callback_data="job_list"), 
           InlineKeyboardButton(text=await db_m.get_setting('btn_shop'), callback_data="food_shop"))
    return kb.as_markup()

def gen_stats_text(u):
    lvl = u['lvl'] or 1
    xp = u['xp'] or 0
    next_xp = get_next_lvl_xp(lvl)
    progress = min(10, int((xp / next_xp) * 10))
    bar = "🟦" * progress + "⬜" * (10 - progress)
    return (f"📈 **Твои показатели:**\n👤 Ник: {u['nickname']}\n"
            f"⭐ Уровень: {lvl} | Опыт: {xp}/{next_xp}\n[{bar}]\n\n"
            f"❤️ ХП: {u['hp']}/100 | 🍖 Голод: {u['hunger']}/100\n💰 Наличные: {u['cash_rub']:,} ₽")

# --- БАНКОВСКАЯ СИСТЕМА ---
@router.callback_query(F.data == "bank")
async def bank_menu(c: types.CallbackQuery):
    u = await db_m.get_user(c.from_user.id)
    br = u['bank_rub'] if u['bank_rub'] is not None else 0
    bu = u['bank_usd'] if u['bank_usd'] is not None else 0
    text = (f"🏦 **БАНК: {BANK_NAME}**\n\n💳 ₽: {br:,} | 💳 $: {bu:,}\n"
            f"📊 1$ = {USD_RUB}₽ (Комиссия 2%)\n💰 Наличные: {u['cash_rub']:,} ₽")
    kb = InlineKeyboardBuilder()
    if u['bank_rub'] is None: kb.row(InlineKeyboardButton(text="🆕 Открыть счет", callback_data="bank_open"))
    else:
        kb.row(InlineKeyboardButton(text="💵 Пополнить ₽", callback_data="dep_rub"), InlineKeyboardButton(text="💰 Снять ₽", callback_data="with_rub"))
        kb.row(InlineKeyboardButton(text="💱 Обмен валют", callback_data="ex_menu"))
    kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="stats"))
    await c.message.edit_text(text, reply_markup=kb.as_markup(), parse_mode="Markdown")

@router.callback_query(F.data == "bank_open")
async def bank_open(c: types.CallbackQuery):
    await db_m.update_user(c.from_user.id, bank_rub=0, bank_usd=0)
    await bank_menu(c)

@router.callback_query(F.data == "dep_rub")
async def deposit(c: types.CallbackQuery):
    u = await db_m.get_user(c.from_user.id)
    amount = min(u['cash_rub'], 20000)
    if amount <= 0: return await c.answer("Нет наличных!")
    await db_m.update_user(c.from_user.id, cash_rub=u['cash_rub']-amount, bank_rub=(u['bank_rub'] or 0)+amount)
    await bank_menu(c)

@router.callback_query(F.data == "with_rub")
async def withdraw(c: types.CallbackQuery):
    u = await db_m.get_user(c.from_user.id)
    if (u['bank_rub'] or 0) <= 0: return await c.answer("Счет пуст!")
    amt = u['bank_rub']
    await db_m.update_user(c.from_user.id, cash_rub=u['cash_rub']+amt, bank_rub=0)
    await bank_menu(c)

@router.callback_query(F.data == "ex_menu")
async def ex_menu(c: types.CallbackQuery):
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="₽ ➡️ $", callback_data="ex_r_u"), InlineKeyboardButton(text="$ ➡️ ₽", callback_data="ex_u_r"))
    kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="bank"))
    await c.message.edit_text("💱 **Обмен валют**", reply_markup=kb.as_markup())

@router.callback_query(F.data == "ex_r_u")
async def ex_r_u(c: types.CallbackQuery):
    u = await db_m.get_user(c.from_user.id)
    cost = USD_RUB * 1.02
    if (u['bank_rub'] or 0) < cost: return await c.answer("Недостаточно ₽ на счету!")
    usds = int(u['bank_rub'] / cost)
    await db_m.update_user(c.from_user.id, bank_rub=int(u['bank_rub'] % cost), bank_usd=(u['bank_usd'] or 0) + usds)
    await c.answer(f"Куплено {usds}$")
    await bank_menu(c)

@router.callback_query(F.data == "ex_u_r")
async def ex_u_r(c: types.CallbackQuery):
    u = await db_m.get_user(c.from_user.id)
    if (u['bank_usd'] or 0) <= 0: return await c.answer("У вас нет $!")
    rubs = int(u['bank_usd'] * USD_RUB)
    await db_m.update_user(c.from_user.id, bank_usd=0, bank_rub=(u['bank_rub'] or 0) + rubs)
    await c.answer(f"Продано валюты на {rubs}₽")
    await bank_menu(c)

# --- СИСТЕМА РАБОТЫ (С ИНФО И ТОЧНЫМ ТАЙМЕРОМ) ---
@router.callback_query(F.data == "job_list")
async def job_list(c: types.CallbackQuery):
    kb = InlineKeyboardBuilder()
    for jid in JOBS_CONFIG:
        kb.row(InlineKeyboardButton(text=JOBS_CONFIG[jid]['name'], callback_data=f"info_{jid}"))
    kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="stats"))
    await c.message.edit_text("📋 **Выберите работу:**", reply_markup=kb.as_markup())

@router.callback_query(F.data.startswith("info_"))
async def job_info(c: types.CallbackQuery):
    jid = c.data.split("_")[1]
    cf = JOBS_CONFIG[jid]
    text = (f"🛠 **Работа: {cf['name']}**\n_{cf['desc']}_\n\n"
            f"💰 ЗП: {cf['pay'][0]}-{cf['pay'][1]} ₽\n"
            f"⏱ Время: {cf['duration']} сек.\n"
            f"🍖 Голод: -{cf['hunger']}\n"
            f"⭐ Опыт: +{cf['xp']} XP")
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="🚀 Приступить", callback_data=f"work_{jid}"))
    kb.row(InlineKeyboardButton(text="⬅️ Назад", callback_data="job_list"))
    await c.message.edit_text(text, reply_markup=kb.as_markup(), parse_mode="Markdown")

@router.callback_query(F.data.startswith("work_"))
async def process_work(c: types.CallbackQuery):
    jid = c.data.split("_")[1]
    u = await db_m.get_user(c.from_user.id)
    now_ts = time.time()
    if now_ts - (u['last_action_time'] or 0) < 30: return await c.answer("⏳ Отдохните немного!", show_alert=True)

    cf = JOBS_CONFIG[jid]
    duration = cf['duration']
    start_time = time.time()
    msg = await c.message.edit_text(f"🚧 **{cf['name']}**: Выполняем заказ...\n⏳ Осталось: {duration}с")
    
    while True:
        passed = int(time.time() - start_time)
        remains = duration - passed
        if remains <= 0: break
        if remains % 5 == 0:
            try: await msg.edit_text(f"🚧 **{cf['name']}**: Выполняем заказ...\n⏳ Осталось: {remains}с")
            except: pass
        await asyncio.sleep(1)

    tips = random.randint(50, 1000)
    base_pay = random.randint(*cf['pay'])
    bonus = 1 + (u['lvl'] - 1) * 0.1
    earned = int(base_pay * bonus)
    stars = "⭐" * random.randint(3, 5)
    
    new_xp = u['xp'] + cf['xp']
    lvl = u['lvl']
    lvl_up = ""
    if new_xp >= get_next_lvl_xp(lvl):
        lvl += 1; new_xp = 0
        lvl_up = f"\n\n🎊 **Новый уровень: {lvl}!**"

    await db_m.update_user(c.from_user.id, cash_rub=u['cash_rub'] + earned + tips, 
                           hunger=max(0, u['hunger'] - cf['hunger']),
                           xp=new_xp, lvl=lvl, last_action_time=int(time.time()),
                           **{f"{jid}_count": u[f"{jid}_count"]+1})

    res = (f"✅ **Заказ успешно доставлен!**\n"
           f"──────────────────\n"
           f"💵 Зарплата: {earned} ₽\n"
           f"💰 Чаевые: {tips} ₽\n"
           f"⭐ Опыт: +{cf['xp']} XP\n"
           f"📊 Рейтинг: {stars}{lvl_up}")
    await c.message.answer(res, reply_markup=await main_kb(), parse_mode="Markdown")

# --- ОСТАЛЬНЫЕ ХЕНДЛЕРЫ ---
@router.message(Command("start"))
async def start(m: types.Message):
    async with aiosqlite.connect(DB_PATH) as d:
        await d.execute('''INSERT INTO users (user_id, username, nickname) VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, nickname=excluded.nickname''', 
            (m.from_user.id, m.from_user.username, m.from_user.first_name))
        await d.commit()
    u = await db_m.get_user(m.from_user.id)
    await m.answer(gen_stats_text(u), reply_markup=await main_kb(), parse_mode="Markdown")

@router.callback_query(F.data == "stats")
async def show_stats_cb(c: types.CallbackQuery):
    u = await db_m.get_user(c.from_user.id)
    await c.message.edit_text(gen_stats_text(u), parse_mode="Markdown", reply_markup=await main_kb())

async def main():
    await db_m.setup()
    bot = Bot(token=TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
