//! field <simdata.json> [threads]: one battle per request line (stdin) on the corrected engine, one reply line per battle (stdout, any order).
//!   {"id":…,"spec":{battle options as the match builds them},"seed":n,"hp":leader pool or null,"cap":game seconds,"every":game seconds between marks (0 = none),"cut":[[game second, least damage], …]}
//!   → {"id","sec","done","hp","by":{"<player>|<uid>":damage to the leader},"marks":[…],"per":{player: result},"dead":[uid…],"err":n}
#[global_allocator]
static GLOBAL: mimalloc::MiMalloc = mimalloc::MiMalloc;
use serde_json::{json, Map, Value};
use std::io::{BufRead, Write};
use std::rc::Rc;
use std::sync::{mpsc, Arc, Mutex};
use stronghold_rs::sim::{boss::BossPool, defs::SimData, Battle, Kind};

/// damage to the leader's pool per operator; a summon's counts for the operator that owns it
fn tally(b: &Battle) -> Map<String, Value> {
    let mut m: Vec<(String, f64)> = vec![];
    for t in &b.leader_tally {
        let mut u = t.0;
        for _ in 0..4 { match (b.units[u].kind == Kind::Token, b.units[u].owner_unit) { (true, Some(o)) => u = o, _ => break } }
        let x = &b.units[u];
        let k = format!("{}|{}", x.owner_id.as_deref().unwrap_or(""), x.uid.unwrap_or(-1));
        match m.iter_mut().find(|e| e.0 == k) { Some(e) => e.1 += t.1, None => m.push((k, t.1)) }
    }
    m.into_iter().map(|(k, v)| (k, json!(v.round()))).collect()
}

fn run(data: Rc<SimData>, q: &Value) -> Value {
    let hp = q["hp"].as_f64().filter(|x| *x > 0.0);
    let mut b = Battle::with_pool(data, &q["spec"], q["seed"].as_u64().unwrap_or(1) as u32, q["spec"]["fieldId"].as_str().unwrap_or("bw"), hp.map(BossPool::shared));
    let every = q["every"].as_f64().unwrap_or(0.0);
    let cap = (q["cap"].as_f64().unwrap_or(120.0) / b.dt).ceil() as usize;
    let cuts: Vec<(f64, f64)> = q["cut"].as_array().map(|a| a.iter().filter_map(|x| Some((x[0].as_f64()?, x[1].as_f64()?))).collect()).unwrap_or_default();
    let (mut n, mut next, mut marks, mut early, mut ci) = (0usize, every, vec![], false, 0usize);
    let left = |b: &Battle| b.shared_boss.as_ref().map(|p| p.hp()).unwrap_or(0.0);
    while n < cap && !b.finished {
        b.step(); n += 1;
        let sec = n as f64 * b.dt;
        if every > 0.0 && sec + 1e-9 >= next { marks.push(Value::Object(tally(&b))); next += every; }
        if let Some(h) = hp {
            if left(&b) <= 0.0 { break; }
            if ci < cuts.len() && sec + 1e-9 >= cuts[ci].0 { if h - left(&b) < cuts[ci].1 { early = true; break; } ci += 1; }
        }
    }
    let sec = n as f64 * b.dt;
    let done = b.finished || (hp.is_some() && left(&b) <= 0.0);
    let by = tally(&b);
    let hp_left = left(&b);
    if !b.finished { b.force_end("timeout"); }
    let per = b.result.as_ref().and_then(|r| r.get("perPlayer")).cloned().unwrap_or(Value::Null);
    let dead: Vec<Value> = b.ally_units.iter().filter(|&&u| b.units[u].kind == Kind::Op && !b.units[u].alive).map(|&u| json!(b.units[u].uid)).collect();
    json!({ "id": q["id"], "sec": (sec * 1000.0).round() / 1000.0, "done": done, "early": early, "hp": hp_left, "by": by, "marks": marks, "per": per, "dead": dead, "err": b.error_count })
}

fn main() {
    let mut a = std::env::args().skip(1);
    let path = a.next().expect("field <simdata.json> [threads]");
    let threads: usize = a.next().and_then(|x| x.parse().ok()).unwrap_or(4).max(1);
    let (tx, rx) = mpsc::channel::<String>();
    let rx = Arc::new(Mutex::new(rx));
    let (otx, orx) = mpsc::channel::<String>();
    let hs: Vec<_> = (0..threads).map(|_| {
        let (rx, otx, path) = (rx.clone(), otx.clone(), path.clone());
        std::thread::Builder::new().stack_size(16 << 20).spawn(move || {
            let data = Rc::new(SimData::load(&path));
            let _ = otx.send(json!({ "ready": true }).to_string());
            loop {
                let line = { let g = rx.lock().unwrap(); g.recv() };
                let line = match line { Ok(l) => l, Err(_) => break };
                let q: Value = match serde_json::from_str(&line) { Ok(v) => v, Err(e) => { let _ = otx.send(json!({ "bad": e.to_string() }).to_string()); continue; } };
                let id = q["id"].clone();
                let t = std::time::Instant::now();
                let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| run(data.clone(), &q)));
                let mut v = match r { Ok(v) => v, Err(e) => json!({ "id": id, "panic": e.downcast_ref::<String>().cloned().or_else(|| e.downcast_ref::<&str>().map(|s| s.to_string())).unwrap_or_default() }) };
                v["ms"] = json!((t.elapsed().as_secs_f64() * 1e4).round() / 10.0);
                let _ = otx.send(v.to_string());
            }
        }).unwrap()
    }).collect();
    drop(otx);
    let out = std::thread::spawn(move || { let so = std::io::stdout(); let mut w = so.lock(); for l in orx { let _ = writeln!(w, "{}", l); let _ = w.flush(); } });
    for l in std::io::stdin().lock().lines() { let Ok(l) = l else { break }; if !l.trim().is_empty() { let _ = tx.send(l); } }
    drop(tx);
    for h in hs { let _ = h.join(); }
    let _ = out.join();
}
