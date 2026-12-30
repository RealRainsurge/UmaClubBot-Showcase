"""Outcome dialogue for Daily Legend Races.

Normal results are keyed by trainee card so alternate outfits and historical
races can have different lines. Historical encounters override those normal
results with a line written for that exact pairing.
"""

from .stats import load_raw_trainee_cards
from .legend_matchup_content import LEGEND_ENCOUNTER_RESULT_LINES


def _result(legend_wins, legend_loses):
    return {
        "legend_wins": legend_wins,
        "legend_loses": legend_loses,
    }


LEGEND_RESULT_LINES = {
    100101: _result(
        "I did it! I wish I could show both my moms this finish!",
        "Ah, I couldn't quite catch you! But I'll keep trying. I don't want to let anyone down.",
    ),
    100102: _result(
        "It's really mine? The Derby...! I can't wait to tell my moms!",
        "I wanted that one so badly. Congratulations! Next time I'll be the one celebrating.",
    ),
    100201: _result(
        "The first corner, the backstretch, the finish... I could see it all.",
        "You caught me. I think I can run a little farther out in front next time.",
    ),
    100301: _result(
        "Woohoo! I beat the world's best! I bet the prez would be proud of me.",
        "Aw, seriously? I was sure I'd win that! Okay, one more race. I can do better!",
    ),
    100302: _result(
        "I really did it...! All that waiting, all that training. I finally get to run like this again!",
        "I made it back to the finish. Next time, I'll make it back to first. That's a promise!",
    ),
    100401: _result(
        "Boy, that was a blast! Nothing beats a good, fast run with company.",
        "Well, look at you! You've got some serious horsepower. We'll have to go for another spin.",
    ),
    100402: _result(
        "Woo! Now that's how you spend a summer afternoon. Let's cool down together.",
        "My, you really breezed past me! I'll have to take you on another spin someday.",
    ),
    100501: _result(
        "There it is! That look on everyone's faces. Thank you for making the show so exciting.",
        "You stole the show, beautifully. Take your bow. You've earned it.",
    ),
    100601: _result(
        "I won. I'm glad. Is it all right to eat now?",
        "You ran well. I want to race you again after I've had something to eat.",
    ),
    100701: _result(
        "All aboard! We have arrived at First Place Station. Remind me to build it a platform.",
        "Hold everything! Who gave you permission to overtake the express?",
    ),
    100801: _result(
        "Did you see that last stretch? That was awesome! ...Ahem. Just like I planned.",
        "Damn, what a run. Don't get cocky, though. I'm getting you next time.",
    ),
    100901: _result(
        "First! All that work paid off exactly the way it should.",
        "Second?! No, I'm not satisfied. I'll be training first thing tomorrow!",
    ),
    101001: _result(
        "Yeehaw! That was a world-class finish! Who's ready for a victory hug?",
        "Wowee, you got me fair and square! C'mere, you earned yourself a big ol' hug!",
    ),
    101101: _result(
        "That was a lovely race. I'm especially glad I didn't have to concede it.",
        "Oh... very well. I won't forget the feeling of chasing you down that stretch.",
    ),
    101102: _result(
        "I held on through the final stretch. What a wonderful way to end the year.",
        "Congratulations. I must admit, I'm already thinking of how to beat you next year.",
    ),
    101201: _result(
        "Now that was a fight! Good job hanging in there. You really made me work for it!",
        "Hah! You got me! That was some guts you showed out there. Let's do it again.",
    ),
    101301: _result(
        "A victory worthy of the effort we put in. I may allow myself a small celebration.",
        "A fine run. I must revise my pacing and approach before we compete again.",
    ),
    101302: _result(
        "We did it. To win the spring Tenno Sho once more... I am deeply grateful.",
        "How frustrating... I worked so hard for the shield. Please don't think I will give up on it.",
    ),
    101401: _result(
        "That is how El does it! A Japan Cup victory calls for a world-sized celebration!",
        "Qué carrera! You beat El this time. But the world's strongest title isn't yours to keep just yet!",
    ),
    101402: _result(
        "¡Victoria! These wings don't need a long runway to carry El to first!",
        "Oof! A clean takedown at the finish. El demands another round!",
    ),
    101501: _result(
        "Magnificent! The world has witnessed its Overlord! ...Ah, what a fortunate audience!",
        "A plot twist! To wrest the spotlight from me so convincingly... I must applaud.",
    ),
    101601: _result(
        "That's it? I thought someone would push me a little harder.",
        "You were strong. Good. Now I've got a reason to run even faster.",
    ),
    101701: _result(
        "A champion's duty does not end at the finish. I hope this result gives others courage.",
        "Well run. There is always something a leader can learn, even in defeat.",
    ),
    101801: _result(
        "Good. Our preparation paid off. I'll reflect on what can be improved all the same.",
        "Your timing was better. I'll review the race as soon as we've finished cooling down.",
    ),
    101802: _result(
        "I won the Oaks...! Mother, I hope I gave you something to be proud of.",
        "I won't excuse a defeat by talking about family. Your race deserves its due.",
    ),
    101901: _result(
        "Wait, I actually won?! Against THAT lineup?! I need a moment... and maybe a commemorative photo.",
        "You were INCREDIBLE! Ah, right, I lost. I should study that finish instead of just fangirling!",
    ),
    102001: _result(
        "Ahh, nice and peaceful up front. It got a little noisy behind me, though.",
        "Wow, you figured out exactly when to catch me. Guess I'll need a new trick.",
    ),
    102301: _result(
        "The training data held up over 3,200 meters. Excellent. Now to review where I expended too much energy.",
        "Your acceleration was outside my estimate. Rather than dismiss that, I'll account for it next time.",
    ),
    102401: _result(
        "Yay! Maya found the perfect opening! Did you see me fly?",
        "Huh? How'd you get there? Maya wants to try that race again!",
    ),
    102402: _result(
        "Maya got it right! That finish was pretty mature and cool, don't you think?",
        "Aww! I had it all figured out until you rushed past. Let's go again!",
    ),
    102601: _result(
        "Derby objective achieved. ...This sensation is pleasant. I am glad our training succeeded.",
        "Objective incomplete. I'll review the final phase and return with a revised plan.",
    ),
    102701: _result(
        "Wow, it really worked! I can't wait to tell everyone at home!",
        "Great effort out there! I need to work on my last spurt. Back to the gym, then!",
    ),
    102801: _result(
        "That was a big, big finish! Come on, everyone's invited to celebrate!",
        "Wow, what a speedy run! I'm a little sad I lost, but I'm still making enough food for us both.",
    ),
    103001: _result(
        "Rice won...! Could this make someone happy, too?",
        "You were really strong. Rice will work harder. Maybe next time someone will cheer for Rice, too.",
    ),
    103201: _result(
        "Excellent results. Particularly that final phase... Oh, yes, the victory was agreeable, too.",
        "Fascinating! Your pace broke my predicted curve. We absolutely must repeat this experiment.",
    ),
    103501: _result(
        "I WON THE DERBY! Aaah, I'm crying again! Thank you, everybody!",
        "Congratulations! You ran a great Derby! I'm crying 'cause I wanted it so much, but I'm happy for you!",
    ),
    103701: _result(
        "The final spurt began at precisely the intended moment. I am pleased we executed the plan.",
        "That change of pace was unexpected. I... will need to allocate more time to reviewing it.",
    ),
    103801: _result(
        "Ehehe, did you get that finish on camera? Curren wants everyone to see it!",
        "Oh! You won? You're pretty cute when you try that hard. Curren will definitely get you next time.",
    ),
    104001: _result(
        "There. That's the part I wanted you to see. I'm pretty proud of it, honestly.",
        "You beat me fair and square. I'll do better. No need to make excuses.",
    ),
    104101: _result(
        "An exemplary sprint! I look forward to demonstrating the same technique again!",
        "Incredible! I must increase my Bakushin! That is clearly the only explanation!",
    ),
    104501: _result(
        "Oh, we made it! Everyone did such a good job. Now let's take a nice break.",
        "You were wonderful. I was trying so hard to catch you! Please let me know when you'd like a rematch.",
    ),
    104601: _result(
        "I did it! Thank you, Ohi! See you at the winning concert!",
        "Aww, I wanted center stage! But your fans must be so happy. Let's give them another great show!",
    ),
    105001: _result(
        "There. Told you I could do it. ...I'm heading out.",
        "Tch. You made your move before I could. Next time won't be the same.",
    ),
    105201: _result(
        "I WON?! Yay! Did everybody see? I really want to run with you again!",
        "You were so fast! I'm gonna practice more so I can keep up next time!",
    ),
    105601: _result(
        "The omen was right! Thank you, lucky charms! And, um, thank my legs too!",
        "A defeat! Which charm did I forget? I must consult the fortune again at once!",
    ),
    105602: _result(
        "A blessed finish! All that armor really did pay off... along with quite a lot of running!",
        "My full set of protections couldn't predict your speed! Your fortune must be extraordinary.",
    ),
    105801: _result(
        "I... I won?! I finally did it! Oh, I should stop crying. Sorry, I'm just so happy!",
        "I'm sorry... I couldn't quite make it. But I didn't give up. I'll try again, I promise.",
    ),
    106001: _result(
        "Wait, FIRST? Seriously? I don't have a speech ready or anything...!",
        "Well, there's that familiar feeling again. Hey, you ran great. I'll give it another shot.",
    ),
    106101: _result(
        "Ohoho! I told you! A first-class victory, no matter what anyone expected of me!",
        "Don't you dare lower your expectations of me! A first-class racer will return stronger.",
    ),
    103002: _result(
        "I did it...! Rice didn't run away from the challenge this time.",
        "Rice couldn't reach you. But I don't want to be afraid of trying again.",
    ),
    104502: _result(
        "What a relief! I'm so glad we got this opportunity. You ran beautifully, too.",
        "You managed that long race so well. Don't forget to rest those tired legs afterwards.",
    ),
    103901: _result(
        "I did it! Ah, was my victory pose properly elegant? I might have jumped a little too hard.",
        "My happy ending isn't over yet! A true princess gets up and trains even harder!",
    ),
    102501: _result(
        "I saw her for a little while... just beyond the finish. I am glad I could run that far.",
        "You were already there when I arrived. ...I shall follow the trail a little farther next time.",
    ),
    101702: _result(
        "An international victory. One more step toward opening the way for others.",
        "You have done superbly. Our responsibility now is to carry this standard forward.",
    ),
    104002: _result(
        "That's one finish I'd actually like a picture of. My legs earned it.",
        "Nice run. Even if I'm not thrilled with the result, I can't pretend you didn't earn it.",
    ),
    104801: _result(
        "Wait, that was a really fast time, right? Nice! Guess all that training actually worked.",
        "Dang, you were fast. Guess I'll need to figure out what you did, then.",
    ),
    105901: _result(
        "I... did it. I didn't think the cheers would feel this nice.",
        "That was a good race. I know what I have to work on. Please don't make a fuss about me.",
    ),
    100602: _result(
        "Everyone is cheering. I can hear them all the way from here. I'm glad I came.",
        "I wanted to win for them. I'll thank them for coming, and try again.",
    ),
    102302: _result(
        "The stamina work made the difference. I'm delighted the actual race confirmed my hypothesis.",
        "The theory wasn't enough today. I'll need to revisit the part where you made your move.",
    ),
    102201: _result(
        "What a wonderful memory! I'd love to celebrate with everyone who made it possible.",
        "You showed me a whole new side of racing. I hope I can learn from that finishing move!",
    ),
    102101: _result(
        "See that?! Ya don't need to be big to run big! That's my Tenno Sho!",
        "Aw, ya got me! That was one heck of a run. Don't think I'm lettin' ya have the next one!",
    ),
    101502: _result(
        "What a finale! Even I must admit that such a narrow path to glory made the drama all the richer.",
        "You have upstaged me! The audience may be forgiven for applauding you this once.",
    ),
    105202: _result(
        "I won? Really? Yaaay! I finally get to tell everybody I won a race!",
        "That was so much fun! I'm glad we got to run together again. Can we do it another time?",
    ),
    106901: _result(
        "I did it! I should write down exactly how this feels before I forget!",
        "You were wonderful! I want to put what I learned today in my notebook and practice again.",
    ),
    102602: _result(
        "Triple Crown objective achieved. The endurance program was successful. ...I am very happy.",
        "The Triple Crown was not achieved. ...I need a moment. After that, I will resume training.",
    ),
    103702: _result(
        "Everything went according to plan. Perhaps I can prepare a special cake to celebrate.",
        "I was not prepared for that move. I will adjust the schedule accordingly.",
    ),
    107101: _result(
        "A fleeting moment, yet one I shall remember for as long as I live. Thank you.",
        "You raced beautifully. I do not regret a single stride I was fortunate enough to take.",
    ),
    103301: _result(
        "I did what I came to do. ...That's enough for now.",
        "I couldn't keep my promise today. I'll run again until I can.",
    ),
    106201: _result(
        "Whoa, first place! I guess an ordinary girl can have an extraordinary run after all!",
        "Oops, not quite! I kept up pretty well, though. Maybe I should practice that last spurt again.",
    ),
    106801: _result(
        "Thank you, everyone! I could hear your cheering right through that last stretch!",
        "Phew, you were amazing! I'll work harder so we can have another race that exciting.",
    ),
    106701: _result(
        "I did it. Our family's dream wasn't out of reach after all!",
        "Not today... but this setback can't decide my future. I'll keep trying.",
    ),
    107401: _result(
        "Oh! I've reached the finish already? And in first! How very lovely.",
        "My, you were quick. I'll keep at my own pace until I can stay alongside you.",
    ),
    100502: _result(
        "A splendid finish! I hope you'll save me another dance on the track.",
        "You've won this dance, my friend. Next time, I'll try to follow your steps a little better.",
    ),
    102002: _result(
        "Hehe. Not bad for someone who looked half-asleep before the gate opened.",
        "Oops. You saw through that one. Fine, fine, I'll actually work on my next plan.",
    ),
    105101: _result(
        "I won...? Oh, thank you! I hope I can make everyone who's helped me smile.",
        "Congratulations! I still have a lot to learn. I'll keep taking little steps forward.",
    ),
    107201: _result(
        "My training has borne fruit! I shall return to my grandparents with good news.",
        "A worthy opponent. I must reflect on my form and refine my technique before we meet again.",
    ),
    106002: _result(
        "Hold on, you're all cheering for me? Wow... That's actually pretty nice.",
        "Heh, guess I'll have to cheer for the winner instead. Seriously, though. Great run.",
    ),
    106102: _result(
        "A splendid achievement! Everyone, your cheering was worthy of the King!",
        "I won't let those cheers go to waste. The King will train until she deserves them!",
    ),
    103101: _result(
        "We did it! I can't wait to see their faces when I get home!",
        "Aw, you caught me! I gave it a good shot, though. I'll make the most of my next chance.",
    ),
    106401: _result(
        "Ahh, that was so freeing! I could actually hear everyone cheering at the finish!",
        "You managed to reel me in! Nice work. I'll see if I can get a little farther away next time.",
    ),
    102202: _result(
        "That was lovely! It felt like the whole race flew by in an instant.",
        "Oh! Your move was so quick I hardly had time to react. I'd love to have another go.",
    ),
    103802: _result(
        "Smile! Today's winning photo is going straight on Umastagram.",
        "You beat Curren to the best photo spot. Guess I'll have to work on an even cuter finish.",
    ),
    103401: _result(
        "Now THAT's a race! Hear that, Oi? I ain't done yet!",
        "Ha! You got some nerve beating me on my home track. Fair's fair, though. Next one's mine!",
    ),
    104401: _result(
        "See?! That was MY victory spell! Now everyone has to believe me!",
        "H-Hey! No fair! My spell was supposed to work! I'll make an even stronger one next time!",
    ),
    101002: _result(
        "Yeehaw! A little mud never bothered Taiki. That was one mighty fine run!",
        "You flew right past me! How about a great big hug and another race?",
    ),
    105902: _result(
        "I had a really good run. ...Thanks for racing me. I mean it.",
        "You beat me. That last stretch was impressive. I'd like to try again, somewhere quieter.",
    ),
    103601: _result(
        "That's the result the numbers called for. Now I've got a more difficult target to solve.",
        "Tch. Where'd the model go wrong? Show me that last section again.",
    ),
    100103: _result(
        "I did it! I raced the world's best and won here in Japan! Thank you for cheering!",
        "I'm disappointed. But wow, you were amazing! I'll train until I can take on the world again.",
    ),
    100702: _result(
        "The gate, the track, the finish! Gold Ship cleared all three. Truly a scientific breakthrough!",
        "Fifteen different plans, and somehow you won. Next time I'm bringing plan sixteen.",
    ),
    101303: _result(
        "A successful grand prix! A celebratory slice of cake would be... quite permissible, surely.",
        "An excellent performance. I am disappointed, but I must acknowledge the strength you demonstrated.",
    ),
    105301: _result(
        "YES! That's what happens when two racers put their whole hearts into a competition!",
        "What a terrific finish! That's the kind of rival I've been looking for. We need a rematch!",
    ),
    109801: _result(
        "Lucky preparation and a strong run! Rickey's happy we could give everyone a reason to smile!",
        "You ran beautifully! I'll go over my feng shui preparations and see what I can improve.",
    ),
    104602: _result(
        "A second year on top! Thank you for believing in me, everyone. Let's celebrate at the concert!",
        "It's a shame I won't be in the center for the encore, but I'll still make sure everyone enjoys the show!",
    ),
    101902: _result(
        "I won a dirt G1... with such an incredible field! My heart is not prepared for this!",
        "That finishing kick was a thing of beauty! If it's okay, can I ask how you trained for it?",
    ),
    102901: _result(
        "I won! Gosh, wait till I tell everyone back home!",
        "You were amazin'! Reckon I've still got some work to do before I'm a real city racer.",
    ),
    103502: _result(
        "YES! One huge step closer! I can't wait for the next race!",
        "Ahhh, I thought I had it! That's okay. I'm gonna give even more at the classics!",
    ),
    105002: _result(
        "I got past them. That's what matters. Don't turn it into a big thing.",
        "You got there first. Fine. I'll remember where I went wrong.",
    ),
}


# Values are (speaker, line). These override the normal line only for the exact
# configured matchup which triggered the pre-race encounter.


def legend_result_dialogue(legend, challenger_card_id, challenger_won):
    card = load_raw_trainee_cards().get(int(challenger_card_id), {})
    challenger_char_id = int(card.get("char_id", card.get("chara_id", 0)) or 0)
    card_id = int(legend.get("card_id", 0))
    encounter_result = LEGEND_ENCOUNTER_RESULT_LINES.get(
        (card_id, challenger_char_id)
    )
    if encounter_result:
        key = "challenger_wins" if challenger_won else "legend_wins"
        return [encounter_result[key]]
    result = LEGEND_RESULT_LINES.get(card_id)
    if result is None:
        fallback = (
            "You were stronger at the finish. I will remember that race."
            if challenger_won
            else "I reached the finish first. Return when you are ready to race again."
        )
        return [(str(legend.get("display_name") or "Daily Legend"), fallback)]
    key = "legend_loses" if challenger_won else "legend_wins"
    return [(str(legend.get("display_name") or "Daily Legend"), result[key])]
