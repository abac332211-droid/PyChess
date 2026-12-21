#!/usr/bin/env python3
"""Paired-color cross-play of PyChess difficulty profiles against Stockfish 19."""
from __future__ import annotations
import argparse, hashlib, io, json, os, platform, random, sys, time
from datetime import datetime, timezone
from pathlib import Path
import chess, chess.engine, chess.pgn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)) if str(ROOT) not in sys.path else None
from educational_arrows.server import EngineBridge, OPPONENT_PROFILES
from tools.benchmark_opponent_strength import OPENINGS, validate_openings

SF_MIN, SF_MAX, BOOTSTRAPS = 1320, 3190, 10000

def wilson(w, n):
    if not n: return None
    z=1.959963984540054; p=w/n; d=1+z*z/n
    c=(p+z*z/(2*n))/d
    r=z*((p*(1-p)/n+z*z/(4*n*n))**0.5)/d
    return [max(0,c-r),min(1,c+r)]

def sign_p(w,l):
    import math
    n=w+l
    if not n: return None
    return min(1.0,2*sum(math.comb(n,k) for k in range(min(w,l)+1))/(2**n))

def bootstrap(values, seed):
    if len(values)<2: return [values[0],values[0]]
    rng=random.Random(seed); n=len(values)
    sims=sorted(sum(values[rng.randrange(n)] for _ in range(n))/n for _ in range(BOOTSTRAPS))
    return [sims[int(.025*(len(sims)-1))],sims[int(.975*(len(sims)-1))]]

def summarize(pairs, requested, seed):
    good=[p for p in pairs if len(p.get("games",[]))==2 and all(g.get("score_pychess") is not None for g in p["games"])]
    incomplete=len(pairs)-len(good)
    if incomplete or len(good)<max(requested,20):
        return {"complete_opening_pairs":len(good),"incomplete_opening_pairs":incomplete,"minimum_pairs_for_strength_verdict":20,"pychess_score":None,"score_95_ci_bootstrap":None,"pychess_pair_wins":None,"stockfish_pair_wins":None,"tied_pairs":None,"pychess_pair_win_rate_95_wilson":None,"paired_sign_test_p_two_sided":None,"verdict":"INCOMPLETE_OR_INSUFFICIENT"}
    scores=[sum(g["score_pychess"] for g in p["games"])/2 for p in good]
    mean=sum(scores)/len(scores); w=sum(x>.5 for x in scores); l=sum(x<.5 for x in scores); t=len(scores)-w-l
    ci=bootstrap(scores,seed); wi=wilson(w,w+l)
    if ci[0]>.5 and wi and wi[0]>.5: verdict="EVIDENCE_PYCHESS_STRONGER"
    elif ci[1]<.5 and wi and wi[1]<.5: verdict="EVIDENCE_STOCKFISH_STRONGER"
    else: verdict="INCONCLUSIVE"
    return {"complete_opening_pairs":len(good),"incomplete_opening_pairs":0,"minimum_pairs_for_strength_verdict":20,"pychess_score":mean,"score_95_ci_bootstrap":ci,"pychess_pair_wins":w,"stockfish_pair_wins":l,"tied_pairs":t,"pychess_pair_win_rate_95_wilson":wi,"paired_sign_test_p_two_sided":sign_p(w,l),"verdict":verdict,"elo_estimate":None,"elo_note":"No Elo conversion: cross-play against UCI_Elo-limited Stockfish under a different per-move budget is not a calibrated rating pool."}

def summarize_search_samples(samples):
    """Summarize per-move engine telemetry without inventing missing counters."""
    node_samples = [x["nodes"] for x in samples if type(x.get("nodes")) is int and x["nodes"] >= 0]
    elapsed_samples = [x["elapsed_ms"] for x in samples if type(x.get("elapsed_ms")) in (int, float) and x["elapsed_ms"] >= 0]
    total_nodes = sum(node_samples)
    total_elapsed_ms = sum(elapsed_samples)
    depths = {}
    stops = {}
    for sample in samples:
        depth = sample.get("depth")
        if type(depth) is int and depth >= 0:
            depths[str(depth)] = depths.get(str(depth), 0) + 1
        reason = sample.get("stop_reason")
        if isinstance(reason, str) and reason:
            stops[reason] = stops.get(reason, 0) + 1
    complete = sum(sample.get("multipv_complete") is True for sample in samples)
    incomplete = sum(sample.get("multipv_complete") is False for sample in samples)
    return {
        "search_count": len(samples),
        "node_count_samples": len(node_samples),
        "total_nodes": total_nodes if node_samples else None,
        "total_elapsed_ms": round(total_elapsed_ms, 3),
        "weighted_nps": round(total_nodes * 1000 / total_elapsed_ms) if node_samples and total_elapsed_ms > 0 else None,
        "depth_counts": depths,
        "stop_reason_counts": stops,
        "multipv_complete_searches": complete,
        "multipv_incomplete_searches": incomplete,
    }


