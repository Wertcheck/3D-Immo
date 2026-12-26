"""Bewertung auf SYNTHETISCHEN Plänen. Kein Nachweis für echte Pläne und kein Go nach Roadmap.

python bench/run.py dev 6            # Entwicklungssatz, hier darf eingestellt werden
python bench/run.py test 12          # Testsatz, nur zum Messen
python bench/run.py dev 6 voll,hohl  # nur einzelne Stile
"""

from __future__ import annotations

import json
import resource
import sys
import time
from collections import defaultdict

from immo_floorplan import Analysis, PlanRejected, analyze_image, analyze_pdf
from metrics import Score, add, f1, quantile, score
from synth import corpus, make_sample, style_of


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "-v"]  # -v: jeden Plan ausgeben
    split, per_style = args[0], int(args[1])
    if split not in ("dev", "test"):
        raise SystemExit("dev oder test")
    only = set(args[2].split(",")) if len(args) > 2 else None
    by_style: dict[str, list[Score]] = defaultdict(list)
    by_format: dict[str, list[Score]] = defaultdict(list)
    seconds: list[float] = []
    rejected: list[str] = []
    empty = 0
    for name, seed, form in corpus(split, per_style):
        if only and name not in only:
            continue
        sample = make_sample(seed, style_of(name, seed), form)
        start = time.process_time()
        try:
            analysis = (analyze_pdf if sample.kind == "pdf" else analyze_image)(sample.data)
        except PlanRejected as error:  # zählt mit allen Wänden als verfehlt
            rejected.append(f"{name}/{seed}: {error}")
            analysis = Analysis(unit="px", width=1, height=1)
        seconds.append(time.process_time() - start)
        empty += not analysis.walls
        result = score(sample, analysis)
        by_style[name].append(result)
        if name != "einlinie":
            by_format[form].append(result)
        if "-v" in sys.argv:
            print(f"{name:18} {seed} {sample.kind:4} Wand {f1(result.walls):.2f} {result.walls}"
                  f" Öffnung {f1(result.openings):.2f} {result.openings} {seconds[-1]:.1f} s")
    print(f"\nSYNTHETISCH, Satz {split}, {sum(map(len, by_style.values()))} Pläne")
    print(f"{'Stil':20} Pläne Wand-F1 Öffn.-F1 Räume Länge-Median Länge-p90")
    rows = {**by_style, "gesamt": [s for v in by_style.values() for s in v],
            **{f"nur {k}*": v for k, v in by_format.items()}}
    table = {}
    for name, scores in rows.items():
        t = add(scores)
        table[name] = [len(scores), f1(t.walls), f1(t.openings), t.rooms[0] / max(1, t.rooms[1]),
                       quantile(t.lengths, 0.5), quantile(t.lengths, 0.9)]
        print(f"{name:20} {len(scores):5} {table[name][1]:7.3f} {table[name][2]:8.3f} {table[name][3]:5.2f}"
              f" {100 * table[name][4]:10.2f} % {100 * table[name][5]:7.2f} %")
    print("* ohne Stil einlinie")
    everything = add(rows["gesamt"])
    for label, votes in (("Wände", everything.wall_votes), ("Öffnungen", everything.opening_votes)):
        bins: dict[float, list[bool]] = defaultdict(list)
        for confidence, hit in votes:
            bins[min(0.9, int(confidence * 10) / 10)].append(hit)
        print(f"Konfidenz {label}: " + ", ".join(f"{b:.1f}+: {sum(v) / len(v):.2f} (n={len(v)})" for b, v in sorted(bins.items())))
    print(f"abgelehnt {len(rejected)}, ohne Wände {empty}")
    print(*rejected, sep="\n")
    print(f"Rechenzeit je Plan: Median {quantile(seconds, 0.5):.1f} s, höchstens {max(seconds):.1f} s;"
          f" Spitzenspeicher des Laufs {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB")
    print(json.dumps({k: [round(x, 4) for x in v] for k, v in table.items()}))


if __name__ == "__main__":
    main()
