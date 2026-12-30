"""Character dialogue and historical-matchup encounters for PvE races.

All prose in this file is original fan-written dialogue. Card IDs keep alternate
outfits and their configured historical races independent from one another.
"""

from .stats import load_raw_trainee_cards
from .legend_matchup_content import LEGEND_ENCOUNTERS

LEGEND_LINES = {
    100101: "Both my moms are counting on me! Tokyo's a big place, but I won't get scared now!",
    100102: "The Derby! I'm so nervous... No, no! I've come all this way. Let's do this!",
    100201: "I want to be at the front from the moment the gate opens. That's where I feel most like myself.",
    100301: "Some of the best runners in the world are here? Great! I'll show 'em what the great Teio can do!",
    100302: "I'm back! My legs feel good, and everybody's here to watch. I can't wait to run!",
    100401: "Ready for a spin? Let's see if you can keep up when I really step on it!",
    100402: "A summer outing with room to open up the throttle? Sounds groovy to me!",
    100501: "A full grandstand! Let's give them a race they'll be talking about on the way home.",
    100601: "I've come a long way for this mile. I want the people back home to see me win.",
    100701: "Attention, passengers! The Golshi express has a very long trip ahead. No refunds, no timetable!",
    100801: "A packed Tokyo grandstand and the toughest rivals. Man, there couldn't be a cooler place to win!",
    100901: "I'll give them a proper performance. First place, of course. What else would I aim for?",
    101001: "Howdy! This mile is gonna be one mighty good race. Let's make the grandstand holler!",
    101101: "Please don't mistake a gentle pace for surrender. I'm here to win.",
    101102: "The year's nearly over. How fortunate we are to have one more chance to give this everything.",
    101201: "C'mon, give Hishiama a real one-on-one! No holding back just because this one's a long race!",
    101301: "The final classic tests stamina and composure alike. I intend to demonstrate both.",
    101302: "The spring Tenno Sho means a great deal to my family. I will not take a single stride for granted.",
    101401: "Amigos! The world is watching, and El has never been more ready for a championship!",
    101402: "A mile? Excellent! El will show you how quickly a champion can turn a match around!",
    101501: "A grand international stage! Naturally, it was waiting for its leading lady. Let the show begin!",
    101601: "The Derby. Strong opponents, good. There's no point if I can win easily.",
    101701: "The grand prix draws so much hope from the crowd. I intend to give them a race befitting it.",
    101801: "Don't be distracted by the crowd. Every decision we make on this course matters.",
    101802: "I have my mother's example to live up to at this Oaks. I'll do it through my own efforts.",
    101901: "Oh my gosh, this turf field is STACKED! Digi, focus! You get to race with them, not just watch!",
    101902: "So many amazing dirt runners in one race! I'll put everything into a performance worthy of them!",
    102001: "Three thousand meters, huh? Plenty of time. You won't mind if I go on ahead, right?",
    102301: "A spring Tenno Sho requires more than endurance. My strategy accounts for the pace changes at each stage.",
    102401: "Maya's ready to take off! When everyone starts moving, I'll know exactly where to go!",
    102402: "Maya's going to be so grown-up today! Watch me pick the perfect moment to make my move!",
    102601: "Objective: win the Derby. Physical condition satisfactory. Training plan complete. Ready to proceed.",
    102701: "I've trained hard for this. I want to see a race where my legs can do everything I've asked of them!",
    102801: "This is going to be a biiig sprint! Let's run hard and have a nice meal together afterwards!",
    103001: "Rice knows everyone has someone they're cheering for. I hope... I hope it's all right if Rice tries to win, too.",
    103201: "A live test over two thousand meters! Splendid. Don't hold back; the more data, the better.",
    103501: "THE DERBY! Just hearing the name makes me want to cry! C'mon, let's run the race of our lives!",
    103502: "The classics are so close! This is where we're gonna get ready for the Derby! LET'S GO!",
    103701: "I have arranged my warm-up, pace, and timing with care. I am ready for the autumn Tenno Sho.",
    103801: "Curren's got the cutest outfit, the best angle, and a whole stadium to charm. Now for first place!",
    104001: "Yeah, I know the cameras are here. Get a good shot of my running, not just my face, okay?",
    104101: "As class rep, I shall demonstrate the most efficient route to first! Maximum speed, straight ahead!",
    104501: "A long race calls for a steady pace. Take care of yourself until the final stretch, won't you?",
    104601: "Hello, Ohi! Falco's got a big dirt race for you today. Be sure to cheer extra loud!",
    105001: "You done staring? Don't judge what I can do by my size. Watch the finish.",
    105002: "Everyone's making a big deal out of the classics. I'll make my point with my legs.",
    105201: "Wow, there's so many people cheering today! I wanna run all the way to the finish with you!",
    105601: "My fortune said the road to the finish is blessed! Ah, but did I remember to face the lucky direction before the gate?",
    105602: "Charm bag: check! Lucky armor: check! Three thousand meters of auspicious running ahead!",
    105801: "I-I'm nervous... but I've run behind the best for so long. I want to see what I can do today.",
    106001: "A favorite? Me? Come on. Well, if you're cheering that loudly, I guess I can't just settle for third.",
    106101: "After all those distances, a first-class racer has finally found her stage. Watch closely!",
    103002: "Rice wants to be someone who brings happiness. Even if it's scary, Rice can't stop running toward that dream.",
    104502: "I'm grateful to have a chance at the final classic. Let's both finish safely and give it our best.",
    103901: "Ohoho! I'll smash through every obstacle like a proper battle princess! Gracefully, of course!",
    102501: "My friend is waiting somewhere ahead. I think... we can reach her together over this distance.",
    101702: "The world has gathered at our home course. Let us give them a reason to remember Japanese racing.",
    104002: "Autumn flowers by the track, cameras in the stands... forget the posing. Today I'll show them my running.",
    104801: "Okay, two thousand meters. Nails are good, legs feel good. Let's do this thing!",
    105901: "Ugh, everyone is looking. Just focus on the track. That's what I'm here for.",
    100602: "It's cold out. But on the track, it doesn't matter. I'll run as hard as I can.",
    102302: "This is our final classic. I've analyzed the distance. It's time to put those calculations into practice.",
    102201: "It's so wonderful that we get to race here! I want to experience every moment, right up to the finish.",
    102101: "This is the big one! No holding back. I'm gonna show ya what the White Lightning's made of!",
    101502: "Behold the final act of the year! The Overlord shall bring this splendid saga to its conclusion!",
    105202: "It's a race just for having fun together! Let's finish with the biggest smiles we can!",
    106901: "The Derby at last! I've written a new goal in my notebook. Run without hesitation, all the way to the finish!",
    102602: "The final classic exceeds my original distance specialty. My training is complete. I will proceed.",
    103702: "Every minute of our Derby preparation is accounted for. I shall do my best to honor it.",
    107101: "However long this race lasts, I intend to cherish every moment of it. Let us run well together.",
    103301: "I have my own reason for standing at this gate. I won't let it slip away.",
    106201: "Okay, nothing too fancy today. If I keep a nice rhythm all the way round, maybe I can do it!",
    106801: "This spring Tenno Sho is like a festival! Everyone's counting on us, so let's make it a great one!",
    106701: "My family has waited a long time for a classic victory. I'll do everything I can to make it happen.",
    107401: "Oh my, a long distance! How nice. We shall have plenty of time to enjoy the race.",
    100502: "May I have this race? Let's give the audience something a little more exciting than a waltz.",
    102002: "Today's plan? Oh, nothing special. Really. ...Why are you looking at me like that?",
    105101: "Everyone has been so kind to me. I'll do my very best to bloom in this race, too.",
    107201: "I have prepared my form and steadied my mind. Let us test our training with a fair contest!",
    106002: "I'm supposed to be the cheerleader today, but I'd like to give everyone something to cheer about, too.",
    106102: "I'll demonstrate how a first-class runner inspires the crowd. Get those cheers ready!",
    103101: "The Derby's here! I want to make Mum and my sisters proud, so I've got to get out there and run!",
    106401: "You know what? Let's forget the pressure and enjoy the race. I'm gonna get out in front and let it roll!",
    102202: "A mile this time! How exciting. I wonder how much faster we'll need to make our moves?",
    103802: "A summer sprint in Hakodate! Curren's going to make this wedding-look racewear famous!",
    103401: "All right, Oi! Let's have a proper hometown showdown. I'll give this crowd a run worth cheering for!",
    104401: "Of course I'm going to win! A real witch has to show everyone what her magic can do!",
    101002: "Rain or shine, there's always room for one more race! Ready, partner?",
    105902: "The Oaks... there are a lot of people here. But I can focus on the course, not on who's watching.",
    103601: "I've run the numbers on this one. No magic, no destiny. Just hit the right positions and win.",
    100103: "Tokyo, everyone from around the world is here! I have to give them a race that makes my moms proud!",
    100702: "Today's challenge: leave the gate on time. Or, hear me out... launch from the moon!",
    101303: "The grand prix is a wonderful opportunity to demonstrate our training. I shall do my utmost.",
    105301: "A true rival brings out your very best! Let's give this sprint everything we've got!",
    109801: "The dirt looks great, and my lucky direction is all lined up! Let's make this a happy race for everyone!",
    104602: "Ohi, are you ready for another year-end show? Falco's not leaving the dirt stage without a big smile!",
    102901: "Everyone back in Iwate's been cheering for me. I'll do my best to look like I belong on this big stage!",
}




