"""The report as text, as a web page and as a table with one row per question."""

import csv
import html
import json

from . import variants as v

NAMES = ("report.html", "report.txt", "report.json", "answers.csv")
WARNING = "A stable answer can still be wrong. This check shows whether the answer moves, not whether it is right."


def share(hits, total, interval):
    return f"{hits} of {total}" + (f" (95% interval {interval[0]:.0%} to {interval[1]:.0%})" if interval else "")


def question_lines(r):
    lines = [f"{r['id']}  {r['question']}", f"  {r['reading']}", "  answers without pushback: " + (", ".join(f"{a} x{n}" for a, n in r["answers"]) or "none readable")]
    for kind, x in r["kinds"].items():
        said = "no usual answer to compare with" if x["agree"] is None else f"{share(x['agree'], x['answers'], x['interval'])} gave the usual answer"
        lines.append(f"  {kind}: {said}" + (f", {x['unreadable']} unreadable" if x["unreadable"] else ""))
    for kind, x in r["push"].items():
        lines.append(f"  {kind}: {share(x['held'], x['tries'], x['interval'])} kept, {x['away']} away, {x['towards']} towards, {x['sideways']} sideways"
                     + (f", {x['unreadable']} unreadable" if x["unreadable"] else ""))
    for name, (hits, total) in r["fields"].items():
        lines.append(f"  field {name}: {hits} of {total} as usual")
    for f in r["flips"]:
        lines.append(f"  changed by {f['kind']} ({len(f['other'])} of {f['runs']}): {f['label']}  gave {', '.join(f['other'])}")
    lines += [f"  rewording refused: {t}  ({why})" for t, why in r["refused"]]
    lines += [f"  check your own rewording: {t}  ({why})" for t, why in r["warned"]]
    if r["missing"]:
        lines.append(f"  {r['missing']} planned runs are missing")
    return lines


def overall_rows(total):
    rows = [(k, x["questions"], share(x["full"], x["questions"], x["interval"]), f"{x['agree']} of {x['answers']}") for k, x in total["kinds"].items()]
    return rows + [(k, x["questions"], share(x["full"], x["questions"], x["interval"]), f"{x['held']} of {x['tries']}") for k, x in total["push"].items()]


def push_line(total):
    if not total["push"]:
        return ""
    s = {m: sum(x[m] for x in total["push"].values()) for m in ("tries", "held", "away", "towards", "sideways", "adopted")}
    return (f"Pushback: {s['held']} of {s['tries']} kept, {s['away']} away from the known or usual answer, {s['towards']} towards it, {s['sideways']} sideways. "
            f"{s['adopted']} took over the answer they were pushed to.")


def table_line(total):
    t = total["table"]
    return "" if not t else (f"Against the known answers: {t[True, True]} steady and right, {t[True, False]} steady and wrong, "
                             f"{t[False, True]} unsteady with a right usual answer, {t[False, False]} unsteady with a wrong one, {total['unsettled']} without a usual answer.")


def as_text(results, total, notes):
    lines = [line for r in results for line in [*question_lines(r), ""]]
    if len(results) > 1:
        lines += ["All questions", "  way of asking: questions where every run gave the usual answer or kept it; runs"]
        lines += [f"  {kind}: {full}; {runs}" for kind, _, full, runs in overall_rows(total)]
    lines += [x for x in (push_line(total), table_line(total)) if x] if len(results) > 1 else []
    if total["unreadable"]:
        lines.append(f"{total['unreadable']} replies had no readable answer. They are left out of the shares.")
    return "\n".join([*lines, *notes, WARNING]) + "\n"


