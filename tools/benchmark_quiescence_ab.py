#!/usr/bin/env python3
"""Fair, reproducible A/B microbenchmark for Quiescence move reuse."""
from __future__ import annotations
import argparse, copy, datetime as dt, json, math, os, platform, statistics, subprocess, sys, time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pychess_engine import search as search_module
from pychess_engine.position import Position
from pychess_engine.search import Searcher
from pychess_engine.tt import TranspositionTable

POSITIONS = [
    {"name":"kiwipete-high-branching","fen":"r3k2r/p1ppqpb1/bn2pnp1/2pP4/1p2P3/2N2N2/PPQBBPPP/R3K2R w KQkq - 0 1","description":"High-branching middlegame with castling rights and tactical captures."},
    {"name":"opening-middlegame","fen":"r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2P2N2/PP1P1PPP/RNBQK2R w KQkq - 0 1","description":"Developed opening position with ordinary captures and quiet moves."},
    {"name":"middlegame","fen":"r3k2r/ppp2ppp/2n1bn2/3pp3/3PP3/2N1BN2/PPP2PPP/R3K2R w KQkq - 0 1","description":"Dense middlegame with multiple piece interactions."},
    {"name":"checking-capture","fen":"4k3/8/8/8/3q4/4R3/8/4K3 b - - 0 1","description":"Black queen can capture a rook; this is a checking-capture workload."},
    {"name":"white-quiet-promotion","fen":"4k3/P7/8/8/8/8/8/4K3 w - - 0 1","description":"White pawn has quiet promotion choices."},
    {"name":"white-capture-promotion","fen":"1r2k3/P7/8/8/8/8/8/4K3 w - - 0 1","description":"White pawn can promote by capturing a rook."},
    {"name":"black-quiet-promotion","fen":"4k3/8/8/8/8/8/p7/4K3 b - - 0 1","description":"Black pawn has quiet promotion choices."},
    {"name":"black-capture-promotion","fen":"4k3/8/8/8/8/8/p7/1N2K3 b - - 0 1","description":"Black pawn can promote by capturing a knight."},
    {"name":"white-en-passant","fen":"4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1","description":"White has an en-passant capture available."},
    {"name":"black-en-passant","fen":"4k3/8/8/8/3pP3/8/8/4K3 b - e3 0 1","description":"Black has an en-passant capture available."},
]

def legacy_quiescence_moves(position, _already_legal):
    """Exact pre-PR #54 behaviour; a plain function, not a mock."""
    return position.legal_moves(True)

def cpu_name():
    name = platform.processor().strip()
    if name:
        return name
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith(("model name","hardware")):
                return line.split(":",1)[1].strip()
    except (OSError,IndexError):
        pass
    return None

def git_commit():
    if os.environ.get("GITHUB_SHA"):
        return os.environ["GITHUB_SHA"]
    try:
        return subprocess.run(["git","rev-parse","HEAD"],cwd=ROOT,check=True,capture_output=True,text=True).stdout.strip()
    except (OSError,subprocess.CalledProcessError):
        return None

def peak_rss_bytes():
    try:
        import resource
        value=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(value*(1 if platform.system()=="Darwin" else 1024)), "resource.getrusage(RUSAGE_SELF).ru_maxrss; process high-water mark, not per-trial RSS"
    except (ImportError,AttributeError,OSError,ValueError):
        return None,"unavailable: resource.ru_maxrss is not supported"

def environment():
    try: affinity=len(os.sched_getaffinity(0))
    except (AttributeError,OSError): affinity=None
    cpu=cpu_name()
    return {"commit_sha":git_commit(),"python_version":sys.version,"os":platform.system(),
            "os_release":platform.release(),"platform":platform.platform(),
            "machine_architecture":platform.machine(),"cpu_name":cpu,
            "cpu_name_status":"identified" if cpu else "not exposed by runner",
            "logical_cpus_os":os.cpu_count(),"cpus_available_to_process":affinity}

def run_once(fen,mode):
    position=Position(fen,strict_fen=True)
    searcher=Searcher(position,TranspositionTable(1))
    before=copy.deepcopy(position.__dict__)
    if mode=="legacy":
        # Patch context is installed before timing; replacement is a normal function.
        with patch.object(search_module,"_quiescence_moves",new=legacy_quiescence_moves):
            started=time.perf_counter()
            score=searcher.quiesce(-10**9,10**9,0)
            elapsed=time.perf_counter()-started
    elif mode=="reused":
        started=time.perf_counter()
        score=searcher.quiesce(-10**9,10**9,0)
        elapsed=time.perf_counter()-started
    else:
        raise ValueError(f"Unknown mode: {mode}")
    restored=position.__dict__==before
    if not restored: raise AssertionError(f"{mode} path failed to restore position; FEN={fen}")
    if not math.isfinite(elapsed) or elapsed<=0: raise RuntimeError(f"Invalid elapsed time: {elapsed!r}")
    return {"score":score,"nodes":searcher.nodes,"elapsed_seconds":elapsed,
            "nps":searcher.nodes/elapsed,"position_restored":restored}

