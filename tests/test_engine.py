"""Тестове за deck.py и engine.py. Без Django."""
import random
from collections import Counter

import pytest

from game import engine as engine_mod
from game.deck import COLORS, DRAW2, NUMBER, REVERSE, SKIP, WILD, WILD4, Card, Deck, build_deck
from game.engine import (
    PHASE_GAME_OVER,
    PHASE_PLAYING,
    PHASE_ROUND_OVER,
    Game,
    GameError,
    Rules,
)

# ---------------------------------------------------------------- помощни

COLOR_CODES = {"r": "red", "y": "yellow", "g": "green", "b": "blue"}
_next_id = [1000]


def card(spec: str) -> Card:
    """'r5' -> червено 5, 'gS' -> зелено Пропусни, 'bR' -> синьо Обърни,
    'y+2' -> жълто +2, 'W' -> Смяна на цвят, 'W4' -> +4."""
    _next_id[0] += 1
    cid = _next_id[0]
    if spec == "W":
        return Card(cid, WILD)
    if spec == "W4":
        return Card(cid, WILD4)
    color = COLOR_CODES[spec[0]]
    rest = spec[1:]
    if rest == "S":
        return Card(cid, SKIP, color)
    if rest == "R":
        return Card(cid, REVERSE, color)
    if rest == "+2":
        return Card(cid, DRAW2, color)
    return Card(cid, NUMBER, color, int(rest))


def make_game(n=2, rules=None, seed=1) -> Game:
    game = Game([(f"p{i}", f"Играч{i}") for i in range(n)], rules or Rules(), random.Random(seed))
    game.start_round()
    game.pop_events()
    return game


def setup(game: Game, hands, top: str, color=None, current=0, draw=None, direction=1):
    """Подрежда масата ръчно. hands: списък от списъци със спецификации на карти."""
    for player, specs in zip(game.players, hands):
        player.hand = [card(s) for s in specs]
        player.called_uno = False
    top_card = card(top)
    game.deck.discard = [top_card]
    # draw() взима от края, затова обръщаме: първата карта в списъка се тегли първа
    if draw is None:
        draw = ["g8"] * 30
    game.deck.draw_pile = list(reversed([card(s) for s in draw]))
    game.color = color if color is not None else top_card.color
    game.current = current
    game.direction = direction
    game.pending_draw = 0
    game.pending_kind = None
    game.drawn_card_id = None
    game.vulnerable_id = None
    game.phase = PHASE_PLAYING
    game.pop_events()
    return game


def hand_of(game, idx):
    return game.players[idx].hand


def find(game, idx, spec_kind=None, value=None, color=None):
    for c in hand_of(game, idx):
        if (spec_kind is None or c.kind == spec_kind) and (value is None or c.value == value) and (
            color is None or c.color == color
        ):
            return c
    raise AssertionError("няма такава карта")


def play(game, idx, i_card, **kw):
    """Изиграва i_card-тата карта от ръката на играч idx."""
    c = hand_of(game, idx)[i_card]
    game.play_card(game.players[idx].id, c.id, **kw)
    return c


def pid(i):
    return f"p{i}"


# ---------------------------------------------------------------- тесте


def test_deck_has_108_cards_with_right_composition():
    cards = build_deck()
    assert len(cards) == 108
    assert len({c.id for c in cards}) == 108
    kinds = Counter(c.kind for c in cards)
    assert kinds[NUMBER] == 76
    assert kinds[SKIP] == kinds[REVERSE] == kinds[DRAW2] == 8
    assert kinds[WILD] == kinds[WILD4] == 4
    for color in COLORS:
        numbers = Counter(c.value for c in cards if c.color == color and c.kind == NUMBER)
        assert numbers[0] == 1
        assert all(numbers[v] == 2 for v in range(1, 10))
        for kind in (SKIP, REVERSE, DRAW2):
            assert sum(1 for c in cards if c.color == color and c.kind == kind) == 2


