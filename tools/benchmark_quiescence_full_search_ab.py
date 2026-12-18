#!/usr/bin/env python3
"""Paired Legacy-vs-Reused full-search benchmark at depths 5-8.

Each measured trial runs in a fresh Python process. Legacy installs a plain
Python selector that calls legal_moves(True); Reused uses production code.
Both use single-PV, one synchronous thread, fresh TT, the same FEN/depth/Hash
and time budget. Timed-out requested depths remain incomplete in raw JSON.
"""
from __future__ import annotations
import argparse, copy, datetime as dt, io, json, math, os, platform, statistics, subprocess, sys, time
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from pychess_engine import search as search_module
from pychess_engine.position import Position, move_to_uci
from pychess_engine.search import Searcher, SearchConfig
from pychess_engine.tt import TranspositionTable

POSITIONS=[
 {"name":"opening-start","fen":"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
  "description":"Initial position; reproducible opening search workload."},
 {"name":"kiwipete-middlegame","fen":"r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
  "description":"High-branching tactical middlegame; identical single-PV workload in both modes."},
]

def legacy_quiescence_moves(position,_already_legal):
    """Exact pre-PR #54 selector, without a mock/proxy invocation."""
    return position.legal_moves(True)

class TrackingSearcher(Searcher):
    """Record depth only when Searcher publishes a fully completed iteration."""
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.completed_depth=0
    def _print_info(self,depth,pvs):
        # search_with_pv calls _print_info only after an entire single-PV
        # iteration completed. This excludes failed/aborted aspiration retries.
        super()._print_info(depth,pvs)
        self.completed_depth=max(self.completed_depth,depth)

def peak_rss_bytes():
    try:
        import resource
        value=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(value*(1 if platform.system()=="Darwin" else 1024)), "resource.getrusage(RUSAGE_SELF).ru_maxrss in isolated worker process"
    except (ImportError,AttributeError,OSError,ValueError):
        return None,"unavailable: resource.ru_maxrss is not supported"

def cpu_name():
    name=platform.processor().strip()
    if name: return name
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith(("model name","hardware")): return line.split(":",1)[1].strip()
    except (OSError,IndexError): pass
    return None

def git_commit():
    if os.environ.get("GITHUB_SHA"): return os.environ["GITHUB_SHA"]
    try:
        return subprocess.run(["git","rev-parse","HEAD"],cwd=ROOT,check=True,capture_output=True,text=True).stdout.strip()
    except (OSError,subprocess.CalledProcessError): return None

def environment():
    try: affinity=len(os.sched_getaffinity(0))
    except (AttributeError,OSError): affinity=None
    cpu=cpu_name()
    return {"commit_sha":git_commit(),"python_version":sys.version,"os":platform.system(),
      "os_release":platform.release(),"platform":platform.platform(),"machine_architecture":platform.machine(),
      "cpu_name":cpu,"cpu_name_status":"identified" if cpu else "not exposed by runner",
      "logical_cpus_os":os.cpu_count(),"cpus_available_to_process":affinity}

def run_worker(mode,fen,depth,timeout_seconds,hash_mb):
    position=Position(fen,strict_fen=True)
    table=TranspositionTable(hash_mb)
    searcher=TrackingSearcher(position,table,movetime=timeout_seconds,config=SearchConfig(),output_stream=io.StringIO())
    before=copy.deepcopy(position.__dict__)
    # Start the engine's time budget at the same point as the measured search.
    searcher.start=time.monotonic()
    if mode=="legacy":
        with patch.object(search_module,"_quiescence_moves",new=legacy_quiescence_moves):
            started=time.perf_counter()
            best,pv=searcher.search_with_pv(max_depth=depth,silent=False)
            elapsed=time.perf_counter()-started
    elif mode=="reused":
        started=time.perf_counter()
        best,pv=searcher.search_with_pv(max_depth=depth,silent=False)
        elapsed=time.perf_counter()-started
    else: raise ValueError(f"Unknown mode: {mode}")
    restored=position.__dict__==before
    rss,rss_method=peak_rss_bytes()
    result={"mode":mode,"requested_depth":depth,"actual_completed_depth":searcher.completed_depth,
      "completed_requested_depth":searcher.completed_depth==depth,
      "timed_out_or_budget_stopped":searcher.stop or searcher.completed_depth<depth,
      "best_move":move_to_uci(best) if best is not None else None,
      "score":searcher.prev_score,"pv":[move_to_uci(m) for m in pv],
      "nodes":searcher.nodes,"elapsed_seconds":elapsed,
      "nps":searcher.nodes/elapsed if elapsed>0 else None,
      "hash_mb":hash_mb,"transposition_table_entries":table.size,"threads":1,"multipv":1,"position_restored":restored,
      "rss_peak_bytes":rss,"rss_measurement_method":rss_method}
    if not math.isfinite(elapsed) or elapsed<=0: result["error"]=f"invalid elapsed time: {elapsed!r}"
    elif not restored: result["error"]="position state was not restored after search"
    else: result["error"]=None
    return result

