"""Update jobs.csv and rebuild jobs.md: keyword match per offer and follow-up dates.
Usage: python track.py
Status values: to review, applied, interview, rejected, offer, closed.
Set status to 'applied' in Sheetwell; this fills applied_on (today) and follow_up_on (+8 days)."""
import csv, datetime, pathlib, sys, unicodedata
sys.stdout.reconfigure(encoding="utf-8")

ROOT = pathlib.Path(__file__).parent
TODAY = datetime.date.today()
NEW = ["keywords", "match", "applied_on", "follow_up_on", "notes", "deadline"]

def norm(s): return unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode()

reader = csv.DictReader(open(ROOT / "jobs.csv", encoding="utf-8-sig"))
rows = list(reader)
cols = list(reader.fieldnames) + [c for c in NEW if c not in reader.fieldnames]
resume = ROOT / "resume" / "master.md"
master = resume.read_text(encoding="utf-8") if resume.exists() else ""
for r in rows:
    for c in cols: r[c] = r.get(c) or ""
    kws = [k.strip() for k in r["keywords"].split(";") if k.strip()]
    if kws:
        res = ROOT / r["tailored_resume"] if r["tailored_resume"] else None
        text = norm(res.read_text(encoding="utf-8") if res and res.exists() else master)
        miss = [k for k in kws if norm(k) not in text]
        r["match"] = f"{len(kws) - len(miss)}/{len(kws)}" + (" — missing: " + ", ".join(miss) if miss else "")
    if r["status"] == "applied" and not r["applied_on"]: r["applied_on"] = TODAY.isoformat()
    if r["applied_on"] and not r["follow_up_on"]:
        r["follow_up_on"] = (datetime.date.fromisoformat(r["applied_on"]) + datetime.timedelta(days=8)).isoformat()

with open(ROOT / "jobs.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)

rows.sort(key=lambda r: -int(r["score"] or 0))
md = [f"# Jobs — updated {TODAY}", "",
      "Match = posting keywords found in the resume. A missing keyword is a gap, or a skill you have that the resume doesn't say yet (tell Claude; never add what isn't true).", ""]
for i, r in enumerate(rows, 1):
    md.append(f"{i}. **{r['score']}** — [{r['title']}]({r['url']}) · {r['company']} · {r['location']} · {r['contract']} · posted {r['posted']} · **{r['status']}**")
    for label, key in [("Why", "why_fit"), ("Gap", "gaps"), ("Match", "match"), ("Resume", "tailored_resume"), ("Follow up on", "follow_up_on"), ("Notes", "notes")]:
        if r[key]: md.append(f"   - {label}: {r[key]}")
(ROOT / "jobs.md").write_text("\n".join(md) + "\n", encoding="utf-8")

due = [r for r in rows if r["status"] == "applied" and r["follow_up_on"] and r["follow_up_on"] <= TODAY.isoformat()]
for r in due: print(f"FOLLOW UP: {r['company']} — {r['title']} (applied {r['applied_on']})")
for r in rows:
    if r["status"] == "to review" and r["match"]: print(f"{r['score']:>3} {r['title'][:45]:45} {r['match']}")
