from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from .database import database_connection, utc_now_string
from .title_image_generator import generate_title_image
from .legend_matchup_content import LEGACY_TITLE_NAMES, TITLE_METADATA_BY_KEY

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TITLE_ASSET_DIRS = (
    PROJECT_ROOT / "Discord Bot" / "Title Assets",
    PROJECT_ROOT / "Assets" / "Titles",
)


def title_image_path(title):
    if not title:
        return None
    display_name = str(
        title.get("display_name") or ""
    ).strip()
    if not display_name:
        return None
    filename = str(
        title.get("image_filename")
        or f"{display_name}.png"
    ).strip()
    filename = Path(filename).name
    existing_path = next(
        (
            directory / filename
            for directory in TITLE_ASSET_DIRS
            if (directory / filename).is_file()
        ),
        None,
    )
    if existing_path is not None:
        return existing_path

    try:
        return generate_title_image(
            display_name,
            filename,
        )
    except (OSError, ValueError) as error:
        print(
            f"[TITLE IMAGE] Could not generate "
            f"{display_name!r}: {error}"
        )
        return None


def grant_title(
    user_id,
    title_key,
    display_name,
    image_filename=None,
    unlock_requirement=None,
    *,
    connection=None,
):
    now = utc_now_string()
    image_filename = image_filename or f"{display_name}.png"
    with (nullcontext(connection) if connection is not None else database_connection()) as c:
        c.execute(
            """
            INSERT INTO player_titles (
                user_id,
                title_key,
                display_name,
                image_filename,
                unlock_requirement,
                unlocked_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (user_id, title_key)
            DO UPDATE SET
                display_name = excluded.display_name,
                image_filename = COALESCE(
                    excluded.image_filename,
                    player_titles.image_filename
                ),
                unlock_requirement = COALESCE(
                    excluded.unlock_requirement,
                    player_titles.unlock_requirement
                )
            """,
            (
                int(user_id),
                str(title_key),
                str(display_name),
                str(image_filename),
                (str(unlock_requirement).strip() if unlock_requirement else None),
                now,
            ),
        )
    return display_name


def _current_title_metadata(row):
    """Render the current label of an earned title without mutating ownership."""
    title = dict(row)
    historical_title = TITLE_METADATA_BY_KEY.get(title["title_key"])
    if historical_title is not None:
        name, requirement = historical_title
        if title["display_name"] != name:
            # A previous label's generated image should not render stale text.
            title["image_filename"] = f"{name}.png"
        title["display_name"] = name
        title["unlock_requirement"] = requirement
    return title


def get_titles(user_id):
    with database_connection() as c:
        rows = c.execute(
            "SELECT * FROM player_titles WHERE user_id=? ORDER BY unlocked_at",
            (int(user_id),),
        ).fetchall()
    return [_current_title_metadata(r) for r in rows]


def format_title_unlock_date(unlocked_at):
    try:
        unlocked = datetime.fromisoformat(str(unlocked_at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return "Unknown date"
    return unlocked.strftime("%d/%m/%Y")


def _normalized_title_name(value):
    return " ".join(str(value).split()).casefold()


def equip_title(user_id, title_name):
    owned_titles = get_titles(user_id)
    normalized_name = _normalized_title_name(title_name)
    matches = [
        title
        for title in owned_titles
        if _normalized_title_name(title["display_name"]) == normalized_name
        or (
            title["title_key"] in LEGACY_TITLE_NAMES
            and _normalized_title_name(LEGACY_TITLE_NAMES[title["title_key"]])
            == normalized_name
        )
    ]
    if len(matches) > 1:
        raise ValueError("More than one owned title has that name.")
    if matches:
        selected_title = matches[0]
    else:
        # Continue accepting an existing key so old instructions and saved
        # shortcuts do not suddenly stop working.
        selected_title = next(
            (
                title
                for title in owned_titles
                if _normalized_title_name(title["title_key"]) == normalized_name
            ),
            None,
        )
    if selected_title is None:
        raise ValueError("You do not own a title with that name.")

    now = utc_now_string()
    with database_connection() as c:
        c.execute(
            "INSERT INTO equipped_titles(user_id,title_key,updated_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET title_key=excluded.title_key,updated_at=excluded.updated_at",
            (int(user_id), selected_title["title_key"], now),
        )
    return selected_title


def get_equipped_title(user_id):
    with database_connection() as c:
        row = c.execute(
            "SELECT t.* FROM equipped_titles e JOIN player_titles t ON t.user_id=e.user_id AND t.title_key=e.title_key WHERE e.user_id=?",
            (int(user_id),),
        ).fetchone()
    return _current_title_metadata(row) if row else None
