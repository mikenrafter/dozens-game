//! Kissytape search hot path — `nix develop -c maturin develop --release` (from engine/).

mod count;
mod search;
mod types;
mod win;

use std::collections::HashSet;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyList;

use count::{count_solutions, CountArgs};
use search::{bot_best_move, bot_choose};
use types::{GoalKind, GoalSpec, Goals, Ignored};

fn parse_goals(obj: &Bound<'_, PyAny>) -> PyResult<Goals> {
    let seats: Vec<Bound<'_, PyAny>> = obj.extract()?;
    if seats.len() != 2 {
        return Err(PyValueError::new_err("goals must have 2 seats"));
    }
    let mut out: Goals = [[GoalSpec {
        length: 0,
        anchor: b'X',
        side_start: true,
    }; 2]; 2];
    for (s, seat_obj) in seats.iter().enumerate() {
        let seat: Vec<Bound<'_, PyAny>> = seat_obj.extract()?;
        if seat.len() != 2 {
            return Err(PyValueError::new_err("each seat needs 2 goals"));
        }
        for (g, goal_obj) in seat.iter().enumerate() {
            let goal: (u8, String, String) = goal_obj.extract()?;
            let (length, anchor_s, side_s) = goal;
            let anchor = match anchor_s.as_str() {
                "X" => b'X',
                "O" => b'O',
                _ => {
                    return Err(PyValueError::new_err(format!(
                        "bad anchor {anchor_s:?}"
                    )))
                }
            };
            let side_start = match side_s.as_str() {
                "start" => true,
                "end" => false,
                _ => {
                    return Err(PyValueError::new_err(format!("bad side {side_s:?}")))
                }
            };
            out[s][g] = GoalSpec {
                length,
                anchor,
                side_start,
            };
        }
    }
    Ok(out)
}

fn parse_ignored(obj: &Bound<'_, PyAny>) -> PyResult<Ignored> {
    let pats: Vec<String> = obj.extract()?;
    let mut out = HashSet::new();
    for s in pats {
        out.insert(s.into_bytes());
    }
    Ok(out)
}

fn sync_ignored(py_list: &Bound<'_, PyList>, ignored: &Ignored) -> PyResult<()> {
    py_list.call_method0("clear")?;
    let mut pats: Vec<&Vec<u8>> = ignored.iter().collect();
    pats.sort();
    for p in pats {
        let s = String::from_utf8_lossy(p).into_owned();
        py_list.call_method1("append", (s,))?;
    }
    Ok(())
}

fn board_bytes(board: &str) -> PyResult<Vec<u8>> {
    let b = board.as_bytes();
    if b.iter().any(|&c| c != b'X' && c != b'O') {
        return Err(PyValueError::new_err("board must be X/O only"));
    }
    Ok(b.to_vec())
}

/// Pick choice index 0 (X) or 1 (O), including intentional blunders.
/// `ignored` is an in/out list of pattern strings (synced after the call).
#[pyfunction]
#[pyo3(signature = (board, bot, depth, goals, rare_draws, mover_advantage, ignored))]
fn choose(
    board: &str,
    bot: u8,
    depth: i32,
    goals: &Bound<'_, PyAny>,
    rare_draws: bool,
    mover_advantage: bool,
    ignored: Bound<'_, PyList>,
) -> PyResult<u8> {
    let goals = parse_goals(goals)?;
    let ig = parse_ignored(&ignored)?;
    let board = board_bytes(board)?;
    let choice = bot_choose(
        &board,
        bot,
        depth,
        &goals,
        &ig,
        rare_draws,
        mover_advantage,
    );
    // Search restores ignore set; sync anyway for API contract.
    sync_ignored(&ignored, &ig)?;
    Ok(choice)
}

/// Return (choice_index, score) with no intentional blunders.
#[pyfunction]
#[pyo3(signature = (board, bot, depth, goals, rare_draws, mover_advantage, ignored))]
fn best_move(
    board: &str,
    bot: u8,
    depth: i32,
    goals: &Bound<'_, PyAny>,
    rare_draws: bool,
    mover_advantage: bool,
    ignored: Bound<'_, PyList>,
) -> PyResult<(u8, i64)> {
    let goals = parse_goals(goals)?;
    let ig = parse_ignored(&ignored)?;
    let board = board_bytes(board)?;
    let mut cache = None;
    let (choice, score) = bot_best_move(
        &board,
        bot,
        depth,
        &goals,
        &ig,
        rare_draws,
        mover_advantage,
        &mut cache,
    );
    sync_ignored(&ignored, &ig)?;
    Ok((choice, score))
}

/// Count human move sequences that hit `goal` inside [min_length, max_length].
#[pyfunction(name = "count_solutions")]
#[pyo3(signature = (
    starts_with,
    min_length,
    max_length,
    goal,
    human_seat,
    bot_depth,
    goals,
    rare_draws,
    mover_advantage,
    stop_after=None,
    bot_depth_mid=None,
    bot_depth_end=None,
    mid_end=None,
))]
fn count_solutions_py(
    starts_with: Vec<String>,
    min_length: usize,
    max_length: usize,
    goal: &str,
    human_seat: u8,
    bot_depth: i32,
    goals: &Bound<'_, PyAny>,
    rare_draws: bool,
    mover_advantage: bool,
    stop_after: Option<u32>,
    bot_depth_mid: Option<i32>,
    bot_depth_end: Option<i32>,
    mid_end: Option<usize>,
) -> PyResult<u32> {
    if rare_draws && mover_advantage {
        return Err(PyValueError::new_err(
            "rare_draws and mover_advantage are mutually exclusive",
        ));
    }
    let goal = GoalKind::parse(goal)
        .ok_or_else(|| PyValueError::new_err(format!("bad goal {goal:?}")))?;
    let goals = parse_goals(goals)?;
    let mut prefix = Vec::with_capacity(starts_with.len());
    for s in &starts_with {
        if s.len() != 1 || (s.as_bytes()[0] != b'X' && s.as_bytes()[0] != b'O') {
            return Err(PyValueError::new_err("starts_with entries must be X/O"));
        }
        prefix.push(s.as_bytes()[0]);
    }
    Ok(count_solutions(CountArgs {
        starts_with: &prefix,
        min_length,
        max_length,
        goal,
        human_seat,
        bot_depth,
        goals: &goals,
        rare_draws,
        mover_advantage,
        stop_after,
        bot_depth_mid,
        bot_depth_end,
        mid_end,
    }))
}

#[pymodule]
fn kissytape_engine(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(choose, m)?)?;
    m.add_function(wrap_pyfunction!(best_move, m)?)?;
    m.add_function(wrap_pyfunction!(count_solutions_py, m)?)?;
    Ok(())
}
