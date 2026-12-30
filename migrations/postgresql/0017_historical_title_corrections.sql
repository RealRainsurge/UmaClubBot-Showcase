-- Correct previously issued Legend title text after historical matchup fixes.

UPDATE player_titles
SET unlock_requirement =
    'Defeat Special Week''s 1999 Tenno Sho (Autumn) Legend using Seiun Sky, King Halo, Tsurumaru Tsuyoshi, Mejiro Bright, or Stay Gold.'
WHERE title_key = 'the_autumn_crown_for_japan';

DELETE FROM player_titles AS intermediate
USING player_titles AS legacy
WHERE intermediate.user_id = legacy.user_id
  AND intermediate.title_key = 'a_ticket_past_the_supporting_cast'
  AND legacy.title_key = 'the_supporting_star_takes_center_stage';

DELETE FROM player_titles AS legacy
USING player_titles AS corrected
WHERE legacy.user_id = corrected.user_id
  AND legacy.title_key IN (
      'the_supporting_star_takes_center_stage',
      'a_ticket_past_the_supporting_cast'
  )
  AND corrected.title_key = 'a_ticket_past_the_support_cast';

UPDATE player_titles
SET
    title_key = 'a_ticket_past_the_support_cast',
    display_name = 'A Ticket Past the Support Cast',
    image_filename = 'A Ticket Past the Support Cast.png',
    unlock_requirement =
        'Defeat Nice Nature''s 1994 Takamatsunomiya Hai Legend using Winning Ticket.'
WHERE title_key IN (
    'the_supporting_star_takes_center_stage',
    'a_ticket_past_the_supporting_cast'
);

UPDATE equipped_titles
SET title_key = 'a_ticket_past_the_support_cast'
WHERE title_key IN (
    'the_supporting_star_takes_center_stage',
    'a_ticket_past_the_supporting_cast'
);
