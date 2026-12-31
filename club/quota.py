PASS = "PASS"
WARNING = "WARNING"
STRIKE = "STRIKE"
EXCUSED = "EXCUSED"


def week_gain(daily_fans, week, *, days_in_month=None):
    checkpoints = {1: (0, 7), 2: (7, 14), 3: (14, 21), 4: (21, 28)}
    if int(week) == 5:
        if days_in_month is None or int(days_in_month) <= 28:
            return None
        checkpoints[5] = (28, int(days_in_month))
    start, end = checkpoints[week]
    if len(daily_fans) <= end:
        return None
    end_value = daily_fans[end]
    if not isinstance(end_value, int) or end_value <= 0:
        return None
    start_value = daily_fans[start]
    # If the normal weekly checkpoint is missing,
    # use the first valid positive value during that week.
    if not isinstance(start_value, int) or start_value <= 0:
        start_value = None
        for index in range(start, end + 1):
            value = daily_fans[index]
            if isinstance(value, int) and value > 0:
                start_value = value
                break
        if start_value is None:
            return None
    return max(0, end_value - start_value)


def determine_status(gain, pass_quota, warning_quota):
    if gain >= pass_quota:
        return PASS
    if gain >= warning_quota:
        return WARNING
    return STRIKE
