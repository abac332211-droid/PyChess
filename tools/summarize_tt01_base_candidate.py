#!/usr/bin/env python3
"""Strictly validate and summarize TT-01 Base/Candidate benchmark artifacts."""
from __future__ import annotations
import argparse, csv, datetime as dt, hashlib, json, math, random, statistics
from pathlib import Path

BASE_SHA = "95bb9f9b410936c8c9e6b946f543bb3a00e92faf"
CANDIDATE_SHA = "7b7243f0a6949306ee4e0ece2c7350bbe050ecbb"
PYTHONS = ("3.11", "3.12")
POSITIONS = ("starting", "kiwipete")
FENS = {
    "starting": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
    "kiwipete": "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
}
DEPTHS = (5, 6, 7, 8)
REPETITIONS = tuple(range(1, 11))
SOURCES = ("A", "B")
T_CRITICAL_95 = {1:12.706,2:4.303,3:3.182,4:2.776,5:2.571,6:2.447,7:2.365,8:2.306,9:2.262,10:2.228,11:2.201,12:2.179,13:2.160,14:2.145,15:2.131,16:2.120,17:2.110,18:2.101,19:2.093,20:2.086}


def expected_keys():
    return {(py,pos,depth,rep,source) for py in PYTHONS for pos in POSITIONS
            for depth in DEPTHS for rep in REPETITIONS for source in SOURCES}


def trial_key(row):
    return (row.get("runtime_python"),row.get("position"),row.get("depth"),
            row.get("repetition"),row.get("source"))


def env_snapshot(header):
    r=header.get("runtime",{})
    return {k:r.get(k) for k in ("python_version","python_full_version","implementation",
        "platform","machine","cpu_model","cpu_count","runner_name","runner_os",
        "image_os","image_version","github_run_id","github_run_attempt","github_ref")}


def read_shards(directory):
    headers,rows,errors,files=[],[],[],[]
    for path in sorted(directory.glob("*.jsonl")):
        files.append(path); local_headers=[]; local_rows=[]
        try:
            with path.open(encoding="utf-8") as stream:
                for ln,line in enumerate(stream,1):
                    if not line.strip(): continue
                    try: item=json.loads(line)
                    except json.JSONDecodeError as exc:
                        errors.append(f"{path.name}:{ln}: invalid JSON: {exc}"); continue
                    if item.get("record_type")=="environment": local_headers.append(item)
                    elif item.get("record_type")=="trial": local_rows.append(item)
                    else: errors.append(f"{path.name}:{ln}: unknown record type")
        except OSError as exc:
            errors.append(f"{path.name}: read failed: {exc}"); continue
        if len(local_headers)!=1:
            errors.append(f"{path.name}: expected one environment header, got {len(local_headers)}")
            snapshot=None
        else:
            h=local_headers[0]; headers.append(h); snapshot=env_snapshot(h)
            for e in h.get("preflight_errors",[]): errors.append(f"{path.name}: preflight: {e}")
            if h.get("expected_sources")!={"A":BASE_SHA,"B":CANDIDATE_SHA}:
                errors.append(f"{path.name}: source SHA declarations mismatch")
        for row in local_rows:
            row["source_shard"]=path.name
            row["runner_environment"]=snapshot
            rows.append(row)
    return headers,rows,errors,files


def stats(values):
    x=[float(v) for v in values if isinstance(v,(int,float)) and not isinstance(v,bool)]
    if not x: return {"count":0,"mean":None,"median":None,"stdev_sample":None,"min":None,"max":None}
    return {"count":len(x),"mean":statistics.mean(x),"median":statistics.median(x),
            "stdev_sample":statistics.stdev(x) if len(x)>1 else None,"min":min(x),"max":max(x)}


def pct(a,b):
    if a is None or b is None or a==0:return None
    return (float(b)/float(a)-1)*100


def bootstrap_ci(values,seed_text):
    x=[float(v) for v in values];n=len(x)
    if n<2:return None
    seed=20261220+sum(ord(c) for c in seed_text);rng=random.Random(seed);means=[]
    for _ in range(20000): means.append(statistics.mean(x[rng.randrange(n)] for _ in range(n)))
    means.sort()
    return {"method":"paired percentile bootstrap of mean, 20,000 resamples","confidence_level":0.95,
            "lower":means[500],"upper":means[19499],"seed":seed}


