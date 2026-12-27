import logging
from typing import Optional
from urllib.parse import urlparse

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands
from discord.ui import Button, LayoutView, Thumbnail

from ui import ASPIRHOSTContainerBuilder, ASPIRHOSTErrorContainer, ASPIRHOSTSuccessContainer

logger = logging.getLogger("ASPIRHOST.Plans")
DB_PATH = "kinetichost.db"


def valid_url(value: Optional[str], image: bool = False) -> bool:
    if value is None:
        return True
    if len(value) > 2048:
        return False
    parsed = urlparse(value)
    schemes = ("https",) if image else ("http", "https")
    return parsed.scheme in schemes and bool(parsed.netloc)


def plan_key(value: str) -> str:
    return value.strip().casefold()


async def send_error(interaction: discord.Interaction, title: str, description: str):
    await interaction.response.send_message(
        view=ASPIRHOSTErrorContainer(title, description).build(),
        ephemeral=True
    )


class PlansPaginationView(LayoutView):
    def __init__(self, rows, owner_id: int):
        super().__init__(timeout=180)
        self.rows = rows
        self.owner_id = owner_id
        self.page = 0
        self.render_page()

    def render_page(self):
        self.clear_items()
        page_size = 3
        page_count = (len(self.rows) + page_size - 1) // page_size
        page_rows = self.rows[self.page * page_size:(self.page + 1) * page_size]
        builder = ASPIRHOSTContainerBuilder(
            "Hosting Plans",
            f"Page {self.page + 1} of {page_count}"
        )
        for plan_name, description, image_url, button_label, button_url in page_rows:
            accessory = Thumbnail(image_url) if image_url else None
            builder.add_section(plan_name, description, accessory=accessory)
            if button_url:
                builder.add_buttons(Button(
                    label=(button_label or "View Plan")[:80],
                    style=discord.ButtonStyle.link,
                    url=button_url
                ))

        previous = Button(
            label="Previous",
            style=discord.ButtonStyle.secondary,
            custom_id="ASPIRHOST:plans:previous",
            disabled=self.page == 0
        )
        following = Button(
            label="Next",
            style=discord.ButtonStyle.secondary,
            custom_id="ASPIRHOST:plans:next",
            disabled=self.page >= page_count - 1
        )

        async def previous_page(interaction: discord.Interaction):
            if interaction.user.id != self.owner_id:
                await interaction.response.send_message(
                    view=ASPIRHOSTErrorContainer("Not Your Menu", "Only the member who opened this plan list can change pages.").build(),
                    ephemeral=True
                )
                return
            self.page = max(0, self.page - 1)
            self.render_page()
            await interaction.response.edit_message(view=self)

        async def next_page(interaction: discord.Interaction):
            if interaction.user.id != self.owner_id:
                await interaction.response.send_message(
                    view=ASPIRHOSTErrorContainer("Not Your Menu", "Only the member who opened this plan list can change pages.").build(),
                    ephemeral=True
                )
                return
            self.page = min(page_count - 1, self.page + 1)
            self.render_page()
            await interaction.response.edit_message(view=self)

        previous.callback = previous_page
        following.callback = next_page
        builder.add_buttons(previous, following)

        built = builder.build()
        for child in built.children:
            self.add_item(child)
        from tickets import validate_v2_layout
        validate_v2_layout(self)


