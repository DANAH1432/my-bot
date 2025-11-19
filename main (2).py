import os
import time
import sqlite3
import discord
from discord.ext import commands

# ================= إعدادات =================
MESSAGE_WEIGHT = 1.0
REACTION_WEIGHT = 0.5
VOICE_MINUTE_WEIGHT = 0.2
DB_PATH = "database.db"  # اسم قاعدة البيانات

# قراءة التوكن من متغير البيئة
TOKEN = os.getenv("TOKEN")  

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True
intents.voice_states = True
intents.reactions = True

bot = commands.Bot(command_prefix="!", intents=intents)

# ---------------- قاعدة البيانات ----------------
def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("""
        CREATE TABLE IF NOT EXISTS clans (
            clan_id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            role_id INTEGER,
            name TEXT,
            manual_points REAL DEFAULT 0
        )""")
        c.execute("""
        CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER,
            user_id INTEGER,
            timestamp INTEGER,
            messages INTEGER DEFAULT 0,
            reactions INTEGER DEFAULT 0,
            voice_minutes REAL DEFAULT 0,
            extra_points REAL DEFAULT 0
        )""")
        try:
            c.execute("ALTER TABLE clans ADD COLUMN manual_points REAL DEFAULT 0")
        except sqlite3.OperationalError:
            pass
        conn.commit()

