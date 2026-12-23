from hyprposture.praise import Streak, praise


def feed(streak, state, seconds, start, every=600, step=0.2):
    t, praised = start, []
    for _ in range(round(seconds / step)):
        t += step
        reached = streak.update(state, t, every)
        if reached:
            praised.append(reached)
    return t, praised


def test_praises_once_at_each_multiple_of_the_interval():
    streak = Streak()
    _, praised = feed(streak, "good", 1250, 0)
    assert praised == [600, 1200]


def test_a_slouch_starts_the_streak_again():
    streak = Streak()
    t, praised = feed(streak, "good", 500, 0)
    t, _ = feed(streak, "slouching", 10, t)
    t, praised = feed(streak, "good", 550, t)
    assert praised == []
    _, praised = feed(streak, "good", 100, t)
    assert praised == [600]


def test_being_away_or_paused_neither_counts_nor_ends_the_streak():
    streak = Streak()
    t, _ = feed(streak, "good", 400, 0)
    t, praised = feed(streak, "away", 900, t)
    assert praised == []
    t, _ = feed(streak, "paused", 10, t + 3600)  # and a long gap, e.g. suspend
    _, praised = feed(streak, "good", 250, t)
    assert praised == [600]


def test_zero_turns_praise_off_and_a_new_interval_applies_at_once():
    streak = Streak()
    t, praised = feed(streak, "good", 1000, 0, every=0)
    assert praised == []
    _, praised = feed(streak, "good", 300, t, every=1200)
    assert praised == [1200]


def test_wording():
    assert praise(1800) == "30 min of good posture without a slouch. Nice work!"
    assert praise(5400) == "1 h 30 min of good posture without a slouch. Nice work!"
