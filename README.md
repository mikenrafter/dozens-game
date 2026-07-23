# Dozens

A local two-player terminal game. Both players share one left-to-right tape of stones. On your turn you place either **X** or **O** — there is no “your color,” and there is no undo.

The classic mode ruleset was made by [thedocruby](https://github.com/thedocruby); this TUI game takes that as inspiration, then explores the state space for balance and interesting variations.

![sample-game.gif](sample-game.gif)

Puzzle Mode:

![puzzle.gif](puzzle.gif)

## How to play

Each seat has a **role**: a pair of goals such as `3(4O)-4(3X)`.

- The `3(...)` side means you need **three** identical, non-overlapping **4-stone** runs.
- The `4(...)` side means you need **four** identical, non-overlapping **3-stone** runs.
- Tokens like `4O` / `3X` name the run shape and which end is anchored (start or finish with that stone).

Patterns both seats could claim count for neither. If both seats complete their win on the same move, the game is a draw (unless mover-advantage is on).

The TUI shows the tape, each seat’s goals, colored run highlights, and a census of how close every winning pattern is.

### Controls

| Key | Action |
|---|---|
| ↑ / ↓ | Select X or O |
| Enter / Space | Play the selected stone |
| `x` / `1` | Play X now |
| `o` / `2` | Play O now |
| ← / → | Cycle highlighted runs |
| `C` | Copy game state |
| `q` | Quit |

## Getting started

Needs Python 3.10+ and a reasonably wide terminal.

```bash
# optional: enter the Nix shell (Python + pynacl)
nix develop

python3 main.py
```

The setup menu lets you pick seats (human or bot), roles / balanced variants, draw rules, puzzle mode, and optional LAN play.

### Useful flags

```bash
python3 main.py --help          # full how-to-play + options
python3 main.py --variant1      # seed a balanced role pair
python3 main.py --p2 :4         # P1 human, P2 bot at depth 4
python3 main.py --host          # host a LAN game (default port 6543)
python3 main.py --connect HOST  # join a host
```

Paste a copied save string into the setup menu (or use `--resume`) to continue a game.

---

## Technical notes

Gameplay and UI are Python. Bot search can use an optional Rust extension (`dozens_engine` under `engine/`) built with Maturin for faster move choice and puzzle solving; without it, pure-Python search still works. Network games use libsodium Box (via PyNaCl) over TCP. Tests live under `tests/`.
