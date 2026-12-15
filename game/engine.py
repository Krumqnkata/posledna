"""Чиста логика на играта. Без нищо от Django.

Сървърът (rooms.py) вика методите на Game с намеренията на играчите.
Всеки невалиден ход вдига GameError със съобщение на български.
Действията трупат събития в Game.events, които rooms.py разпраща.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field, fields
from typing import Optional

from .deck import (
    COLORS,
    DRAW2,
    NUMBER,
    REVERSE,
    SKIP,
    WILD,
    WILD4,
    Card,
    Deck,
    build_deck,
)

HAND_SIZE = 7
MIN_PLAYERS = 2
MAX_PLAYERS = 10

PHASE_PLAYING = "playing"
PHASE_ROUND_OVER = "round_over"
PHASE_GAME_OVER = "game_over"

TIMER_CHOICES = (0, 15, 30, 60)


class GameError(Exception):
    """Невалиден ход. Текстът е на български и се показва на играча."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class Rules:
    target_score: int = 500
    stacking: bool = False  # Трупане на +2 / +4
    seven_zero: bool = False  # 7 разменя ръце, 0 завърта ръцете
    jump_in: bool = False  # Скачане извън ред с идентична карта
    draw_until_playable: bool = False  # Теглене до карта, която може да се изиграе
    challenge: bool = True  # Оспорване на +4
    turn_timer: int = 0  # секунди, 0 = изключен (движи се от rooms.py)

    BOOL_FIELDS = ("stacking", "seven_zero", "jump_in", "draw_until_playable", "challenge")

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    def update(self, data: dict) -> None:
        """Валидира и прилага настройки от клиента. Непознатите ключове се игнорират."""
        if not isinstance(data, dict):
            raise GameError("Невалидни настройки.")
        if "target_score" in data:
            value = data["target_score"]
            if isinstance(value, bool) or not isinstance(value, int) or not 50 <= value <= 5000:
                raise GameError("Точките до победа трябва да са между 50 и 5000.")
            self.target_score = value
        if "turn_timer" in data:
            value = data["turn_timer"]
            if isinstance(value, bool) or value not in TIMER_CHOICES:
                raise GameError("Таймерът може да е 15, 30, 60 секунди или изключен.")
            self.turn_timer = value
        for name in self.BOOL_FIELDS:
            if name in data:
                value = data[name]
                if not isinstance(value, bool):
                    raise GameError("Невалидна стойност за домашно правило.")
                setattr(self, name, value)

    @classmethod
    def from_dict(cls, data: dict) -> "Rules":
        rules = cls()
        rules.update(data)
        return rules


@dataclass
class Player:
    id: str
    name: str
    hand: list[Card] = field(default_factory=list)
    score: int = 0
    called_uno: bool = False

    def find(self, card_id) -> Optional[Card]:
        for card in self.hand:
            if card.id == card_id:
                return card
        return None

    def hand_points(self) -> int:
        return sum(card.points for card in self.hand)


