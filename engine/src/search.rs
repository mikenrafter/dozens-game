//! Minimax search and move selection (port of bots.py hot path).

use std::collections::HashMap;
use std::collections::hash_map::DefaultHasher;
use std::hash::{Hash, Hasher};

use crate::types::{other, Goals, Ignored, SYMBOLS, WIN_SCORE, P1, P2};
use crate::win::{player_wins, run_counts, winning_patterns};

fn ignored_hash(ignored: &Ignored) -> u64 {
    let mut pats: Vec<&Vec<u8>> = ignored.iter().collect();
    pats.sort();
    let mut h = DefaultHasher::new();
    for p in pats {
        p.hash(&mut h);
    }
    h.finish()
}

type CacheKey = (Vec<u8>, u8, u8, i32, i32, u64, bool, bool);
type Cache = HashMap<CacheKey, i64>;

fn resolve_rare_simultaneous(
    board: &[u8],
    bot: u8,
    goals: &Goals,
    ignored: &mut Ignored,
) -> Option<i64> {
    let opp = other(bot);
    while player_wins(board, bot, goals, ignored) && player_wins(board, opp, goals, ignored) {
        let mut pats: Ignored = Ignored::new();
        for p in winning_patterns(board, bot, goals, ignored) {
            pats.insert(p);
        }
        for p in winning_patterns(board, opp, goals, ignored) {
            pats.insert(p);
        }
        let new: Vec<Vec<u8>> = pats.into_iter().filter(|p| !ignored.contains(p)).collect();
        if new.is_empty() {
            return Some(0);
        }
        for p in new {
            ignored.insert(p);
        }
    }
    if player_wins(board, bot, goals, ignored) {
        return Some(WIN_SCORE);
    }
    if player_wins(board, opp, goals, ignored) {
        return Some(-WIN_SCORE);
    }
    None
}

/// Terminal score for `bot`, or None if not terminal. May extend `ignored`.
pub fn outcome(
    board: &[u8],
    bot: u8,
    goals: &Goals,
    ignored: &mut Ignored,
    rare_draws: bool,
    mover_advantage: bool,
) -> Option<i64> {
    let opp = other(bot);
    let bot_wins = player_wins(board, bot, goals, ignored);
    let opp_wins = player_wins(board, opp, goals, ignored);
    if bot_wins && opp_wins {
        if mover_advantage {
            let last = if board.len() % 2 == 1 { P1 } else { P2 };
            return Some(if bot == last { WIN_SCORE } else { -WIN_SCORE });
        }
        if rare_draws {
            return resolve_rare_simultaneous(board, bot, goals, ignored);
        }
        return Some(0);
    }
    if bot_wins {
        return Some(WIN_SCORE);
    }
    if opp_wins {
        return Some(-WIN_SCORE);
    }
    None
}

pub fn evaluate(
    board: &[u8],
    bot: u8,
    goals: &Goals,
    ignored: &mut Ignored,
    rare_draws: bool,
    mover_advantage: bool,
) -> i64 {
    if let Some(term) = outcome(board, bot, goals, ignored, rare_draws, mover_advantage) {
        return term;
    }
    let opp = other(bot);
    let (b3, b4) = run_counts(board, bot, goals, ignored);
    let (o3, o4) = run_counts(board, opp, goals, ignored);
    (b3.max(b4) as i64) * 100
        + (b3 as i64) * 4
        + (b4 as i64) * 5
        - (o3.max(o4) as i64) * 80
        - (o3 as i64) * 3
        - (o4 as i64) * 4
}

fn with_ignored_base<R>(
    ignored: &mut Ignored,
    base: &Ignored,
    f: impl FnOnce(&mut Ignored) -> R,
) -> R {
    ignored.clear();
    ignored.extend(base.iter().cloned());
    f(ignored)
}

fn immediate_move_score(
    board: &[u8],
    sym: u8,
    bot: u8,
    ply_after: i32,
    goals: &Goals,
    ignored: &mut Ignored,
    rare_draws: bool,
    mover_advantage: bool,
) -> Option<i64> {
    let mut nxt = board.to_vec();
    nxt.push(sym);
    let term = outcome(&nxt, bot, goals, ignored, rare_draws, mover_advantage)?;
    if term == WIN_SCORE {
        Some(WIN_SCORE - ply_after as i64)
    } else if term == -WIN_SCORE {
        Some(-WIN_SCORE + ply_after as i64)
    } else {
        Some(0)
    }
}

fn opp_has_immediate_win(
    board: &[u8],
    bot: u8,
    goals: &Goals,
    ignored: &Ignored,
    rare_draws: bool,
    mover_advantage: bool,
) -> bool {
    let base = ignored.clone();
    let settled = {
        let mut tmp = Ignored::new();
        with_ignored_base(&mut tmp, &base, |ig| {
            if outcome(board, bot, goals, ig, rare_draws, mover_advantage).is_some() {
                return None;
            }
            Some(ig.clone())
        })
    };
    let Some(settled) = settled else {
        return false;
    };
    for &sym in &SYMBOLS {
        let mut tmp = Ignored::new();
        let hit = with_ignored_base(&mut tmp, &settled, |ig| {
            let mut nxt = board.to_vec();
            nxt.push(sym);
            outcome(&nxt, bot, goals, ig, rare_draws, mover_advantage) == Some(-WIN_SCORE)
        });
        if hit {
            return true;
        }
    }
    false
}

