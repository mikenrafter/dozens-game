"""UI themes: default golf (Dozens) and the --kissy red/pink easter egg.

Saturation/value of kissy palette colors are matched to the golf theme's
HSV levels; only hue shifts into red/pink.
"""

from __future__ import annotations

from dataclasses import dataclass


def _blend(
    base: tuple[int, int, int], tint: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return tuple(
        int(base[i] + (tint[i] - base[i]) * factor) for i in range(3)  # type: ignore[misc]
    )


TERMINAL_BASELINE_RGB = (24, 24, 24)
FAIRWAY_MUTE = 0.3


@dataclass(frozen=True)
class Theme:
    name: str
    # Raw fairway bases (muted for stone/panel bgs).
    fairway_p1: tuple[int, int, int]
    fairway_p2: tuple[int, int, int]
    fairway_prefix: tuple[int, int, int]
    box_p1_fg: tuple[int, int, int]
    box_p2_fg: tuple[int, int, int]
    stone_fg: tuple[int, int, int]
    run_rgb: tuple[tuple[int, int, int], ...]
    census_p1: dict[str, tuple[int, int, int]]
    census_p2: dict[str, tuple[int, int, int]]
    # Setup-menu accents
    accent: tuple[int, int, int]
    warn: tuple[int, int, int]
    ok: tuple[int, int, int]
    fg: tuple[int, int, int]
    fg_dim: tuple[int, int, int]
    # Copy / branding
    title: str  # wordmark text key: DOZENS | KISSYTAPE
    tagline: str
    human_noun: str
    bot_noun: str
    stone_noun: str
    wild: str  # run-description filler (⋅ golf / ♥ kissy)
    tag_win: str
    tag_won: str
    tag_tie: str
    show_hearts: bool
    # Depth ♥ colors (kissy); unused when show_hearts is False.
    depth_heart_a: tuple[int, int, int] = (220, 130, 145)  # pink
    depth_heart_b: tuple[int, int, int] = (200, 70, 85)  # red

    def muted(self, color: tuple[int, int, int]) -> tuple[int, int, int]:
        return _blend(TERMINAL_BASELINE_RGB, color, 1.0 - FAIRWAY_MUTE)

    @property
    def stone_p1_bg(self) -> tuple[int, int, int]:
        return self.muted(self.fairway_p1)

    @property
    def stone_p2_bg(self) -> tuple[int, int, int]:
        return self.muted(self.fairway_p2)

    @property
    def stone_prefix_bg(self) -> tuple[int, int, int]:
        return self.muted(self.fairway_prefix)

    def win_status(self, who: str, other: str = "") -> str:
        if self.name == "kissy":
            return f"How lovely! {who} kissed {other} <3!"
        return f"That's a dozen! {who} won!"

    def draw_status(self, p1: str, p2: str) -> str:
        if self.name == "kissy":
            return f"How lovely! {p1} and {p2} shared admiration!"
        return f"That's a dozen! {p1} DREW with {p2}!"


# Golf / Dozens — muted sand + green fairways.
GOLF = Theme(
    name="golf",
    fairway_p1=(82, 74, 58),
    fairway_p2=(46, 72, 48),
    fairway_prefix=(110, 110, 112),
    box_p1_fg=(238, 234, 222),
    box_p2_fg=(245, 242, 235),
    stone_fg=(228, 224, 214),
    run_rgb=(
        (130, 210, 220),
        (210, 185, 95),
        (200, 150, 200),
        (115, 175, 125),
    ),
    census_p1={
        "green": (95, 205, 105),
        "yellow": (255, 215, 75),
        "red": (255, 115, 95),
        "gray": (178, 172, 158),
    },
    census_p2={
        "green": (155, 255, 168),
        "yellow": (255, 236, 132),
        "red": (255, 148, 138),
        "gray": (178, 198, 182),
    },
    accent=(210, 185, 95),
    warn=(255, 148, 138),
    ok=(155, 255, 168),
    fg=(238, 234, 222),
    fg_dim=(168, 162, 148),
    title="DOZENS",
    tagline="run-building on one shared tape",
    human_noun="player",
    bot_noun="bot",
    stone_noun="stone",
    wild="\u22c5",  # ⋅
    tag_win="(win)",
    tag_won="(won)",
    tag_tie="(tie)",
    show_hearts=False,
)

# Kissy easter egg — same sat/value as golf, hues shifted to red / pink.
KISSY = Theme(
    name="kissy",
    fairway_p1=(82, 61, 58),  # muted red (sand sat/val, hue~8°)
    fairway_p2=(72, 46, 59),  # muted pink (green sat/val, hue~330°)
    fairway_prefix=(112, 106, 108),  # cool rose-gray
    box_p1_fg=(238, 222, 225),
    box_p2_fg=(245, 235, 238),
    stone_fg=(228, 214, 216),
    run_rgb=(
        (220, 130, 145),  # rose
        (210, 124, 95),  # coral
        (200, 150, 200),  # orchid
        (175, 115, 135),  # blush
    ),
    census_p1={
        "green": (205, 95, 132),
        "yellow": (255, 135, 75),
        "red": (255, 115, 95),
        "gray": (178, 158, 161),
    },
    census_p2={
        "green": (255, 155, 205),
        "yellow": (255, 173, 132),
        "red": (255, 153, 138),
        "gray": (198, 178, 185),
    },
    accent=(220, 130, 145),
    warn=(255, 148, 138),
    ok=(255, 155, 205),
    fg=(238, 222, 225),
    fg_dim=(168, 148, 155),
    title="KISSYTAPE",
    tagline="candy-building on one shared tape",
    human_noun="valentine",
    bot_noun="cupid",
    stone_noun="candy",
    wild="\u2665",  # ♥
    tag_win="(smooch)",
    tag_won="(kissed)",
    tag_tie="(admire)",
    show_hearts=True,
    depth_heart_a=(220, 130, 145),
    depth_heart_b=(200, 70, 85),
)

_active: Theme = GOLF


def get() -> Theme:
    return _active


def set_theme(theme: Theme) -> None:
    global _active
    _active = theme


def enable_kissy(on: bool = True) -> None:
    set_theme(KISSY if on else GOLF)