def t_ci(values):
    x=[float(v) for v in values];n=len(x)
    if n<2:return None
    t=T_CRITICAL_95.get(n-1,2.0);m=statistics.mean(x);margin=t*statistics.stdev(x)/math.sqrt(n)
    return {"method":"two-sided paired t interval for mean percentage change","confidence_level":0.95,
            "degrees_of_freedom":n-1,"lower":m-margin,"upper":m+margin}


def valid_trial(r):
    sha=BASE_SHA if r.get("source")=="A" else CANDIDATE_SHA
    return (
        r.get("source") in SOURCES and r.get("expected_sha")==sha and r.get("actual_sha")==sha
        and r.get("trial_valid") is True and r.get("trial_status")=="complete"
        and r.get("completed") is True and r.get("actual_depth")==r.get("depth")
        and r.get("settings_verified") is True and r.get("hash_allocation_verified") is True
        and r.get("hash_mb")==32 and r.get("threads")==1 and r.get("multipv")==1
        and r.get("own_book") is False and r.get("fresh_process_and_tt") is True
        and r.get("bestmove") not in (None,"","(none)") and isinstance(r.get("score"),dict)
        and isinstance(r.get("pv"),list) and bool(r.get("pv"))
        and r.get("nodes") is not None and r.get("nps") is not None
        and r.get("elapsed_seconds") is not None and r.get("timed_out") is False
        and r.get("fen")==FENS.get(r.get("position")) and r.get("runtime_python") in PYTHONS
        and r.get("bestmove")==r.get("pv",[None])[0]
        and r.get("runner_environment") is not None
    )


def row_errors(key,r):
    e=[];sha=BASE_SHA if key[4]=="A" else CANDIDATE_SHA
    checks=[
        (r.get("expected_sha")==sha and r.get("actual_sha")==sha,"source SHA mismatch"),
        (r.get("hash_mb")==32,"Hash setting mismatch"),
        (r.get("threads")==1,"Threads setting mismatch"),
        (r.get("multipv")==1,"MultiPV setting mismatch"),
        (r.get("own_book") is False,"OwnBook setting mismatch"),
        (r.get("fresh_process_and_tt") is True,"fresh process/TT not confirmed"),
        (r.get("settings_verified") is True and r.get("hash_allocation_verified") is True,"settings or actual Hash allocation unverified"),
        (r.get("trial_valid") is True and r.get("trial_status")=="complete","trial incomplete/invalid"),
        (r.get("completed") is True and r.get("actual_depth")==key[2],"requested depth not completed"),
        (r.get("fen")==FENS.get(key[1]),"FEN mismatch"),
        (r.get("timed_out") is False,"trial timed out"),
        (bool(r.get("bestmove")) and bool(r.get("pv")),"BestMove/PV missing"),
        (not r.get("pv") or r.get("bestmove")==r.get("pv",[None])[0],"BestMove differs from first PV move"),
        (r.get("score") is not None and r.get("nodes") is not None and r.get("nps") is not None,"Score/Nodes/NPS missing"),
        (r.get("runtime_python") in PYTHONS,"unexpected Python version"),
        (r.get("runner_environment") is not None,"runner environment missing"),
    ]
    for ok,msg in checks:
        if not ok:e.append(msg)
    return e