def test_card_points():
    assert card("r7").points == 7
    assert card("r0").points == 0
    assert card("gS").points == 20
    assert card("bR").points == 20
    assert card("y+2").points == 20
    assert card("W").points == 50
    assert card("W4").points == 50


def test_deck_shuffle_is_seeded():
    a = Deck(random.Random(5))
    b = Deck(random.Random(5))
    assert [c.id for c in a.draw_pile] == [c.id for c in b.draw_pile]


def test_deck_recycles_discard_except_top():
    deck = Deck(random.Random(1), cards=[])
    deck.discard = [card("r1"), card("r2"), card("r3")]
    top = deck.discard[-1]
    drawn, recycled = deck.draw(2)
    assert recycled
    assert len(drawn) == 2
    assert deck.discard == [top]
    assert len(deck.draw_pile) == 0


def test_deck_draw_when_everything_empty():
    deck = Deck(random.Random(1), cards=[])
    deck.discard = [card("r1")]
    drawn, _ = deck.draw(3)
    assert drawn == []


# ---------------------------------------------------------------- раздаване


def test_start_deals_seven_and_flips():
    game = make_game(4)
    assert all(len(p.hand) == 7 for p in game.players)
    assert game.top is not None and game.top.kind != WILD4
    total = sum(len(p.hand) for p in game.players) + len(game.deck.draw_pile) + len(game.deck.discard)
    assert total == 108
    assert game.phase == PHASE_PLAYING


def _force_first_card(monkeypatch, n, kinds):
    """Подрежда тестето така, че първите обърнати карти да са от дадените видове."""

    class RiggedDeck(Deck):
        def __init__(self, rng=None, cards=None):
            super().__init__(rng, cards)
            if cards is not None:
                return
            pile = self.draw_pile
            dealt = n * 7
            chosen = []
            for kind in kinds:
                c = next(c for c in pile if c.kind == kind and c not in chosen)
                chosen.append(c)
            for c in chosen:
                pile.remove(c)
            # картите се теглят от края: след раздаването следват chosen[0], chosen[1]...
            for c in chosen:
                pile.insert(len(pile) - dealt, c)
                dealt += 1

        def shuffle(self):
            # не разбъркваме при връщане на +4, за да е предвидимо
            if getattr(self, "_shuffled_once", False):
                return
            self._shuffled_once = True
            super().shuffle()

    monkeypatch.setattr(engine_mod, "Deck", RiggedDeck)


def test_first_card_wild4_is_returned(monkeypatch):
    _force_first_card(monkeypatch, 2, [WILD4, NUMBER])
    game = Game([("a", "A"), ("b", "B")], rng=random.Random(3))
    game.start_round()
    assert game.top.kind == NUMBER
    assert len(game.deck.discard) == 1
    total = sum(len(p.hand) for p in game.players) + len(game.deck.draw_pile) + 1
    assert total == 108


def test_first_card_skip_skips_first_player(monkeypatch):
    _force_first_card(monkeypatch, 3, [SKIP])
    game = Game([("a", "A"), ("b", "B"), ("c", "C")], rng=random.Random(3))
    game.start_round()
    assert game.current_player.id == "b"


def test_first_card_reverse(monkeypatch):
    _force_first_card(monkeypatch, 3, [REVERSE])
    game = Game([("a", "A"), ("b", "B"), ("c", "C")], rng=random.Random(3))
    game.start_round()
    assert game.direction == -1
    assert game.current_player.id == "c"  # раздаващият започва в обратна посока


def test_first_card_draw2(monkeypatch):
    _force_first_card(monkeypatch, 3, [DRAW2])
    game = Game([("a", "A"), ("b", "B"), ("c", "C")], rng=random.Random(3))
    game.start_round()
    assert len(game.player("a").hand) == 9
    assert game.current_player.id == "b"


