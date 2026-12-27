import copy
import logging
import re

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

from ui import ASPIRHOSTContainerBuilder, ASPIRHOSTErrorContainer, ASPIRHOSTSuccessContainer

logger = logging.getLogger("ASPIRHOST.CommandAliases")
DB_PATH = "kinetichost.db"
ALIAS_PATTERN = re.compile(r"^[a-z0-9_-]{1,32}$")


async def send_error(interaction: discord.Interaction, title: str, description: str):
    await interaction.response.send_message(
        view=ASPIRHOSTErrorContainer(title, description).build(),
        ephemeral=True
    )


class CommandAliases(commands.GroupCog, group_name="allias", group_description="Create and manage server-specific slash command aliases"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self):
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS command_aliases (
                    guild_id TEXT NOT NULL,
                    alias TEXT NOT NULL,
                    target_path TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (guild_id, alias)
                )
            """)
            await db.commit()
            async with db.execute("SELECT guild_id, alias, target_path FROM command_aliases") as cursor:
                rows = await cursor.fetchall()

        guilds_to_sync = set()
        for guild_id, alias, target_path in rows:
            guild = discord.Object(id=int(guild_id))
            try:
                alias_command = self._build_alias(alias, target_path)
                if alias_command is None:
                    logger.warning(
                        "Skipping saved alias %s in guild %s: target /%s no longer exists.",
                        alias, guild_id, target_path
                    )
                    continue
                if self.bot.tree.get_command(alias, guild=guild) is None and self.bot.tree.get_command(alias) is None:
                    self.bot.tree.add_command(alias_command, guild=guild)
                    guilds_to_sync.add(guild.id)
            except Exception:
                logger.exception("Failed to restore slash alias %s in guild %s.", alias, guild_id)

        for guild_id in guilds_to_sync:
            try:
                await self.bot.tree.sync(guild=discord.Object(id=guild_id))
            except Exception:
                logger.exception("Failed to sync saved slash aliases for guild %s.", guild_id)

    def _resolve_target(self, target_path: str):
        parts = target_path.strip().lstrip("/").split()
        if not parts:
            return None
        command = self.bot.tree.get_command(parts[0])
        for part in parts[1:]:
            if not isinstance(command, app_commands.Group):
                return None
            command = command.get_command(part)
            if command is None:
                return None
        if not isinstance(command, app_commands.Command):
            return None
        return command

    def _build_alias(self, alias: str, target_path: str):
        target = self._resolve_target(target_path)
        if target is None:
            return None
        alias_command = copy.copy(target)
        alias_command.name = alias
        alias_command.description = ("Alias for /" + target_path.strip().lstrip("/"))[:100]
        alias_command.parent = None
        alias_command._attr = None
        return alias_command

    @app_commands.command(name="create", description="Create a slash alias for an existing command")
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.describe(
        name="Alias name, without a slash",
        command="Target command path, such as invites me or /invites me"
    )
    async def create(self, interaction: discord.Interaction, name: str, command: str):
        if interaction.guild_id is None:
            await send_error(interaction, "Server Only", "Aliases can only be created inside a server.")
            return

        alias = name.strip().lower()
        target_path = command.strip().lstrip("/")
        if not ALIAS_PATTERN.fullmatch(alias):
            await send_error(interaction, "Invalid Alias Name", "Alias names must be 1–32 characters using lowercase letters, numbers, underscores, or hyphens.")
            return
        if self._resolve_target(target_path) is None:
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer(
                    "Command Not Found",
                    "No slash command matches /" + target_path + ". Enter its command path without arguments."
                ).build(),
                ephemeral=True
            )
            return

        guild = discord.Object(id=interaction.guild_id)
        if self.bot.tree.get_command(alias) is not None or self.bot.tree.get_command(alias, guild=guild) is not None:
            await send_error(interaction, "Name Already Used", "That name is already used by a command or alias.")
            return

        alias_command = self._build_alias(alias, target_path)
        try:
            self.bot.tree.add_command(alias_command, guild=guild)
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "INSERT INTO command_aliases (guild_id, alias, target_path, created_by) VALUES (?, ?, ?, ?)",
                    (str(interaction.guild_id), alias, target_path, str(interaction.user.id))
                )
                await db.commit()
            await self.bot.tree.sync(guild=guild)
        except aiosqlite.IntegrityError:
            self.bot.tree.remove_command(alias, guild=guild)
            await send_error(interaction, "Alias Already Exists", "That alias already exists in this server.")
            return
        except Exception:
            self.bot.tree.remove_command(alias, guild=guild)
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "DELETE FROM command_aliases WHERE guild_id = ? AND alias = ?",
                    (str(interaction.guild_id), alias)
                )
                await db.commit()
            logger.exception("Could not create slash alias %s in guild %s.", alias, interaction.guild_id)
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer(
                    "Alias Creation Failed",
                    "Discord could not register the alias. The attempted database entry was rolled back."
                ).build(),
                ephemeral=True
            )
            return

        await interaction.response.send_message(
            view=ASPIRHOSTSuccessContainer(
                "Alias Created",
                "/" + alias + " now invokes /" + target_path + " in this server."
            ).build(),
            ephemeral=True
        )

    @app_commands.command(name="delete", description="Delete a server slash command alias")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def delete(self, interaction: discord.Interaction, name: str):
        if interaction.guild_id is None:
            await send_error(interaction, "Server Only", "Aliases can only be deleted inside a server.")
            return
        alias = name.strip().lower()
        guild = discord.Object(id=interaction.guild_id)
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT 1 FROM command_aliases WHERE guild_id = ? AND alias = ?",
                (str(interaction.guild_id), alias)
            ) as cursor:
                saved_alias = await cursor.fetchone()
            if not saved_alias:
                await interaction.response.send_message(
                    view=ASPIRHOSTErrorContainer("Alias Not Found", "No server alias named /" + alias + " exists.").build(),
                    ephemeral=True
                )
                return
            self.bot.tree.remove_command(alias, guild=guild)
            await db.execute(
                "DELETE FROM command_aliases WHERE guild_id = ? AND alias = ?",
                (str(interaction.guild_id), alias)
            )
            await db.commit()
        await self.bot.tree.sync(guild=guild)
        await interaction.response.send_message(
            view=ASPIRHOSTSuccessContainer("Alias Deleted", "/" + alias + " has been removed from this server.").build(),
            ephemeral=True
        )

    @app_commands.command(name="list", description="List all slash aliases configured for this server")
    async def list_aliases(self, interaction: discord.Interaction):
        if interaction.guild_id is None:
            await send_error(interaction, "Server Only", "This command can only be used inside a server.")
            return
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT alias, target_path FROM command_aliases WHERE guild_id = ? ORDER BY alias",
                (str(interaction.guild_id),)
            ) as cursor:
                rows = await cursor.fetchall()
        if not rows:
            await interaction.response.send_message(
                view=ASPIRHOSTErrorContainer(
                    "No Aliases",
                    "No custom slash aliases have been created for this server."
                ).build(),
                ephemeral=True
            )
            return

        builder = ASPIRHOSTContainerBuilder("Server Command Aliases")
        for alias, target_path in rows:
            builder.add_section("/" + alias, "Runs /" + target_path)
        await interaction.response.send_message(view=builder.build(), ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(CommandAliases(bot))