def build_summaries(by_key):
    variants=[];paired=[]
    for py in PYTHONS:
      for pos in POSITIONS:
       for depth in DEPTHS:
        groups={}
        for source in SOURCES:
            vals=[r for k,r in by_key.items() if k[:3]==(py,pos,depth) and k[4]==source and valid_trial(r)]
            groups[source]=vals
            variants.append({"python_version":py,"position":pos,"depth":depth,"source":source,
                "expected_trials":10,"valid_trials":len(vals),
                "elapsed_seconds":stats([r["elapsed_seconds"] for r in vals]),
                "nodes":stats([r["nodes"] for r in vals]),
                "nps":stats([r["nps"] for r in vals]),
                "startup_seconds":stats([r["startup_seconds"] for r in vals if r.get("startup_seconds") is not None])})
        pairs=[];deltas={"elapsed_seconds":[],"nodes":[],"nps":[]}
        order_deltas={"A->B":[],"B->A":[]}
        runner_deltas={}
        parity={"bestmove_equal":0,"score_equal":0,"pv_equal":0,"nodes_equal":0}
        env_bad=order_bad=0
        for rep in REPETITIONS:
            a=by_key.get((py,pos,depth,rep,"A"));b=by_key.get((py,pos,depth,rep,"B"))
            if not a or not b:continue
            ea=a.get("runner_environment") or {};eb=b.get("runner_environment") or {}
            same=(a.get("source_shard")==b.get("source_shard")
                and ea.get("runner_name")==eb.get("runner_name")
                and ea.get("cpu_model")==eb.get("cpu_model"))
            order="A->B" if rep%2 else "B->A"
            order_ok=a.get("pair_order")==order and b.get("pair_order")==order
            env_bad+=int(not same);order_bad+=int(not order_ok)
            pr={name:a.get(field)==b.get(field) for name,field in
                (("bestmove_equal","bestmove"),("score_equal","score"),("pv_equal","pv"),("nodes_equal","nodes"))}
            for name,value in pr.items():parity[name]+=int(value)
            p={
                "python_version":py,"position":pos,"depth":depth,"repetition":rep,
                "pair_order":order,"order_verified":order_ok,"same_runner_and_cpu":same,
                "runner_name":ea.get("runner_name"),"cpu_model":ea.get("cpu_model"),
                "source_shard":a.get("source_shard"),
                "base_valid":valid_trial(a),"candidate_valid":valid_trial(b),
                "base_elapsed_seconds":a.get("elapsed_seconds"),"candidate_elapsed_seconds":b.get("elapsed_seconds"),
                "elapsed_change_percent":pct(a.get("elapsed_seconds"),b.get("elapsed_seconds")),
                "base_nodes":a.get("nodes"),"candidate_nodes":b.get("nodes"),
                "nodes_change_percent":pct(a.get("nodes"),b.get("nodes")),
                "base_nps":a.get("nps"),"candidate_nps":b.get("nps"),
                "nps_change_percent":pct(a.get("nps"),b.get("nps")),
                "base_bestmove":a.get("bestmove"),"candidate_bestmove":b.get("bestmove"),
                "base_score":a.get("score"),"candidate_score":b.get("score"),
                "base_pv":a.get("pv"),"candidate_pv":b.get("pv"),**pr}
            pairs.append(p)
            if p["base_valid"] and p["candidate_valid"] and same and order_ok:
                for field,delta in (("elapsed_seconds","elapsed_change_percent"),("nodes","nodes_change_percent"),("nps","nps_change_percent")):
                    if p[delta] is not None:deltas[field].append(p[delta])
                if p["elapsed_change_percent"] is not None:
                    order_deltas[order].append(p["elapsed_change_percent"])
                    runner_key=f"{ea.get('runner_name')} | {ea.get('cpu_model')}"
                    runner_deltas.setdefault(runner_key,[]).append(p["elapsed_change_percent"])
        order_stats={order:stats(values) for order,values in order_deltas.items()}
        paired_stats={}
        for field,values in deltas.items():
            paired_stats[field]={**stats(values),"t_95_ci":t_ci(values),
                "bootstrap_95_ci":bootstrap_ci(values,f"{py}-{pos}-{depth}-{field}")}
        paired.append({"python_version":py,"position":pos,"depth":depth,
            "expected_pairs":10,"pairs_present":len(pairs),
            "valid_paired_comparisons":len(deltas["elapsed_seconds"]),
            "missing_or_invalid_pairs":10-len(deltas["elapsed_seconds"]),
            "paired_changes_percent":paired_stats,"order_stratified_elapsed_change_percent":order_stats,
            "runner_stratified_elapsed_change_percent":{name:stats(values) for name,values in runner_deltas.items()},
            "parity_counts":parity,
            "environment_mismatch_pairs":env_bad,"order_mismatch_pairs":order_bad,"pairs":pairs})
    return variants,paired


def sha256(path):
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):h.update(block)
    return h.hexdigest()


def fmt(v,d=3):return "—" if v is None else f"{v:.{d}f}"