def worker_cli(args):
    try: result=run_worker(args.mode,args.fen,args.depth,args.timeout_seconds,args.hash_mb)
    except Exception as exc:
        result={"mode":args.mode,"requested_depth":args.depth,"actual_completed_depth":0,
          "completed_requested_depth":False,"timed_out_or_budget_stopped":False,
          "best_move":None,"score":None,"pv":[],"nodes":None,"elapsed_seconds":None,"nps":None,
          "hash_mb":args.hash_mb,"threads":1,"multipv":1,"position_restored":False,
          "rss_peak_bytes":None,"rss_measurement_method":"worker failed before measurement",
          "error":f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result.get("error") is None else 1

def run_trial(case,mode,depth,repetition,timeout_seconds,hash_mb):
    command=[sys.executable,"-u",str(Path(__file__).resolve()),"--worker","--mode",mode,
      "--fen",case["fen"],"--depth",str(depth),"--timeout-seconds",str(timeout_seconds),"--hash-mb",str(hash_mb)]
    wall_start=time.perf_counter()
    try:
        completed=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=timeout_seconds+20.0,check=False)
        wall_elapsed=time.perf_counter()-wall_start
        lines=completed.stdout.strip().splitlines()
        payload=json.loads(lines[-1]) if lines else {}
        if not payload: raise RuntimeError(f"worker returned no JSON (exit={completed.returncode}); stderr={completed.stderr[-1000:]}")
        payload.update({"position":case["name"],"fen":case["fen"],"depth":depth,"repetition":repetition,
          "launcher_wall_seconds":wall_elapsed,
          "process_startup_seconds":max(0.0,wall_elapsed-(payload.get("elapsed_seconds") or 0.0)),
          "worker_exit_code":completed.returncode})
        if completed.returncode!=0 and payload.get("error") is None:
            payload["error"]=f"worker exited with status {completed.returncode}"
            payload["completed_requested_depth"]=False
        return payload
    except (subprocess.TimeoutExpired,OSError,ValueError,RuntimeError) as exc:
        return {"mode":mode,"position":case["name"],"fen":case["fen"],"depth":depth,"repetition":repetition,
          "requested_depth":depth,"actual_completed_depth":0,"completed_requested_depth":False,
          "timed_out_or_budget_stopped":True,"best_move":None,"score":None,"pv":[],"nodes":None,
          "elapsed_seconds":None,"nps":None,"hash_mb":hash_mb,"threads":1,"multipv":1,
          "position_restored":None,"rss_peak_bytes":None,
          "rss_measurement_method":"unavailable: worker did not return a complete measurement",
          "launcher_wall_seconds":time.perf_counter()-wall_start,"process_startup_seconds":None,
          "worker_exit_code":None,"error":f"{type(exc).__name__}: {exc}"}

def compare_pair(legacy,reused):
    same_depth=(legacy.get("actual_completed_depth",0)>0 and
                legacy.get("actual_completed_depth")==reused.get("actual_completed_depth"))
    comparable=same_depth and legacy.get("error") is None and reused.get("error") is None
    best=legacy.get("best_move")==reused.get("best_move") if comparable else None
    score=legacy.get("score")==reused.get("score") if comparable else None
    pv=legacy.get("pv")==reused.get("pv") if comparable else None
    return {"legacy_completed_requested_depth":legacy.get("completed_requested_depth",False),
      "reused_completed_requested_depth":reused.get("completed_requested_depth",False),
      "same_completed_depth":same_depth,"comparison_at_same_completed_depth":comparable,
      "best_move_equal_at_same_completed_depth":best,"score_equal_at_same_completed_depth":score,
      "pv_equal_at_same_completed_depth":pv,
      "all_search_outputs_equal_at_same_completed_depth":bool(best and score and pv) if comparable else None,
      "full_requested_depth_pair_completed":legacy.get("completed_requested_depth",False) and reused.get("completed_requested_depth",False)}