def test_first_card_wild_lets_first_player_play_anything(monkeypatch):
    _force_first_card(monkeypatch, 2, [WILD])
    game = Game([("a", "A"), ("b", "B")], rng=random.Random(3))
    game.start_round()
    assert game.color is None
    a = game.player("a")
    assert len(game.playable_ids("a")) == len(a.hand)


# ---------------------------------------------------------------- съвпадения


def test_match_by_color_number_and_symbol():
    game = setup(make_game(), [["r1", "g5", "bS", "y9"], ["r2"]], top="b5")
    p = game.players[0]
    playable = set(game.playable_ids("p0"))
    by_spec = {(c.color, c.kind, c.value): c.id for c in p.hand}
    assert by_spec[("green", NUMBER, 5)] in playable  # същото число
    assert by_spec[("blue", SKIP, None)] in playable  # същият цвят
    assert by_spec[("red", NUMBER, 1)] not in playable
    assert by_spec[("yellow", NUMBER, 9)] not in playable


def test_symbol_match_across_colors():
    game = setup(make_game(), [["rS", "y3"], ["r2"]], top="bS")
    assert game.playable_ids("p0") == [hand_of(game, 0)[0].id]


def test_invalid_card_rejected():
    game = setup(make_game(), [["r1", "g2"], ["r2"]], top="b5")
    with pytest.raises(GameError):
        play(game, 0, 0)
    assert len(hand_of(game, 0)) == 2


def test_not_your_turn():
    game = setup(make_game(), [["b1", "g2"], ["b2", "b3"]], top="b5")
    with pytest.raises(GameError, match="Не е твой ред"):
        play(game, 1, 0)


def test_card_not_in_hand():
    game = setup(make_game(), [["b1", "g2"], ["b2"]], top="b5")
    with pytest.raises(GameError, match="Нямаш"):
        game.play_card("p0", 999999)
    with pytest.raises(GameError):
        game.play_card("p0", "abc")


def test_valid_play_moves_turn_and_sets_color():
    game = setup(make_game(3), [["b1", "g2"], ["r2", "r3"], ["y1", "y2"]], top="b5")
    play(game, 0, 0)
    assert game.top.color == "blue" and game.top.value == 1
    assert game.color == "blue"
    assert game.current == 1


# ---------------------------------------------------------------- теглене


def test_draw_playable_card_can_be_played_or_passed():
    game = setup(make_game(), [["r1", "g2"], ["r2", "r3"]], top="b5", draw=["b7"])
    game.draw("p0")
    drawn = hand_of(game, 0)[-1]
    assert game.drawn_card_id == drawn.id
    assert game.current == 0
    # друга карта не може
    with pytest.raises(GameError):
        play(game, 0, 0)
    game.pass_turn("p0")
    assert game.current == 1


def test_draw_playable_card_and_play_it():
    game = setup(make_game(), [["r1", "g2"], ["r2", "r3"]], top="b5", draw=["b7"])
    game.draw("p0")
    game.play_card("p0", game.drawn_card_id)
    assert game.top.value == 7
    assert game.current == 1


def test_draw_unplayable_card_passes_turn():
    game = setup(make_game(), [["r1", "g2"], ["r2", "r3"]], top="b5", draw=["y7"])
    game.draw("p0")
    assert len(hand_of(game, 0)) == 3
    assert game.current == 1
    assert game.drawn_card_id is None


def test_cannot_draw_twice_or_pass_without_drawing():
    game = setup(make_game(), [["r1"], ["r2"]], top="b5", draw=["b7", "b8"])
    with pytest.raises(GameError, match="Първо изтегли"):
        game.pass_turn("p0")
    game.draw("p0")
    with pytest.raises(GameError, match="Вече изтегли"):
        game.draw("p0")


def test_draw_until_playable_house_rule():
    rules = Rules(draw_until_playable=True)
    game = setup(make_game(rules=rules), [["r1"], ["r2"]], top="b5", draw=["y1", "g2", "b9", "r3"])
    game.draw("p0")
    assert len(hand_of(game, 0)) == 4  # r1 + y1, g2, b9
    assert game.drawn_card_id == hand_of(game, 0)[-1].id
    assert game.current == 0


