import discord
from discord import app_commands
from discord.ext import commands
import aiosqlite
import os
import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "tickets.db")

PRIORITIES = {
    "low":    ("🟢", "Low",    discord.Color.green()),
    "medium": ("🟡", "Medium", discord.Color.yellow()),
    "high":   ("🔴", "High",   discord.Color.red()),
}

DEFAULT_CATEGORIES = [
    ("🛠", "Support",   "Ai nevoie de ajutor tehnic sau general."),
    ("🚨", "Report",    "Raportează un utilizator sau o problemă."),
    ("💰", "Financiar", "Probleme legate de donații sau plăți."),
    ("💡", "Sugestie",  "Propune o idee sau îmbunătățire."),
    ("🔖", "Altele",    "Orice altceva nu se încadrează mai sus."),
]

# ── DB ────────────────────────────────────────────────────────────────────────

async def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""CREATE TABLE IF NOT EXISTS ticket_config (
            guild_id INTEGER PRIMARY KEY, category_id INTEGER,
            staff_role_id INTEGER, log_channel_id INTEGER,
            panel_channel_id INTEGER)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS ticket_categories (
            guild_id INTEGER, name TEXT, category_id INTEGER,
            PRIMARY KEY (guild_id, name))""")
        await db.execute("""CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER,
            channel_id INTEGER UNIQUE, user_id INTEGER, category TEXT,
            priority TEXT DEFAULT 'low', status TEXT DEFAULT 'open',
            claimed_by INTEGER, opened_at TEXT, closed_at TEXT,
            ticket_number INTEGER, nume_id TEXT, subiect TEXT)""")
        await db.execute("""CREATE TABLE IF NOT EXISTS ticket_counter (
            guild_id INTEGER PRIMARY KEY, count INTEGER DEFAULT 0)""")
        await db.commit()

async def get_config(guild_id):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT category_id, staff_role_id, log_channel_id, panel_channel_id FROM ticket_config WHERE guild_id=?",
            (guild_id,)) as c:
            return await c.fetchone()

async def next_ticket_number(guild_id):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO ticket_counter(guild_id,count) VALUES(?,1) ON CONFLICT(guild_id) DO UPDATE SET count=count+1",
            (guild_id,))
        await db.commit()
        async with db.execute("SELECT count FROM ticket_counter WHERE guild_id=?", (guild_id,)) as c:
            return (await c.fetchone())[0]

async def get_ticket(channel_id):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT * FROM tickets WHERE channel_id=?", (channel_id,)) as c:
            return await c.fetchone()

async def get_ticket_category_id(guild_id, category_name):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT category_id FROM ticket_categories WHERE guild_id=? AND name=?",
            (guild_id, category_name)) as c:
            row = await c.fetchone()
            if row:
                return row[0]
    config = await get_config(guild_id)
    return config[0] if config else None

async def generate_transcript_embed(channel, ticket, guild):
    messages = []
    async for msg in channel.history(limit=15, oldest_first=True):
        if msg.author.bot:
            continue
        ts = msg.created_at.strftime("%H:%M")
        content = msg.content[:80] + "..." if len(msg.content) > 80 else msg.content
        if content:
            messages.append(f"`{ts}` **{msg.author.display_name}**: {content}")

    embed = discord.Embed(title=f"📋 Transcript — #{channel.name}",
        color=discord.Color.blurple(), timestamp=datetime.datetime.utcnow())
    user = guild.get_member(ticket[3])
    claimer = guild.get_member(ticket[7]) if ticket[7] else None
    embed.add_field(name="👤 User", value=user.mention if user else f"<@{ticket[3]}>", inline=True)
    embed.add_field(name="🛠 Staff", value=claimer.mention if claimer else "—", inline=True)
    embed.add_field(name="📂 Categorie", value=ticket[4], inline=True)
    embed.add_field(name="🎯 Prioritate", value=ticket[5].capitalize(), inline=True)
    if ticket[11]: embed.add_field(name="👤 Nume + ID", value=ticket[11], inline=True)
    if ticket[12]: embed.add_field(name="📋 Subiect", value=ticket[12], inline=False)
    if messages:
        embed.add_field(name=f"💬 Mesaje ({len(messages)})", value="\n".join(messages), inline=False)
    return embed

# ── RATING ────────────────────────────────────────────────────────────────────

class RatingView(discord.ui.View):
    def __init__(self, staff_name, log_channel=None):
        super().__init__(timeout=300)
        self.staff_name = staff_name
        self.log_channel = log_channel

    async def send_rating(self, interaction, stars):
        stars_display = "⭐" * stars + "☆" * (5 - stars)
        embed = discord.Embed(title="⭐ Rating Primit",
            description=f"{interaction.user.mention} a dat **{stars}/5** pentru staff-ul **{self.staff_name}**\n{stars_display}",
            color=discord.Color.gold())
        if self.log_channel:
            try: await self.log_channel.send(embed=embed)
            except: pass
        for item in self.children: item.disabled = True
        await interaction.response.edit_message(content=f"✅ Mulțumim! Ai dat **{stars}/5** {stars_display}", view=self)

    @discord.ui.button(label="⭐ 1", style=discord.ButtonStyle.secondary)
    async def r1(self, i, b): await self.send_rating(i, 1)
    @discord.ui.button(label="⭐ 2", style=discord.ButtonStyle.secondary)
    async def r2(self, i, b): await self.send_rating(i, 2)
    @discord.ui.button(label="⭐ 3", style=discord.ButtonStyle.secondary)
    async def r3(self, i, b): await self.send_rating(i, 3)
    @discord.ui.button(label="⭐ 4", style=discord.ButtonStyle.success)
    async def r4(self, i, b): await self.send_rating(i, 4)
    @discord.ui.button(label="⭐ 5", style=discord.ButtonStyle.success)
    async def r5(self, i, b): await self.send_rating(i, 5)

# ── PRIORITY ──────────────────────────────────────────────────────────────────

class PriorityView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=60)

    async def set_prio(self, interaction, level):
        emoji, label, color = PRIORITIES[level]
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE tickets SET priority=? WHERE channel_id=?", (level, interaction.channel.id))
            await db.commit()
        await interaction.response.edit_message(content=f"{emoji} Prioritate setată: **{label}**", view=None)
        try: await interaction.channel.edit(topic=f"Prioritate: {emoji} {label}")
        except: pass
        # Actualizează embed-ul original
        async for msg in interaction.channel.history(limit=10, oldest_first=True):
            if msg.author == interaction.guild.me and msg.embeds:
                old = msg.embeds[0]
                new_desc = "\n".join(
                    f"**Prioritate:** {emoji} {label}" if l.startswith("**Prioritate:**") else l
                    for l in old.description.split("\n")
                )
                new_embed = old.copy()
                new_embed.description = new_desc
                new_embed.color = color
                try: await msg.edit(embed=new_embed)
                except: pass
                break
        await interaction.channel.send(embed=discord.Embed(
            description=f"{emoji} Prioritate schimbată la **{label}** de {interaction.user.mention}", color=color))

    @discord.ui.button(label="🟢 Low", style=discord.ButtonStyle.success)
    async def low(self, i, b): await self.set_prio(i, "low")
    @discord.ui.button(label="🟡 Medium", style=discord.ButtonStyle.secondary)
    async def medium(self, i, b): await self.set_prio(i, "medium")
    @discord.ui.button(label="🔴 High", style=discord.ButtonStyle.danger)
    async def high(self, i, b): await self.set_prio(i, "high")

# ── TICKET CONTROL ────────────────────────────────────────────────────────────

class TicketControlView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def is_staff(self, interaction):
        config = await get_config(interaction.guild.id)
        if not config: return interaction.user.guild_permissions.administrator
        staff_role = interaction.guild.get_role(config[1])
        return (staff_role in interaction.user.roles) if staff_role else interaction.user.guild_permissions.administrator

    @discord.ui.button(label="🔒 Închide", style=discord.ButtonStyle.danger, custom_id="ticket_close")
    async def close_ticket(self, interaction, button):
        ticket = await get_ticket(interaction.channel.id)
        if not ticket:
            return await interaction.response.send_message("❌ Nu e un canal de ticket.", ephemeral=True)
        if not await self.is_staff(interaction) and interaction.user.id != ticket[3]:
            return await interaction.response.send_message("❌ Doar staff-ul sau creatorul poate închide.", ephemeral=True)
        await interaction.response.defer()
        config = await get_config(interaction.guild.id)
        log_channel = interaction.guild.get_channel(config[2]) if config else None
        transcript_embed = await generate_transcript_embed(interaction.channel, ticket, interaction.guild)
        if log_channel:
            close_embed = discord.Embed(title="🔒 Ticket Închis", color=discord.Color.red(),
                timestamp=datetime.datetime.utcnow())
            close_embed.add_field(name="Canal", value=interaction.channel.name)
            close_embed.add_field(name="Închis de", value=str(interaction.user))
            close_embed.add_field(name="Deschis de", value=f"<@{ticket[3]}>")
            close_embed.add_field(name="Categorie", value=ticket[4])
            close_embed.add_field(name="Prioritate", value=ticket[5])
            await log_channel.send(embeds=[close_embed, transcript_embed])
        user = interaction.guild.get_member(ticket[3])
        if user:
            try:
                claimer = interaction.guild.get_member(ticket[7]) if ticket[7] else None
                rating_embed = discord.Embed(title="🎫 Ticket Închis",
                    description=f"Ticketul tău a fost închis.\n**Staff:** {claimer.mention if claimer else 'Niciun staff'}\n\nCum a fost experiența ta?",
                    color=discord.Color.blurple())
                if claimer: rating_embed.set_thumbnail(url=claimer.display_avatar.url)
                await user.send(embed=rating_embed,
                    view=RatingView(claimer.display_name if claimer else "—", log_channel))
            except: pass
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE tickets SET status='closed', closed_at=? WHERE channel_id=?",
                (datetime.datetime.utcnow().isoformat(), interaction.channel.id))
            await db.commit()
        await interaction.followup.send("🔒 Ticket închis. Canalul se șterge în 5 secunde...")
        await discord.utils.sleep_until(discord.utils.utcnow() + datetime.timedelta(seconds=5))
        try: await interaction.channel.delete()
        except: pass

    @discord.ui.button(label="👋 Claim", style=discord.ButtonStyle.primary, custom_id="ticket_claim")
    async def claim_ticket(self, interaction, button):
        if not await self.is_staff(interaction):
            return await interaction.response.send_message("❌ Doar staff-ul poate prelua tickete.", ephemeral=True)
        ticket = await get_ticket(interaction.channel.id)
        if not ticket: return await interaction.response.send_message("❌ Nu e un canal de ticket.", ephemeral=True)
        if ticket[7]:
            claimer = interaction.guild.get_member(ticket[7])
            return await interaction.response.send_message(
                f"❌ Deja preluat de {claimer.mention if claimer else 'cineva'}.", ephemeral=True)
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("UPDATE tickets SET claimed_by=? WHERE channel_id=?",
                (interaction.user.id, interaction.channel.id))
            await db.commit()
        await interaction.response.send_message(embed=discord.Embed(
            description=f"✅ {interaction.user.mention} a preluat ticketul.", color=discord.Color.blurple()))

    @discord.ui.button(label="📋 Transcript", style=discord.ButtonStyle.secondary, custom_id="ticket_transcript")
    async def get_transcript(self, interaction, button):
        if not await self.is_staff(interaction):
            return await interaction.response.send_message("❌ Doar staff-ul poate vedea transcriptul.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        ticket = await get_ticket(interaction.channel.id)
        embed = await generate_transcript_embed(interaction.channel, ticket, interaction.guild)
        await interaction.followup.send(embed=embed, ephemeral=True)

    @discord.ui.button(label="⚙️ Prioritate", style=discord.ButtonStyle.secondary, custom_id="ticket_priority")
    async def set_priority(self, interaction, button):
        if not await self.is_staff(interaction):
            return await interaction.response.send_message("❌ Doar staff-ul poate schimba prioritatea.", ephemeral=True)
        await interaction.response.send_message("Alege prioritatea:", view=PriorityView(), ephemeral=True)

# ── MODAL + CREATE ────────────────────────────────────────────────────────────

class TicketModal(discord.ui.Modal):
    def __init__(self, cat_emoji, cat_name):
        super().__init__(title=f"Ticket — {cat_name}")
        self.cat_emoji = cat_emoji
        self.cat_name = cat_name
        self.add_item(discord.ui.TextInput(label="Nume + ID",
            placeholder="Ex: RobyRobert | 12345", min_length=2, max_length=100))
        self.add_item(discord.ui.TextInput(label="Subiect",
            placeholder="Descrie pe scurt problema ta...",
            style=discord.TextStyle.paragraph, min_length=5, max_length=500))

    async def on_submit(self, interaction):
        nume_id = self.children[0].value
        subiect = self.children[1].value
        await create_ticket(interaction, self.cat_emoji, self.cat_name, nume_id, subiect)


async def create_ticket(interaction, emoji, category_name, nume_id, subiect):
    config = await get_config(interaction.guild.id)
    if not config:
        return await interaction.response.send_message("❌ Sistemul de tickete nu e configurat.", ephemeral=True)
    _, staff_role_id, log_channel_id, _ = config
    specific_cat_id = await get_ticket_category_id(interaction.guild.id, category_name)
    category = interaction.guild.get_channel(specific_cat_id) if specific_cat_id else None
    staff_role = interaction.guild.get_role(staff_role_id)

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT channel_id FROM tickets WHERE guild_id=? AND user_id=? AND status='open' AND category=?",
            (interaction.guild.id, interaction.user.id, category_name)) as c:
            existing = await c.fetchone()
    if existing:
        ch = interaction.guild.get_channel(existing[0])
        if ch:
            return await interaction.response.send_message(f"❌ Ai deja un ticket deschis: {ch.mention}", ephemeral=True)

    ticket_num = await next_ticket_number(interaction.guild.id)
    channel_name = f"{emoji}{category_name.lower()}-{ticket_num:04d}"
    overwrites = {
        interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
        interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
        interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
    }
    if staff_role:
        overwrites[staff_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
    for member in interaction.guild.members:
        if member.bot and member.id != interaction.guild.me.id:
            overwrites[member] = discord.PermissionOverwrite(view_channel=False)

    ticket_channel = await interaction.guild.create_text_channel(
        name=channel_name, category=category, overwrites=overwrites,
        topic=f"Ticket #{ticket_num:04d} | {category_name} | {interaction.user} | Prioritate: 🟢 Low")

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO tickets (guild_id,channel_id,user_id,category,priority,status,opened_at,ticket_number,nume_id,subiect) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (interaction.guild.id, ticket_channel.id, interaction.user.id, category_name,
             "low", "open", datetime.datetime.utcnow().isoformat(), ticket_num, nume_id, subiect))
        await db.commit()

    embed = discord.Embed(title=f"{emoji} Ticket #{ticket_num:04d} — {category_name}",
        color=discord.Color.green(), timestamp=datetime.datetime.utcnow())
    embed.description = (
        f"Bun venit, {interaction.user.mention}! 👋\n\n"
        f"**Categoria:** {emoji} {category_name}\n"
        f"**Prioritate:** 🟢 Low\n"
        f"**Status:** 🟢 Deschis\n\n"
        f"**👤 Nume + ID:** {nume_id}\n"
        f"**📋 Subiect:** {subiect}\n\n"
        + (f"**Rol staff:** {staff_role.mention}" if staff_role else ""))
    embed.set_footer(text=f"Deschis de {interaction.user} • #{ticket_num:04d}",
        icon_url=interaction.user.display_avatar.url)

    try:
        await ticket_channel.send(
            content=f"{interaction.user.mention}{' | ' + staff_role.mention if staff_role else ''}",
            embed=embed, view=TicketControlView())
    except Exception as e:
        print(f"[TICKET ERROR] {e}")

    await interaction.response.send_message(f"✅ Ticket deschis: {ticket_channel.mention}", ephemeral=True)

    log_channel = interaction.guild.get_channel(log_channel_id)
    if log_channel:
        log_embed = discord.Embed(title="🎫 Ticket Nou", color=discord.Color.green(),
            timestamp=datetime.datetime.utcnow())
        log_embed.add_field(name="User", value=f"{interaction.user} ({interaction.user.id})")
        log_embed.add_field(name="Categorie", value=f"{emoji} {category_name}")
        log_embed.add_field(name="Canal", value=ticket_channel.mention)
        log_embed.add_field(name="Nume + ID", value=nume_id, inline=False)
        log_embed.add_field(name="Subiect", value=subiect, inline=False)
        log_embed.set_footer(text=str(interaction.user), icon_url=interaction.user.display_avatar.url)
        await log_channel.send(embed=log_embed)

# ── PANEL VIEW ────────────────────────────────────────────────────────────────

class CategoryButton(discord.ui.Button):
    def __init__(self, emoji, name, desc):
        super().__init__(label=f"{emoji} {name}", style=discord.ButtonStyle.secondary,
            custom_id=f"ticket_cat_{name.lower()}")
        self.cat_name = name
        self.cat_emoji = emoji

    async def callback(self, interaction):
        await interaction.response.send_modal(TicketModal(self.cat_emoji, self.cat_name))


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for emoji, name, desc in DEFAULT_CATEGORIES:
            self.add_item(CategoryButton(emoji, name, desc))

# ── SLASH COMMANDS ────────────────────────────────────────────────────────────

class TicketGroup(app_commands.Group):
    def __init__(self):
        super().__init__(name="ticket", description="Sistem de tickete.")

    @app_commands.command(name="setup", description="Configurează sistemul de tickete.")
    @app_commands.describe(category="Categoria Discord implicită", staff_role="Rolul staff", log_channel="Canal log-uri")
    @app_commands.default_permissions(administrator=True)
    async def setup(self, interaction, category: discord.CategoryChannel,
                    staff_role: discord.Role, log_channel: discord.TextChannel):
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""INSERT INTO ticket_config(guild_id,category_id,staff_role_id,log_channel_id)
                VALUES(?,?,?,?) ON CONFLICT(guild_id) DO UPDATE SET
                category_id=excluded.category_id, staff_role_id=excluded.staff_role_id,
                log_channel_id=excluded.log_channel_id""",
                (interaction.guild.id, category.id, staff_role.id, log_channel.id))
            await db.commit()
        embed = discord.Embed(title="✅ Tickete Configurate", color=discord.Color.green())
        embed.add_field(name="Categorie default", value=category.name)
        embed.add_field(name="Staff Role", value=staff_role.mention)
        embed.add_field(name="Log Canal", value=log_channel.mention)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(name="panel", description="Trimite panoul de tickete.")
    @app_commands.describe(channel="Canalul unde se trimite panoul")
    @app_commands.default_permissions(administrator=True)
    async def panel(self, interaction, channel: discord.TextChannel):
        if not await get_config(interaction.guild.id):
            return await interaction.response.send_message("❌ Configurează cu `/ticket setup` mai întâi.", ephemeral=True)
        embed = discord.Embed(title="🎫 Sistem de Tickete",
            description=(
                "Ai nevoie de ajutor? Deschide un ticket!\n\n"
                "**📂 Categorii disponibile:**\n"
                + "\n".join(f"{e} **{n}** — {d}" for e, n, d in DEFAULT_CATEGORIES)
                + "\n\n*Apasă pe butonul categoriei dorite.*"),
            color=discord.Color.blurple())
        embed.set_thumbnail(url=interaction.guild.icon.url if interaction.guild.icon else None)
        embed.set_footer(text=f"{interaction.guild.name} • Sistem Tickete")
        await channel.send(embed=embed, view=TicketPanelView())
        await interaction.response.send_message(f"✅ Panou trimis în {channel.mention}.", ephemeral=True)

    @app_commands.command(name="setcategory", description="Setează categoria Discord pentru un tip de ticket.")
    @app_commands.choices(ticket_type=[
        app_commands.Choice(name="🛠 Support",   value="Support"),
        app_commands.Choice(name="🚨 Report",    value="Report"),
        app_commands.Choice(name="💰 Financiar", value="Financiar"),
        app_commands.Choice(name="💡 Sugestie",  value="Sugestie"),
        app_commands.Choice(name="🔖 Altele",    value="Altele"),
    ])
    @app_commands.default_permissions(administrator=True)
    async def setcategory(self, interaction, ticket_type: str, category: discord.CategoryChannel):
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""INSERT INTO ticket_categories(guild_id,name,category_id) VALUES(?,?,?)
                ON CONFLICT(guild_id,name) DO UPDATE SET category_id=excluded.category_id""",
                (interaction.guild.id, ticket_type, category.id))
            await db.commit()
        await interaction.response.send_message(
            f"✅ Ticketele **{ticket_type}** merg în categoria **{category.name}**.", ephemeral=True)

    @app_commands.command(name="add", description="Adaugă un user la ticket.")
    @app_commands.default_permissions(manage_channels=True)
    async def add(self, interaction, member: discord.Member):
        if not await get_ticket(interaction.channel.id):
            return await interaction.response.send_message("❌ Nu ești într-un canal de ticket.", ephemeral=True)
        await interaction.channel.set_permissions(member, view_channel=True, send_messages=True, read_message_history=True)
        await interaction.response.send_message(f"✅ {member.mention} adăugat.")

    @app_commands.command(name="remove", description="Scoate un user din ticket.")
    @app_commands.default_permissions(manage_channels=True)
    async def remove(self, interaction, member: discord.Member):
        if not await get_ticket(interaction.channel.id):
            return await interaction.response.send_message("❌ Nu ești într-un canal de ticket.", ephemeral=True)
        await interaction.channel.set_permissions(member, overwrite=None)
        await interaction.response.send_message(f"✅ {member.mention} scos.")

    @app_commands.command(name="list", description="Listează ticketele deschise.")
    @app_commands.default_permissions(manage_channels=True)
    async def list_tickets(self, interaction):
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT channel_id, user_id, category, priority, claimed_by FROM tickets WHERE guild_id=? AND status='open'",
                (interaction.guild.id,)) as c:
                rows = await c.fetchall()
        if not rows:
            return await interaction.response.send_message("ℹ️ Nu există tickete deschise.", ephemeral=True)
        embed = discord.Embed(title="🎫 Tickete Deschise", color=discord.Color.blurple())
        for ch_id, user_id, cat, prio, claimed in rows:
            ch = interaction.guild.get_channel(ch_id)
            emoji, label, _ = PRIORITIES.get(prio, ("🟢", "Low", None))
            embed.add_field(name=ch.name if ch else f"ID:{ch_id}",
                value=f"User: <@{user_id}>\nCat: {cat}\nPrio: {emoji} {label}\nClaim: {'<@'+str(claimed)+'>' if claimed else '—'}",
                inline=True)
        await interaction.response.send_message(embed=embed, ephemeral=True)


# ── COG ───────────────────────────────────────────────────────────────────────

class TicketCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.bot.tree.add_command(TicketGroup())
        self.bot.add_view(TicketPanelView())
        self.bot.add_view(TicketControlView())

    async def cog_load(self):
        await init_db()


async def setup(bot):
    await bot.add_cog(TicketCog(bot))