def save_json(path,data):
    path.parent.mkdir(parents=True,exist_ok=True); tmp=path.with_name(path.name+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8"); tmp.replace(path)

def sha256(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
    return h.hexdigest()

def stockfish_configuration(anchor):
    """Return the complete, explicit UCI configuration for one benchmark game."""
    cfg={"Threads":1,"Hash":32,"UCI_LimitStrength":anchor is not None}
    if anchor is not None:
        cfg["UCI_Elo"]=anchor
    return cfg


def open_stockfish(path, anchor):
    e=chess.engine.SimpleEngine.popen_uci(path,timeout=15)
    try:
        cfg=stockfish_configuration(anchor)
        required=set(cfg)
        if not required.issubset(e.options):
            missing=", ".join(sorted(required-set(e.options)))
            raise RuntimeError(f"Stockfish missing required UCI options: {missing}")
        # UCI has no standard get-option/read-back command. configure() sends
        # the exact setoption commands; ping() verifies the engine is ready
        # after processing them. The requested values are recorded per game.
        e.configure(cfg)
        e.ping()
        return e
    except BaseException:
        e.quit()
        raise


def _score_from_outcome(outcome, py_white):
    """Return PyChess's score for a completed python-chess Outcome."""
    if outcome is None:
        raise ValueError("Cannot score a non-terminal game")
    if outcome.winner is None:
        return 0.5
    return 1.0 if outcome.winner == py_white else 0.0


def _pgn_result_tag(score_pychess, py_white):
    """Translate a PyChess-perspective score to the PGN white/black result."""
    if score_pychess is None:
        return "*"
    if score_pychess == 0.5:
        return "1/2-1/2"
    py_won = score_pychess == 1.0
    white_won = py_won if py_white else not py_won
    return "1-0" if white_won else "0-1"


def _push_legal_move(board, move, source):
    """Reject an illegal move before mutating the authoritative game board."""
    if move not in board.legal_moves:
        raise RuntimeError(f"{source} returned illegal move {move.uci()}")
    board.push(move)


def _close_engines(py, sf):
    """Close both engine processes even if the first close operation fails."""
    try:
        py.close()
    finally:
        if sf is not None:
            sf.quit()

def play(level, anchor, sf_path, opening, line, py_white, sf_time, max_plies):
    board=chess.Board(); game=chess.pgn.Game(); node=game
    game.headers.update({"Event":"PyChess vs Stockfish 19 level benchmark","Site":"GitHub Actions","Date":datetime.now(timezone.utc).strftime("%Y.%m.%d"),"Round":opening,"Opening":opening,"White":f"PyChess level {level}" if py_white else "Stockfish 19","Black":"Stockfish 19" if py_white else f"PyChess level {level}","StockfishUciElo":"full-strength" if anchor is None else str(anchor)})
    for u in line:
        m=chess.Move.from_uci(u)
        _push_legal_move(board,m,f"Opening {opening}")
        node=node.add_variation(m)
    py=EngineBridge(); sf=None; pysec=sfsec=0.0; pymoves=sfmoves=0; py_searches=[]; sf_searches=[]; history=[m.uci() for m in board.move_stack]
    try:
        sf=open_stockfish(sf_path,anchor)
        while True:
            outcome=board.outcome(claim_draw=True)
            if outcome is not None:
                termination=outcome.termination.name.lower(); break
            if board.ply()>=max_plies:
                termination="ply_cap_censored"; break
            py_turn=(board.turn==chess.WHITE)==py_white
            start=time.perf_counter()
            if py_turn:
                analysis=py.best_move_analysis_for_level(board.fen(en_passant="fen"),level=level,history=history,start_fen=chess.STARTING_FEN)
                pysec+=time.perf_counter()-start
                u=analysis.get("move")
                py_searches.append({"move":u,"depth":analysis.get("depth"),"nodes":analysis.get("nodes"),"nps":analysis.get("nps"),"elapsed_ms":analysis.get("elapsedMs"),"stop_reason":analysis.get("stopReason"),"multipv_complete":analysis.get("multipv_complete")})
                if not u: raise RuntimeError(f"PyChess level {level} returned no move")
                move=chess.Move.from_uci(u)
                _push_legal_move(board,move,"PyChess")
                pymoves+=1
            else:
                result=sf.play(board,chess.engine.Limit(time=sf_time),info=chess.engine.INFO_ALL); sfsec+=time.perf_counter()-start
                move=result.move
                sf_info=result.info or {}
                sf_elapsed=sf_info.get("time")
                sf_searches.append({"move":move.uci() if move is not None else None,"depth":sf_info.get("depth"),"seldepth":sf_info.get("seldepth"),"nodes":sf_info.get("nodes"),"nps":sf_info.get("nps"),"elapsed_ms":round(sf_elapsed*1000,3) if isinstance(sf_elapsed,(int,float)) else None})
                if move is None: raise RuntimeError("Stockfish returned no move")
                _push_legal_move(board,move,"Stockfish")
                sfmoves+=1
            history.append(move.uci()); node=node.add_variation(move)
        if termination=="ply_cap_censored":
            score=None
        else:
            score=_score_from_outcome(outcome,py_white)
        result_tag=_pgn_result_tag(score,py_white)
        game.headers["Result"]=result_tag; game.headers["Termination"]=termination; game.headers["PlyCount"]=str(board.ply())
        pgn=io.StringIO(); pgn.write(game.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False))+"\n\n")
        rec={"opening":opening,"pychess_is_white":py_white,"score_pychess":score,"termination":termination,"plies":board.ply(),"moves_uci":history,"final_fen":board.fen(en_passant="fen"),"pychess_search_seconds":round(pysec,6),"stockfish_search_seconds":round(sfsec,6),"stockfish_uci_configuration":stockfish_configuration(anchor),"pychess_moves":pymoves,"stockfish_moves":sfmoves,"pychess_searches":py_searches,"stockfish_searches":sf_searches,"pychess_search_summary":summarize_search_samples(py_searches),"stockfish_search_summary":summarize_search_samples(sf_searches)}
        return rec,pgn.getvalue()
    finally:
        _close_engines(py,sf)