def test_new_draw_pile_from_discard():
    game = setup(make_game(), [["r1"], ["r2"]], top="b5", draw=[])
    old = [card("g1"), card("g2"), card("g3")]
    top = game.deck.discard[-1]
    game.deck.discard = old + [top]
    game.deck.draw_pile = []
    game.draw("p0")
    assert game.deck.discard == [top]
    assert len(game.deck.draw_pile) == 2
    assert any(e["kind"] == "reshuffle" for e in game.pop_events())


# ---------------------------------------------------------------- специални карти


def test_skip():
    game = setup(make_game(3), [["bS", "r1"], ["r2", "r3"], ["y1", "y2"]], top="b5")
    play(game, 0, 0)
    assert game.current == 2


def test_reverse_changes_direction():
    game = setup(make_game(4), [["bR", "r1"], ["r2", "r3"], ["y1", "y2"], ["g1", "g2"]], top="b5")
    play(game, 0, 0)
    assert game.direction == -1
    assert game.current == 3


def test_reverse_with_two_players_acts_as_skip():
    game = setup(make_game(2), [["bR", "r1"], ["r2", "r3"]], top="b5")
    play(game, 0, 0)
    assert game.current == 0


def test_draw2_next_draws_and_loses_turn():
    game = setup(make_game(3), [["b+2", "r1"], ["r2", "r3"], ["y1", "y2"]], top="b5")
    play(game, 0, 0)
    assert len(hand_of(game, 1)) == 4
    assert game.current == 2


def test_wild_requires_color():
    game = setup(make_game(), [["W", "r1"], ["r2"]], top="b5")
    with pytest.raises(GameError, match="Избери цвят"):
        play(game, 0, 0)
    with pytest.raises(GameError, match="Избери цвят"):
        play(game, 0, 0, chosen_color="purple")
    play(game, 0, 0, chosen_color="green")
    assert game.color == "green"
    assert game.current == 1


def test_wild4_strict_without_challenge():
    rules = Rules(challenge=False)
    game = setup(make_game(rules=rules), [["W4", "b1"], ["r2"]], top="b5")
    with pytest.raises(GameError, match="само ако нямаш"):
        play(game, 0, 0, chosen_color="red")


def test_wild4_without_challenge_applies_immediately():
    rules = Rules(challenge=False)
    game = setup(make_game(3, rules=rules), [["W4", "r1"], ["r2"], ["g1"]], top="b5")
    play(game, 0, 0, chosen_color="red")
    assert len(hand_of(game, 1)) == 5
    assert game.current == 2


def test_wild4_accept_draw():
    game = setup(make_game(3), [["W4", "r1"], ["r2"], ["g1"]], top="b5")
    play(game, 0, 0, chosen_color="red")
    assert game.current == 1
    assert game.pending_draw == 4
    with pytest.raises(GameError, match="Трябва да изтеглиш"):
        play(game, 1, 0)
    game.draw("p1")
    assert len(hand_of(game, 1)) == 5
    assert game.current == 2


def test_wild4_challenge_success():
    # p0 има синя карта при син цвят -> нечестно
    game = setup(make_game(3), [["W4", "b1", "r1"], ["r2"], ["g1"]], top="b5")
    play(game, 0, 0, chosen_color="red")
    assert game.can_challenge("p1")
    game.challenge("p1")
    assert len(hand_of(game, 0)) == 6  # 2 + 4
    assert len(hand_of(game, 1)) == 1
    assert game.current == 1  # оспорващият продължава


def test_wild4_challenge_fail():
    game = setup(make_game(3), [["W4", "r1"], ["r2"], ["g1"]], top="b5")
    play(game, 0, 0, chosen_color="red")
    game.challenge("p1")
    assert len(hand_of(game, 1)) == 7  # 1 + 6
    assert len(hand_of(game, 0)) == 1
    assert game.current == 2