fn horizon_score(
    board: &[u8],
    turn: u8,
    bot: u8,
    ply: i32,
    goals: &Goals,
    ignored: &Ignored,
    rare_draws: bool,
    mover_advantage: bool,
) -> i64 {
    let base = ignored.clone();
    if turn != bot {
        let mut saw_draw = false;
        for &sym in &SYMBOLS {
            let mut tmp = Ignored::new();
            let scored = with_ignored_base(&mut tmp, &base, |ig| {
                immediate_move_score(board, sym, bot, ply + 1, goals, ig, rare_draws, mover_advantage)
            });
            if let Some(scored) = scored {
                if scored <= -WIN_SCORE / 2 {
                    return scored;
                }
                if scored == 0 {
                    saw_draw = true;
                }
            }
        }
        if saw_draw {
            return 0;
        }
        let mut tmp = Ignored::new();
        return with_ignored_base(&mut tmp, &base, |ig| {
            evaluate(board, bot, goals, ig, rare_draws, mover_advantage)
        });
    }

    let mut saw_loss = false;
    let mut saw_draw = false;
    let mut quiet: Vec<u8> = Vec::new();
    for &sym in &SYMBOLS {
        let mut tmp = Ignored::new();
        let scored = with_ignored_base(&mut tmp, &base, |ig| {
            immediate_move_score(board, sym, bot, ply + 1, goals, ig, rare_draws, mover_advantage)
        });
        match scored {
            None => quiet.push(sym),
            Some(scored) => {
                if scored >= WIN_SCORE / 2 {
                    return scored;
                }
                if scored <= -WIN_SCORE / 2 {
                    saw_loss = true;
                } else if scored == 0 {
                    saw_draw = true;
                }
            }
        }
    }

    if !quiet.is_empty() {
        if quiet.iter().all(|&sym| {
            let mut nxt = board.to_vec();
            nxt.push(sym);
            opp_has_immediate_win(&nxt, bot, goals, &base, rare_draws, mover_advantage)
        }) {
            return -WIN_SCORE + ply as i64 + 2;
        }
        let mut tmp = Ignored::new();
        return with_ignored_base(&mut tmp, &base, |ig| {
            evaluate(board, bot, goals, ig, rare_draws, mover_advantage)
        });
    }

    if saw_loss {
        return -WIN_SCORE + ply as i64 + 1;
    }
    if saw_draw {
        return 0;
    }
    let mut tmp = Ignored::new();
    with_ignored_base(&mut tmp, &base, |ig| {
        evaluate(board, bot, goals, ig, rare_draws, mover_advantage)
    })
}

pub fn bot_search(
    board: &[u8],
    turn: u8,
    bot: u8,
    depth: i32,
    ply: i32,
    goals: &Goals,
    ignored: &mut Ignored,
    rare_draws: bool,
    mover_advantage: bool,
    cache: &mut Option<Cache>,
) -> i64 {
    let enter_ignored = ignored.clone();
    let cache_key = if cache.is_some() {
        Some((
            board.to_vec(),
            turn,
            bot,
            depth,
            ply,
            ignored_hash(ignored),
            rare_draws,
            mover_advantage,
        ))
    } else {
        None
    };
    if let (Some(c), Some(key)) = (cache.as_ref(), cache_key.as_ref()) {
        if let Some(&hit) = c.get(key) {
            return hit;
        }
    }

    let val = {
        let term = outcome(board, bot, goals, ignored, rare_draws, mover_advantage);
        match term {
            Some(WIN_SCORE) => WIN_SCORE - ply as i64,
            Some(x) if x == -WIN_SCORE => -WIN_SCORE + ply as i64,
            Some(0) => 0,
            Some(_) => 0, // unreachable for our outcomes
            None => {
                let node_ignored = ignored.clone();
                if depth == 0 {
                    horizon_score(
                        board,
                        turn,
                        bot,
                        ply,
                        goals,
                        &node_ignored,
                        rare_draws,
                        mover_advantage,
                    )
                } else {
                    let maximizing = turn == bot;
                    if maximizing {
                        let mut best = -WIN_SCORE * 2;
                        for &sym in &SYMBOLS {
                            let mut tmp = Ignored::new();
                            let child = with_ignored_base(&mut tmp, &node_ignored, |ig| {
                                if let Some(scored) = immediate_move_score(
                                    board,
                                    sym,
                                    bot,
                                    ply + 1,
                                    goals,
                                    ig,
                                    rare_draws,
                                    mover_advantage,
                                ) {
                                    scored
                                } else {
                                    let mut nxt = board.to_vec();
                                    nxt.push(sym);
                                    bot_search(
                                        &nxt,
                                        other(turn),
                                        bot,
                                        depth - 1,
                                        ply + 1,
                                        goals,
                                        ig,
                                        rare_draws,
                                        mover_advantage,
                                        cache,
                                    )
                                }
                            });
                            if child > best {
                                best = child;
                            }
                        }
                        best
                    } else {
                        let mut best = WIN_SCORE * 2;
                        let mut quiet: Vec<u8> = Vec::new();
                        let mut immediate_loss: Option<i64> = None;
                        for &sym in &SYMBOLS {
                            let mut tmp = Ignored::new();
                            let scored = with_ignored_base(&mut tmp, &node_ignored, |ig| {
                                immediate_move_score(
                                    board,
                                    sym,
                                    bot,
                                    ply + 1,
                                    goals,
                                    ig,
                                    rare_draws,
                                    mover_advantage,
                                )
                            });
                            match scored {
                                None => quiet.push(sym),
                                Some(scored) => {
                                    if scored <= -WIN_SCORE / 2 {
                                        if immediate_loss.is_none()
                                            || scored < immediate_loss.unwrap()
                                        {
                                            immediate_loss = Some(scored);
                                        }
                                    } else if scored < best {
                                        best = scored;
                                    }
                                }
                            }
                        }
                        if let Some(loss) = immediate_loss {
                            loss
                        } else {
                            for &sym in &quiet {
                                let mut tmp = Ignored::new();
                                let child = with_ignored_base(&mut tmp, &node_ignored, |ig| {
                                    let mut nxt = board.to_vec();
                                    nxt.push(sym);
                                    bot_search(
                                        &nxt,
                                        other(turn),
                                        bot,
                                        depth - 1,
                                        ply + 1,
                                        goals,
                                        ig,
                                        rare_draws,
                                        mover_advantage,
                                        cache,
                                    )
                                });
                                if child < best {
                                    best = child;
                                }
                            }
                            best
                        }
                    }
                }
            }
        }
    };

    if let (Some(c), Some(key)) = (cache.as_mut(), cache_key) {
        c.insert(key, val);
    }
    ignored.clear();
    ignored.extend(enter_ignored);
    val
}