def write_pairs_csv(path,paired):
    cols=["python_version","position","depth","repetition","pair_order","order_verified",
      "same_runner_and_cpu","runner_name","cpu_model","source_shard","base_valid","candidate_valid",
      "base_elapsed_seconds","candidate_elapsed_seconds","elapsed_change_percent",
      "base_nodes","candidate_nodes","nodes_change_percent","base_nps","candidate_nps","nps_change_percent",
      "base_bestmove","candidate_bestmove","base_score","candidate_score","base_pv","candidate_pv",
      "bestmove_equal","score_equal","pv_equal","nodes_equal"]
    with path.open("w",encoding="utf-8",newline="") as stream:
        w=csv.DictWriter(stream,fieldnames=cols,extrasaction="ignore");w.writeheader()
        for g in paired:
            for r in g["pairs"]:
                x=dict(r);x["base_score"]=json.dumps(r.get("base_score"));x["candidate_score"]=json.dumps(r.get("candidate_score"))
                x["base_pv"]=" ".join(r.get("base_pv") or []);x["candidate_pv"]=" ".join(r.get("candidate_pv") or [])
                w.writerow(x)


def render_markdown(overall,variants,paired):
    vm={(v["python_version"],v["position"],v["depth"],v["source"]):v for v in variants}
    pm={(p["python_version"],p["position"],p["depth"]):p for p in paired}
    lines=["# TT-01 Base vs Candidate — direct A/B benchmark","",
      f"**Collection status: {overall['status']}**",
      f"**Functional parity: {overall['functional_parity']}**","",
      f"- Measurements present: {overall['measurements_present']}/320",
      f"- Valid complete measurements: {overall['valid_measurements']}/320",
      f"- Valid matched A/B comparisons: {overall['valid_paired_comparisons']}/160",
      f"- Base SHA: {BASE_SHA}",f"- Candidate SHA: {CANDIDATE_SHA}",
      "- Settings: Hash 32 MB; Threads 1; MultiPV 1; OwnBook false; fresh engine process and TT per trial.",
      "- Odd repetitions use A then B; even repetitions use B then A.",
      "- Search elapsed time is measured from UCI go depth to bestmove; process start and TT allocation are recorded separately.",
      "- Positive time change means Candidate is slower; negative means faster.","",
      "## Paired aggregates","",
      "| Python | Position | Depth | Pairs | A mean s | A median s | A SD s | B mean s | B median s | B SD s | Mean Δ% | Median Δ% | t-based 95% CI | Bootstrap 95% CI |",
      "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for py in PYTHONS:
      for pos in POSITIONS:
       for depth in DEPTHS:
        a=vm[(py,pos,depth,"A")];b=vm[(py,pos,depth,"B")];p=pm[(py,pos,depth)]
        d=p["paired_changes_percent"]["elapsed_seconds"];t=d["t_95_ci"];bc=d["bootstrap_95_ci"]
        lines.append(f"| {py} | {pos} | {depth} | {p['valid_paired_comparisons']}/10 | "
          f"{fmt(a['elapsed_seconds']['mean'])} | {fmt(a['elapsed_seconds']['median'])} | {fmt(a['elapsed_seconds']['stdev_sample'])} | "
          f"{fmt(b['elapsed_seconds']['mean'])} | {fmt(b['elapsed_seconds']['median'])} | {fmt(b['elapsed_seconds']['stdev_sample'])} | "
          f"{fmt(d['mean'],2)} | {fmt(d['median'],2)} | "
          f"{'—' if not t else '['+fmt(t['lower'],2)+', '+fmt(t['upper'],2)+']'} | "
          f"{'—' if not bc else '['+fmt(bc['lower'],2)+', '+fmt(bc['upper'],2)+']'} |")
    lines.extend(["","## Functional parity","","| Python | Position | Depth | Pairs | BestMove | Score | PV | Nodes | Env/order issues |",
      "|---|---|---:|---:|---:|---:|---:|---:|---:|"])
    for p in paired:
        n=p["pairs_present"];q=p["parity_counts"]
        lines.append(f"| {p['python_version']} | {p['position']} | {p['depth']} | {n}/10 | "
          f"{q['bestmove_equal']}/{n} | {q['score_equal']}/{n} | {q['pv_equal']}/{n} | "
          f"{q['nodes_equal']}/{n} | {p['environment_mismatch_pairs']}/{p['order_mismatch_pairs']} |")
    lines.extend(["","## Each paired measurement","","All pair-level raw values are also in pairs.csv and summary.json.","",
      "| Python | Position | Depth | Rep | Order | A time | B time | Δ% | Nodes A/B | BestMove | Score | PV | CPU / Runner |",
      "|---|---|---:|---:|---|---:|---:|---:|---:|---|---|---|---|"])
    for p in paired:
        for r in p["pairs"]:
            lines.append(f"| {r['python_version']} | {r['position']} | {r['depth']} | {r['repetition']} | {r['pair_order']} | "
              f"{fmt(r['base_elapsed_seconds'],4)} | {fmt(r['candidate_elapsed_seconds'],4)} | {fmt(r['elapsed_change_percent'],3)} | "
              f"{r['base_nodes']}/{r['candidate_nodes']} | {'=' if r['bestmove_equal'] else 'DIFF'} | "
              f"{'=' if r['score_equal'] else 'DIFF'} | {'=' if r['pv_equal'] else 'DIFF'} | {r['cpu_model']} / {r['runner_name']} |")
    lines.extend(["","## Environment limitations","",
      f"- A/B runner or CPU mismatched pairs: {overall['environment_mismatch_pairs']}. Pair results are calculated only when both members share one shard and runner.",
      "- Hosted runner CPU models vary between shards, so absolute times from different runners are not directly comparable.",
      "- This run does not record CPU load average, CPU temperature, or thermal-throttling counters. Thermal/load effects cannot be quantified or ruled out.",
      "- Order was alternated by repetition and verified from raw records; see pair-level data.",
      "- Runner-stratified paired means are included in summary.json; the pairs.csv file identifies the runner and CPU for every pair.",
      "- The t and bootstrap intervals resample individual pairs and are not cluster-adjusted for runner-level variation. With only two runner shards per ten-pair cell, host-cluster uncertainty remains under-sampled.",
      "- Confidence intervals are descriptive for the sampled paired differences; they do not prove causality or an Elo/playing-strength change.",
      "- No improvement or regression is declared merely from small percentage differences. Intervals crossing zero do not resolve the direction.",
      "- Missing, timed-out, or invalid samples are not imputed.","",
      "## Validation errors",""])
    lines.extend([f"- {e}" for e in overall["errors"]] or ["- None detected in collected shards."])
    if overall["missing_or_invalid_keys"]:
        lines.extend(["","## Missing or invalid measurements",""]+[f"- {x}" for x in overall["missing_or_invalid_keys"]])
    return "\n".join(lines)+"\n"


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input-dir",type=Path,required=True)
    ap.add_argument("--output-dir",type=Path,required=True)
    ap.add_argument("--run-id",required=True)
    args=ap.parse_args();args.output_dir.mkdir(parents=True,exist_ok=True)
    headers,rows,errors,files=read_shards(args.input_dir)
    expected=expected_keys();by={};duplicates=[];invalid_reasons={}
    for row in rows:
        key=trial_key(row)
        if key in by:
            duplicates.append(key);errors.append(f"duplicate trial key: {key}");continue
        by[key]=row
    for key,row in by.items():
        if key not in expected:errors.append(f"unexpected trial key: {key}");continue
        reason=row_errors(key,row)
        if reason:invalid_reasons[key]=reason
    missing=expected-set(by);invalid=set(invalid_reasons)
    valid_keys={k for k,r in by.items() if k in expected and k not in invalid and valid_trial(r)}
    env_bad=order_bad=valid_pairs=0;functional=[]
    for py in PYTHONS:
      for pos in POSITIONS:
       for depth in DEPTHS:
        for rep in REPETITIONS:
            ka=(py,pos,depth,rep,"A");kb=(py,pos,depth,rep,"B")
            a=by.get(ka);b=by.get(kb)
            if not a or not b:continue
            ea=a.get("runner_environment") or {};eb=b.get("runner_environment") or {}
            same=(a.get("source_shard")==b.get("source_shard") and ea.get("runner_name")==eb.get("runner_name") and ea.get("cpu_model")==eb.get("cpu_model"))
            order="A->B" if rep%2 else "B->A"
            order_ok=a.get("pair_order")==order and b.get("pair_order")==order
            if not same:env_bad+=1;errors.append(f"runner/CPU mismatch in pair {(py,pos,depth,rep)}")
            if not order_ok:order_bad+=1;errors.append(f"pair-order mismatch in {(py,pos,depth,rep)}")
            if ka in valid_keys and kb in valid_keys and same and order_ok:valid_pairs+=1
            mismatch=[field for field in ("bestmove","score","pv","nodes") if a.get(field)!=b.get(field)]
            if mismatch:functional.append({"python_version":py,"position":pos,"depth":depth,"repetition":rep,
               "fields":mismatch,"base":{k:a.get(k) for k in mismatch},"candidate":{k:b.get(k) for k in mismatch}})
    missing_bad=sorted(missing|invalid,key=str)
    complete=(len(by)==320 and len(valid_keys)==320 and valid_pairs==160 and not errors and not duplicates and not functional)
    overall={"status":"COMPLETE" if complete else "INCOMPLETE",
      "functional_parity":"PASS" if complete and not functional else "MISMATCH" if functional else "INCOMPLETE",
      "base_sha":BASE_SHA,"candidate_sha":CANDIDATE_SHA,
      "expected_measurements":320,"measurements_present":len(by),"valid_measurements":len(valid_keys),
      "expected_paired_comparisons":160,"valid_paired_comparisons":valid_pairs,
      "environment_shards":len(headers),"raw_shards":len(files),"environment_mismatch_pairs":env_bad,
      "pair_order_errors":order_bad,"functional_mismatches":functional,
      "missing_or_invalid_keys":[list(k) for k in missing_bad],
      "invalid_reasons":{str(k):v for k,v in invalid_reasons.items()},
      "errors":errors,"telemetry_limits":{"cpu_load_average_recorded":False,"cpu_temperature_recorded":False,"thermal_throttling_recorded":False},
      "created_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"run_id":args.run_id}
    variants,paired=build_summaries(by)
    raw=args.output_dir/"raw.jsonl"
    with raw.open("w",encoding="utf-8") as out:
        for h in headers:out.write(json.dumps(h,ensure_ascii=False,sort_keys=True)+"\n")
        for r in rows:out.write(json.dumps(r,ensure_ascii=False,sort_keys=True)+"\n")
    env=args.output_dir/"environment.json"
    env.write_text(json.dumps({"base_sha":BASE_SHA,"candidate_sha":CANDIDATE_SHA,
      "shards":headers,"runner_environments":[{"shard":r["source_shard"],**(r.get("runner_environment") or {})} for r in rows]},
      ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    summary={"overall":overall,"variant_summaries":variants,"paired_summaries":paired}
    sp=args.output_dir/"summary.json";sp.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    cp=args.output_dir/"pairs.csv";write_pairs_csv(cp,paired)
    md=args.output_dir/"summary.md";md.write_text(render_markdown(overall,variants,paired),encoding="utf-8")
    tracked=(raw,env,sp,cp,md)
    manifest={"schema_version":2,"run_id":args.run_id,"created_at_utc":overall["created_at_utc"],
      "base_sha":BASE_SHA,"candidate_sha":CANDIDATE_SHA,
      "design":{"python_versions":list(PYTHONS),"positions":FENS,"depths":list(DEPTHS),
        "repetitions_per_source_position_depth_python":10,"expected_measurements":320,
        "expected_paired_comparisons":160,"hash_mb":32,"threads":1,"multipv":1,"own_book":False,
        "fresh_process_and_tt_per_measurement":True,"pair_order":"odd A->B; even B->A",
        "timeouts_seconds_by_depth":{"5":120,"6":120,"7":600,"8":1200}},
      "outcome":overall,"files":{p.name:{"size_bytes":p.stat().st_size,"sha256":sha256(p)} for p in tracked}}
    mp=args.output_dir/"manifest.json";mp.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    sums=args.output_dir/"SHA256SUMS.txt"
    sums.write_text("".join(f"{sha256(p)}  {p.name}\n" for p in tracked+(mp,)),encoding="utf-8")
    print(md.read_text(encoding="utf-8"));print(f"Evidence directory: {args.output_dir}")
    return 0 if complete else 2


if __name__=="__main__":raise SystemExit(main())