def test_challenge_only_when_allowed():
    game = setup(make_game(3), [["b1", "r1"], ["r2"], ["g1"]], top="b5")
    with pytest.raises(GameError):
        game.challenge("p0")


# ---------------------------------------------------------------- последна карта


def test_call_and_catch():
    game = setup(make_game(3), [["b1", "b2"], ["r2", "b7"], ["g1", "g2"]], top="b5")
    play(game, 0, 0)  # остава с 1 карта без да извика
    assert game.vulnerable_id == "p0"
    game.catch("p2", "p0")
    assert len(hand_of(game, 0)) == 3
    assert game.vulnerable_id is None


def test_call_at_two_cards_protects():
    game = setup(make_game(3), [["b1", "b2"], ["r2", "b7"], ["g1", "g2"]], top="b5")
    game.call_uno("p0")
    play(game, 0, 0)
    assert game.vulnerable_id is None
    with pytest.raises(GameError, match="Няма кого"):
        game.catch("p1", "p0")


def test_call_after_last_card_before_caught():
    game = setup(make_game(3), [["b1", "b2"], ["r2", "b7"], ["g1", "g2"]], top="b5")
    play(game, 0, 0)
    game.call_uno("p0")
    with pytest.raises(GameError):
        game.catch("p1", "p0")


def test_catch_window_closes_when_next_player_plays():
    game = setup(make_game(3), [["b1", "b2"], ["r2", "b7"], ["g1", "g2"]], top="b5")
    play(game, 0, 0)
    play(game, 1, 1)  # p1 играе синьо 7
    with pytest.raises(GameError):
        game.catch("p2", "p0")


def test_cannot_call_with_many_cards():
    game = setup(make_game(), [["b1", "b2", "b3"], ["r2"]], top="b5")
    with pytest.raises(GameError):
        game.call_uno("p0")


# ---------------------------------------------------------------- край на рунда


def test_round_end_scoring():
    game = setup(
        make_game(3, rules=Rules(target_score=500)),
        [["b1"], ["r9", "gS", "W"], ["y3", "W4"]],
        top="b5",
    )
    game.players[0].called_uno = True
    play(game, 0, 0)
    assert game.phase == PHASE_ROUND_OVER
    assert game.round_result["winner_id"] == "p0"
    assert game.round_result["points"] == 9 + 20 + 50 + 3 + 50
    assert game.players[0].score == 132


def test_last_card_draw2_still_applies():
    game = setup(make_game(2), [["b+2"], ["r1"]], top="b5")
    play(game, 0, 0)
    assert len(hand_of(game, 1)) == 3
    assert game.phase == PHASE_ROUND_OVER


def test_game_over_at_target():
    game = setup(make_game(2, rules=Rules(target_score=50)), [["b1"], ["W"]], top="b5")
    play(game, 0, 0)
    assert game.phase == PHASE_GAME_OVER
    assert game.winner_id == "p0"
    with pytest.raises(GameError):
        game.start_round()


def test_new_round_rotates_dealer_and_keeps_scores():
    game = setup(make_game(3), [["b1"], ["r9"], ["y3"]], top="b5")
    first_dealer = game.dealer
    play(game, 0, 0)
    game.start_round()
    assert game.dealer == (first_dealer + 1) % 3
    assert game.players[0].score == 12
    assert game.round_number == 2
    assert all(len(p.hand) == 7 for p in game.players)


def test_cannot_act_after_round_over():
    game = setup(make_game(2), [["b1"], ["b2", "b3"]], top="b5")
    play(game, 0, 0)
    with pytest.raises(GameError):
        play(game, 1, 0)


# ---------------------------------------------------------------- трупане


def test_stacking_draw2():
    rules = Rules(stacking=True)
    game = setup(make_game(3, rules=rules), [["b+2", "r1"], ["g+2", "r3"], ["y1", "y2"]], top="b5")
    play(game, 0, 0)
    assert game.pending_draw == 2
    assert game.playable_ids("p1") == [hand_of(game, 1)[0].id]
    play(game, 1, 0)
    assert game.pending_draw == 4
    assert game.current == 2
    game.draw("p2")
    assert len(hand_of(game, 2)) == 6
    assert game.current == 0