pub fn bot_best_move(
    board: &[u8],
    bot: u8,
    depth: i32,
    goals: &Goals,
    ignored: &Ignored,
    rare_draws: bool,
    mover_advantage: bool,
    cache: &mut Option<Cache>,
) -> (u8, i64) {
    let root_ignored = ignored.clone();
    let mut best_i: u8 = 0;
    let mut best_val = -WIN_SCORE * 2;
    for (i, &sym) in SYMBOLS.iter().enumerate() {
        let mut tmp = Ignored::new();
        let val = with_ignored_base(&mut tmp, &root_ignored, |ig| {
            let mut nxt = board.to_vec();
            nxt.push(sym);
            match outcome(&nxt, bot, goals, ig, rare_draws, mover_advantage) {
                Some(WIN_SCORE) => WIN_SCORE - 1,
                Some(x) if x == -WIN_SCORE => -WIN_SCORE + 1,
                Some(0) => 0,
                Some(_) => 0,
                None => {
                    if opp_has_immediate_win(&nxt, bot, goals, ig, rare_draws, mover_advantage) {
                        -WIN_SCORE + 2
                    } else {
                        bot_search(
                            &nxt,
                            other(bot),
                            bot,
                            depth - 1,
                            1,
                            goals,
                            ig,
                            rare_draws,
                            mover_advantage,
                            cache,
                        )
                    }
                }
            }
        });
        if val > best_val {
            best_val = val;
            best_i = i as u8;
        }
    }
    (best_i, best_val)
}

pub fn bot_choose(
    board: &[u8],
    bot: u8,
    depth: i32,
    goals: &Goals,
    ignored: &Ignored,
    rare_draws: bool,
    mover_advantage: bool,
) -> u8 {
    let mut cache: Option<Cache> = None;
    let (best_i, _) = bot_best_move(
        board,
        bot,
        depth,
        goals,
        ignored,
        rare_draws,
        mover_advantage,
        &mut cache,
    );
    let move_n = (board.len() / 2) + 1;
    if move_n as i32 % (depth + 1) == 0 {
        let wrong = 1 - best_i;
        let root_ignored = ignored.clone();
        if depth != 2 && depth != 3 {
            let mut tmp = Ignored::new();
            let take_win = with_ignored_base(&mut tmp, &root_ignored, |ig| {
                let mut nxt = board.to_vec();
                nxt.push(SYMBOLS[best_i as usize]);
                outcome(&nxt, bot, goals, ig, rare_draws, mover_advantage) == Some(WIN_SCORE)
            });
            if take_win {
                return best_i;
            }
        }
        if depth > 3 {
            let mut tmp = Ignored::new();
            let skip = with_ignored_base(&mut tmp, &root_ignored, |ig| {
                let mut nxt = board.to_vec();
                nxt.push(SYMBOLS[wrong as usize]);
                if outcome(&nxt, bot, goals, ig, rare_draws, mover_advantage) == Some(-WIN_SCORE)
                {
                    return true;
                }
                opp_has_immediate_win(&nxt, bot, goals, ig, rare_draws, mover_advantage)
            });
            if skip {
                return best_i;
            }
        }
        return wrong;
    }
    best_i
}