class Game:
    def __init__(
        self,
        players: list[tuple[str, str]],
        rules: Optional[Rules] = None,
        rng: Optional[random.Random] = None,
    ):
        if not MIN_PLAYERS <= len(players) <= MAX_PLAYERS:
            raise GameError(f"Нужни са от {MIN_PLAYERS} до {MAX_PLAYERS} играчи.")
        self.players = [Player(id=pid, name=name) for pid, name in players]
        self.rules = rules or Rules()
        self.rng = rng or random.Random()
        self.deck = Deck(self.rng)
        self.round_number = 0
        # start_round() мести раздаващия с едно напред, така в първия рунд
        # раздава последният играч и пръв играе първият (домакинът).
        self.dealer = (len(self.players) - 2) % len(self.players)
        self.phase: Optional[str] = None
        self.current = 0
        self.direction = 1
        self.color: Optional[str] = None
        self.pending_draw = 0
        self.pending_kind: Optional[str] = None
        self.wild4_player_id: Optional[str] = None
        self.wild4_guilty = False
        self.drawn_card_id: Optional[int] = None
        self.vulnerable_id: Optional[str] = None
        self.round_result: Optional[dict] = None
        self.winner_id: Optional[str] = None
        self.events: list[dict] = []

    # ------------------------------------------------------------------ помощни
    @property
    def n(self) -> int:
        return len(self.players)

    @property
    def top(self) -> Optional[Card]:
        return self.deck.top

    @property
    def current_player(self) -> Player:
        return self.players[self.current]

    def index_of(self, player_id: str) -> int:
        for i, p in enumerate(self.players):
            if p.id == player_id:
                return i
        raise GameError("Няма такъв играч.")

    def player(self, player_id: str) -> Player:
        return self.players[self.index_of(player_id)]

    def next_index(self, index: int, steps: int = 1) -> int:
        return (index + self.direction * steps) % self.n

    def _advance(self, steps: int = 1) -> None:
        self.current = self.next_index(self.current, steps)

    def _emit(self, kind: str, **data) -> None:
        self.events.append({"kind": kind, **data})

    def pop_events(self) -> list[dict]:
        events, self.events = self.events, []
        return events

    def _require_playing(self) -> None:
        if self.phase != PHASE_PLAYING:
            raise GameError("Рундът не е в ход.")

    def _give(self, player: Player, count: int, reason: str) -> list[Card]:
        cards, recycled = self.deck.draw(count)
        if recycled:
            self._emit("reshuffle")
        player.hand.extend(cards)
        if len(player.hand) > 1:
            player.called_uno = False
        if self.vulnerable_id == player.id:
            self.vulnerable_id = None
        self._emit("draw", player=player.id, count=len(cards), reason=reason)
        return cards

    # ------------------------------------------------------------------ рунд
    def start_round(self) -> None:
        if self.phase == PHASE_PLAYING:
            raise GameError("Рундът вече е започнал.")
        if self.phase == PHASE_GAME_OVER:
            raise GameError("Играта е приключила.")
        self.round_number += 1
        self.dealer = (self.dealer + 1) % self.n
        self.deck = Deck(self.rng)
        for p in self.players:
            p.hand = []
            p.called_uno = False
        for _ in range(HAND_SIZE):
            for p in self.players:
                card, _ = self.deck.draw_one()
                p.hand.append(card)
        self.direction = 1
        self.pending_draw = 0
        self.pending_kind = None
        self.wild4_player_id = None
        self.wild4_guilty = False
        self.drawn_card_id = None
        self.vulnerable_id = None
        self.round_result = None
        self.phase = PHASE_PLAYING

        # Първа карта: +4 се връща в тестето и се обръща нова.
        while True:
            card, _ = self.deck.draw_one()
            if card.kind != WILD4:
                break
            self.deck.draw_pile.insert(0, card)
            self.deck.shuffle()
        self.deck.put_on_discard(card)
        self.current = self.next_index(self.dealer)
        self._emit("round_start", round=self.round_number, card=card.to_dict())
        self._apply_start_card(card)

    def _apply_start_card(self, card: Card) -> None:
        self.color = card.color  # при „Смяна на цвят“ е None: първият играч избира с картата си
        if card.kind == SKIP:
            self._emit("skip", player=self.current_player.id)
            self._advance()
        elif card.kind == REVERSE:
            self.direction = -1
            self._emit("reverse", direction=self.direction)
            # Раздаващият започва; при двама това е пропускане на първия.
            self.current = self.dealer
        elif card.kind == DRAW2:
            victim = self.current_player
            self._give(victim, 2, reason="draw2")
            self._emit("skip", player=victim.id)
            self._advance()

    # ------------------------------------------------------------------ проверки
    def has_color(self, player: Player, color: Optional[str], exclude_id=None) -> bool:
        if color is None:
            return False
        return any(c.color == color and c.id != exclude_id for c in player.hand)

    def is_playable(self, card: Card, player: Player) -> bool:
        """Може ли текущият играч да изиграе картата (без скачане извън ред)."""
        if self.phase != PHASE_PLAYING:
            return False
        if self.players[self.current] is not player:
            return False
        if self.pending_draw > 0:
            return self.rules.stacking and card.kind == self.pending_kind
        if self.drawn_card_id is not None and card.id != self.drawn_card_id:
            return False
        if card.kind == WILD:
            return True
        if card.kind == WILD4:
            if self.rules.challenge:
                return True  # нечестна игра се наказва чрез оспорване
            return not self.has_color(player, self.color, exclude_id=card.id)
        if self.color is None:
            return True
        if card.color == self.color:
            return True
        top = self.top
        if top is None or top.is_wild:
            return False
        if card.kind == NUMBER:
            return top.kind == NUMBER and top.value == card.value
        return card.kind == top.kind

    def can_jump_in(self, card: Card, player: Player) -> bool:
        top = self.top
        return (
            self.rules.jump_in
            and self.phase == PHASE_PLAYING
            and self.pending_draw == 0
            and top is not None
            and card.same_face(top)
            and self.color == top.color
            and self.players[self.current] is not player
        )

    def playable_ids(self, player_id: str) -> list[int]:
        try:
            player = self.player(player_id)
        except GameError:
            return []
        return [
            c.id for c in player.hand if self.is_playable(c, player) or self.can_jump_in(c, player)
        ]

    # ------------------------------------------------------------------ действия
    def play_card(
        self,
        player_id: str,
        card_id,
        chosen_color: Optional[str] = None,
        target_id: Optional[str] = None,
    ) -> None:
        self._require_playing()
        index = self.index_of(player_id)
        player = self.players[index]
        card = player.find(card_id)
        if card is None:
            raise GameError("Нямаш тази карта.")

        jumping = False
        if index != self.current:
            if self.can_jump_in(card, player):
                jumping = True
            else:
                raise GameError("Не е твой ред.")
        elif not self.is_playable(card, player):
            if self.pending_draw > 0:
                raise GameError(f"Трябва да изтеглиш {self.pending_draw} карти.")
            if self.drawn_card_id is not None:
                raise GameError("Можеш да изиграеш само изтеглената карта или да пропуснеш.")
            if card.kind == WILD4:
                raise GameError("„+4“ се играе само ако нямаш карта в текущия цвят.")
            raise GameError("Тази карта не може да се изиграе сега.")

        if card.is_wild and chosen_color not in COLORS:
            raise GameError("Избери цвят.")

        swap_target: Optional[Player] = None
        swaps = (
            self.rules.seven_zero
            and card.kind == NUMBER
            and card.value == 7
            and len(player.hand) > 1
        )
        if swaps:
            if target_id is None or target_id == player_id:
                raise GameError("Избери с кого да размениш картите.")
            swap_target = self.player(target_id)

        # --- картата е валидна, прилагаме я
        guilty = card.kind == WILD4 and self.has_color(player, self.color, exclude_id=card.id)
        player.hand.remove(card)
        self.deck.put_on_discard(card)
        self.drawn_card_id = None
        if self.vulnerable_id and self.vulnerable_id != player_id:
            self.vulnerable_id = None  # следващият изигра карта - вече не може да бъде хванат
        if jumping:
            self.current = index
        self.color = card.color if not card.is_wild else chosen_color
        self._emit("play", player=player_id, card=card.to_dict(), color=self.color, jump=jumping)

        if len(player.hand) == 1:
            if not player.called_uno:
                self.vulnerable_id = player_id
        elif len(player.hand) > 1:
            player.called_uno = False

        self._apply_effect(card, player, guilty, swap_target)

        if not player.hand:
            self._finish_round(player)

    def _apply_effect(self, card: Card, player: Player, guilty: bool, swap_target) -> None:
        going_out = not player.hand
        if card.kind == NUMBER:
            if swap_target is not None:
                player.hand, swap_target.hand = swap_target.hand, player.hand
                self._after_hands_moved()
                self._emit("swap", player=player.id, target=swap_target.id)
            elif self.rules.seven_zero and card.value == 0 and not going_out:
                self._rotate_hands()
            self._advance()
        elif card.kind == SKIP:
            victim = self.players[self.next_index(self.current)]
            self._emit("skip", player=victim.id)
            self._advance(2)
        elif card.kind == REVERSE:
            self.direction *= -1
            self._emit("reverse", direction=self.direction)
            if self.n == 2:
                self._emit("skip", player=self.players[self.next_index(self.current)].id)
                self._advance(2)
            else:
                self._advance()
        elif card.kind == DRAW2:
            if self.rules.stacking:
                self.pending_draw += 2
                self.pending_kind = DRAW2
                self._advance()
            else:
                victim = self.players[self.next_index(self.current)]
                self._give(victim, 2, reason="draw2")
                self._emit("skip", player=victim.id)
                self._advance(2)
        elif card.kind == WILD:
            self._emit("color", player=player.id, color=self.color)
            self._advance()
        elif card.kind == WILD4:
            self._emit("color", player=player.id, color=self.color)
            if self.rules.stacking or self.rules.challenge:
                self.pending_draw += 4
                self.pending_kind = WILD4
                self.wild4_player_id = player.id
                self.wild4_guilty = guilty
                self._advance()
            else:
                victim = self.players[self.next_index(self.current)]
                self._give(victim, 4, reason="wild4")
                self._emit("skip", player=victim.id)
                self._advance(2)

    def _after_hands_moved(self) -> None:
        """След размяна на ръце никой не може да бъде хванат за непредупредена последна карта."""
        self.vulnerable_id = None
        for p in self.players:
            p.called_uno = len(p.hand) == 1

    def _rotate_hands(self) -> None:
        hands = [p.hand for p in self.players]
        for i, hand in enumerate(hands):
            self.players[self.next_index(i)].hand = hand
        self._after_hands_moved()
        self._emit("rotate", direction=self.direction)

    def _clear_pending(self) -> None:
        self.pending_draw = 0
        self.pending_kind = None
        self.wild4_player_id = None
        self.wild4_guilty = False

    def draw(self, player_id: str) -> None:
        self._require_playing()
        index = self.index_of(player_id)
        if index != self.current:
            raise GameError("Не е твой ред.")
        player = self.players[index]
        if self.vulnerable_id and self.vulnerable_id != player_id:
            self.vulnerable_id = None

        if self.pending_draw > 0:
            reason = self.pending_kind
            amount = self.pending_draw
            self._clear_pending()
            self._give(player, amount, reason=reason)
            self._emit("skip", player=player.id)
            self._advance()
            return

        if self.drawn_card_id is not None:
            raise GameError("Вече изтегли карта. Изиграй я или пропусни.")

        drawn: list[Card] = []
        while True:
            cards = self._give(player, 1, reason="turn")
            if not cards:
                break
            drawn.extend(cards)
            if not self.rules.draw_until_playable or self.is_playable(cards[0], player):
                break

        last = drawn[-1] if drawn else None
        if last is not None and self.is_playable(last, player):
            self.drawn_card_id = last.id
        else:
            self._emit("pass", player=player.id)
            self._advance()

    def pass_turn(self, player_id: str) -> None:
        self._require_playing()
        if self.index_of(player_id) != self.current:
            raise GameError("Не е твой ред.")
        if self.drawn_card_id is None:
            raise GameError("Първо изтегли карта.")
        self.drawn_card_id = None
        self._emit("pass", player=player_id)
        self._advance()

    def call_uno(self, player_id: str) -> None:
        self._require_playing()
        player = self.player(player_id)
        if len(player.hand) > 2:
            raise GameError("Можеш да извикаш само когато имаш 1 или 2 карти.")
        if player.called_uno:
            return
        player.called_uno = True
        if self.vulnerable_id == player_id:
            self.vulnerable_id = None
        self._emit("uno", player=player_id)

    def catch(self, catcher_id: str, target_id: str) -> None:
        self._require_playing()
        self.player(catcher_id)
        target = self.player(target_id)
        if catcher_id == target_id:
            raise GameError("Не можеш да хванеш себе си.")
        if self.vulnerable_id != target_id or len(target.hand) != 1 or target.called_uno:
            raise GameError("Няма кого да хванеш.")
        self.vulnerable_id = None
        self._emit("catch", player=catcher_id, target=target_id)
        self._give(target, 2, reason="catch")

    def can_challenge(self, player_id: str) -> bool:
        return (
            self.phase == PHASE_PLAYING
            and self.rules.challenge
            and self.pending_kind == WILD4
            and self.pending_draw == 4
            and self.wild4_player_id is not None
            and self.current_player.id == player_id
        )

    def challenge(self, player_id: str) -> None:
        self._require_playing()
        if self.index_of(player_id) != self.current:
            raise GameError("Не е твой ред.")
        if not self.can_challenge(player_id):
            raise GameError("Сега няма какво да оспорваш.")
        challenger = self.players[self.current]
        offender = self.player(self.wild4_player_id)
        guilty = self.wild4_guilty
        self._clear_pending()
        self._emit("challenge", player=challenger.id, target=offender.id, success=guilty)
        if guilty:
            self._give(offender, 4, reason="challenge")
            # оспорващият продължава хода си нормално
        else:
            self._give(challenger, 6, reason="challenge")
            self._emit("skip", player=challenger.id)
            self._advance()

    def timeout(self, player_id: str) -> None:
        """Изтекло време: системата тегли автоматично и ходът минава."""
        self._require_playing()
        if self.index_of(player_id) != self.current:
            return
        self._emit("timeout", player=player_id)
        if self.pending_draw > 0:
            self.draw(player_id)
            return
        if self.drawn_card_id is None:
            self.draw(player_id)
        if self.drawn_card_id is not None and self.current_player.id == player_id:
            self.pass_turn(player_id)

    # ------------------------------------------------------------------ край
    def _finish_round(self, winner: Player) -> None:
        if self.pending_draw > 0:
            victim = self.players[self.current]
            reason = self.pending_kind
            amount = self.pending_draw
            self._clear_pending()
            self._give(victim, amount, reason=reason)
        self.vulnerable_id = None
        self.drawn_card_id = None
        hands = []
        points = 0
        for p in self.players:
            value = p.hand_points()
            points += value
            hands.append(
                {"id": p.id, "name": p.name, "cards": [c.to_dict() for c in p.hand], "points": value}
            )
        winner.score += points
        self.round_result = {
            "round": self.round_number,
            "winner_id": winner.id,
            "points": points,
            "hands": hands,
        }
        self._emit("round_over", player=winner.id, points=points)
        if winner.score >= self.rules.target_score:
            self.phase = PHASE_GAME_OVER
            self.winner_id = winner.id
            self._emit("game_over", player=winner.id)
        else:
            self.phase = PHASE_ROUND_OVER

    def standings(self) -> list[Player]:
        return sorted(self.players, key=lambda p: -p.score)

    # ------------------------------------------------------------------ запис
    def to_dict(self) -> dict:
        """Пълното състояние като JSON-съвместим речник (картите са по id)."""
        return {
            "players": [
                {"id": p.id, "name": p.name, "hand": [c.id for c in p.hand], "score": p.score, "called": p.called_uno}
                for p in self.players
            ],
            "rules": self.rules.to_dict(),
            "draw_pile": [c.id for c in self.deck.draw_pile],
            "discard": [c.id for c in self.deck.discard],
            "round_number": self.round_number,
            "dealer": self.dealer,
            "phase": self.phase,
            "current": self.current,
            "direction": self.direction,
            "color": self.color,
            "pending_draw": self.pending_draw,
            "pending_kind": self.pending_kind,
            "wild4_player_id": self.wild4_player_id,
            "wild4_guilty": self.wild4_guilty,
            "drawn_card_id": self.drawn_card_id,
            "vulnerable_id": self.vulnerable_id,
            "round_result": self.round_result,
            "winner_id": self.winner_id,
        }

    @classmethod
    def from_dict(cls, data: dict, rng: Optional[random.Random] = None) -> "Game":
        cards = {c.id: c for c in build_deck()}
        game = cls([(p["id"], p["name"]) for p in data["players"]], Rules.from_dict(data["rules"]), rng)
        for player, saved in zip(game.players, data["players"]):
            player.hand = [cards[i] for i in saved["hand"]]
            player.score = saved["score"]
            player.called_uno = saved["called"]
        game.deck = Deck(game.rng, cards=[cards[i] for i in data["draw_pile"]])
        game.deck.discard = [cards[i] for i in data["discard"]]
        for key in (
            "round_number", "dealer", "phase", "current", "direction", "color", "pending_draw",
            "pending_kind", "wild4_player_id", "wild4_guilty", "drawn_card_id", "vulnerable_id",
            "round_result", "winner_id",
        ):
            setattr(game, key, data[key])
        return game

    # ------------------------------------------------------------------ изглед
    def view_for(self, player_id: Optional[str]) -> dict:
        """Състоянието, видимо за конкретния играч: собствената ръка, за другите само броят."""
        me = None
        if player_id is not None:
            try:
                me = self.player(player_id)
            except GameError:
                me = None
        current_id = self.current_player.id if self.phase == PHASE_PLAYING else None
        return {
            "phase": self.phase,
            "round": self.round_number,
            "top": self.top.to_dict() if self.top else None,
            "color": self.color,
            "direction": self.direction,
            "current_id": current_id,
            "pending_draw": self.pending_draw,
            "pending_kind": self.pending_kind,
            "draw_pile": len(self.deck.draw_pile),
            "discard_count": len(self.deck.discard),
            "vulnerable_id": self.vulnerable_id,
            "hand": [c.to_dict() for c in me.hand] if me else [],
            "playable": self.playable_ids(me.id) if me else [],
            "drawn_card_id": self.drawn_card_id if me and current_id == me.id else None,
            "can_challenge": bool(me) and self.can_challenge(me.id),
            "counts": {p.id: len(p.hand) for p in self.players},
            "called": {p.id: p.called_uno for p in self.players},
            "scores": {p.id: p.score for p in self.players},
            "round_result": self.round_result,
            "winner_id": self.winner_id,
        }