def test_stacking_wild4_on_wild4():
    rules = Rules(stacking=True)
    game = setup(make_game(3, rules=rules), [["W4", "r1"], ["W4", "r3"], ["y1", "y2"]], top="b5")
    play(game, 0, 0, chosen_color="red")
    play(game, 1, 0, chosen_color="green")
    assert game.pending_draw == 8
    assert not game.can_challenge("p2")  # оспорване само при единична +4
    game.draw("p2")
    assert len(hand_of(game, 2)) == 10


def test_stacking_wild4_not_on_draw2():
    rules = Rules(stacking=True)
    game = setup(make_game(3, rules=rules), [["b+2", "r1"], ["W4", "r3"], ["y1", "y2"]], top="b5")
    play(game, 0, 0)
    with pytest.raises(GameError):
        play(game, 1, 0, chosen_color="red")


def test_without_stacking_draw2_on_draw2_not_possible():
    game = setup(make_game(3), [["b+2", "r1"], ["g+2", "r3"], ["y1", "y2"]], top="b5")
    play(game, 0, 0)
    assert len(hand_of(game, 1)) == 4  # изтегли веднага
    assert game.current == 2


# ---------------------------------------------------------------- 7-0


def test_seven_swaps_hands():
    rules = Rules(seven_zero=True)
    game = setup(make_game(3, rules=rules), [["b7", "r1", "r2"], ["g1"], ["y1", "y2", "y3", "y4"]], top="b5")
    with pytest.raises(GameError, match="размениш"):
        play(game, 0, 0)
    play(game, 0, 0, target_id="p2")
    assert len(hand_of(game, 0)) == 4
    assert [c.color for c in hand_of(game, 2)] == ["red", "red"]
    assert game.current == 1


def test_seven_as_last_card_wins_without_swap():
    rules = Rules(seven_zero=True)
    game = setup(make_game(2, rules=rules), [["b7"], ["g1", "g2"]], top="b5")
    play(game, 0, 0)
    assert game.phase == PHASE_ROUND_OVER


def test_zero_rotates_hands_in_direction():
    rules = Rules(seven_zero=True)
    game = setup(
        make_game(3, rules=rules), [["b0", "r1"], ["g1", "g2"], ["y1", "y2", "y3"]], top="b5"
    )
    play(game, 0, 0)
    # посока +1: p0 -> p1, p1 -> p2, p2 -> p0
    assert [c.color for c in hand_of(game, 1)] == ["red"]
    assert [c.color for c in hand_of(game, 2)] == ["green", "green"]
    assert [c.color for c in hand_of(game, 0)] == ["yellow"] * 3


def test_zero_rotates_reverse_direction():
    rules = Rules(seven_zero=True)
    game = setup(
        make_game(3, rules=rules),
        [["b0", "r1"], ["g1", "g2"], ["y1", "y2", "y3"]],
        top="b5",
        direction=-1,
    )
    play(game, 0, 0)
    # посока -1: p0 -> p2, p2 -> p1, p1 -> p0
    assert [c.color for c in hand_of(game, 2)] == ["red"]
    assert [c.color for c in hand_of(game, 0)] == ["green", "green"]


def test_seven_zero_off_by_default():
    game = setup(make_game(3), [["b7", "r1"], ["g1"], ["y1"]], top="b5")
    play(game, 0, 0)
    assert [c.color for c in hand_of(game, 0)] == ["red"]


# ---------------------------------------------------------------- скачане извън ред


def test_jump_in_identical_card():
    rules = Rules(jump_in=True)
    game = setup(make_game(4, rules=rules), [["r1"], ["g1"], ["b5", "y1"], ["r2"]], top="b5")
    assert hand_of(game, 2)[0].id in game.playable_ids("p2")
    play(game, 2, 0)
    assert game.current == 3