class Plans(commands.GroupCog, group_name="plans", group_description="View and manage hosting plans"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("PRAGMA journal_mode=WAL")
            await db.execute("""
                CREATE TABLE IF NOT EXISTS hosting_plans (
                    guild_id TEXT NOT NULL,
                    plan_key TEXT NOT NULL,
                    name TEXT NOT NULL,
                    description TEXT NOT NULL,
                    image_url TEXT,
                    button_label TEXT,
                    button_url TEXT,
                    position INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (guild_id, plan_key)
                )
            """)
            await db.execute(
                "CREATE INDEX IF NOT EXISTS idx_hosting_plans_guild_position "
                "ON hosting_plans (guild_id, position, name)"
            )
            await db.execute("""
                CREATE TABLE IF NOT EXISTS hosting_plans_seeded (
                    guild_id TEXT PRIMARY KEY,
                    seeded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await db.commit()

        for guild in self.bot.guilds:
            await self._seed_defaults(guild.id)

    async def _seed_defaults(self, guild_id: int):
        defaults = [
            (
                str(guild_id), "minecraft", "Minecraft",
                "Starting from only **₹80/m**\nHigh performance, uptime etc.\n\n**Visit The Plans:** [Click Here](https://ASPIRHOST.dev)",
                "https://i.imgur.com/8N48x3W.png", "MC-Plans", "https://ASPIRHOST.dev/minecraft"
            ),
            (
                str(guild_id), "vps", "VPS",
                "Starting from only **₹120/m**\nHigh performance, uptime etc.\n\n**Visit The Plans:** [Click Here](https://ASPIRHOST.dev)",
                "https://i.imgur.com/kP859e8.png", "VPS Plans", "https://ASPIRHOST.dev/vps"
            ),
            (
                str(guild_id), "bot", "Bot",
                "Starting from only **₹20/m**\nHigh performance, uptime etc.\n\n**Visit The Plans:** [Click Here](https://ASPIRHOST.dev)",
                "https://i.imgur.com/7b58w3H.png", "Bot Plans", "https://ASPIRHOST.dev/bot"
            )
        ]
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT 1 FROM hosting_plans_seeded WHERE guild_id = ?",
                (str(guild_id),)
            ) as cursor:
                seeded = await cursor.fetchone()
            if seeded:
                return
            await db.executemany(
                "INSERT OR IGNORE INTO hosting_plans "
                "(guild_id, plan_key, name, description, image_url, button_label, button_url) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                defaults
            )
            await db.execute(
                "INSERT OR IGNORE INTO hosting_plans_seeded (guild_id) VALUES (?)",
                (str(guild_id),)
            )
            await db.commit()

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            await self._seed_defaults(guild.id)

    @commands.Cog.listener()
    async def on_ready(self):
        for guild in self.bot.guilds:
            await self._seed_defaults(guild.id)

    @commands.Cog.listener()
    async def on_guild_join(self, guild: discord.Guild):
        await self._seed_defaults(guild.id)

    @app_commands.command(name="show", description="Display one plan or every plan configured for this server")
    @app_commands.describe(name="Leave blank to display all configured plans")
    async def show(self, interaction: discord.Interaction, name: Optional[str] = None):
        if interaction.guild_id is None:
            await send_error(interaction, "Server Only", "This command can only be used in a server.")
            return

        async with aiosqlite.connect(DB_PATH) as db:
            if name:
                async with db.execute(
                    "SELECT name, description, image_url, button_label, button_url "
                    "FROM hosting_plans WHERE guild_id = ? AND plan_key = ?",
                    (str(interaction.guild_id), plan_key(name))
                ) as cursor:
                    rows = await cursor.fetchall()
            else:
                async with db.execute(
                    "SELECT name, description, image_url, button_label, button_url "
                    "FROM hosting_plans WHERE guild_id = ? ORDER BY position, name COLLATE NOCASE",
                    (str(interaction.guild_id),)
                ) as cursor:
                    rows = await cursor.fetchall()

        if not rows:
            message = f"No plan named **{discord.utils.escape_markdown(name)}** exists." if name else "No plans have been configured for this server yet."
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer("No Plans Found", message).build(),
                ephemeral=True
            )
            return

        if len(rows) > 3:
            view = PlansPaginationView(rows, interaction.user.id)
            await interaction.response.send_message(view=view, ephemeral=True)
            return

        builder = ASPIRHOSTContainerBuilder("Hosting Plans")
        for plan_name, description, image_url, button_label, button_url in rows:
            accessory = Thumbnail(image_url) if image_url else None
            builder.add_section(plan_name, description, accessory=accessory)
            if button_url:
                builder.add_buttons(Button(
                    label=(button_label or "View Plan")[:80],
                    style=discord.ButtonStyle.link,
                    url=button_url
                ))

        await interaction.response.send_message(view=builder.build(), ephemeral=True)

    @app_commands.command(name="create", description="Create a hosting plan for this server")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        name="Unique plan name",
        description="Plan details shown to members",
        image_url="Optional HTTPS image URL shown as the plan thumbnail",
        button_label="Optional link button label",
        button_url="Optional destination URL for the link button"
    )
    async def create(
        self,
        interaction: discord.Interaction,
        name: str,
        description: str,
        image_url: Optional[str] = None,
        button_label: Optional[str] = None,
        button_url: Optional[str] = None
    ):
        if interaction.guild_id is None:
            await send_error(interaction, "Server Only", "This command can only be used in a server.")
            return
        name = name.strip()
        description = description.strip()
        if not name or len(name) > 80 or not description or len(description) > 4000:
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer("Invalid Plan", "Plan names must be 1–80 characters and descriptions 1–4000 characters.").build(),
                ephemeral=True
            )
            return
        if image_url is not None and not valid_url(image_url, image=True):
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer("Invalid Image URL", "Use a valid HTTPS image URL.").build(),
                ephemeral=True
            )
            return
        if button_url is not None and not valid_url(button_url):
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer("Invalid Button URL", "Use a valid HTTP or HTTPS destination URL.").build(),
                ephemeral=True
            )
            return
        if button_label is not None and (not button_label.strip() or len(button_label) > 80):
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer("Invalid Button Label", "Button labels must be 1–80 characters.").build(),
                ephemeral=True
            )
            return
        if button_label is not None and button_url is None:
            await send_error(interaction, "Button URL Required", "A button label requires a button URL.")
            return

        try:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "INSERT INTO hosting_plans (guild_id, plan_key, name, description, image_url, button_label, button_url) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (str(interaction.guild_id), plan_key(name), name, description, image_url, button_label, button_url)
                )
                await db.commit()
        except aiosqlite.IntegrityError:
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer("Plan Already Exists", "A plan with that name already exists. Use /plans edit to change it.").build(),
                ephemeral=True
            )
            return

        await interaction.response.send_message(
            view=ASPIRHOSTSuccessContainer("Plan Created", f"**{discord.utils.escape_markdown(name)}** is now available through /plans show.").build(),
            ephemeral=True
        )

    @app_commands.command(name="edit", description="Edit a plan's name, description, image, or button")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        name="Current plan name",
        new_name="Optional replacement display name",
        description="Optional replacement description",
        image_url="Optional replacement HTTPS image URL",
        clear_image="Remove the current plan image",
        button_label="Optional replacement link button label",
        button_url="Optional replacement button destination",
        clear_button="Remove the current link button"
    )
    async def edit(
        self,
        interaction: discord.Interaction,
        name: str,
        new_name: Optional[str] = None,
        description: Optional[str] = None,
        image_url: Optional[str] = None,
        clear_image: bool = False,
        button_label: Optional[str] = None,
        button_url: Optional[str] = None,
        clear_button: bool = False
    ):
        if interaction.guild_id is None:
            await send_error(interaction, "Server Only", "This command can only be used in a server.")
            return
        if clear_image and image_url is not None:
            await send_error(interaction, "Conflicting Image Options", "Choose either a replacement image or clear_image, not both.")
            return
        if clear_button and (button_label is not None or button_url is not None):
            await send_error(interaction, "Conflicting Button Options", "Choose either replacement button fields or clear_button, not both.")
            return
        if image_url is not None and not valid_url(image_url, image=True):
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer("Invalid Image URL", "Use a valid HTTPS image URL.").build(),
                ephemeral=True
            )
            return
        if button_url is not None and not valid_url(button_url):
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer("Invalid Button URL", "Use a valid HTTP or HTTPS destination URL.").build(),
                ephemeral=True
            )
            return
        if new_name is not None and (not new_name.strip() or len(new_name.strip()) > 80):
            await send_error(interaction, "Invalid Plan Name", "New plan names must be 1–80 characters.")
            return
        if description is not None and (not description.strip() or len(description.strip()) > 4000):
            await send_error(interaction, "Invalid Description", "Descriptions must be 1–4000 characters.")
            return
        if button_label is not None and (not button_label.strip() or len(button_label) > 80):
            await send_error(interaction, "Invalid Button Label", "Button labels must be 1–80 characters.")
            return

        updates = []
        values = []
        if new_name is not None:
            updates.append("name = ?")
            values.append(new_name.strip())
        if description is not None:
            updates.append("description = ?")
            values.append(description.strip())
        if image_url is not None:
            updates.append("image_url = ?")
            values.append(image_url)
        elif clear_image:
            updates.append("image_url = NULL")
        if button_label is not None:
            updates.append("button_label = ?")
            values.append(button_label.strip())
        if button_url is not None:
            updates.append("button_url = ?")
            values.append(button_url)
        elif clear_button:
            updates.extend(["button_label = NULL", "button_url = NULL"])
        if not updates:
            await send_error(interaction, "No Changes Provided", "Provide at least one field to change, or use clear_image / clear_button.")
            return
        updates.append("updated_at = CURRENT_TIMESTAMP")

        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT 1 FROM hosting_plans WHERE guild_id = ? AND plan_key = ?",
                (str(interaction.guild_id), plan_key(name))
            ) as cursor:
                exists = await cursor.fetchone()
            if not exists:
                await interaction.response.send_message(
                    view=ASPIRHOSTErrorContainer("Plan Not Found", f"No plan named **{discord.utils.escape_markdown(name)}** exists.").build(),
                    ephemeral=True
                )
                return
            if new_name is not None:
                new_key = plan_key(new_name)
                async with db.execute(
                    "SELECT 1 FROM hosting_plans WHERE guild_id = ? AND plan_key = ? AND plan_key != ?",
                    (str(interaction.guild_id), new_key, plan_key(name))
                ) as cursor:
                    collision = await cursor.fetchone()
                if collision:
                    await send_error(interaction, "Duplicate Plan Name", "Another plan already uses that name.")
                    return
                updates.append("plan_key = ?")
                values.append(new_key)
            values.extend([str(interaction.guild_id), plan_key(name)])
            await db.execute(
                f"UPDATE hosting_plans SET {', '.join(updates)} WHERE guild_id = ? AND plan_key = ?",
                values
            )
            await db.commit()

        await interaction.response.send_message(
            view=ASPIRHOSTSuccessContainer("Plan Updated", f"**{discord.utils.escape_markdown(new_name or name)}** has been updated.").build(),
            ephemeral=True
        )

    @app_commands.command(name="delete", description="Delete a hosting plan")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(name="Plan name", confirm="Set this to true to confirm permanent deletion")
    async def delete(self, interaction: discord.Interaction, name: str, confirm: bool = False):
        if interaction.guild_id is None:
            await send_error(interaction, "Server Only", "This command can only be used in a server.")
            return
        if not confirm:
            await send_error(interaction, "Confirmation Required", "Set confirm to true to permanently delete this plan.")
            return
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "DELETE FROM hosting_plans WHERE guild_id = ? AND plan_key = ?",
                (str(interaction.guild_id), plan_key(name))
            )
            await db.commit()
            deleted = cursor.rowcount > 0
        if not deleted:
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer("Plan Not Found", f"No plan named **{discord.utils.escape_markdown(name)}** exists.").build(),
                ephemeral=True
            )
            return
        await interaction.response.send_message(
            view=ASPIRHOSTSuccessContainer("Plan Deleted", f"**{discord.utils.escape_markdown(name)}** has been deleted.").build(),
            ephemeral=True
        )


async def setup(bot: commands.Bot):
    await bot.add_cog(Plans(bot))
