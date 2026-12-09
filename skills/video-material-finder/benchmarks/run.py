from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from core import Runtime, dump
from finder import search


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--providers", default="commons,archive,nasa,pexels,pixabay,filmot,find_scene")
    p.add_argument("--repeat", choices=(1, 2, 3), type=int, default=1)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--profile", default="economy", choices=("economy", "balanced", "quality"))
    args = p.parse_args()
    names = args.providers.split(",")
    cases_file = Path(__file__).with_name("cases.tsv")
    with cases_file.open(encoding="utf-8", newline="") as f:
        cases = list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
    args.out.mkdir(parents=True, exist_ok=True)

    def run(task):
        repeat, case = task
        destination = args.out / f"pass-{repeat}" / case["id"]
        start = time.monotonic()
        rt = Runtime(destination / "cache", destination / "search_log.jsonl", 40, 35)
        seg = {"id": case["id"], "brief": case["brief"], "kind": case["kind"], "queries": [case["query"], case["alternate"]]}
        if case["kind"] == "quote":
            seg["quote"] = case["query"].strip('"')
        rows, statuses = search(seg, rt, args.profile, names, cases_file)
        result = {"repeat": repeat, "id": case["id"], "kind": case["kind"], "query": case["query"],
                  "gold_reference": case["gold"], "rubric": case["label_rule"], "providers": statuses,
                  "elapsed_seconds": round(time.monotonic() - start, 3), "api_cost_usd": 0,
                  "lead_count": len(rows), "top3": [r.id for r in rows[:3]], "top5": [r.id for r in rows[:5]],
                  "judgment": "UNTESTED", "candidates": [
                      {k: v for k, v in c.as_dict().items() if k != "media_url"} for c in rows]}
        dump(destination / "case.json", result)
        return result

    tasks = [(i, case) for i in range(1, args.repeat + 1) for case in cases]
    # Run repetitions sequentially for lower concurrent upstream load across repeated queries.
    by_pass = []
    for i in range(1, args.repeat + 1):
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            by_pass.append(list(pool.map(run, (task for task in tasks if task[0] == i))))
    rows = [r for group in by_pass for r in group]
    statistics_by_provider = {}
    for name in names:
        provider_rows = [r["providers"][name] for r in rows if name in r["providers"]]
        logs = [e for path in args.out.glob("pass-*/*/search_log.jsonl")
                for line in path.read_text(encoding="utf-8").splitlines()
                if (e := json.loads(line)).get("provider") == name and e.get("event") == "search"]
        statistics_by_provider[name] = {
            "routed": len(provider_rows), "responded": sum(r["state"] == "OK" for r in provider_rows),
            "blocked_or_error": sum(r["state"] in {"BLOCKED", "ERROR"} for r in provider_rows),
            "cases_with_leads": sum(r["returned"] > 0 for r in provider_rows),
            "mean_search_seconds": round(statistics.mean(e["elapsed_seconds"] for e in logs), 3) if logs else None,
            "block_reasons": sorted({x for r in provider_rows for x in r["reasons"]}),
        }
    stability = []
    if args.repeat > 1:
        for left, right in zip(by_pass[0], by_pass[1]):
            a, b = set(left["top5"]), set(right["top5"])
            if a or b:
                stability.append(len(a & b) / len(a | b))
    output = {"profile": args.profile, "distinct_cases": len(cases), "case_executions": len(rows),
              "cases_with_leads": sum(r["lead_count"] > 0 for r in rows),
              "mean_search_seconds": round(statistics.mean(r["elapsed_seconds"] for r in rows), 3),
              "api_cost_usd": 0, "mean_top5_lead_jaccard_pass1_vs2": round(statistics.mean(stability), 3) if stability else None,
              "providers": statistics_by_provider,
              "unjudged": ["relevance_at_3", "relevance_at_5", "verbatim_accuracy", "timestamp_error",
                           "mood_visual_fit", "acquisition_rate", "end_to_end_success"]}
    dump(args.out / "summary.json", output)
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
