"""Game seat configuration and turn/board state."""

from __future__ import annotations

# Seats in turn order: P1 moves first, P2 second.
P1, P2 = 0, 1

ROLE_GOALS: dict[str, tuple[tuple[int, str, str], tuple[int, str, str]]] = {
    # start-anchored: 3× O**** or 4× X**
    "O34-X43": ((4, "O", "start"), (3, "X", "start")),
    # end-anchored: 3× ****X or 4× **O
    "34X-43O": ((4, "X", "end"), (3, "O", "end")),
}
ROLE_ALIASES = {
    "O34-X43": "O34-X43",
    "O": "O34-X43",
    "34O-43X": "O34-X43",
    "34X-43O": "34X-43O",
    "X": "34X-43O",
}
DEFAULT_ORDER = ("O34-X43", "34X-43O")
NAMES: tuple[str, str] = DEFAULT_ORDER
GOALS: tuple = (
    ROLE_GOALS[DEFAULT_ORDER[0]],
    ROLE_GOALS[DEFAULT_ORDER[1]],
)
SYMBOLS = ("X", "O")  # choice index 0 → X, 1 → O
NEED = {3: 4, 4: 3}  # run length -> identical non-overlapping copies to win
DEFAULT_BOT_VBOT_PAUSE_MS = 2000


def set_seat_roles(role_p1: str, role_p2: str) -> None:
    """Assign roles to turn-order seats (P1 first, P2 second)."""
    global NAMES, GOALS
    if role_p1 == role_p2:
        raise ValueError(f"both seats cannot be {role_p1}")
    if role_p1 not in ROLE_GOALS or role_p2 not in ROLE_GOALS:
        raise ValueError(f"unknown role(s): {role_p1}, {role_p2}")
    NAMES = (role_p1, role_p2)
    GOALS = (ROLE_GOALS[role_p1], ROLE_GOALS[role_p2])


def other_role(role: str) -> str:
    for name in ROLE_GOALS:
        if name != role:
            return name
    raise RuntimeError("no other role")


def other(player: int) -> int:
    return P2 if player == P1 else P1


def apply_move(
    board: list[str], turn: int, choice: int
) -> tuple[int, int | None]:
    """Append the chosen symbol. Returns (next_turn, winner_or_None)."""
    from win import winner_of

    board.append(SYMBOLS[choice])
    board_s = "".join(board)
    w = winner_of(board_s, turn)
    if w is not None:
        return turn, w
    return other(turn), None


def play_instant(bots: dict[int, int], max_moves: int = 10_000) -> tuple[str, int]:
    """Play bot vs bot with no UI/delays. Returns (board, winner)."""
    from bots import bot_choose

    board: list[str] = []
    turn = P1
    for _ in range(max_moves):
        choice = bot_choose("".join(board), turn, bots[turn])
        turn, winner = apply_move(board, turn, choice)
        if winner is not None:
            return "".join(board), winner
    raise RuntimeError("game exceeded max moves without a winner")
