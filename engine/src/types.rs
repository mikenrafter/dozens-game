//! Shared constants and goal / board types for the search hot path.

use std::collections::HashSet;

pub const P1: u8 = 0;
pub const P2: u8 = 1;
pub const DRAW: i8 = -1;

pub const SYM_X: u8 = b'X';
pub const SYM_O: u8 = b'O';
pub const SYMBOLS: [u8; 2] = [SYM_X, SYM_O];

pub const WIN_SCORE: i64 = 1_000_000;

#[inline]
pub fn need(length: u8) -> usize {
    match length {
        3 => 4,
        4 => 3,
        _ => 0,
    }
}

#[inline]
pub fn other(player: u8) -> u8 {
    if player == P1 {
        P2
    } else {
        P1
    }
}

/// One (length, anchor, side) goal. `side_start` is true for `"start"`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct GoalSpec {
    pub length: u8,
    pub anchor: u8,
    pub side_start: bool,
}

/// Two goals per seat, two seats.
pub type Goals = [[GoalSpec; 2]; 2];

pub type Ignored = HashSet<Vec<u8>>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GoalKind {
    Win,
    Lose,
    Draw,
}

impl GoalKind {
    pub fn parse(s: &str) -> Option<Self> {
        match s {
            "win" => Some(Self::Win),
            "lose" => Some(Self::Lose),
            "draw" => Some(Self::Draw),
            _ => None,
        }
    }
}
