def process_strikes(weekly_results, strikes_db, strike_thresholds=None):
    strike_thresholds = strike_thresholds or {}
    rebuilt_db = {}
    for month in sorted(weekly_results.keys()):
        for week_name in sorted(weekly_results[month].keys()):
            record_id = f"{month}-{week_name}"
            for viewer_id, result in weekly_results[month][week_name].items():
                viewer_id = str(viewer_id)
                if viewer_id not in rebuilt_db:
                    rebuilt_db[viewer_id] = {
                        "total_strikes": 0,
                        "consecutive_strikes": 0,
                        "last_status": None,
                        "processed_records": [],
                        "last_strike": None,
                        "needs_removal": False,
                        "flagged_on": None,
                    }
                player = rebuilt_db[viewer_id]
                status = result["status"]
                player["last_status"] = status
                if status == "STRIKE":
                    player["total_strikes"] += 1
                    player["consecutive_strikes"] += 1
                    player["last_strike"] = record_id
                    threshold = max(1, int(strike_thresholds.get(record_id, 2)))
                    if (
                        player["consecutive_strikes"] >= threshold
                        and not player["needs_removal"]
                    ):
                        player["needs_removal"] = True
                        player["flagged_on"] = record_id
                else:
                    player["consecutive_strikes"] = 0
                    # A non-strike result breaks the consecutive-strike chain.
                    # Clear any old removal flag so excused/pass/warning members
                    # are not still shown as currently flagged from a prior week.
                    player["needs_removal"] = False
                    player["flagged_on"] = None
                player["processed_records"].append(record_id)
    return rebuilt_db