def summary_rows(results):
    groups={}
    for row in results: groups.setdefault((row["position"],row["depth"],row["mode"]),[]).append(row)
    summary=[]
    for (position,depth,mode),rows in sorted(groups.items()):
        complete=[r for r in rows if r.get("completed_requested_depth")]
        def median(field):
            values=[r[field] for r in complete if isinstance(r.get(field),(int,float)) and math.isfinite(r[field])]
            return statistics.median(values) if values else None
        summary.append({"position":position,"requested_depth":depth,"mode":mode,"trials":len(rows),
          "completed_requested_depth_trials":len(complete),
          "median_elapsed_seconds_completed_only":median("elapsed_seconds"),
          "median_nodes_completed_only":median("nodes"),"median_nps_completed_only":median("nps"),
          "median_rss_peak_bytes_completed_only":median("rss_peak_bytes"),
          "incomplete_trials":[{"repetition":r["repetition"],"actual_completed_depth":r.get("actual_completed_depth"),
             "error":r.get("error"),"elapsed_seconds":r.get("elapsed_seconds")}
             for r in rows if not r.get("completed_requested_depth")]})
    return summary

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker",action="store_true")
    parser.add_argument("--mode",choices=("legacy","reused"),default="reused")
    parser.add_argument("--fen",default="")
    parser.add_argument("--depth",type=int,default=2)
    parser.add_argument("--depths",default="5,6,7,8")
    parser.add_argument("--repetitions",type=int,default=3)
    parser.add_argument("--timeout-seconds",type=float,default=120.0)
    parser.add_argument("--hash-mb",type=int,default=32)
    parser.add_argument("--warmup-depth",type=int,default=2)
    parser.add_argument("--fail-on-incomplete",action="store_true",help="Return exit code 2 when any requested-depth trial is incomplete")
    parser.add_argument("--output",type=Path,default=ROOT/"artifacts/quiescence-full-search-ab.json")
    args=parser.parse_args()
    if args.worker:
        if not args.fen or args.depth<1 or args.hash_mb<1 or args.timeout_seconds<=0:
            parser.error("worker requires a FEN and positive depth, timeout, and Hash size")
        return worker_cli(args)
    try: depths=[int(x.strip()) for x in args.depths.split(",")]
    except ValueError as exc: parser.error(f"invalid --depths: {exc}")
    if not depths or len(set(depths))!=len(depths) or any(d not in (5,6,7,8) for d in depths):
        parser.error("--depths must contain unique depths selected from 5,6,7,8")
    if args.repetitions<2 or args.repetitions>10: parser.error("--repetitions must be between 2 and 10")
    if args.timeout_seconds<=0 or args.timeout_seconds>3600: parser.error("--timeout-seconds must be >0 and <=3600")
    if args.hash_mb<1 or args.hash_mb>4096: parser.error("--hash-mb must be between 1 and 4096")
    if args.warmup_depth<1 or args.warmup_depth>4: parser.error("--warmup-depth must be between 1 and 4")
    for case in POSITIONS: Position(case["fen"],strict_fen=True)
    report={"schema_version":1,"benchmark":"full-search-legacy-versus-reused-quiescence",
      "created_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"environment":environment(),
      "configuration":{"depths":depths,"repetitions_per_mode_position_depth":args.repetitions,
       "timeout_seconds_per_trial":args.timeout_seconds,"warmup_depth":args.warmup_depth,
       "warmup_trials_per_mode_per_position":1,"hash_mb":args.hash_mb,"threads":1,"multipv":1,
       "own_book":False,"single_pv_only":True,"fresh_python_process_per_trial":True,
       "fresh_transposition_table_per_trial":True,"same_fen_legacy_reused":True,
       "legacy_path":"plain Python function calling position.legal_moves(True), no MagicMock",
       "reused_path":"production _quiescence_moves reusing generated legal moves",
       "search_config":{"use_tt":True,"use_quiesce":True,"use_null_move":True,"use_lmr":True,
        "use_pvs":True,"use_aspiration":True,"use_killers_history":True,"use_see_ordering":False},
       "time_measurement":"Searcher.search_with_pv only; process setup/startup reported separately"},
      "positions":POSITIONS,"warmups":[],"results":[],"paired_comparisons":[],"summary":[],"functional_mismatches":[]}
    for index,case in enumerate(POSITIONS):
        order=["legacy","reused"] if index%2==0 else ["reused","legacy"]
        for mode in order:
            warm=run_trial(case,mode,args.warmup_depth,0,args.timeout_seconds,args.hash_mb)
            warm["excluded_from_measured_trials"]=True
            report["warmups"].append(warm)
    expected_trials=len(POSITIONS)*len(depths)*args.repetitions*2
    expected_pairs=len(POSITIONS)*len(depths)*args.repetitions
    args.output.parent.mkdir(parents=True,exist_ok=True)

    def save_checkpoint(final=False):
        """Atomically persist all rows collected so far, including interrupted runs."""
        report["summary"]=summary_rows(report["results"])
        completed=sum(r.get("completed_requested_depth",False) for r in report["results"])
        recorded_pairs=len(report["paired_comparisons"])
        full_pairs=[r for r in report["paired_comparisons"] if r["full_requested_depth_pair_completed"]]
        report["completion"]={
            "completed_requested_depth_trials":completed,
            "recorded_trials":len(report["results"]),
            "total_trials":expected_trials,
            "complete_percent":round(100.0*completed/expected_trials,2) if expected_trials else 0.0,
            "full_depth_paired_comparisons":len(full_pairs),
            "recorded_pairs":recorded_pairs,
            "full_depth_pairs_total":recorded_pairs,
            "full_depth_pairs_expected":expected_pairs,
            "all_pairs_recorded":recorded_pairs==expected_pairs,
            "status":(
                "COMPLETE" if final and completed==expected_trials
                else "PARTIAL_INCOMPLETE_TRIALS_RETAINED" if final and recorded_pairs==expected_pairs
                else "RUNNING_OR_INTERRUPTED"
            ),
            "policy":"lower completed depths are recorded but never promoted as completed requested-depth results",
        }
        if report["functional_mismatches"]:
            report["functional_status"]="FAIL"
            report["status"]="FUNCTIONAL_MISMATCH"
        elif final and recorded_pairs==expected_pairs and completed==expected_trials:
            report["functional_status"]="PASS"
            report["status"]="PASS"
        elif final and recorded_pairs==expected_pairs:
            report["functional_status"]="PASS"
            report["status"]="INCOMPLETE_DEPTH_TRIALS"
        else:
            report["functional_status"]="RUNNING"
            report["status"]="RUNNING_OR_INTERRUPTED"
        temporary=args.output.with_suffix(args.output.suffix+".tmp")
        temporary.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        temporary.replace(args.output)

    save_checkpoint(final=False)
    for case in POSITIONS:
        for depth in depths:
            for repetition in range(1,args.repetitions+1):
                order=["legacy","reused"] if repetition%2 else ["reused","legacy"]
                paired={}
                for mode in order:
                    row=run_trial(case,mode,depth,repetition,args.timeout_seconds,args.hash_mb)
                    paired[mode]=row
                    report["results"].append(row)
                comparison={"position":case["name"],"fen":case["fen"],"requested_depth":depth,
                  "repetition":repetition,"execution_order":order,**compare_pair(paired["legacy"],paired["reused"]),
                  "legacy_elapsed_seconds":paired["legacy"].get("elapsed_seconds"),
                  "reused_elapsed_seconds":paired["reused"].get("elapsed_seconds"),
                  "legacy_nodes":paired["legacy"].get("nodes"),"reused_nodes":paired["reused"].get("nodes"),
                  "legacy_nps":paired["legacy"].get("nps"),"reused_nps":paired["reused"].get("nps"),
                  "legacy_rss_peak_bytes":paired["legacy"].get("rss_peak_bytes"),
                  "reused_rss_peak_bytes":paired["reused"].get("rss_peak_bytes")}
                report["paired_comparisons"].append(comparison)
                if comparison["comparison_at_same_completed_depth"] and not comparison["all_search_outputs_equal_at_same_completed_depth"]:
                    report["functional_mismatches"].append(comparison)
                save_checkpoint(final=False)
    save_checkpoint(final=True)
    print(json.dumps({"status":report["status"],"completion":report["completion"],
      "functional_mismatches":len(report["functional_mismatches"]),"report":str(args.output)},ensure_ascii=False))
    # Partial depth completion is explicitly recorded, not silently promoted to full success.
    if report["functional_status"]!="PASS": return 1
    if args.fail_on_incomplete and report["completion"]["status"]!="COMPLETE": return 2
    return 0

if __name__=="__main__":
    raise SystemExit(main())
