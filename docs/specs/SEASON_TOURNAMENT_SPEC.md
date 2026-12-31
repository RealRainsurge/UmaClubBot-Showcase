# URA League specification

URA League (Umamusume Racing Association League) is the monthly competitive
Season and Tournament system implemented by `Game/ura_league.py`. It uses
`Asia/Ho_Chi_Minh` and the existing 22:00 effective-day rollover.

## Server opt-in

Set `ura_league_channel_id` in `Discord Bot/config.json` to the dedicated
channel ID. A missing, invalid, or deleted channel suspends every League
command, report, reward, automatic forfeit, and pending League challenge without
deleting progress. Restoring the channel resumes the same season. First-time
activation on Days 1–21 starts that month's season; activation after Day 21
waits for the next month.

## Calendar

- Days 1–21: Regular Season
- Day 22: free tiebreaks, final seeding, and Regular Season awards
- Day 23: Round of 16
- Day 24: Quarterfinals
- Day 25: Semifinals
- Day 26: break
- Day 27: Finals
- Day 28: final report and celebration
- Days 29–31: inactive

## Regular Season

- `!season @player` uses the normal ten-minute challenge flow.
- Every linked account may join midway.
- Both trainers need three trainees and six supports on every trainee.
- The limit is 21 games per player, with no daily cap.
- The same pair may meet at most four times.
- Each player wagers 30 Carats; the winner receives the 60-Carat pot.
- Season games update League and ordinary lifetime records and cannot draw.
- The race display shows each participant's own ordinal game number.

`!season standings` displays Rank, Name, W, L, PCT, DPT, STRK, and status.
DPT is the combined distance travelled per turn by all three trainees. Ranking
starts with wins and then PCT, so 17-0 ranks above 17-4, while 17-4 ranks above
16-0. Remaining tiebreakers are tied-player head-to-head/mini-table, total
head-to-head wins, adjusted game-weighted strength of schedule, DPT, then a Day
22 tiebreak. From Day 22, incomplete players retain their sorted position but
show `E`, while numeric seeds compress around them. Exactly 21 games are
required to qualify.

Day 22 tiebreaks are free and do not affect the 21-game record or Regular
Season award statistics. They do affect ordinary lifetime records.

## Regular Season Umamusume awards

An exact owned trainee-card version needs at least 17 Regular Season
appearances. The player does not need to qualify. An individual win requires
that trainee to finish first; a team victory alone is not an individual win.

- MVU has exactly one winner.
- Dueling Umamusume uses Push impact: narrow +1, clear +2, dominant +3,
  overwhelming +4.
- Comeback Umamusume requires the eventual winner to enter the late phase after
  an enemy. On the same turn, the farther-forward trainee entered first.

## Tournament

At least 16 players must qualify. The Top 16 are seeded 1v16, 2v15, and so on.
Every matchup is first to four wins/best-of-seven. Tournament games wager 30
Carats per trainer and update both ordinary lifetime and separate Tournament
profile records.

Game 1 snapshots the complete series loadout: trainees, versions, slots, stars,
stats, aptitudes, support cards and limit breaks, Pal allocation effects,
scenario-link effects, held items, Manuals, and unique items. Actual teams may
change, but all games in that series use the snapshot. Both players receive a
DM scouting report containing the opponent's full competitive snapshot. A new
snapshot is taken for the next series. Every Finals race forces Great mood.

At a round cutoff, the current series leader advances. Only if the score is tied
does proven nonresponse override seeding. Proven nonresponse requires two valid
unanswered challenges that expire at least 30 minutes apart. If still tied, a
sole present player advances; otherwise the higher seed advances.

## Rewards and titles

Rewards are cumulative and retained after elimination:

- Qualify: 1,000 Carats and `YYYY-MM Playoff Qualifier`
- Reach Quarterfinals: +2,000 and `YYYY-MM Dark Horse`
- Reach Semifinals: +3,000 and `YYYY-MM Title Contender`
- Reach Finals: +4,000 and `YYYY-MM Championship Finalist`
- Champion: +5,000 and singular `YYYY-MM Champion`

The Champion earns 15,000 Carats in total, one Aptitude Enhancement Manual,
and one Championship on Game Profile. Finals MVU is selected in the final
report using individual wins, clutch/comeback performance, impact, successful
actions, average finish, and DPT.

## Commands and reports

- `!season`: personal dashboard
- `!season @player`: eligible League challenge
- `!season standings`: complete standings

There is no history or bracket command; the dedicated channel is the history.
It receives Days 7/14/21 updates, Day 22 awards/seeds, round results, and the Day
28 final report. Challenges remain in the normal bot-command channel.