def percentages(legacy_time,reused_time):
    if (not math.isfinite(legacy_time) or not math.isfinite(reused_time) or legacy_time<=0 or reused_time<=0):
        return {"elapsed_time_reduction_percent":None,"speedup_increase_percent":None,
                "percentage_status":"unavailable: times must be finite and positive"}
    return {"elapsed_time_reduction_percent":((legacy_time-reused_time)/legacy_time)*100.0,
            "speedup_increase_percent":((legacy_time/reused_time)-1.0)*100.0,
            "percentage_status":"valid"}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions",type=int,default=7)
    parser.add_argument("--output",type=Path,default=ROOT/"artifacts/quiescence-ab-benchmark.json")
    args=parser.parse_args()
    if args.repetitions<3 or args.repetitions>100: parser.error("--repetitions must be between 3 and 100")
    report={"schema_version":2,"benchmark":"quiescence-legacy-versus-reused-legal-moves",
            "created_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"environment":environment(),
            "configuration":{"repetitions_per_mode_per_position":args.repetitions,
             "warmups_per_mode_per_position":1,"hash_mb":1,"threads":1,"alpha":-10**9,"beta":10**9,"ply":0,
             "timing_scope":"Searcher.quiesce only; setup, patch installation, and warmups excluded",
             "legacy_path":"plain Python function calling position.legal_moves(True); no MagicMock",
             "reused_path":"production _quiescence_moves using already-generated legal list"},
            "positions":POSITIONS,"warmups":[],"results":[],"summary":[],"functional_mismatches":[]}
    for position_index,case in enumerate(POSITIONS):
        order=["legacy","reused"] if position_index%2==0 else ["reused","legacy"]
        warm={}
        for mode in order:
            warm[mode]=run_once(case["fen"],mode)
            report["warmups"].append({"position":case["name"],"mode":mode,"result":warm[mode],"excluded_from_measurements":True})
        if warm["legacy"]["score"]!=warm["reused"]["score"] or warm["legacy"]["nodes"]!=warm["reused"]["nodes"]:
            report["functional_mismatches"].append({"position":case["name"],"kind":"warmup score or node mismatch"})
        rows=[]
        for repetition in range(1,args.repetitions+1):
            execution_order=["legacy","reused"] if repetition%2 else ["reused","legacy"]
            measured={mode:run_once(case["fen"],mode) for mode in execution_order}
            legacy,reused=measured["legacy"],measured["reused"]
            row={"position":case["name"],"fen":case["fen"],"repetition":repetition,
                 "execution_order":execution_order,"legacy":legacy,"reused":reused,
                 "scores_identical":legacy["score"]==reused["score"],
                 "nodes_identical":legacy["nodes"]==reused["nodes"],
                 "position_restored_both_modes":legacy["position_restored"] and reused["position_restored"]}
            rows.append(row); report["results"].append(row)
            if not row["scores_identical"] or not row["nodes_identical"]:
                report["functional_mismatches"].append({"position":case["name"],"repetition":repetition,"kind":"score or node mismatch"})
        legacy_median=statistics.median(row["legacy"]["elapsed_seconds"] for row in rows)
        reused_median=statistics.median(row["reused"]["elapsed_seconds"] for row in rows)
        report["summary"].append({"position":case["name"],"fen":case["fen"],"trials_per_mode":args.repetitions,
            "legacy_median_seconds":legacy_median,"reused_median_seconds":reused_median,
            "legacy_median_nodes":statistics.median(row["legacy"]["nodes"] for row in rows),
            "reused_median_nodes":statistics.median(row["reused"]["nodes"] for row in rows),
            "legacy_median_nps":statistics.median(row["legacy"]["nps"] for row in rows),
            "reused_median_nps":statistics.median(row["reused"]["nps"] for row in rows),
            **percentages(legacy_median,reused_median),
            "scores_identical_all_trials":all(row["scores_identical"] for row in rows),
            "nodes_identical_all_trials":all(row["nodes_identical"] for row in rows)})
    rss,rss_method=peak_rss_bytes()
    report["memory"]={"process_peak_rss_bytes":rss,"measurement_method":rss_method,"per_trial_rss_bytes":None,
        "per_trial_status":"not isolated: microbenchmark modes share one process; only process high-water RSS is reported"}
    report["status"]="PASS" if not report["functional_mismatches"] else "FAIL"
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":report["status"],"report":str(args.output),"positions":len(POSITIONS),
        "paired_trials":len(report["results"]),"mismatches":len(report["functional_mismatches"])},ensure_ascii=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