# Obey drops her easygoing facade only after the race. A winning trainee
# may be outside the historical trio, so the fallback does not name a rival.
OBEY_PLAYER_WIN_OUTCOMES = {
    1006: [
        ("Obey Your Master", "I watched so much footage of you. And you still found a way to make all of it useless."),
        ("Oguri Cap", "I ran the way that felt right. It was a very good race."),
    ],
    1021: [
        ("Obey Your Master", "Every countermeasure I prepared for you... and you kept coming. I couldn't stop you."),
        ("Tamamo Cross", "Ya did your homework, I'll give ya that! But a race ain't decided on paper."),
    ],
    1040: [
        ("Obey Your Master", "I was careful not to underestimate the favorites. I should have watched you just as closely."),
        ("Gold City", "Great. Now you know me for something other than a picture."),
    ],
    "default": [
        ("Obey Your Master", "I thought I'd accounted for everyone. Apparently I left the most important runner out of my notes."),
    ],
}


RAID_ENCOUNTERS = {
    "dicta_striker": [
        {
            "required_char_ids": {1070},
            "dialogue": [
                ("Sirius Symboli", "Heard you're back in top form. Good. It's no fun beating someone who ain't at her best."),
                ("Dicta Striker", "Same here, Sirius. Don't give me an excuse to hold back at Hakodate!"),
            ],
            "outcomes": {
                "players_win": [
                    ("Dicta Striker", "Damn! I hit full speed and you still got past me. Heh... that's what I'm talking about!"),
                    ("Sirius Symboli", "Now that's a race worth coming all the way to Hakodate for."),
                ],
                "boss_wins": [
                    ("Dicta Striker", "There's the finish! Feels good to finally let these legs do what they can."),
                    ("Sirius Symboli", "Tch. Don't get too comfortable up there. We'll be doing this again."),
                ],
            },
        },
    ],
    "obey_your_master": [
        {
            "required_char_ids": {1006, 1021, 1040},
            "dialogue": [
                ("Obey Your Master", "Omigosh, all three of Japan's stars in one race! Can we take a picture afterward?"),
                ("Gold City", "Quit with the camera stuff. I know that look. You're here to win."),
                ("Tamamo Cross", "Oi, Ogurin! Ya kept your promise! Let's see if you've gotten any faster in a month."),
                ("Oguri Cap", "I have. I want to beat you and everyone else here, Tama."),
                ("Obey Your Master", "Oooh, serious faces! I'd better try to keep up, huh?"),
            ],
            "outcomes": {
                "players_win": OBEY_PLAYER_WIN_OUTCOMES,
                "boss_wins": [
                    ("Obey Your Master", "I knew what I was coming here to do. Even so, there were a few moments I thought I might not get through."),
                    ("Tamamo Cross", "All that smilin', and ya were plannin' THAT?! Fine. Next time I know what I'm up against."),
                    ("Oguri Cap", "I didn't reach either of you. I need to become stronger."),
                    ("Gold City", "Well, at least now we know what was behind that smile. I'm not forgetting it."),
                ],
            },
        },
        {
            "required_char_ids": {1006, 1021},
            "dialogue": [
                ("Tamamo Cross", "Ogurin! Four weeks since that Tenno Sho. Ya gonna make me work harder today?"),
                ("Oguri Cap", "Yes. I have been waiting a long time for this race."),
                ("Obey Your Master", "Aww, you two are so intense! Hope there's room up front for a visitor!"),
            ],
            "outcomes": {
                "players_win": OBEY_PLAYER_WIN_OUTCOMES,
                "boss_wins": [
                    ("Obey Your Master", "You were both exactly as strong as I expected. I'm grateful that I got to race you."),
                    ("Tamamo Cross", "Jeez, you're serious all of a sudden. Don't think we'll be caught off guard again!"),
                    ("Oguri Cap", "I won't. I want another race against both of you."),
                ],
            },
        },
        {
            "required_char_ids": {1006, 1040},
            "dialogue": [
                ("Obey Your Master", "Eee, Gold City! Oguri Cap! I can't believe I get to race with you two!"),
                ("Gold City", "You're making a whole show of it. Just run, okay?"),
                ("Oguri Cap", "I think she's looking forward to the race. I am too."),
            ],
            "outcomes": {
                "players_win": OBEY_PLAYER_WIN_OUTCOMES,
                "boss_wins": [
                    ("Obey Your Master", "It took a long time to prepare for this course. I'm glad I got what I came for."),
                    ("Gold City", "So much for just a tourist. Next time I'm watching you, not the cameras."),
                    ("Oguri Cap", "She had a gear I couldn't reach. I want to find it."),
                ],
            },
        },
        {
            "required_char_ids": {1021, 1040},
            "dialogue": [
                ("Obey Your Master", "Wow, Japan's beautiful model AND the White Lightning! How lucky am I?"),
                ("Gold City", "Do yourself a favor and pay attention to how we run."),
                ("Tamamo Cross", "Yeah! Ya came here for the race, didn't ya? Then get ready."),
            ],
            "outcomes": {
                "players_win": OBEY_PLAYER_WIN_OUTCOMES,
                "boss_wins": [
                    ("Obey Your Master", "I took every precaution against that final charge. I barely had enough left to make it work."),
                    ("Tamamo Cross", "Huh. Ya really did come prepared. I'll find a way past that next time."),
                    ("Gold City", "Don't expect that little act to fool anyone at the rematch."),
                ],
            },
        },
        {
            "required_char_ids": {1006},
            "dialogue": [
                ("Obey Your Master", "Hey, Oguri! You're the big star everyone's talking about, right? Let's have fun out there!"),
                ("Oguri Cap", "Yes. But I'm going to run to win, not just for fun."),
            ],
            "outcomes": {
                "players_win": OBEY_PLAYER_WIN_OUTCOMES,
                "boss_wins": [
                    ("Obey Your Master", "Your instinct to race is something no amount of footage quite captures. This was a hard-earned win."),
                    ("Oguri Cap", "I couldn't catch you. I'm frustrated... I want to race you again."),
                ],
            },
        },
        {
            "required_char_ids": {1021},
            "dialogue": [
                ("Obey Your Master", "You're White Lightning, right? Your videos are amazing! Think I can keep up?"),
                ("Tamamo Cross", "Ya'll find out soon enough. I'm not slowin' down for anybody."),
            ],
            "outcomes": {
                "players_win": OBEY_PLAYER_WIN_OUTCOMES,
                "boss_wins": [
                    ("Obey Your Master", "You were the hardest part of my plan. Thank you for giving me the race I came here for."),
                    ("Tamamo Cross", "Huh, fancy words now. Just wait for our next race, ya hear?"),
                ],
            },
        },
        {
            "required_char_ids": {1040},
            "dialogue": [
                ("Obey Your Master", "Gold City! You're even prettier in person! Can I get a selfie?"),
                ("Gold City", "No. And if you're here to race, look me in the eye instead of at the camera."),
                ("Obey Your Master", "Ahaha! Sorry, sorry. See you at the starting gate!"),
            ],
            "outcomes": {
                "players_win": OBEY_PLAYER_WIN_OUTCOMES,
                "boss_wins": [
                    ("Obey Your Master", "You weren't fooled for a moment, were you? I'm impressed."),
                    ("Gold City", "I should've spent less time worrying about that smile and more time watching your feet."),
                ],
            },
        },
    ],
}