def run(a):
    validate_openings()
    levels=[int(x) for x in a.levels.split(",")]
    if not levels or len(set(levels))!=len(levels) or any(x not in OPPONENT_PROFILES for x in levels): raise ValueError("Invalid levels")
    anchors=[]
    for x in a.stockfish_elo.split(","):
        x=x.strip().lower()
        if x=="full": anchors.append(None)
        else:
            v=int(x)
            if not SF_MIN<=v<=SF_MAX: raise ValueError(f"Stockfish UCI_Elo must be {SF_MIN}..{SF_MAX}")
            anchors.append(v)
    if not anchors or len(set(anchors))!=len(anchors): raise ValueError("Invalid or duplicate Stockfish anchors")
    if not 2<=a.pairs<=len(OPENINGS): raise ValueError(f"pairs must be 2..{len(OPENINGS)}")
    if not .05<=a.move_time<=5: raise ValueError("move-time must be 0.05..5 seconds")
    if not 40<=a.max_plies<=500: raise ValueError("max-plies must be 40..500")
    probe=chess.engine.SimpleEngine.popen_uci(a.stockfish,timeout=15)
    try: sf_id=probe.id.copy(); sf_options=sorted(probe.options)
    finally: probe.quit()
    rng=random.Random(a.seed); chosen=list(OPENINGS); rng.shuffle(chosen); chosen=chosen[:a.pairs]
    report={"schema_version":2,"started_at_utc":datetime.now(timezone.utc).isoformat(),"completed_at_utc":None,"repository_commit":os.environ.get("GITHUB_SHA"),"experiment":"pychess_level_vs_stockfish19_anchors","environment":{"python":platform.python_version(),"platform":platform.platform(),"machine":platform.machine()},"pychess_profiles":{str(n):OPPONENT_PROFILES[n] for n in levels},"stockfish":{"identity":sf_id,"binary_sha256":sha256(a.stockfish),"release":"official Stockfish 19 tag sf_19","uci_options":sf_options},"protocol":{"opening_set":"legacy-openings-v1","pairs_per_configuration":a.pairs,"games_per_configuration":2*a.pairs,"color_swap":True,"pychess_search":"native depth/MultiPV profile; no book","stockfish_search":f"{a.move_time:.3f}s per move; Threads=1; Hash=32MB; explicit UCI_LimitStrength; no book", "uci_option_verification":"UCI has no standard option read-back; exact setoption values are sent and ping confirms readiness after processing. Requested values are recorded per game.","resource_caveat":"Not equal budgets: PyChess uses depth-limited profiles, Stockfish uses a fixed per-move time. Both search times are recorded.","stockfish_uci_elo":"1320..3190 are Stockfish-internal strength anchors, not human/FIDE ratings; full disables UCI_LimitStrength.","draw_policy":"automatic endings plus valid claimable threefold/fifty-move draws; no synthetic adjudication","max_plies":a.max_plies,"ply_cap":"censored, not a draw; incomplete pair blocks verdict","bootstrap_resamples":BOOTSTRAPS,"bootstrap_unit":"two-game color-swapped opening pair"},"seed":a.seed,"opening_names":[n for n,_ in chosen],"configurations":[]}
    pgn_path=a.output.with_suffix(".pgn"); pgn_path.parent.mkdir(parents=True,exist_ok=True); pgn_path.write_text("",encoding="utf-8")
    configs=[(n,e) for n in levels for e in anchors]
    for ci,(level,anchor) in enumerate(configs,1):
        name="full" if anchor is None else str(anchor); cfg={"pychess_level":level,"stockfish_uci_elo":name,"pairs":[]}; report["configurations"].append(cfg)
        for pi,(opening,line) in enumerate(chosen,1):
            pair={"opening":opening,"games":[]}; cfg["pairs"].append(pair)
            for gi,white in enumerate((True,False),1):
                print(f"[{ci}/{len(configs)}] PyChess {level} vs SF {name}: {opening} game {gi}/2",flush=True)
                rec,pgn=play(level,anchor,a.stockfish,opening,line,white,a.move_time,a.max_plies)
                pair["games"].append(rec)
                with pgn_path.open("a",encoding="utf-8") as f: f.write(pgn)
                cfg["summary"]=summarize(cfg["pairs"],a.pairs,a.seed+level*10000+(anchor or 0))
                report["last_completed_game"]={"level":level,"stockfish_anchor":name,"opening":opening,"game":gi,"termination":rec["termination"]}
                save_json(a.output,report)
        cfg["summary"]=summarize(cfg["pairs"],a.pairs,a.seed+level*10000+(anchor or 0)); save_json(a.output,report)
    report["completed_at_utc"]=datetime.now(timezone.utc).isoformat(); report.pop("last_completed_game",None); save_json(a.output,report)
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--stockfish",required=True); p.add_argument("--levels",default="1,2,3,4,5")
    p.add_argument("--stockfish-elo",default="1320,1600,1900,2200,2500,full")
    p.add_argument("--pairs",type=int,default=20); p.add_argument("--seed",type=int,default=20261221)
    p.add_argument("--move-time",type=float,default=.25); p.add_argument("--max-plies",type=int,default=500)
    p.add_argument("--output",type=Path,default=Path("artifacts/stockfish-level-benchmark.json")); a=p.parse_args()
    try: report=run(a)
    except (ValueError,RuntimeError,TimeoutError,chess.engine.EngineError) as e:
        print(f"Benchmark failed closed: {e}",file=sys.stderr); return 2
    for c in report["configurations"]:
        print(f"PyChess {c['pychess_level']} vs Stockfish {c['stockfish_uci_elo']}: {c['summary']['verdict']} score={c['summary']['pychess_score']}",flush=True)
    return 0 if all(c["summary"]["incomplete_opening_pairs"]==0 and c["summary"]["complete_opening_pairs"]==a.pairs for c in report["configurations"]) else 2

if __name__=="__main__": raise SystemExit(main())
