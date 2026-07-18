//! Win detection and run-pattern scoring (port of win.py).

use crate::types::{need, other, Goals, Ignored, DRAW, P1, P2};

pub fn occurrences(board: &[u8], pattern: &[u8]) -> Vec<(usize, usize)> {
    let mut out = Vec::new();
    let n = board.len();
    let m = pattern.len();
    let mut i = 0;
    while i + m <= n {
        if &board[i..i + m] == pattern {
            out.push((i, i + m));
            i += m;
        } else {
            i += 1;
        }
    }
    out
}

pub fn matches_goal(pattern: &[u8], length: u8, anchor: u8, side_start: bool) -> bool {
    if pattern.len() != length as usize {
        return false;
    }
    let key = if side_start {
        pattern[0]
    } else {
        pattern[pattern.len() - 1]
    };
    key == anchor
}

fn pattern_owners(pattern: &[u8], goals: &Goals) -> Vec<u8> {
    let length = pattern.len() as u8;
    let mut owners = Vec::new();
    for player in [P1, P2] {
        for g in &goals[player as usize] {
            if g.length == length
                && matches_goal(pattern, g.length, g.anchor, g.side_start)
            {
                owners.push(player);
                break;
            }
        }
    }
    owners
}

pub fn is_contested(pattern: &[u8], goals: &Goals) -> bool {
    pattern_owners(pattern, goals).len() >= 2
}

/// Distinct patterns of `length` anchored on the given side; contested omitted.
pub fn all_patterns(
    board: &[u8],
    length: u8,
    anchor: u8,
    side_start: bool,
    goals: &Goals,
    ignored: &Ignored,
) -> Vec<(Vec<u8>, Vec<(usize, usize)>)> {
    let len = length as usize;
    let mut out = Vec::new();
    let mut seen: Vec<Vec<u8>> = Vec::new();
    if board.len() < len {
        return out;
    }
    let max_i = board.len() - len + 1;
    for i in 0..max_i {
        let p = board[i..i + len].to_vec();
        let key = if side_start {
            p[0]
        } else {
            p[p.len() - 1]
        };
        if key != anchor || seen.iter().any(|s| s == &p) {
            continue;
        }
        seen.push(p.clone());
        if ignored.contains(&p) {
            continue;
        }
        if is_contested(&p, goals) {
            continue;
        }
        let spans = occurrences(board, &p);
        out.push((p, spans));
    }
    out
}

pub fn best_pattern(
    board: &[u8],
    length: u8,
    anchor: u8,
    side_start: bool,
    goals: &Goals,
    ignored: &Ignored,
) -> (Option<Vec<u8>>, Vec<(usize, usize)>) {
    let mut best_p: Option<Vec<u8>> = None;
    let mut best_spans: Vec<(usize, usize)> = Vec::new();
    for (p, spans) in all_patterns(board, length, anchor, side_start, goals, ignored) {
        if spans.len() > best_spans.len() {
            best_p = Some(p);
            best_spans = spans;
        }
    }
    (best_p, best_spans)
}

pub fn is_win(spans: &[(usize, usize)], length: u8) -> bool {
    spans.len() >= need(length)
}

pub fn player_wins(board: &[u8], player: u8, goals: &Goals, ignored: &Ignored) -> bool {
    for g in &goals[player as usize] {
        let (_, spans) = best_pattern(board, g.length, g.anchor, g.side_start, goals, ignored);
        if is_win(&spans, g.length) {
            return true;
        }
    }
    false
}

pub fn winning_patterns(
    board: &[u8],
    player: u8,
    goals: &Goals,
    ignored: &Ignored,
) -> Vec<Vec<u8>> {
    let mut out = Vec::new();
    for g in &goals[player as usize] {
        let (p, spans) = best_pattern(board, g.length, g.anchor, g.side_start, goals, ignored);
        if let Some(pat) = p {
            if is_win(&spans, g.length) {
                out.push(pat);
            }
        }
    }
    out
}

pub fn run_counts(board: &[u8], player: u8, goals: &Goals, ignored: &Ignored) -> (usize, usize) {
    let mut c3 = 0usize;
    let mut c4 = 0usize;
    for g in &goals[player as usize] {
        let (_, spans) = best_pattern(board, g.length, g.anchor, g.side_start, goals, ignored);
        match g.length {
            3 => c3 = spans.len(),
            4 => c4 = spans.len(),
            _ => {}
        }
    }
    (c3, c4)
}

/// Who won after mover's stone, if anyone. `Some(DRAW)` for simultaneous draw.
pub fn winner_of(
    board: &[u8],
    mover: u8,
    goals: &Goals,
    ignored: &Ignored,
    mover_advantage: bool,
) -> Option<i8> {
    let mover_wins = player_wins(board, mover, goals, ignored);
    let other_p = other(mover);
    let other_wins = player_wins(board, other_p, goals, ignored);
    if mover_wins && other_wins {
        return Some(if mover_advantage {
            mover as i8
        } else {
            DRAW
        });
    }
    if mover_wins {
        return Some(mover as i8);
    }
    if other_wins {
        return Some(other_p as i8);
    }
    None
}