def legend_line(legend):
    return LEGEND_LINES.get(
        int(legend.get("card_id", 0)),
        "This race matters to me. If you want the finish, run with everything you have.",
    )


def legend_encounter(legend, challenger_card_id):
    card = load_raw_trainee_cards().get(int(challenger_card_id), {})
    challenger_char_id = int(card.get("char_id", card.get("chara_id", 0)) or 0)
    encounter = LEGEND_ENCOUNTERS.get(int(legend.get("card_id", 0)), {}).get(
        challenger_char_id
    )
    if encounter is None:
        return None
    return {
        **encounter,
        "challenger_char_id": challenger_char_id,
    }


def raid_encounter(boss, participant_card_ids):
    participant_char_ids = {
        int(card.get("char_id", card.get("chara_id", 0)) or 0)
        for card_id in participant_card_ids
        if (card := load_raw_trainee_cards().get(int(card_id), {}))
    }
    matching = [
        encounter
        for encounter in RAID_ENCOUNTERS.get(str(boss.get("boss_id")), [])
        if set(encounter["required_char_ids"]).issubset(participant_char_ids)
    ]
    if not matching:
        return None
    return max(matching, key=lambda encounter: len(encounter["required_char_ids"]))


def raid_result_dialogue(
    boss,
    players_won,
    encounter=None,
    winning_trainee_card_id=None,
):
    if players_won and boss.get("reveal_defeat_dialogue"):
        return [
            (str(speaker), str(line))
            for speaker, line in boss["reveal_defeat_dialogue"]
        ]
    if encounter and encounter.get("outcomes"):
        key = "players_win" if players_won else "boss_wins"
        outcome = encounter["outcomes"].get(key, [])
        if isinstance(outcome, dict):
            card = load_raw_trainee_cards().get(
                int(winning_trainee_card_id or 0),
                {},
            )
            winning_char_id = int(
                card.get("char_id", card.get("chara_id", 0)) or 0
            )
            outcome = outcome.get(
                winning_char_id,
                outcome.get("default", []),
            )
        return list(outcome)
    dialogue = boss.get("dialogue", {})
    key = "defeat" if players_won else "victory"
    fallback_key = "defeat_line" if players_won else "victory_line"
    line = str(dialogue.get(key) or boss.get(fallback_key) or "").strip()
    if not line:
        line = (
            "You earned this victory. I will be waiting for the next race."
            if players_won
            else "This finish is mine. Return when your team is ready."
        )
    return [
        (
            str(
                boss.get("dialogue_name")
                or boss.get("display_name")
                or "Raid Boss"
            ),
            line,
        )
    ]
