from pathlib import Path

from app_core.storage import load_json, save_json


ACTIVE_MEMBER_STATUSES = {"new", "veteran"}
MEMBER_STATUS_STATE_VERSION = 1


def _member_snapshot(members_db):
    snapshot = {}
    for raw_viewer_id, member in members_db.items():
        if not isinstance(member, dict):
            continue
        status = str(member.get("status") or "").strip().lower()
        if status not in ACTIVE_MEMBER_STATUSES | {"left"}:
            continue
        viewer_id = str(raw_viewer_id)
        name = str(member.get("name") or f"Unknown ({viewer_id})").strip()
        snapshot[viewer_id] = {
            "name": name,
            "active": status in ACTIVE_MEMBER_STATUSES,
            "has_left": status == "left",
        }
    return snapshot


def initialize_member_status_state(members_db, state_path):
    """Create a silent baseline without treating existing members as joins."""
    state_path = Path(state_path)
    state = load_json(str(state_path), {})
    if state.get("initialized") and isinstance(state.get("members"), dict):
        return state

    members = _member_snapshot(members_db)
    if not members:
        return {
            "version": MEMBER_STATUS_STATE_VERSION,
            "initialized": False,
            "members": {},
        }

    state = {
        "version": MEMBER_STATUS_STATE_VERSION,
        "initialized": True,
        "members": members,
    }
    save_json(str(state_path), state)
    return state


def record_member_status_changes(members_db, state_path):
    """Persist the current roster state and return newly detected changes."""
    state_path = Path(state_path)
    state = load_json(str(state_path), {})
    if not state.get("initialized") or not isinstance(state.get("members"), dict):
        initialize_member_status_state(members_db, state_path)
        return []

    previous_members = state["members"]
    current_members = _member_snapshot(members_db)
    events = []

    for viewer_id, current in current_members.items():
        previous = previous_members.get(viewer_id)
        if previous is None:
            if current["active"]:
                events.append({
                    "event_type": "joined",
                    "viewer_id": viewer_id,
                    "name": current["name"],
                })
            continue

        was_active = bool(previous.get("active"))
        is_active = bool(current["active"])
        if was_active and not is_active:
            events.append({
                "event_type": "left",
                "viewer_id": viewer_id,
                "name": current["name"],
            })
        elif not was_active and is_active:
            event_type = "rejoined" if previous.get("has_left") else "joined"
            events.append({
                "event_type": event_type,
                "viewer_id": viewer_id,
                "name": current["name"],
            })

    merged_members = dict(previous_members)
    for viewer_id, current in current_members.items():
        previous = previous_members.get(viewer_id, {})
        current["has_left"] = bool(
            previous.get("has_left") or not current["active"]
        )
        merged_members[viewer_id] = current

    save_json(str(state_path), {
        "version": MEMBER_STATUS_STATE_VERSION,
        "initialized": True,
        "members": merged_members,
    })
    return events
