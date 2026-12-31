# Club customization contract

Status: approved design for Phase 6 storage/calculation work and Phase 11
website controls. Phase 5 implements only the equal-quota warning toggle that
is required by the current installation command.

## Authority and timing

- Only the verified club owner may change club policy settings. The
  Tazuna-bot owner may do so during the closed pilot or for audited support.
- The public settings interface belongs on the authenticated website in Phase
  11. Until then, protected bot-owner tooling is the pilot placeholder.
- A club's circle ID is assigned through the verified application. It is not
  an editable setting. Moving to a different circle requires a new verified
  application rather than editing the existing identity.
- A settings change applies immediately to the current open week/month and all
  later periods. It may recalculate an unfinalized quota/report preview, but it
  never rewrites an already finalized report, discipline decision, or reward.
- Every change must be audited with the old value, new value, actor, club, and
  timestamp.

## Existing installation settings

The verified owner configures the officer role, report/command channels,
optional URA League channel, weekly pass quota, and warning threshold. The
warning threshold may be lower than or equal to the pass quota. Equality means
that the warning zone is disabled: anyone below the pass quota receives a
strike unless excused by another rule.

## Week 5 quota

`week5_quota_enabled` is a per-club Boolean and defaults to `false`, preserving
Example Club's current behavior.

When enabled and the month has more than 28 days:

```text
week_5_days = days_in_month - 28
effective_days = week_5_days - 0.5
week_5_pass = round(base_pass_quota * effective_days / 7)
week_5_warning = round(base_warning_quota * effective_days / 7)
```

A 28-day month has no Week 5. If warnings are disabled, they stay disabled in
Week 5. The website should show the calculated values before saving.

## Consecutive-strike flagging

`consecutive_strikes_to_flag` is a positive per-club integer. The compatibility
default is `2`. A value of `1` flags the first strike; larger values require
that many consecutive strike results. Any non-strike result continues to break
the chain as it does today. Existing historical outcomes are not rewritten;
the new threshold affects the current unfinalized evaluation and later weeks.

## Overtime

Each club may configure a nullable rank threshold for every quota week. A
current rank numerically greater than that week's threshold activates overtime
(for example, rank 501 is below a Top-500 target). `null` disables overtime for
that week.

Overtime also requires a configured `member_role_id`. The bot mentions that
role by ID with restricted Discord allowed-mentions behavior. It must never
send the literal text `@Members` or locate a role by name. The role and every
threshold are validated as belonging to the installation's guild.

## Fans Coverage

`fans_coverage_enabled` is optional and defaults to `false`.

For the current open week, use the immediately preceding finalized week:

1. Inspect every participant's gain, including excused members.
2. For each person still active in the club now, calculate
   `max(0, previous_effective_pass_quota - previous_gain)`.
3. Exclude a shortfall when that person is no longer an active club member.
4. Sum the remaining shortfalls.
5. Divide by the current active member count and round up to a whole fan.
6. Add that per-member surcharge to the current pass threshold and, when the
   warning zone is enabled, to the warning threshold as well.

Because the current roster is authoritative, joins/leaves during the open week
recalculate both the eligible shortfall sum and denominator. Calculations must
read one finalized source snapshot plus current membership state; they may not
mutate the previous report. The effective thresholds used when the current
week finalizes are snapshotted for discipline, rewards, and auditability.

## Disbanded or unavailable clubs

A transient provider error or one missing response never proves that a club
was disbanded. A provider-confirmed archived/deleted state, or a separately
defined repeated-confirmation policy, places the installation into a
`disbanded_review`/suspended workflow, stops club jobs and new authority
changes, preserves all player and historical data, and privately alerts the
verified owner and Tazuna-bot owner. It does not automatically delete data or
release the circle/guild binding. Final deletion follows the verified-owner
confirmation and retention rules already in the roadmap.

## Planned delivery

- Phase 6: add club-scoped fields/tables, replace hard-coded strike/overtime
  behavior, implement Week 5 and Fans Coverage calculations, and add
  isolation/idempotency tests.
- Phases 9–10: exercise the settings with Example Club and external pilot clubs.
- Phase 11: expose validated verified-owner controls on the website with
  previews, audit history, and confirmation for sensitive changes.
