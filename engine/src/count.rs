//! Phased solution counting (port of puzzle.count_solutions).

use std::collections::HashMap;

use crate::search::bot_choose;
use crate::types::{other, GoalKind, Goals, Ignored, SYMBOLS, DRAW, P1, P2};
use crate::win::{winner_of, winning_patterns};

fn puzzle_bot_depth_at(
    board_len: usize,
    mid_end: usize,
    bot_depth_mid: i32,
    bot_depth_end: i32,
) -> i32 {
    if board_len < mid_end {
        bot_depth_mid
    } else {
        bot_depth_end
    }
}

fn goal_met(
    result: Option<i8>,
    goal: GoalKind,
    human_seat: u8,
    length: Option<usize>,
    min_length: Option<usize>,
    max_length: Option<usize>,
) -> bool {
    match goal {
        GoalKind::Win => result == Some(human_seat as i8),
        GoalKind::Lose => result == Some(other(human_seat) as i8),
        GoalKind::Draw => {
            let (Some(length), Some(min_length), Some(max_length)) =
                (length, min_length, max_length)
            else {
                return result == Some(DRAW);
            };
            if length < min_length || length > max_length {
                return false;
            }
            if matches!(result, Some(r) if r == P1 as i8 || r == P2 as i8) {
                return false;
            }
            true
        }
    }
}

/// Append symbol; mutates `board` and possibly `ignored`. Returns (next_turn, result).
pub fn apply_move(
    board: &mut Vec<u8>,
    turn: u8,
    choice: u8,
    goals: &Goals,
    ignored: &mut Ignored,
    rare_draws: bool,
    mover_advantage: bool,
) -> (u8, Option<i8>) {
    board.push(SYMBOLS[choice as usize]);
    let mut w = winner_of(board, turn, goals, ignored, mover_advantage);
    while w == Some(DRAW) && rare_draws {
        let mut pats: Ignored = Ignored::new();
        for p in winning_patterns(board, turn, goals, ignored) {
            pats.insert(p);
        }
        for p in winning_patterns(board, other(turn), goals, ignored) {
            pats.insert(p);
        }
        let new: Vec<Vec<u8>> = pats.into_iter().filter(|p| !ignored.contains(p)).collect();
        if new.is_empty() {
            break;
        }
        for p in new {
            ignored.insert(p);
        }
        w = winner_of(board, turn, goals, ignored, false);
    }
    if w == Some(DRAW) {
        return (other(turn), Some(DRAW));
    }
    if let Some(seat) = w {
        return (turn, Some(seat));
    }
    (other(turn), None)
}

fn game_from_prefix(
    prefix: &[u8],
    goals: &Goals,
    ignored: &Ignored,
    mover_advantage: bool,
) -> (Vec<u8>, u8, Option<i8>) {
    let board = prefix.to_vec();
    let turn = if board.len() % 2 == 0 { P1 } else { P2 };
    if board.is_empty() {
        return (board, turn, None);
    }
    let last_mover = if board.len() % 2 == 1 { P1 } else { P2 };
    let w = winner_of(&board, last_mover, goals, ignored, mover_advantage);
    (board, turn, w)
}

pub struct CountArgs<'a> {
    pub starts_with: &'a [u8],
    pub min_length: usize,
    pub max_length: usize,
    pub goal: GoalKind,
    pub human_seat: u8,
    pub bot_depth: i32,
    pub goals: &'a Goals,
    pub rare_draws: bool,
    pub mover_advantage: bool,
    pub stop_after: Option<u32>,
    pub bot_depth_mid: Option<i32>,
    pub bot_depth_end: Option<i32>,
    pub mid_end: Option<usize>,
}

pub fn count_solutions(args: CountArgs<'_>) -> u32 {
    let use_phased = args.bot_depth_mid.is_some()
        && args.bot_depth_end.is_some()
        && args.mid_end.is_some();

    let mut ignored = Ignored::new();
    let (board, turn, prefix_winner) = game_from_prefix(
        args.starts_with,
        args.goals,
        &ignored,
        args.mover_advantage,
    );
    if prefix_winner.is_some() {
        return 0;
    }

    type BotKey = (Vec<u8>, u8, i32, u64);
    let mut bot_cache: HashMap<BotKey, u8> = HashMap::new();

    fn ignored_hash(ignored: &Ignored) -> u64 {
        use std::collections::hash_map::DefaultHasher;
        use std::hash::{Hash, Hasher};
        let mut pats: Vec<&Vec<u8>> = ignored.iter().collect();
        pats.sort();
        let mut h = DefaultHasher::new();
        for p in pats {
            p.hash(&mut h);
        }
        h.finish()
    }

    let mut found: u32 = 0;

    fn walk(
        board_l: &[u8],
        turn: u8,
        found: &mut u32,
        bot_cache: &mut HashMap<BotKey, u8>,
        ignored: &mut Ignored,
        args: &CountArgs<'_>,
        use_phased: bool,
    ) {
        if let Some(stop) = args.stop_after {
            if *found > stop {
                return;
            }
        }
        let n = board_l.len();
        if n > args.max_length {
            return;
        }

        let depth_at = |n: usize| -> i32 {
            if use_phased {
                puzzle_bot_depth_at(
                    n,
                    args.mid_end.unwrap(),
                    args.bot_depth_mid.unwrap(),
                    args.bot_depth_end.unwrap(),
                )
            } else {
                args.bot_depth
            }
        };

        let choices: Vec<u8> = if turn == args.human_seat {
            vec![0, 1]
        } else {
            let depth = depth_at(n);
            let key = (
                board_l.to_vec(),
                turn,
                depth,
                ignored_hash(ignored),
            );
            let choice = if let Some(&c) = bot_cache.get(&key) {
                c
            } else {
                let c = bot_choose(
                    board_l,
                    turn,
                    depth,
                    args.goals,
                    ignored,
                    args.rare_draws,
                    args.mover_advantage,
                );
                bot_cache.insert(key, c);
                c
            };
            vec![choice]
        };

        for &choice in &choices {
            if let Some(stop) = args.stop_after {
                if *found > stop {
                    return;
                }
            }
            let saved_ignored = ignored.clone();
            let mut b = board_l.to_vec();
            let (_nxt, result) = apply_move(
                &mut b,
                turn,
                choice,
                args.goals,
                ignored,
                args.rare_draws,
                args.mover_advantage,
            );
            let length = b.len();
            match args.goal {
                GoalKind::Draw => {
                    if matches!(result, Some(r) if r == P1 as i8 || r == P2 as i8) {
                        // decisive — fail
                    } else if length >= args.min_length {
                        if length <= args.max_length {
                            *found += 1;
                        }
                    } else if result.is_none() && length < args.max_length {
                        walk(&b, _nxt, found, bot_cache, ignored, args, use_phased);
                    }
                }
                _ => {
                    if let Some(res) = result {
                        if length >= args.min_length
                            && length <= args.max_length
                            && goal_met(
                                Some(res),
                                args.goal,
                                args.human_seat,
                                Some(length),
                                Some(args.min_length),
                                Some(args.max_length),
                            )
                        {
                            *found += 1;
                        }
                    } else if length < args.max_length {
                        walk(&b, _nxt, found, bot_cache, ignored, args, use_phased);
                    }
                }
            }
            ignored.clear();
            ignored.extend(saved_ignored);
        }
    }

    walk(
        &board,
        turn,
        &mut found,
        &mut bot_cache,
        &mut ignored,
        &args,
        use_phased,
    );
    found
}
