import asyncio
from contextlib import asynccontextmanager

from .club_context import (
    ClubAccessError,
    active_context_for_user,
    require_active_club_context,
    require_active_member,
)


async def send_private_interaction_message(interaction, message):
    if interaction.response.is_done():
        await interaction.followup.send(str(message), ephemeral=True)
    else:
        await interaction.response.send_message(str(message), ephemeral=True)


async def interaction_belongs_to_owner(
    interaction,
    owner_id,
    message="This control belongs to another trainer.",
):
    if int(interaction.user.id) == int(owner_id):
        return True
    await send_private_interaction_message(interaction, f"❌ {message}")
    return False


class OperationLock:
    def __init__(self, busy_message="That action is already being processed."):
        self._lock = asyncio.Lock()
        self.busy_message = str(busy_message)

    @property
    def locked(self):
        return self._lock.locked()

    @asynccontextmanager
    async def hold(self, interaction=None):
        if self._lock.locked():
            if interaction is not None:
                await send_private_interaction_message(
                    interaction,
                    f"⏳ {self.busy_message}",
                )
            yield False
            return
        await self._lock.acquire()
        try:
            yield True
        finally:
            self._lock.release()


async def authorize_view_interaction(view, interaction):
    access_level = getattr(view, "club_access_level", "member")
    if access_level == "public":
        return True

    return await asyncio.to_thread(
        _authorize_club_access,
        access_level,
        getattr(interaction, "guild_id", None),
        interaction.user.id,
    )


def _authorize_club_access(access_level, guild_id, user_id):
    """Run database-backed authorization away from Discord's event loop."""
    if guild_id is None:
        context = active_context_for_user(user_id)
        if context is None:
            raise ClubAccessError("wrong_club")
    else:
        context = require_active_club_context(guild_id)

    if access_level == "member":
        require_active_member(context, user_id)
    return True


def install_club_interaction_checks(view_base_class):
    """Apply approved-installation checks to every loaded project View."""

    def descendants(base):
        found = []
        for child in base.__subclasses__():
            found.append(child)
            found.extend(descendants(child))
        return found

    project_views = [
        view_class
        for view_class in descendants(view_base_class)
        if view_class.__module__ == "__main__"
        or view_class.__module__.startswith("Game.")
    ]
    for view_class in sorted(
        project_views,
        key=lambda item: len(item.mro()),
        reverse=True,
    ):
        original_check = view_class.interaction_check
        if getattr(original_check, "_club_context_wrapped", False):
            continue

        async def club_context_check(
            self,
            interaction,
            _original_check=original_check,
        ):
            try:
                if not await authorize_view_interaction(self, interaction):
                    return False
            except ClubAccessError as error:
                await send_private_interaction_message(
                    interaction,
                    f"❌ {error.message}",
                )
                return False
            return await _original_check(self, interaction)

        club_context_check._club_context_wrapped = True
        view_class.interaction_check = club_context_check