def test_jump_in_needs_identical():
    rules = Rules(jump_in=True)
    game = setup(make_game(4, rules=rules), [["r1"], ["g1"], ["g5", "y1"], ["r2"]], top="b5")
    with pytest.raises(GameError, match="Не е твой ред"):
        play(game, 2, 0)


def test_jump_in_disabled_by_default():
    game = setup(make_game(4), [["r1"], ["g1"], ["b5", "y1"], ["r2"]], top="b5")
    with pytest.raises(GameError):
        play(game, 2, 0)


# ---------------------------------------------------------------- таймер и изглед


def test_timeout_draws_and_passes():
    game = setup(make_game(), [["r1"], ["r2"]], top="b5", draw=["b7"])
    game.timeout("p0")
    assert len(hand_of(game, 0)) == 2
    assert game.current == 1


def test_timeout_accepts_pending_draw():
    game = setup(make_game(3), [["W4", "r1"], ["r2"], ["g1"]], top="b5")
    play(game, 0, 0, chosen_color="red")
    game.timeout("p1")
    assert len(hand_of(game, 1)) == 5
    assert game.current == 2


def test_view_hides_other_hands():
    game = setup(make_game(3), [["r1", "r2"], ["g1"], ["y1", "y2", "y3"]], top="b5")
    view = game.view_for("p1")
    assert [c["color"] for c in view["hand"]] == ["green"]
    assert view["counts"] == {"p0": 2, "p1": 1, "p2": 3}
    text = str(view)
    for c in hand_of(game, 0) + hand_of(game, 2):
        assert f"'id': {c.id}," not in text


def test_rules_validation():
    rules = Rules()
    rules.update({"target_score": 200, "turn_timer": 30, "stacking": True})
    assert rules.target_score == 200 and rules.turn_timer == 30 and rules.stacking
    with pytest.raises(GameError):
        rules.update({"turn_timer": 17})
    with pytest.raises(GameError):
        rules.update({"target_score": "500"})
    with pytest.raises(GameError):
        rules.update({"stacking": "yes"})


def test_full_random_games_stay_consistent():
    """Симулация на много ходове с произволни валидни действия: тестето винаги е 108 карти."""
    for seed in range(30):
        rng = random.Random(seed)
        rules = Rules(
            stacking=rng.random() < 0.5,
            seven_zero=rng.random() < 0.5,
            jump_in=rng.random() < 0.5,
            draw_until_playable=rng.random() < 0.5,
            challenge=rng.random() < 0.5,
            target_score=200,
        )
        game = Game([(f"p{i}", f"P{i}") for i in range(rng.randint(2, 6))], rules, random.Random(seed))
        game.start_round()
        for _ in range(3000):
            if game.phase == PHASE_GAME_OVER:
                break
            if game.phase == PHASE_ROUND_OVER:
                game.start_round()
                continue
            p = game.current_player
            if game.can_challenge(p.id) and rng.random() < 0.3:
                game.challenge(p.id)
            else:
                ids = [cid for cid in game.playable_ids(p.id) if p.find(cid) and game.is_playable(p.find(cid), p)]
                if ids:
                    c = p.find(rng.choice(ids))
                    others = [q.id for q in game.players if q.id != p.id]
                    if len(p.hand) == 2:
                        game.call_uno(p.id)
                    game.play_card(p.id, c.id, chosen_color=rng.choice(COLORS), target_id=rng.choice(others))
                elif game.drawn_card_id is not None:
                    game.pass_turn(p.id)
                else:
                    game.draw(p.id)
            total = sum(len(q.hand) for q in game.players) + len(game.deck.draw_pile) + len(game.deck.discard)
            assert total == 108
            ids = [c.id for q in game.players for c in q.hand] + [c.id for c in game.deck.draw_pile] + [
                c.id for c in game.deck.discard
            ]
            assert len(set(ids)) == 108
        game.pop_events()
