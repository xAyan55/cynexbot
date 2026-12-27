import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace

import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands

import aliases
import plans
from aliases import CommandAliases
from plans import Plans, PlansPaginationView


class PlanFeatureTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_plans_seed_once_per_guild(self):
        with tempfile.TemporaryDirectory() as directory:
            original_path = plans.DB_PATH
            plans.DB_PATH = os.path.join(directory, "plans.db")
            try:
                cog = Plans(SimpleNamespace(guilds=[SimpleNamespace(id=123456789)]))
                await cog.cog_load()

                async with aiosqlite.connect(plans.DB_PATH) as db:
                    async with db.execute(
                        "SELECT name, image_url, button_url FROM hosting_plans "
                        "WHERE guild_id = ? ORDER BY plan_key",
                        ("123456789",)
                    ) as cursor:
                        rows = await cursor.fetchall()

                self.assertEqual(len(rows), 3)
                self.assertTrue(all(row[1] and row[2] for row in rows))

                async with aiosqlite.connect(plans.DB_PATH) as db:
                    await db.execute("DELETE FROM hosting_plans WHERE guild_id = ?", ("123456789",))
                    await db.commit()

                await cog._seed_defaults(123456789)
                async with aiosqlite.connect(plans.DB_PATH) as db:
                    async with db.execute(
                        "SELECT COUNT(*) FROM hosting_plans WHERE guild_id = ?",
                        ("123456789",)
                    ) as cursor:
                        count = (await cursor.fetchone())[0]

                self.assertEqual(count, 0, "Deleted plans must not be silently recreated on restart.")
            finally:
                plans.DB_PATH = original_path

    def test_plan_list_uses_components_v2_pagination(self):
        rows = [
            (
                "Plan " + str(index),
                "Plan description",
                "https://cdn.example.com/plan.png",
                "View Plan",
                "https://example.com/plans/" + str(index)
            )
            for index in range(4)
        ]
        view = PlansPaginationView(rows, owner_id=123)
        self.assertGreater(len(view.children), 0)

    def test_slash_alias_clones_nested_command(self):
        client = commands.Bot(command_prefix="-", intents=discord.Intents.none())
        group = app_commands.Group(name="invites", description="Invite commands")

        async def invites_me(interaction: discord.Interaction):
            return None

        target = app_commands.Command(
            name="me",
            description="View invite stats",
            callback=invites_me
        )
        group.add_command(target)
        client.tree.add_command(group)

        cog = CommandAliases(SimpleNamespace(tree=client.tree))
        alias = cog._build_alias("i", "invites me")

        self.assertIsNotNone(alias)
        self.assertEqual(alias.name, "i")
        self.assertIsNone(alias.parent)
        self.assertIs(alias.callback, target.callback)

        guild = discord.Object(id=987654321)
        client.tree.add_command(alias, guild=guild)
        self.assertEqual(client.tree.get_command("i", guild=guild).name, "i")


if __name__ == "__main__":
    unittest.main()