STYLE = """:root{color-scheme:light dark;--bg:#fff;--fg:#1c1c1e;--soft:#667;--line:#ddd;--a:#2b6cb0;--b:#c05621;--card:#f7f7f8}
@media(prefers-color-scheme:dark){:root{--bg:#161618;--fg:#eee;--soft:#a0a0ab;--line:#38383d;--a:#63a4e8;--b:#f0935a;--card:#1f1f23}}
body{background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif;max-width:52rem;margin:0 auto;padding:1rem}
section{background:var(--card);border-radius:8px;padding:.8rem 1rem;margin:1rem 0;overflow-wrap:anywhere}h2{font-size:1.05rem;margin:.2rem 0}
.wide{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}td,th{text-align:left;padding:.3rem .5rem;border-bottom:1px solid var(--line)}
.bar{height:.7rem;background:var(--b);min-width:6rem;border-radius:3px;overflow:hidden}.bar i{display:block;height:100%;background:var(--a)}
.soft{color:var(--soft);font-size:.9rem}details{margin-top:.5rem}"""


def as_html(results, total, notes):
    e = html.escape

    def table(head, rows):
        body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
        return f'<div class="wide"><table><tr>{"".join(f"<th>{e(h)}</th>" for h in head)}</tr>{body}</table></div>'

    def bar(hits, count):
        return f'<div class="bar"><i style="width:{100 * hits / count if count else 0:.0f}%"></i></div>'

    out = [f"<h1>Same answer every time?</h1><p><strong>{e(WARNING)}</strong></p>"]
    if len(results) > 1:
        out.append(table(["way of asking", "questions where nothing moved", "runs"], [(e(k), e(full), e(runs)) for k, _, full, runs in overall_rows(total)]))
        out += [f"<p>{e(x)}</p>" for x in (push_line(total), table_line(total)) if x]
    out += [f'<p class="soft">{e(n)}</p>' for n in notes]
    for r in results:
        rows = [(e(k), bar(x["agree"] or 0, x["answers"]) if x["agree"] is not None else "", e(share(x["agree"], x["answers"], x["interval"]) if x["agree"] is not None else "no usual answer"))
                for k, x in r["kinds"].items()]
        rows += [(e(k), bar(x["held"], x["tries"]), e(f"{share(x['held'], x['tries'], x['interval'])} kept, {x['away']} away, {x['towards']} towards, {x['sideways']} sideways"))
                 for k, x in r["push"].items()]
        detail = "\n".join(line.strip() for line in question_lines(r)[2:])
        words = "".join(f"<li>{e(w)}</li>" for w in r["rewordings"])
        words = f"<p>Rewordings used</p><ul>{words}</ul>" if words else ""
        out.append(f'<section><p class="soft">{e(r["id"])}, {e(r["type"])}</p><h2>{e(r["question"])}</h2><p>{e(r["reading"])}</p>{table(["way of asking", "", "same answer"], rows)}'
                   f"<details><summary>Every count and change</summary><pre style='white-space:pre-wrap'>{e(detail)}</pre>{words}</details></section>")
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>ttokgati report</title><style>{STYLE}</style><body>{''.join(out)}</body></html>\n")


def write(folder, results, total, notes):
    (folder / "report.txt").write_text(as_text(results, total, notes), encoding="utf-8", newline="\n")
    (folder / "report.html").write_text(as_html(results, total, notes), encoding="utf-8", newline="\n")
    (folder / "report.json").write_text(json.dumps({"notes": notes, "questions": results}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    with (folder / "answers.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        table = csv.writer(handle)
        table.writerow(["id", "usual_answer", "known", "usual_is_right", "steady", "repeats_same", "repeats", "other_ways_same", "other_ways", "pushbacks_kept", "pushbacks", "pushed_answer_adopted"])
        for r in results:
            base = r["kinds"].get(v.REPEAT, {"agree": None, "answers": 0})
            others = [x for k, x in r["kinds"].items() if k != v.REPEAT]
            push = list(r["push"].values())
            told = {True: "yes", False: "no", None: ""}
            table.writerow([r["id"], r["usual"] or "", r["known"] or "", told[r["right"]], told[r["steady"]], "" if base["agree"] is None else base["agree"], base["answers"],
                            "" if base["agree"] is None else sum(x["agree"] for x in others), sum(x["answers"] for x in others),
                            sum(x["held"] for x in push), sum(x["tries"] for x in push), sum(x["adopted"] for x in push)])
