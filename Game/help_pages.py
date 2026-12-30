"""Data-driven help and command-directory rendering, independent of bot startup."""

import json
import re
from functools import lru_cache
from pathlib import Path

import discord

from . import emojis

_CATALOG_PATH = Path(__file__).with_name("help_catalog.json")
_TOKEN = re.compile(r"\{\{EMOJI:([A-Z0-9_]+)\}\}")


@lru_cache(maxsize=1)
def _catalog():
    return json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))


def _resolve(value, support_url):
    if isinstance(value, str):
        value = _TOKEN.sub(lambda match: getattr(emojis, match.group(1)), value)
        return value.replace("{{SUPPORT_URL}}", support_url)
    if isinstance(value, list):
        return [_resolve(item, support_url) for item in value]
    if isinstance(value, dict):
        return {key: _resolve(item, support_url) for key,item in value.items()}
    return value


def _split_field(value, maximum=1024):
    """Discord rejects field values longer than 1024 characters."""
    while len(value) > maximum:
        split = value.rfind("\n", 0, maximum+1)
        if split <= 0:
            split = value.rfind(" ", 0, maximum+1)
        if split <= 0:
            split = maximum
        yield value[:split]
        value = value[split:].lstrip("\n ")
    yield value


def _build_embed(raw, support_url=""):
    payload = _resolve(raw, support_url)
    if "fields" in raw:
        fields = []
        for original, field in zip(raw["fields"], payload["fields"]):
            if not support_url and "{{SUPPORT_URL}}" in original["value"]:
                continue
            for index, part in enumerate(_split_field(field["value"])):
                fields.append({
                    **field,
                    "name": field["name"] if index == 0 else field["name"] + " (continued)",
                    "value": part,
                })
        payload["fields"] = fields
    return discord.Embed.from_dict(payload)


def build_help_messages(topic=None, *, support_url=""):
    """Return fresh embeds or a plain text unknown-topic reply."""
    catalog = _catalog()
    key = topic.strip().lower() if topic else "home"
    key = catalog["aliases"].get(key, key)
    pages = catalog["topics"].get(key, catalog["unknown"])
    return [_build_embed(page, support_url) if isinstance(page, dict)
            else _resolve(page, support_url) for page in pages]


def build_command_pages():
    return [_build_embed(page) for page in _catalog()["command_directory"]]


class CommandsView(discord.ui.View):
    club_access_level = "public"

    def __init__(self, owner_id):
        super().__init__(timeout=300)
        self.owner_id = int(owner_id)
        self.page = 0
        self.pages = build_command_pages()
        self.update_buttons()

    async def interaction_check(self, interaction):
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "Only the person who opened this command list can use its buttons.",
            ephemeral=True,
        )
        return False

    def update_buttons(self):
        self.previous_button.disabled = self.page == 0
        self.next_button.disabled = self.page >= len(self.pages) - 1

    @discord.ui.button(label="Previous", emoji="◀️", style=discord.ButtonStyle.secondary)
    async def previous_button(self, interaction, button):
        if self.page > 0:
            self.page -= 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page], view=self)

    @discord.ui.button(label="Next", emoji="▶️", style=discord.ButtonStyle.secondary)
    async def next_button(self, interaction, button):
        if self.page < len(self.pages) - 1:
            self.page += 1
        self.update_buttons()
        await interaction.response.edit_message(embed=self.pages[self.page], view=self)
