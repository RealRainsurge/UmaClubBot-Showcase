import asyncio

from .database import database_connection, utc_now_string

MAINTENANCE_KEY = "maintenance_mode"
MAINTENANCE_MESSAGE = (
    "🚧 **Tracen Academy is currently under renovation.**\n"
    "Tazuna and the team are preparing the facilities. Please check back soon."
)


def maintenance_is_enabled():
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT setting_value
            FROM bot_settings
            WHERE setting_key = ?
            """,
            (MAINTENANCE_KEY,),
        ).fetchone()
    return row is not None and row["setting_value"] == "on"


def set_maintenance_mode(enabled, owner_id):
    value = "on" if enabled else "off"
    with database_connection() as connection:
        connection.execute(
            """
            INSERT INTO bot_settings (
                setting_key,
                setting_value,
                updated_at,
                updated_by
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT (setting_key)
            DO UPDATE SET
                setting_value = excluded.setting_value,
                updated_at = excluded.updated_at,
                updated_by = excluded.updated_by
            """,
            (
                MAINTENANCE_KEY,
                value,
                utc_now_string(),
                int(owner_id),
            ),
        )


async def allow_interaction_during_maintenance(interaction):
    if not await asyncio.to_thread(maintenance_is_enabled):
        return True
    if interaction.response.is_done():
        await interaction.followup.send(
            MAINTENANCE_MESSAGE,
            ephemeral=True,
        )
    else:
        await interaction.response.send_message(
            MAINTENANCE_MESSAGE,
            ephemeral=True,
        )
    return False


def install_maintenance_interaction_checks(view_base_class):
    """
    Wrap every project View that is already loaded.

    Discord component callbacks do not pass through normal command checks, so
    this closes existing buttons and menus while maintenance mode is enabled.
    """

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
        if getattr(original_check, "_maintenance_wrapped", False):
            continue

        async def maintenance_check(
            self,
            interaction,
            _original_check=original_check,
        ):
            if not await allow_interaction_during_maintenance(interaction):
                return False
            return await _original_check(self, interaction)

        maintenance_check._maintenance_wrapped = True
        view_class.interaction_check = maintenance_check
