def daily_gains(daily_fans):
    gains = []
    for i in range(1, len(daily_fans)):
        prev = daily_fans[i - 1]
        curr = daily_fans[i]
        if prev > 0 and curr > 0:
            gains.append(curr - prev)
        else:
            gains.append(0)
    return gains


def calculate_awards(month_key, historical_months, members_db):
    if month_key not in historical_months:
        return None
    month_data = historical_months[month_key]
    players = month_data["members"]
    awards = {}
    month_data = historical_months[month_key]
    players = month_data["members"]
    awards = {}
    #
    # MVP
    #
    mvp_scores = []
    for player in players:
        viewer_id = str(player["viewer_id"])
        valid = [x for x in player["daily_fans"] if x > 0]
        if len(valid) < 2:
            monthly_total = 0
        else:
            monthly_total = valid[-1] - valid[0]
        mvp_scores.append((viewer_id, monthly_total))
    mvp_scores.sort(key=lambda x: x[1], reverse=True)
    if len(mvp_scores) > 0:
        awards["MVP"] = {
            "winner": mvp_scores[0][0],
            "runner_up": mvp_scores[1][0] if len(mvp_scores) > 1 else None,
            "third": mvp_scores[2][0] if len(mvp_scores) > 2 else None,
        }
    #
    # FMVP
    #
    fmvp_id = None
    fmvp_score = -1
    for player in players:
        viewer_id = str(player["viewer_id"])
        valid = [x for x in player["daily_fans"] if x > 0]
        #
        # Need at least day 29
        #
        if len(valid) <= 28:
            continue
        fmvp_total = valid[-1] - valid[27]
        if fmvp_total > fmvp_score:
            fmvp_score = fmvp_total
            fmvp_id = viewer_id
    awards["FMVP"] = fmvp_id
    #
    # ROM
    #
    rom_id = None
    rom_score = -1
    for player in players:
        viewer_id = str(player["viewer_id"])
        if members_db.get(viewer_id, {}).get("join_date") != month_key:
            continue
        valid = [x for x in player["daily_fans"] if x > 0]
        if len(valid) < 2:
            score = 0
        else:
            score = valid[-1] - valid[0]
        if score > rom_score:
            rom_score = score
            rom_id = viewer_id
    awards["ROM"] = rom_id
    #
    # MIP
    #
    mip_id = None
    mip_score = float("-inf")
    months = sorted(historical_months.keys())
    idx = months.index(month_key)
    if idx > 0:
        previous_month = months[idx - 1]
        previous_players = {
            str(p["viewer_id"]): p for p in historical_months[previous_month]["members"]
        }
        for player in players:
            viewer_id = str(player["viewer_id"])
            if viewer_id not in previous_players:
                continue
            current_valid = [x for x in player["daily_fans"] if x > 0]
            previous_valid = [
                x for x in previous_players[viewer_id]["daily_fans"] if x > 0
            ]
            if len(current_valid) < 2 or len(previous_valid) < 2:
                continue
            current_total = current_valid[-1] - current_valid[0]
            previous_total = previous_valid[-1] - previous_valid[0]
            if previous_total <= 0:
                continue
            improvement = (current_total - previous_total) / previous_total
            if improvement > mip_score:
                mip_score = improvement
                mip_id = viewer_id
    awards["MIP"] = mip_id
    #
    # CPOM
    #
    #
    # CPOM
    #
    cpom_id = None
    cpom_score = -1
    for player in players:
        viewer_id = str(player["viewer_id"])
        gains = daily_gains(player["daily_fans"])
        valid_gains = [g for g in gains if g > 0]
        if len(valid_gains) < 7:
            continue
        total_days = len(valid_gains)
        clutch_start = int(total_days * 0.75)
        clutch_gains = valid_gains[clutch_start:]
        normal_gains = valid_gains[:clutch_start]
        if len(normal_gains) == 0:
            continue
        normal_avg = sum(normal_gains) / len(normal_gains)
        clutch_total = sum(clutch_gains)
        clutch_avg = clutch_total / len(clutch_gains)
        improvement = clutch_avg / normal_avg
        score = clutch_total * 0.6 + improvement * 1000000 * 0.4
        if score > cpom_score:
            cpom_score = score
            cpom_id = viewer_id
    awards["CPOM"] = cpom_id
    #
    # POM
    #
    pom_player = None
    pom_fans = -1
    pom_day = None
    for player in players:
        viewer_id = str(player["viewer_id"])
        gains = daily_gains(player["daily_fans"])
        for day, gain in enumerate(gains, start=2):
            if gain > pom_fans:
                pom_fans = gain
                pom_player = viewer_id
                pom_day = day
    awards["POM"] = {"winner": pom_player, "fans": pom_fans, "day": pom_day}
    return awards