# ---------------- دوال النشاط والكلانات ----------------
def add_activity(guild_id: int, user_id: int, messages: int = 0, reactions: int = 0,
                 voice_minutes: float = 0.0, extra_points: float = 0.0):
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        ts = int(time.time())
        c.execute("""
        INSERT INTO activity (guild_id, user_id, timestamp, messages, reactions, voice_minutes, extra_points)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (guild_id, user_id, ts, messages, reactions, voice_minutes, extra_points))
        conn.commit()

def register_clan_in_db(guild_id: int, role_id: int, name: str):
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("INSERT INTO clans (guild_id, role_id, name) VALUES (?, ?, ?)", (guild_id, role_id, name))
        conn.commit()

def get_clans(guild_id: int):
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("SELECT clan_id, role_id, name, manual_points FROM clans WHERE guild_id=?", (guild_id,))
        return c.fetchall()

def update_clan_manual_points(guild_id: int, role_id: int, delta: float):
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("SELECT clan_id FROM clans WHERE guild_id=? AND role_id=?", (guild_id, role_id))
        row = c.fetchone()
        if not row:
            return False
        c.execute("UPDATE clans SET manual_points = manual_points + ? WHERE guild_id=? AND role_id=?", (delta, guild_id, role_id))
        conn.commit()
        return True

def leaderboard_data(guild_id: int):
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("""
        SELECT user_id, SUM(messages), SUM(reactions), SUM(voice_minutes), SUM(extra_points)
        FROM activity WHERE guild_id=? GROUP BY user_id
        """, (guild_id,))
        rows = c.fetchall()

    result = []
    for user_id, m, r, v, e in rows:
        m = m or 0
        r = r or 0
        v = v or 0.0
        e = e or 0.0
        score = m * MESSAGE_WEIGHT + r * REACTION_WEIGHT + v * VOICE_MINUTE_WEIGHT + e
        result.append((int(user_id), score))
    result.sort(key=lambda x: x[1], reverse=True)
    return result

def clan_score_by_role(guild: discord.Guild, role_id: int, lb_all=None):
    if lb_all is None:
        lb_all = leaderboard_data(guild.id)
    role = guild.get_role(role_id)
    members_set = set(m.id for m in role.members) if role else set()
    total_from_members = sum(score for uid, score in lb_all if uid in members_set)
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("SELECT manual_points FROM clans WHERE guild_id=? AND role_id=?", (guild.id, role_id))
        row = c.fetchone()
        manual = row[0] if row else 0.0
    return total_from_members + (manual or 0.0)

# ---------------- تحقق من رول معين ----------------
def has_role(role_name: str):
    async def predicate(ctx):
        role = discord.utils.get(ctx.guild.roles, name=role_name)
        if not role:
            await ctx.send(f"❌ لم يتم العثور على رول اسمه '{role_name}' في السيرفر.")
            return False
        if role not in ctx.author.roles:
            await ctx.send("🚫 ما عندك صلاحية استخدام هذا الأمر.")
            return False
        return True
    return commands.check(predicate)

# ---------------- الأحداث ----------------
@bot.event
async def on_ready():
    init_db()
    print(f"✅ Logged in as {bot.user} (ID: {bot.user.id})")

@bot.event
async def on_message(message):
    if message.author.bot or not message.guild:
        return
    add_activity(message.guild.id, message.author.id, messages=1)
    await bot.process_commands(message)

@bot.event
async def on_raw_reaction_add(payload):
    if payload.user_id == getattr(bot.user, "id", None):
        return
    if payload.guild_id:
        add_activity(payload.guild_id, payload.user_id, reactions=1)

@bot.event
async def on_voice_state_update(member, before, after):
    if before.channel is None and after.channel is not None:
        member.join_time = int(time.time())
    elif before.channel is not None and after.channel is None and hasattr(member, "join_time"):
        minutes = (int(time.time()) - member.join_time) / 60
        add_activity(member.guild.id, member.id, voice_minutes=minutes)

# ---------------- الأوامر ----------------
@bot.command(name="register_clan")
@has_role("clans admin")
async def register_clan(ctx, role: discord.Role, *, name=None):
    clan_name = name or role.name
    register_clan_in_db(ctx.guild.id, role.id, clan_name)
    await ctx.send(f"✅ تم تسجيل الكلان `{clan_name}` مرتبط بالرول `{role.name}`")

@bot.command(name="leaderboard")
async def leaderboard(ctx, top: int = 10):
    lb = leaderboard_data(ctx.guild.id)
    if not lb:
        return await ctx.send("📊 لا توجد بيانات بعد.")
    embed = discord.Embed(title="🏆 قائمة التوب", color=discord.Color.gold())
    for i, (user_id, score) in enumerate(lb[:top], start=1):
        member = ctx.guild.get_member(user_id)
        name = member.display_name if member else f"User {user_id}"
        embed.add_field(name=f"{i}. {name}", value=f"النقاط: {score:.1f}", inline=False)
    await ctx.send(embed=embed)

@bot.command(name="clan_top")
async def clan_top(ctx):
    clans = get_clans(ctx.guild.id)
    if not clans:
        return await ctx.send("❌ لا يوجد كلانات مسجلة.")
    lb_all = leaderboard_data(ctx.guild.id)
    results = []
    for clan_id, role_id, name, manual in clans:
        role = ctx.guild.get_role(role_id)
        if not role:
            continue
        total_score = clan_score_by_role(ctx.guild, role_id, lb_all)
        results.append((name, total_score))
    results.sort(key=lambda x: x[1], reverse=True)
    lines = [f"{i+1}. {n} — {s:.1f} نقطة" for i, (n, s) in enumerate(results)]
    await ctx.send("🏅 **توب الكلانات:**\n" + "\n".join(lines))

@bot.command(name="clan_points")
async def clan_points(ctx, role: discord.Role):
    lb_all = leaderboard_data(ctx.guild.id)
    total = clan_score_by_role(ctx.guild, role.id, lb_all)
    await ctx.send(f"💎 نقاط الكلان `{role.name}` هي: **{total:.1f}** نقطة!")

@bot.command(name="add_clan_points")
@has_role("clans admin")
async def add_clan_points(ctx, role: discord.Role, amount: float):
    ok = update_clan_manual_points(ctx.guild.id, role.id, abs(amount))
    if not ok:
        return await ctx.send("❌ هذا الكلان غير مسجّل.")
    await ctx.send(f"✅ تمت إضافة **{amount:.1f}** نقطة إلى كلان `{role.name}`")

@bot.command(name="remove_clan_points")
@has_role("clans admin")
async def remove_clan_points(ctx, role: discord.Role, amount: float):
    ok = update_clan_manual_points(ctx.guild.id, role.id, -abs(amount))
    if not ok:
        return await ctx.send("❌ هذا الكلان غير مسجّل.")
    await ctx.send(f"⚠️ تم خصم **{amount:.1f}** نقطة من كلان `{role.name}`")

@bot.command(name="add_points")
@has_role("clans admin")
async def add_points(ctx, target: discord.Member = None, amount: float = 0):
    if not target or amount == 0:
        return await ctx.send("❌ استخدم: `!add_points @member <amount>`")
    add_activity(ctx.guild.id, target.id, extra_points=amount)
    await ctx.send(f"✅ تمت إضافة `{amount}` نقطة إلى {target.mention} بنجاح!")

@bot.command(name="remove_points")
@has_role("clans admin")
async def remove_points(ctx, target: discord.Member = None, amount: float = 0):
    if not target or amount == 0:
        return await ctx.send("❌ استخدم: `!remove_points @member <amount>`")
    add_activity(ctx.guild.id, target.id, extra_points=-abs(amount))
    await ctx.send(f"⚠️ تم خصم `{amount}` نقطة من {target.mention}.")

@bot.command(name="delete_clan")
@has_role("clans admin")
async def delete_clan(ctx, role: discord.Role):
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("DELETE FROM clans WHERE guild_id=? AND role_id=?", (ctx.guild.id, role.id))
        conn.commit()
    await ctx.send(f"🗑️ تم حذف الكلان `{role.name}` بالكامل.")

@bot.command(name="reset_all_clan_points")
@has_role("clans admin")
async def reset_all_clan_points(ctx):
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("UPDATE clans SET manual_points=0")
        conn.commit()
    await ctx.send("♻️ تم تصفير نقاط جميع الكلانات اليدوية.")

@bot.command(name="reset_all_points")
@has_role("clans admin")
async def reset_all_points(ctx):
    with sqlite3.connect(DB_PATH) as conn:
        c = conn.cursor()
        c.execute("DELETE FROM activity")  # يمسح جميع سجلات النشاط
        c.execute("UPDATE clans SET manual_points=0")  # يصفر نقاط الكلانات اليدوية
        conn.commit()
    await ctx.send("⚡ تم تصفير جميع النقاط لجميع الأعضاء والكلانات.")

# ---------------- تشغيل البوت ----------------
bot.run(TOKEN)