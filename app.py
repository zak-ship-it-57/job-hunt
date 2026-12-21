"""Local interface for the job hunt: jobs, statuses, notes, follow-ups, documents, study progress, rebuild.
Usage: python app.py   (or double-click start.bat) -> opens http://127.0.0.1:8765
Runs only on this PC; nothing is sent anywhere."""
import concours, lf, refresh, tailor, csv, threading, datetime, email.utils, html, json, os, pathlib, re, subprocess, sys, time, unicodedata, urllib.request, webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, quote_plus

ROOT = pathlib.Path(__file__).parent.resolve()
PORT = 8765
EDITABLE = ("study", "tailored", "prep", "resume", "exam")
CSV = ROOT / "jobs.csv"
for d in EDITABLE: (ROOT / d).mkdir(exist_ok=True)   # fresh download: these don't exist yet
if not CSV.exists(): CSV.write_bytes((ROOT / "jobs.example.csv").read_bytes())

def run(script, *args):
    p = subprocess.run([sys.executable, script, *args], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return (p.stdout + p.stderr).strip() or "done"

def read_rows(): return list(csv.DictReader(open(CSV, encoding="utf-8-sig")))

def header(): return next(csv.reader(open(CSV, encoding="utf-8-sig")))

def write_rows(rows):
    cols = list(rows[0]) if rows else header()
    with open(CSV, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)

def jobs():
    rows = read_rows()
    for r in rows:
        stem = pathlib.Path(r.get("tailored_resume") or "").stem
        r["files"] = {k: p for k, p in [("PDF", f"pdf/{stem}.pdf"), ("ATS PDF", f"pdf/ats/{stem}.pdf"),
                      ("Letter", f"pdf/{stem}-letter.pdf"), ("Prep", f"prep/{stem}.md")]
                      if stem and (ROOT / p).exists()}
        if "Prep" in r["files"]:
            boxes = re.findall(r"^\s*- \[([ x])\]", (ROOT / r["files"]["Prep"]).read_text(encoding="utf-8"), re.M)
            if boxes: r["study"] = f"{boxes.count('x')}/{len(boxes)}"
    return rows

def set_field(url, field, value):
    if field not in ("status", "notes", "deadline"): raise PermissionError(field)
    rows = read_rows()
    for r in rows:
        if r["url"] == url: r[field] = value
    write_rows(rows)
    return run("track.py")

def tailor_job(url):
    row = next((r for r in read_rows() if r["url"] == url), None)
    if not row: return "Offer not found."
    if not (ROOT / "resume" / "master.md").exists(): return "Write your resume in the My resume tab first."
    try: msg, f = tailor.run(row)
    except Exception as e: return f"Could not tailor: {e}"
    rows = read_rows()
    for r in rows:
        if r["url"] == url: r["tailored_resume"] = f
    write_rows(rows)
    return msg + "\n" + run("track.py")

def refresh_jobs(search):
    rows = read_rows()
    closed, listed, unread = refresh.check(rows)
    msg = f"Checked your offers to review: {closed} closed, {listed} with no sign of closing, {unread} could not be checked."
    key = tailor.settings().get("key")
    if search and key:
        read = lambda p: (ROOT / p).read_text(encoding="utf-8") if (ROOT / p).exists() else ""
        if not read("resume/master.md"): msg += " To search for new offers, write your resume in the My resume tab first."
        else:
            try:
                new = refresh.search(rows, read("resume/master.md"), read("profile.md"), key)
                rows += [{c: r.get(c, "") for c in header()} for r in new]
                msg += f" Claude found {len(new)} new offers. Open each one to confirm it before you apply."
            except Exception as e: msg += f" Search failed: {e}"
    if rows: write_rows(rows); run("track.py")
    return msg

def add(d):
    rows = read_rows()
    if any(r["url"] == d["url"].strip() for r in rows): return "This offer is already in the list."
    r = {c: "" for c in header()}
    r.update({k: str(d.get(k, "")).strip() for k in ("score", "title", "company", "location", "contract", "url", "keywords", "notes", "deadline") if k in r})
    r.update(status="to review", posted=d.get("posted") or datetime.date.today().isoformat())
    write_rows(rows + [r])
    return "Added. " + run("track.py")

# --- Find jobs: the public search feeds of two Moroccan job boards ---
BOARDS = {"Dreamjob": "https://www.dreamjob.ma/?s={}&feed=rss2", "iJob": "https://ijob.ma/?s={}&feed=rss2"}

def rekrute(q):
    """Rekrute has no feed: read its search result page."""
    url = "https://www.rekrute.com/offres.html?s=1&p=1&o=1&keyword=" + quote_plus(q)
    page = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15).read().decode("utf-8", "replace")
    out = []
    for part in re.split(r"class=['\"]titreJob['\"]", page)[1:]:
        m = re.match(r"\s*href=['\"](/offre-emploi-[^'\"?]+)[^>]*>(.*?)</a>", part, re.S)
        if not m: continue
        d = re.search(r"Publication : du\s*<span>\s*(\d\d)/(\d\d)/(\d{4})", part)
        title = re.sub(r"\s+", " ", html.unescape(m[2])).strip()
        out.append({"title": title, "link": "https://www.rekrute.com" + m[1], "date": f"{d[3]}-{d[2]}-{d[1]}" if d else "", "cats": ""})
    return out

def find(q, city):
    out, failed = [], []
    readers = {n: (lambda u=u: concours.read_feed(u.format(quote_plus(q)))) for n, u in BOARDS.items()}
    for name, read in {**readers, "Rekrute": lambda: rekrute(q)}.items():
        try: out += [{**i, "source": name} for i in read()]
        except Exception: failed.append(name)
    out = [i for i in out if norm(city) in norm(i["title"] + " " + i["cats"])]
    return {"items": sorted(out, key=lambda i: i["date"], reverse=True), "failed": failed}

# --- News: public RSS feeds of Moroccan economic media, filtered by topic (only headlines are downloaded) ---
FEEDS = {"Médias24": "https://medias24.com/feed/", "LesEco": "https://www.leseco.ma/feed/", "La Vie éco": "https://www.lavieeco.com/feed/",
         "Challenge": "https://www.challenge.ma/feed/", "EcoActu": "https://ecoactu.ma/feed/", "Hespress FR": "https://fr.hespress.com/feed",
         "TelQuel": "https://telquel.ma/feed", "LNT": "https://lnt.ma/feed/"}
TOPICS = {
    "Banks & credit": ["banque", "banques", "bancaire", "bancaires", "credit", "credits", "creances", "attijariwafa", "cih", "bmci", "bank of africa",
                       "credit du maroc", "banque populaire", "bcp", "al barid", "saham bank", "cfg bank", "microfinance", "microcredit", "fintech",
                       "tamwilcom", "gpbm", "inclusion financiere", "taux d'interet"],
    "Central bank & rates": ["bank al-maghrib", "bank al maghrib", "bam", "taux directeur", "inflation", "jouahri", "dirham", "politique monetaire",
                             "liquidite bancaire", "reserves de change"],
    "Markets": ["bourse", "masi", "ammc", "obligataire", "introduction en bourse", "ipo", "marche des capitaux", "opcvm"],
    "Companies & SMEs": ["pme", "tpe", "chiffre d'affaires", "rnpg", "benefice", "resultat net", "resultats annuels", "resultats semestriels", "cgem",
                         "promotion immobiliere", "promoteurs immobiliers", "levee de fonds", "augmentation de capital"],
    "Insurance & regulation": ["acaps", "assurance", "assurances", "ifrs", "circulaire", "reglementation", "loi de finances", "fiscalite", "dgi"],
    "Jobs & careers": ["recrutement", "emploi", "chomage", "marche du travail", "competences", "talents", "salaires", "anapec"]}
PATTERNS = {t: re.compile(r"\b(" + "|".join(re.escape(k) for k in ks) + r")\b") for t, ks in TOPICS.items()}
_news = {"at": 0, "items": []}

def norm(s): return unicodedata.normalize("NFKD", s.lower().replace("’", "'")).encode("ascii", "ignore").decode()

def clean(b): return html.unescape(re.sub(r"<!\[CDATA\[|\]\]>|<[^>]+>", " ", b.decode("utf-8", "replace"))).split("\xa0[")[0].strip()

def feed(src, url):
    try: raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (local RSS reader)"}), timeout=15).read()
    except Exception: return []
    out, since = [], datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=10)
    for it in re.findall(rb"<item[\s>].*?</item>", raw, re.S):
        tag = lambda t: [clean(m) for m in re.findall(f"<{t}[^>]*>(.*?)</{t}>".encode(), it, re.S)]
        title, link, date = (tag("title") or [""])[0], (tag("link") or [""])[0], (tag("pubDate") or [""])[0]
        try: when = email.utils.parsedate_to_datetime(date)
        except Exception: continue
        if when < since or not title: continue
        desc = re.sub(r"\s+", " ", (tag("description") or [""])[0])
        text = norm(" ".join([title, desc] + tag("category")))
        tags = [t for t, p in PATTERNS.items() if p.search(text)]
        if tags: out.append({"source": src, "title": title, "link": link, "date": when.isoformat(), "desc": desc[:260], "tags": tags})
    return out

def news(force=False):
    if force or time.time() - _news["at"] > 1800:
        with ThreadPoolExecutor(8) as ex: items = [i for lst in ex.map(lambda kv: feed(*kv), FEEDS.items()) for i in lst]
        seen = set(); items = [i for i in sorted(items, key=lambda i: i["date"], reverse=True) if not (norm(i["title"]) in seen or seen.add(norm(i["title"])))]
        _news.update(at=time.time(), items=items)
    return _news["items"]

def save_news(d):
    p = ROOT / "study" / "news.md"
    if not p.exists(): p.write_text("# Actualités à retenir\n\nSous chaque article : ce que j'en retiens, et ce que ça change pour une banque ou une entreprise.\n\n", encoding="utf-8")
    if d["link"] in p.read_text(encoding="utf-8"): return "Already saved"
    with open(p, "a", encoding="utf-8") as f: f.write(f"- [ ] [{d['title']}]({d['link']}) — {d['source']}, {d['date'][:10]}\n  - À retenir : \n")
    return "Saved to study/news.md"

def docs():
    out = [p for d in EDITABLE for p in sorted((ROOT / d).rglob("*.md"))] + [ROOT / "profile.md"]
    return [p.relative_to(ROOT).as_posix() for p in out if p.exists()]

def safe(rel):
    p = (ROOT / rel).resolve()
    if ROOT not in p.parents: raise PermissionError(rel)
    return p

def prep(d):
    slug = re.sub(r"[^a-z0-9]+", "-", norm(d["title"])).strip("-")[:60]
    p = ROOT / "exam" / f"prep-{slug}.md"
    if not p.exists():
        p.write_text(f"""# Préparation : {d['title']}

Avis : {d['link']}
Créé le {datetime.date.today().isoformat()}. À personnaliser : colle dans Claude Code la demande copiée par le bouton « Help me prepare ».

## 1. Vérifier l'avis (cette semaine)

- [ ] Lire l'avis complet et noter ici : grade, nombre de postes, diplôme exigé, limite d'âge, date limite, date du concours
- [ ] Confirmer que je remplis les conditions (diplôme, âge, nationalité, pièces)
- [ ] Noter les épreuves, coefficients et durées (écrit, oral, entretien)
- [ ] Rassembler les pièces : CIN, diplômes, relevés, photo, CV à jour

## 2. Candidature

- [ ] Créer ou mettre à jour mon compte sur le site de recrutement indiqué dans l'avis
- [ ] Déposer le dossier avant la date limite (viser 3 jours avant)
- [ ] Garder la preuve de dépôt (capture ou PDF)

## 3. Plan de révision

Calcule le nombre de semaines entre aujourd'hui et la date de l'écrit, puis répartis les blocs ci-dessous. Pour les matières communes, reprends `exam/plan.md`, `exam/annales.md`, `exam/tendances.md` et `exam/resumes.md`.

- [ ] Matières de l'écrit (une ligne par épreuve) :
- [ ] Fiches d'une page par thème, relues chaque lundi
- [ ] 1 annale chronométrée par semaine (sujets des sessions passées de cet organisme)
- [ ] Actualité : 20 minutes par semaine (onglet News)

## 4. Oral / entretien

- [ ] Préparer « parlez-moi de vous » et la motivation pour cet organisme
- [ ] Étudier l'organisme : missions, chiffres clés, actualité récente
- [ ] Simuler un entretien avec Claude ou un proche

## 5. Jour J

- [ ] Convocation imprimée, CIN, trajet et horaire vérifiés la veille
""", encoding="utf-8")
    return p.relative_to(ROOT).as_posix()

if "deadline" not in header(): run("track.py")   # older lists get the new column

def watch():
    while True:
        try: concours.check()
        except Exception: pass
        try:
            res = lf.run()
            if res.get("new") and res["status"] == "final": concours.toast("Loi de finances 2027 adopted", "The reading outline is ready in the Exam tab")
        except Exception: pass
        time.sleep(4 * 3600)

class H(BaseHTTPRequestHandler):
    def send(self, body, ctype="application/json", code=200):
        b = body if isinstance(body, bytes) else (json.dumps(body) if ctype == "application/json" else body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype if ctype.endswith("pdf") else ctype + "; charset=utf-8")
        self.send_header("Content-Length", len(b)); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path == "/": return self.send(PAGE, "text/html")
        if u.path == "/icon.png": return self.send((ROOT / "icon.png").read_bytes(), "image/png")
        if u.path == "/api/jobs": return self.send(jobs())
        if u.path == "/api/ai": return self.send({"on": tailor.has_key()})
        if u.path == "/api/docs": return self.send(docs())
        if u.path == "/api/find": return self.send(find(q.get("q", [""])[0], q.get("city", [""])[0]))
        if u.path == "/api/news": return self.send(news("force" in q))
        if u.path == "/api/lf":
            try: res = lf.run("force" in q) if "run" in q else {}
            except Exception as e: res = {"error": str(e)}
            return self.send({**lf.state(), **res, "file": lf.OUT.exists()})
        if u.path == "/api/concours":
            if "force" in q: concours.check()
            if "seen" in q: concours.mark_seen()
            return self.send(concours.load())
        if u.path == "/file":
            p = safe(q["p"][0])
            if not p.exists(): return self.send("not found", "text/plain", 404)
            return self.send(p.read_bytes(), "application/pdf" if p.suffix == ".pdf" else "text/plain")
        self.send("not found", "text/plain", 404)

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "{}")
        if self.path == "/api/set": return self.send({"out": set_field(d["url"], d["field"], d["value"])})
        if self.path == "/api/refresh": return self.send({"out": refresh_jobs(d.get("search"))})
        if self.path == "/api/tailor": return self.send({"out": tailor_job(d["url"])})
        if self.path == "/api/key": tailor.set_key(d["key"]); return self.send({"on": tailor.has_key()})
        if self.path == "/api/prep": return self.send({"p": prep(d)})
        if self.path == "/api/add": return self.send({"out": add(d)})
        if self.path == "/api/savenews": return self.send({"out": save_news(d)})
        if self.path == "/api/track": return self.send({"out": run("track.py")})
        if self.path == "/api/build": return self.send({"out": run("build.py", *([d["only"]] if d.get("only") else []))})
        if self.path == "/api/save":
            p = safe(d["p"])
            rel = p.relative_to(ROOT).parts
            if not ((p.suffix == ".md" and (rel[0] in EDITABLE or rel == ("profile.md",))) or rel in (("study", "progress.json"), ("exam", "mock.json"))): raise PermissionError(d["p"])
            p.parent.mkdir(exist_ok=True); p.write_text(d["text"], encoding="utf-8"); return self.send({"out": f"Saved {d['p']}"})
        self.send("not found", "text/plain", 404)

    def handle_one_request(self):
        try: super().handle_one_request()
        except PermissionError: self.send("forbidden", "text/plain", 403)

    def log_message(self, *a): pass

PAGE = r"""<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Job Hunt</title><link rel=icon href=/icon.png>
<style>
:root{--bg:#f6f5f1;--card:#fff;--ink:#1f2a37;--mute:#6b7280;--line:#e5e2da;--gold:#b08a1e;--ok:#2f7d4f;--warn:#b4531a;--blue:#2d5f9a}
@media (prefers-color-scheme:dark){:root{--bg:#14181e;--card:#1d232b;--ink:#e8ecf1;--mute:#9aa3ad;--line:#2c343e;--gold:#d9b44a;--ok:#5cc08a;--warn:#e8925a;--blue:#7fb0e8}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 "Segoe UI",system-ui,sans-serif}
header{display:flex;gap:10px;align-items:center;padding:12px 20px;border-bottom:1px solid var(--line);background:var(--card);position:sticky;top:0;z-index:2;flex-wrap:wrap}
h1.logo{font:600 20px Georgia,serif;margin:0 10px 0 0}nav button{background:none;border:0;color:var(--mute);font:inherit;padding:6px 10px;cursor:pointer;border-radius:6px}
nav button.on{color:var(--ink);background:var(--bg);font-weight:600}.sp{flex:1}
.b{background:var(--ink);color:var(--bg);border:0;border-radius:6px;padding:7px 12px;font:inherit;cursor:pointer;text-decoration:none;display:inline-block}.g{background:none;color:var(--ink);border:1px solid var(--line)}
main{max-width:1100px;margin:0 auto;padding:18px 16px}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:14px}.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px}
.stat b{display:block;font:600 24px Georgia,serif}.stat span{color:var(--mute);font-size:12px}
.bar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;align-items:center}.chip{border:1px solid var(--line);background:var(--card);border-radius:99px;padding:3px 12px;cursor:pointer;color:var(--mute);font-size:13px}.chip.on{border-color:var(--gold);color:var(--ink)}
input,select,textarea{font:inherit;padding:6px 8px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--ink)}#q{flex:1;min-width:200px}
details#add{width:100%}details#add summary{list-style:none;display:inline-block}#add form{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px}
#add form .w{grid-column:1/-1}#add label{font-size:12px;color:var(--mute);display:flex;flex-direction:column;gap:3px}
.alert{background:var(--card);border-left:4px solid var(--warn);padding:10px 14px;border-radius:6px;margin-bottom:12px}
.job{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:10px;display:grid;grid-template-columns:56px 1fr auto;gap:14px}
.job[data-s=applied]{border-left-color:var(--blue)}.job[data-s=interview],.job[data-s=offer]{border-left-color:var(--ok)}.job[data-s=rejected],.job[data-s=closed]{opacity:.55}
.score{font:600 22px Georgia,serif;color:var(--gold);text-align:center}.score small{display:block;font:11px "Segoe UI";color:var(--mute)}
.t{font-weight:600;font-size:15px}.m{color:var(--mute);font-size:13px}.why{margin:6px 0 2px}.gap{color:var(--warn)}.match{font-size:13px;margin-top:4px}
.links{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}.links a{font-size:13px;color:var(--ink);border:1px solid var(--line);padding:2px 9px;border-radius:5px;text-decoration:none}
.study{color:var(--ok);font-weight:600}.side{display:flex;flex-direction:column;gap:6px;align-items:flex-end}
.job details{margin-top:8px}.job summary{cursor:pointer;color:var(--mute);font-size:13px}.job textarea{width:100%;height:70px;margin-top:6px}
.docs{display:grid;grid-template-columns:250px 1fr;gap:16px}.list a{display:block;padding:5px 10px;border-radius:6px;color:var(--ink);text-decoration:none;font-size:13px;word-break:break-all}
.list a.on{background:var(--card);font-weight:600}.list h4{margin:12px 10px 4px;color:var(--mute);font-size:12px;text-transform:uppercase}
#tx{width:100%;height:72vh;font:13px/1.5 Consolas,monospace;padding:12px}
.md{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 28px 20px;max-width:860px}.md a{color:var(--blue)}
.md h1{font:600 22px Georgia,serif}.md h2{font:600 18px Georgia,serif;border-bottom:1px solid var(--gold);padding-bottom:4px;margin-top:26px}.md h3{margin:20px 0 6px}
.md table{border-collapse:collapse;width:100%;font-size:13px}.md td,.md th{border:1px solid var(--line);padding:5px 8px;text-align:left;vertical-align:top}
.md li:has(input){list-style:none;margin-left:-20px}.prog{display:flex;align-items:center;gap:8px;font-size:13px;color:var(--mute)}.prog i{display:block;width:140px;height:8px;border-radius:9px;background:var(--line);overflow:hidden}.prog i b{display:block;height:100%;background:var(--ok)}
.md li:has(input:checked){color:var(--mute);text-decoration:line-through}.md input{accent-color:var(--ok);width:16px;height:16px;vertical-align:-3px}
.md hr{border:0;border-top:1px solid var(--line);margin:24px 0}.md code{background:var(--bg);padding:1px 4px;border-radius:4px}
.art{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 16px;margin-bottom:10px}.art a.t{color:var(--ink);text-decoration:none;display:block;margin:3px 0}.art a.t:hover{color:var(--blue)}
.tag{font-size:11px;border:1px solid var(--line);border-radius:99px;padding:0 7px;margin-left:4px}.art .b{padding:3px 10px;font-size:12px}
pre#log{white-space:pre-wrap;background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px;font-size:12px;max-height:180px;overflow:auto}
#toast{position:fixed;bottom:16px;right:16px;background:var(--ink);color:var(--bg);padding:8px 14px;border-radius:6px;display:none;max-width:420px}
.sgrid{display:grid;grid-template-columns:1fr 2fr 1fr;gap:12px;margin-bottom:14px}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.ring{width:100px;height:100px;border-radius:50%;background:conic-gradient(var(--ok) calc(var(--p)*1%),var(--line) 0);display:grid;place-items:center;margin:0 auto 8px}.ring b{width:80px;height:80px;border-radius:50%;background:var(--card);display:grid;place-items:center;font:600 22px Georgia,serif}
.dots{display:flex;gap:3px;margin-top:10px}.dots i{flex:1;max-width:14px;aspect-ratio:1;border-radius:3px;background:var(--line)}.dots i.on{background:var(--ok)}
.now-c{border-top:4px solid var(--c)}.next{display:flex;gap:8px;align-items:flex-start;margin:10px 0;padding:10px;border:1px dashed var(--line);border-radius:8px;cursor:pointer}.next a{color:var(--blue)}.next input{accent-color:var(--ok);width:18px;height:18px;margin-top:2px}
.blks{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.bh{font:600 14px Georgia,serif;margin:0 0 8px}.wk{cursor:pointer;border-top:4px solid var(--c);margin-bottom:10px;padding:10px 12px}.wk:hover{border-color:var(--c)}
.wk.now{outline:2px solid var(--gold)}.wk.done{opacity:.7}.mini{height:6px;background:var(--line);border-radius:9px;overflow:hidden;margin:8px 0 4px}.mini b{display:block;height:100%;background:var(--c)}
.flash{min-height:220px;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;gap:10px;max-width:720px;margin:0 auto}.fq{font:600 19px Georgia,serif;margin:0}.fa{background:var(--bg);border-radius:8px;padding:10px 14px;margin:0}
.timer{display:flex;align-items:center;gap:10px;margin-top:12px;padding-top:10px;border-top:1px solid var(--line)}#tm{font:600 22px Consolas,monospace}
.cases{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}a.card{color:var(--ink);text-decoration:none;display:block}details.cor{margin-top:26px;border-top:2px solid var(--gold);padding-top:10px}details.cor>summary{cursor:pointer;font-weight:600;color:var(--gold)}
.md blockquote{margin:10px 0;padding:8px 14px;border-left:4px solid var(--gold);background:var(--bg);border-radius:0 6px 6px 0}#study .card a:not(.b){color:var(--blue)}
.vid{display:flex;gap:10px;align-items:flex-start;padding:7px 0;border-top:1px solid var(--line);cursor:pointer}.vid input{accent-color:var(--ok);width:17px;height:17px;margin-top:2px}.vid:has(input:checked) a{color:var(--mute);text-decoration:line-through}details.card>summary{cursor:pointer;padding-bottom:4px}
.say{border-left:4px solid var(--gold);margin:0 0 10px;padding:10px 14px}.say .b{padding:2px 9px;font-size:12px}a.more{color:var(--blue)}
@media (max-width:760px){.sgrid,.blks{grid-template-columns:1fr}.job{grid-template-columns:1fr}.side{align-items:flex-start}.docs{grid-template-columns:1fr}.score{text-align:left}.stats{grid-template-columns:repeat(2,1fr)}#add form{grid-template-columns:1fr}}
</style>
<header><h1 class=logo>Job Hunt</h1><nav><button data-v=jobs class=on>Jobs</button><button data-v=find>Find jobs</button><button data-v=resume>My resume</button><button data-v=study>Study</button><button data-v=news>News</button><button data-v=exam>Exam<span id=eb></span></button><button data-v=docs>Documents</button></nav><span class=sp></span>
<button class="b g" onclick="act('track')">Refresh match</button><button class=b onclick="act('build')">Rebuild all PDFs</button></header>
<main>
<section id=jobs><div id=top></div>
 <div class=bar><input id=q placeholder="Search title, company, city, notes…" type=search>
 <details id=add><summary class="b g">+ Add an offer</summary><form>
  <label>Title *<input name=title required></label><label>Company *<input name=company required></label><label>City<input name=location></label>
  <label class=w>Offer link *<input name=url type=url required></label>
  <label>Contract<input name=contract placeholder=CDI></label><label>Fit /100 (optional)<input name=score type=number min=0 max=100></label><label>Posted<input name=posted type=date></label>
  <label class=w>Keywords from the posting (separate with ;)<input name=keywords placeholder="analyse financière; risque crédit; PME"></label>
  <label>Closes<input name=deadline type=date></label><label class=w>Notes<input name=notes></label><div class=w><button class=b>Add</button> <span class=m>Write your resume in the My resume tab.</span></div>
 </form></details>
 <button class="b g" id=rf title="Closes offers that have ended">Refresh my offers</button>
 <label class=m id=rfl hidden><input type=checkbox id=rfs> also search for new ones with Claude (uses your API key, billed)</label></div>
 <p class=m id=rfo></p>
 <div id=list></div></section>
<section id=find hidden>
 <form class=bar id=ff><input id=fq placeholder="Job title, e.g. comptable" required><input id=fc placeholder="City (optional)"><button class=b>Search</button></form>
 <p class=m>Searches Dreamjob, iJob and Rekrute (Morocco). For other sites or countries, open the same search here:</p><div class=links id=fx></div><div class=bar id=fb hidden><select id=fs><option value="">All sites<option>Dreamjob<option>iJob<option>Rekrute</select><select id=fa><option value=0>Any date<option value=7>Last 7 days<option value=30>Last 30 days</select></div><div id=fl style=margin-top:12px></div></section>
<section id=resume hidden>
 <div class=bar><button class=b id=rm>Save + make PDF</button><a class="b g" id=rp target=_blank href="/file?p=pdf/my-resume.pdf" hidden>Open designed PDF</a><a class="b g" id=ra target=_blank href="/file?p=pdf/ats/my-resume.pdf" hidden>Open plain PDF (job sites)</a></div>
 <p class=m>Replace the example with your own details. Keep the first 6 lines in the same places, start each section with ##, each job with ### and each bullet with a dash. A photo saved as resume/photo.jpg is added to the designed PDF.</p>
 <details class=m style="margin-bottom:10px"><summary id=aiS>Claude API key (optional)</summary><p>Without a key, "Tailor resume" on a job reorders your resume by the offer's keywords and fills a letter template, offline. With a Claude API key (console.anthropic.com), Claude rewrites both for each offer; your resume and the offer text are then sent to Anthropic. It also lets "Refresh my offers" search the web and score new offers: your resume without name and contact lines, profile.md and your offer links are sent. Anthropic bills each use to your API account. The key stays in settings.json on this PC.</p><form id=kf class=bar><input id=kk type=password placeholder="sk-ant-…" autocomplete=off><button class=b>Save key</button></form></details>
 <textarea id=rt style="width:100%;height:65vh;font:13px/1.5 Consolas,monospace;padding:12px" spellcheck=false></textarea></section>
<section id=study hidden></section><section id=docs hidden></section><section id=news hidden></section><pre id=log hidden></pre></main><div id=toast></div>
<script>
const S=["to review","applied","interview","rejected","offer","closed"];let J=[],F="open",cur=null,SRC="",mode="read";
const $=s=>document.querySelector(s),esc=s=>(s??"").toString().replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const post=(u,d)=>fetch(u,{method:"POST",body:JSON.stringify(d||{})}).then(r=>r.json());
function toast(t){const e=$("#toast");e.textContent=t;e.style.display="block";clearTimeout(e.t);e.t=setTimeout(()=>e.style.display="none",3000)}
function log(t){const e=$("#log");e.hidden=false;e.textContent=t}
const inl=s=>esc(s).replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g,'<a href="$2" target=_blank>$1</a>').replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g,'$1<a href="$2" target=_blank>$2</a>').replace(/\*\*(.+?)\*\*/g,"<b>$1</b>").replace(/\*(.+?)\*/g,"<i>$1</i>").replace(/`(.+?)`/g,"<code>$1</code>");
function md(t){let o=[],list=null,tbl=false,cb=0;const close=()=>{if(list){o.push(`</${list}>`);list=null}if(tbl){o.push("</table>");tbl=false}};
 for(const l of t.split(/\r?\n/)){let m;
  if(m=l.match(/^(#{1,4}) (.*)/)){close();o.push(`<h${m[1].length}>${inl(m[2])}</h${m[1].length}>`)}
  else if(/^\s*\|/.test(l)){if(/^\s*\|[\s:|-]+\|\s*$/.test(l))continue;const c=l.trim().replace(/^\||\|$/g,"").split("|"),tag=tbl?"td":"th";if(!tbl){close();o.push("<table>");tbl=true}o.push("<tr>"+c.map(x=>`<${tag}>${inl(x.trim())}</${tag}>`).join("")+"</tr>")}
  else if(m=l.match(/^\s*(?:- |(\d+)\. )(.*)/)){const k=m[1]?"ol":"ul";if(list!=k){close();o.push(`<${k}>`);list=k}const x=m[2].match(/^\[( |x)\] (.*)/);
   o.push("<li>"+(x?`<label><input type=checkbox data-i=${cb++} ${x[1]=="x"?"checked":""}> ${inl(x[2])}</label>`:inl(m[2]))+"</li>")}
  else if(m=l.match(/^> ?(.*)/)){close();o.push(`<blockquote>${inl(m[1])}</blockquote>`)}
  else if(/^-{3,}$/.test(l.trim())){close();o.push("<hr>")}else if(l.trim()){close();o.push(`<p>${inl(l)}</p>`)}else close()}
 close();return o.join("")}
async function load(){J=await (await fetch("/api/jobs")).json();jobsView()}
function jobsView(){
 const today=new Date().toISOString().slice(0,10),due=J.filter(r=>r.status=="applied"&&r.follow_up_on&&r.follow_up_on<=today),n=s=>J.filter(r=>r.status==s).length;
 const open=J.filter(r=>!["rejected","closed"].includes(r.status)).length,q=$("#q").value.toLowerCase();
 let h=`<div class=stats><div class=stat><b>${open}</b><span>open offers</span></div><div class=stat><b>${n("applied")}</b><span>applied</span></div><div class=stat><b>${n("interview")+n("offer")}</b><span>interviews & offers</span></div><div class=stat><b style="color:${due.length?"var(--warn)":"inherit"}">${due.length}</b><span>follow-ups due</span></div></div>`;
 const soon=J.filter(r=>r.status=="to review"&&r.deadline&&r.deadline>=today&&r.deadline<=new Date(Date.now()+7*864e5).toISOString().slice(0,10));
 if(soon.length)h+=`<div class=alert><b>Closing within a week:</b> ${soon.map(r=>esc(r.company)+" — "+esc(r.title)+" ("+r.deadline+")").join(" · ")}. Apply before the deadline.</div>`;
 if(due.length)h+=`<div class=alert><b>Follow up today:</b> ${due.map(r=>esc(r.company)+" — "+esc(r.title)).join(" · ")}. Send a short polite message asking about your application.</div>`;
 h+=`<div class=bar>`+["open","all",...S].map(s=>`<span class="chip ${F==s?"on":""}" data-f="${s}">${s}${S.includes(s)?" ("+n(s)+")":""}</span>`).join("")+`</div>`;
 $("#top").innerHTML=h;
 const keep=r=>(F=="all"||(F=="open"?!["rejected","closed"].includes(r.status):r.status==F))&&(!q||[r.title,r.company,r.location,r.notes].join(" ").toLowerCase().includes(q));
 $("#list").innerHTML=J.filter(keep).sort((a,b)=>(+b.score||0)-(+a.score||0)).map(r=>{const i=J.indexOf(r);return `<div class=job data-s="${r.status}">
  <div class=score title="How well this offer fits you (skills, seniority, location, contract), out of 100">${esc(r.score)||"–"}<small>fit /100</small></div>
  <div><div class=t>${esc(r.title)}</div>
  <div class=m>${esc([r.company,r.location,r.contract,r.posted&&"posted "+r.posted].filter(Boolean).join(" · "))}${r.deadline&&r.status=="to review"?" · closes "+r.deadline:""}${r.applied_on?" · applied "+r.applied_on:""}${r.follow_up_on&&r.status=="applied"?" · follow up "+r.follow_up_on:""}</div>
  ${r.why_fit?`<div class=why>${esc(r.why_fit)}</div>`:""}${r.gaps?`<div class="m gap">Gap: ${esc(r.gaps)}</div>`:""}${r.match?`<div class=match>Keywords: ${esc(r.match)}</div>`:""}
  <div class=links><a href="${esc(r.url)}" target=_blank>Offer ↗</a>${Object.entries(r.files).map(([k,p])=>k=="Prep"?`<a href="#doc=${encodeURIComponent(p)}">Study & prep${r.study?` <span class=study>${r.study}</span>`:""}</a>`:`<a href="/file?p=${encodeURIComponent(p)}" target=_blank>${k}</a>`).join("")}</div>
  <details ${r.notes?"open":""}><summary>Notes</summary><textarea data-n="${i}" placeholder="Contact name, interview date, what they said…">${esc(r.notes)}</textarea></details></div>
  <div class=side><select data-s="${i}">${S.map(s=>`<option ${s==r.status?"selected":""}>${s}</option>`).join("")}</select>
  <label class=m>Closes <input type=date data-d="${i}" value="${esc(r.deadline)}"></label>
  <button class="b g" data-t="${i}" title="Writes a resume and cover letter for this offer from your My resume tab">${r.tailored_resume?"Re-tailor":"Tailor resume"}</button>
  <button class="b g" data-c="${i}">Copy Claude prompt</button></div></div>`}).join("")||"<p class=m>No offers here.</p>"}
$("#top").onclick=e=>{if(e.target.dataset.f){F=e.target.dataset.f;jobsView()}};$("#q").oninput=jobsView;
$("#list").onclick=async e=>{const t0=e.target.dataset.t;if(t0!=null){if(J[t0].tailored_resume&&!confirm("This replaces the resume and letter already written for this offer. Continue?"))return;toast("Writing… this can take a minute");e.target.disabled=true;toast((await post("/api/tailor",{url:J[t0].url})).out.split("\n")[0]);return load()}
 const c=e.target.dataset.c;if(c==null)return;const r=J[c],who=`"${r.title}"${r.company?" at "+r.company:""}`;
 const t=r.status=="interview"?(r.files.Prep?`/job-hunt mock interview for ${who} (prep sheet ${r.files.Prep})`:`/job-hunt interview prep + study plan for ${who}`)
  :r.tailored_resume?`/job-hunt review my resume ${r.tailored_resume} for ${who}${r.files.Letter?"":" and write a cover letter"}`:`/job-hunt score this offer and tailor a resume: ${who} (${r.url})`;
 navigator.clipboard.writeText(t);toast("Copied — paste it in Claude Code")};
$("#list").onchange=async e=>{const s=e.target.dataset.s,n=e.target.dataset.n,d=e.target.dataset.d;
 if(d!=null){await post("/api/set",{url:J[d].url,field:"deadline",value:e.target.value});toast("Deadline saved");load()}
 if(s!=null){await post("/api/set",{url:J[s].url,field:"status",value:e.target.value});toast(e.target.value=="interview"?"Interview! Use \"Copy Claude prompt\" to get a prep sheet and study plan":"Status saved: "+e.target.value);load()}
 if(n!=null){await post("/api/set",{url:J[n].url,field:"notes",value:e.target.value});J[n].notes=e.target.value;toast("Notes saved")}};
$("#add form").onsubmit=async e=>{e.preventDefault();const d=Object.fromEntries(new FormData(e.target));const o=await post("/api/add",d);
 toast(o.out.split("\n")[0]);if(o.out.startsWith("Added")){e.target.reset();$("#add").open=false;load()}};
async function docsView(){const D=await (await fetch("/api/docs")).json(),g={};D.forEach(p=>(g[p.includes("/")?p.split("/")[0]:"profile"]??=[]).push(p));
 $("#docs").innerHTML=`<div class=docs><div class=list>${Object.entries(g).map(([k,v])=>`<h4>${k=="prep"?"study & prep":k}</h4>`+v.map(p=>`<a href="#doc=${encodeURIComponent(p)}" class="${p==cur?"on":""}">${p.split("/").pop().replace(/\.md$/,"")}</a>`).join("")).join("")}</div>
 <div id=ed>${cur?"":"<p class=m>Pick a file to read or edit. Edit only what's true, then save and rebuild its PDF.</p>"}</div></div>`;if(cur)openDoc(cur)}
function caseMd(t,p){const i=p.startsWith("study/cases/")?t.search(/^## Corrigé/m):-1;return i<0?md(t):md(t.slice(0,i))+`<details class=cor><summary>Show the correction (try on your own first)</summary>${md(t.slice(i))}</details>`}
async function openDoc(p){if(p!=cur)mode="read";cur=p;SRC=await (await fetch("/file?p="+encodeURIComponent(p))).text();
 document.querySelectorAll(".list a").forEach(a=>a.classList.toggle("on",decodeURIComponent(a.hash.slice(5))==p));
 const stem=p.startsWith("tailored/")?p.slice(9,-3):"";
 $("#ed").innerHTML=`<div class=bar>${p.startsWith("study/")?`<a class="b g" href="#study">← Dashboard</a>`:""}<b>${esc(p.split("/").pop())}</b><span id=prog class=prog>${progress()}</span><span class=sp></span>
  <button class="b ${mode=="read"?"":"g"}" data-m=read>Read</button><button class="b ${mode=="edit"?"":"g"}" data-m=edit>Edit</button>
  ${mode=="edit"?`<button class=b id=sv>Save</button>`:""}${p.startsWith("study/cases/")?`<button class="b g" id=ck>Ask Claude to check</button>`:""}${stem?`<button class="b g" id=rb>Save + rebuild PDF</button><a class="b g" target=_blank href="/file?p=pdf/${stem}.pdf">Open PDF</a>`:""}</div>
  ${mode=="read"?`<div class=md>${caseMd(SRC,p)}</div>`:`<textarea id=tx spellcheck=false></textarea>`}`;
 if(mode=="edit")$("#tx").value=SRC;
 if(p=="exam/plan.md"){$("#ed").insertAdjacentHTML("afterbegin","<div id=lfc class=card style=margin-bottom:12px></div><div id=mk class=card style=margin-bottom:12px></div><div id=cc class=card style=margin-bottom:12px></div>");concoursBox(0);lfBox(false);mockBox()}
 if(GO)[...document.querySelectorAll(".md h2")].find(h=>h.textContent.startsWith("Semaine "+GO+" "))?.scrollIntoView();GO=null}
const save=()=>{if(mode=="edit")SRC=$("#tx").value;return post("/api/save",{p:cur,text:SRC})};
$("#docs").onclick=async e=>{const t=e.target;
 if(t.dataset.m){if(mode=="edit")SRC=$("#tx").value;mode=t.dataset.m;const s=SRC;await openDoc(cur);if(mode=="edit")$("#tx").value=s}
 if(t.id=="sv"){toast((await save()).out)}
 if(t.id=="ck")copy(`Corrige mes réponses du cas ${cur} (section « Mes réponses ») : vérifie les calculs et le raisonnement étape par étape, dis-moi ce qui est juste, ce qui est faux et pourquoi, sans tout réécrire à ma place.`);
 if(t.id=="rb"){await save();toast("Building PDF…");log((await post("/api/build",{only:cur.slice(9,-3)})).out);toast("PDF rebuilt")}};
$("#docs").onchange=async e=>{const i=e.target.dataset.i;if(i==null)return;let k=-1;
 SRC=SRC.replace(/^(\s*(?:- |\d+\. ))\[( |x)\]/gm,(a,p,v)=>++k==i?p+(v=="x"?"[ ]":"[x]"):a);await save();if(e.target.checked&&/^(study|prep)\//.test(cur))markDay(0,"s");
 $("#prog").innerHTML=progress();toast("Progress saved");load()};
function progress(){const b=SRC.match(/^\s*(?:- |\d+\. )\[[ x]\]/gm)||[],d=b.filter(x=>x.includes("[x]")).length;
 return b.length?`<i><b style="width:${Math.round(100*d/b.length)}%"></b></i>${d}/${b.length} done`:""}
async function act(k){toast(k=="build"?"Building all PDFs… (about a minute)":"Refreshing…");log((await post("/api/"+k)).out);await load();toast("Done")}
const TP=["All","Banks & credit","Central bank & rates","Markets","Companies & SMEs","Insurance & regulation","Jobs & careers"];let N=null,NT="All";
async function newsView(force){if(!$("#nl")){$("#news").innerHTML=`<div class=bar><span id=nchips></span><span class=sp></span><input id=nq type=search placeholder="Search news…"><button class="b g" id=nr>Refresh</button></div>
 <p class=m>Moroccan economic news from the last 10 days (Médias24, LesEco, La Vie éco, Challenge, EcoActu, Hespress, TelQuel, LNT), filtered for banking, finance and jobs. Only public headlines are downloaded; nothing about you is sent. <b>Save</b> keeps an article in study/news.md with a line for your notes.</p><div id=nl></div>`;
 $("#nq").oninput=newsList;$("#nr").onclick=()=>newsView(true)}
 if(!N||force){$("#nl").innerHTML="<p class=m>Loading news… (a few seconds)</p>";N=await (await fetch("/api/news"+(force?"?force=1":""))).json()}newsList()}
function ago(d){const n=Math.floor((Date.now()-new Date(d))/864e5);return n<1?"today":n<2?"yesterday":n+" days ago"}
function newsList(){const q=$("#nq").value.toLowerCase(),c=t=>t=="All"?N.length:N.filter(i=>i.tags.includes(t)).length;
 $("#nchips").innerHTML=TP.map(t=>`<span class="chip ${NT==t?"on":""}" data-t="${t}">${t} (${c(t)})</span> `).join("");
 const L=N.filter(i=>(NT=="All"||i.tags.includes(NT))&&(!q||(i.title+" "+i.desc).toLowerCase().includes(q)));
 $("#nl").innerHTML=L.map(i=>`<div class=art><div class=m>${esc(i.source)} · ${ago(i.date)}${i.tags.map(t=>`<span class=tag>${esc(t)}</span>`).join("")}</div>
  <a class=t href="${esc(i.link)}" target=_blank><b>${esc(i.title)}</b></a><div class=m>${esc(i.desc)}${i.desc.length>=260?"…":""}</div>
  <div class=links><button class="b g" data-sv="${N.indexOf(i)}">Save</button><button class="b g" data-ask="${N.indexOf(i)}">Ask Claude</button></div></div>`).join("")||"<p class=m>No articles here.</p>"}
$("#news").onclick=async e=>{const d=e.target.dataset;if(d.t){NT=d.t;newsList()}
 if(d.sv){toast((await post("/api/savenews",N[d.sv])).out)}
 if(d.ask)askNews(N[d.ask])};
function askNews(i){navigator.clipboard.writeText(`Explique-moi cette actualité et ce qu'elle change pour une banque ou une entreprise marocaine, pour pouvoir en parler en entretien : "${i.title}" (${i.source}, ${i.link})`);toast("Copied — paste it in Claude Code")}
let P=null,PR=null,SP="weeks",QS="due",VS="done",QZ=null,VC=null,GO=null,NW=null,T=null;const COL=["#3a78c2","#c9a227","#3c9a68","#9a5fc2"],BX=/^(\s*(?:- |\d+\. ))\[( |x)\]/gm,IV=[1,1,3,7,14,30,60];
const fmt=d=>d.toLocaleDateString("sv"),today=()=>fmt(new Date()),addD=n=>{const d=new Date();d.setDate(d.getDate()+n);return fmt(d)};
const shuf=a=>a.map(x=>[Math.random(),x]).sort((a,b)=>a[0]-b[0]).map(x=>x[1]),copy=(t,m)=>{navigator.clipboard.writeText(t);toast(m||"Copied — paste it in Claude Code")};
async function loadPR(){if(PR)return PR;const r=await fetch("/file?p=study%2Fprogress.json");PR=r.ok?await r.json():{};PR.days??={};PR.watched??={};PR.quiz??={};PR.log??=[];
 try{const D=JSON.parse(localStorage.getItem("jh-days")||"[]"),Q=JSON.parse(localStorage.getItem("jh-quiz")||"{}");
  if(D.length||Object.keys(Q).length){D.forEach(d=>PR.days[d]??=0);for(const[k,v]of Object.entries(Q))PR.quiz[k]??={lv:v[2]?1:0,due:today(),ok:v[0],miss:v[1]};
   await savePR();localStorage.removeItem("jh-days");localStorage.removeItem("jh-quiz")}}catch{}
 return PR}
const savePR=()=>post("/api/save",{p:"study/progress.json",text:JSON.stringify(PR)});
async function markDay(min=0,k){await loadPR();const t=today();PR.days[t]=(PR.days[t]||0)+min;if(k)PR.log=[...PR.log.slice(-1999),{d:t,k}];await savePR()}
function openPlan(n){GO=n;go("#doc="+encodeURIComponent("study/plan.md"))}
function parsePlan(t){const W=[],ans={},pr={};let w=null,sec="",blk="",box=0;
 for(const m of t.matchAll(/^\*\*Semaine (\d+)\*\* — (.*)$/gm)){const a=[],s=" "+m[2];let k=1,i=s.indexOf(" 1) ");while(i>=0){const j=s.indexOf(` ${k+1}) `,i+1);a.push(s.slice(i+String(k).length+3,j<0?undefined:j).trim());i=j;k++}ans[m[1]]=a}
 for(const l of t.split(/\r?\n/)){let m;
  if(/^\s*(?:- |\d+\. )\[[ x]\]/.test(l)){const d=l.includes("[x]");if(m=l.match(/\] S(\d+) — /))pr[m[1]]={i:box,done:d};else if(w&&sec=="Séances")w.s.push({i:box,done:d,t:l.replace(/^\s*- \[[ x]\] /,"")});box++}
  else if(m=l.match(/^# (?:Bloc \d+ — )?(.*)/)){blk=m[1].replace(/ \(.*\)$/,"");w=null}
  else if(m=l.match(/^## Semaine (\d+) — (.*)/)){w={n:+m[1],title:m[2],blk,sec:{},s:[],q:[],voc:[],obj:"",say:"",a:ans[m[1]]||[]};W.push(w);sec=""}
  else if(m=l.match(/^### (.*)/))sec=m[1];
  else if(w){if(sec=="Notions clés"||/^Exemple chiffré/.test(sec))(w.sec[sec[0]]??=[]).push(l);if(m=l.match(/^\*\*Objectif\*\* : (.*)/))w.obj=m[1];
   else if(sec=="Auto-évaluation"&&(m=l.match(/^\d+\. (.*)/)))w.q.push(m[1]);
   else if(sec=="Vocabulaire anglais"&&l.includes(" = "))w.voc=l.split(" · ").map(x=>x.split(/ = | ≈ /));
   else if(l.startsWith(">")&&!w.say)w.say=l.replace(/^>\s*/,"")}}
 W.forEach(w=>w.p=pr[w.n]);return W}
function parseVids(t){const V=[];let lab="";for(const l of t.split(/\r?\n/)){let m;if(m=l.match(/^## Semaine (\d+)/))lab="S"+m[1];else if(/^# Bonus/.test(l))lab="Bonus";else if(/^# /.test(l))lab="";if(!lab)continue;
 for(const x of l.matchAll(/\[([^\]]+)\]\((https:\/\/www\.youtube\.com\/(?:watch\?v=|playlist\?list=)([\w-]+))\)(?: — ([^·\n]*?) · (FR|EN))?/g))if(!V.some(v=>v.id==x[3]))V.push({lab,t:x[1],u:x[2],id:x[3],ch:x[4]||"",lg:x[5]||"",pl:x[2].includes("playlist")})}return V}
let VO=null,VF="all";const wdone=w=>w.p?.done||(w.s.length>0&&w.s.every(s=>s.done)),curW=()=>P.W.find(w=>!wdone(w))||P.W.at(-1),soFar=w=>wdone(w)||w==curW();
const cards=()=>P.W.flatMap(w=>w.q.map((q,i)=>({k:w.n+"-"+i,w,q,a:w.a[i]||"See the answers at the end of the plan."}))),isDue=c=>soFar(c.w)&&(!PR.quiz[c.k]||PR.quiz[c.k].due<=today());
const noteP=n=>`study/notes/semaine-${String(n).padStart(2,"0")}.md`,colOf=n=>COL[[...new Set(P.W.map(w=>w.blk))].indexOf(P.W.find(w=>w.n==n)?.blk)]||"var(--line)";
function caseInfo(p,t){const b=t.match(BX)||[],a=t.match(/\*\*Après\*\* : ([^·\n]*)/)?.[1]||"";
 return {p,title:t.split("\n")[0].replace(/^# /,""),wk:+(a.match(/semaine (\d+)/)?.[1]||0),lvl:t.match(/\*\*Niveau\*\* : (\S+)/)?.[1]||"",n:b.length,d:b.filter(x=>x.includes("[x]")).length}}
async function studyView(){const[t,D]=await Promise.all([fetch("/file?p=study%2Fplan.md").then(r=>r.text()),fetch("/api/docs").then(r=>r.json()),loadPR()]);
 const cs=D.filter(p=>p.startsWith("study/cases/")),CT=await Promise.all(cs.map(p=>fetch("/file?p="+encodeURIComponent(p)).then(r=>r.text())));
 P={src:t,V:parseVids(t),W:parsePlan(t),news:D.includes("study/news.md"),cases:cs.map((p,i)=>caseInfo(p,CT[i]))};
 if(!P.W.length){$("#study").innerHTML="<p class=m>No study plan yet. In Claude Code, opened in this folder, ask: write me a weekly study plan in study/plan.md, in the format parsePlan in app.py reads.</p>";return}studyDash()}
const tmText=()=>{const s=T?Math.max(0,Math.round((T.end-Date.now())/1000)):1500;return String(s/60|0).padStart(2,"0")+":"+String(s%60).padStart(2,"0")};
function beep(){try{const a=new AudioContext(),o=a.createOscillator();o.connect(a.destination);o.frequency.value=880;o.start();o.stop(a.currentTime+.5)}catch{}}
setInterval(()=>{if(!T)return;const e=$("#tm");if(e)e.textContent=tmText();document.title=tmText()+" · Job Hunt";
 if(Date.now()>=T.end){const L=T.len||25;T=null;document.title="Job Hunt";beep();markDay(L,"t").then(()=>{toast(L+" minutes done and saved. Tick the session if you finished it.");if(!$("#study").hidden&&P)studyDash()})}},1000);
function studyDash(){const W=P.W,S=W.flatMap(w=>w.s),d=S.filter(s=>s.done).length,pc=S.length?Math.round(100*d/S.length):0,cw=curW(),nx=cw.s.find(s=>!s.done),D=PR.days;
 let st=0;const x=new Date();if(!(fmt(x) in D))x.setDate(x.getDate()-1);while(fmt(x) in D){st++;x.setDate(x.getDate()-1)}
 const dots=[...Array(14)].map((_,i)=>{const y=addD(i-13);return `<i class="${y in D?"on":""}" title="${y}${D[y]?" · "+D[y]+" min":""}"></i>`}).join("");
 const C=cards(),mq=C.filter(c=>PR.quiz[c.k]?.lv>=4).length,due=C.filter(isDue).length,wm=[...Array(7)].reduce((a,_,i)=>a+(D[addD(-i)]||0),0);
 $("#study").innerHTML=`<div class=sgrid>
 <div class=card style="text-align:center"><div class=ring style="--p:${pc}"><b>${pc}%</b></div><div class=m>${d}/${S.length} sessions · ${W.filter(wdone).length}/${W.length} weeks</div><div class=m>${mq}/${C.length} quiz cards mastered · ${P.V.filter(v=>PR.watched[v.id]).length}/${P.V.length} videos</div>
  ${due?`<button class="b" style="margin-top:8px" data-sp=quiz data-w=due>Review ${due} card${due>1?"s":""} due</button>`:`<div class=m style="margin-top:8px">No cards due today ✓</div>`}</div>
 <div class="card now-c" style="--c:${colOf(cw.n)}"><div class=m>THIS WEEK · ${esc(cw.blk)}</div><div style="font:600 19px Georgia,serif;margin:4px 0">Semaine ${cw.n} — ${esc(cw.title)}</div><div class=m>${inl(cw.obj)}</div>
  ${nx?`<label class=next><input type=checkbox data-b=${nx.i}><span><b>Next:</b> ${inl(nx.t)}</span></label>`:`<p>All sessions done. Take the quiz, then move on.</p>`}
  <div class=links><button class=b data-wp=${cw.n}>Open this week</button>${cw.q.length?`<button class="b g" data-sp=quiz data-w=${cw.n}>Quiz this week</button>`:""}<button class="b g" data-nt=${cw.n}>My notes</button></div></div>
 <div class=card><div class=m>STUDY STREAK</div><div style="font:600 30px Georgia,serif">${st} day${st==1?"":"s"}</div><div class=m>${wm} min studied this week</div><div class=dots>${dots}</div>
  <div class=timer><span id=tm>${tmText()}</span>${T?`<button class="b g" data-tm=stop>Stop</button>`:`<button class=b data-tm=go>▶ Focus 25 min</button>`}</div></div></div>
 <div class=bar>${[["Learn",[["weeks","Weeks"],["videos","Videos"],["notes","My notes"]]],["Practice",[["quiz","Quiz"],["cases","Practice cases"],["mock","Mock interview"],["vocab","Vocabulary"]]],["Review",[["say","Interview phrases"],["review","Weekly review"]]]].map(([g,L])=>`<span class=m style="margin-left:6px">${g}</span>`+L.map(([k,l])=>`<span class="chip ${SP==k?"on":""}" data-sp=${k}>${l}</span>`).join("")).join("")}<span class=sp></span>
  <button class="b g" data-go=0>Full plan</button>${P.news?`<a class="b g" href="#doc=${encodeURIComponent("study/news.md")}">Saved news</a>`:""}</div>
 <div id=spn></div><div id=snews></div>`;studyPanel();studyNews()}
let IVD=null,IM=null,IT="all",WK=1;
function weekPanel(){const w=P.W.find(x=>x.n==WK)||curW();WK=w.n;const vids=P.V.filter(v=>v.lab=="S"+w.n),wt=PR.watched,n=w.s.filter(s=>s.done).length,k=[...new Set(P.W.map(x=>x.blk))].indexOf(w.blk),prev=P.W.find(x=>x.n==w.n-1),next=P.W.find(x=>x.n==w.n+1),ex=w.sec.E?.join("\n");
 const sess=w.s.map((s,j)=>{const mins=/\((\d+) h\)/.test(s.t)?60*s.t.match(/\((\d+) h\)/)[1]:60,run=T&&T.len==mins&&T.wk==w.n&&T.j==j;
  return `<div class=card style="margin-bottom:8px;${s.done?"opacity:.6":""}"><label style="display:flex;gap:10px;align-items:flex-start"><input type=checkbox data-b=${s.i} ${s.done?"checked":""} style="margin-top:4px"><span>${inl(s.t)}</span></label>
   ${s.done?"":`<div class=links style="margin-left:26px">${run?`<span class=m>Running: see the timer above</span><button class="b g" data-tm=stop>Stop</button>`:`<button class="b g" data-ss=${mins} data-wk=${w.n} data-j=${j}>▶ Start ${mins/60} h session</button>`}</div>`}</div>`}).join("");
 $("#spn").innerHTML=`<div class=bar><button class="b g" data-sp=weeks>← All weeks</button>${prev?`<button class="b g" data-wp=${prev.n}>‹ Week ${prev.n}</button>`:""}${next?`<button class="b g" data-wp=${next.n}>Week ${next.n} ›</button>`:""}<span class=sp></span><button class="b g" data-go=${w.n}>Open in the full plan</button></div>
  <div class="card" style="border-top:4px solid ${COL[k]};margin-bottom:12px"><div class=m>Semaine ${w.n} · ${esc(w.blk)}</div><h2 style="font:600 22px Georgia,serif;margin:4px 0">${esc(w.title)}</h2><p>${inl(w.obj)}</p><div class=mini><b style="width:${w.s.length?100*n/w.s.length:0}%;background:${COL[k]}"></b></div><div class=m>${n}/${w.s.length} sessions done</div></div>
  <div class=bar><span class=m>Learn it your way:</span><button class="b g" data-ly=open data-t=wn>📖 Read</button>${w.sec.N?`<button class="b g" data-ly=N>🔊 Listen to the key notions</button>`:""}${ex?`<button class="b g" data-ly=E>🔊 Listen to the example</button>`:""}${vids.length?`<button class="b g" data-ly=open data-t=wv>▶ Watch</button>`:""}${w.q.length?`<button class="b g" data-sp=quiz data-w=${w.n}>✍ Practice</button>`:""}<button class="b g" data-ly=stop>■ Stop audio</button></div>
  ${w.sec.N?`<details id=wn class=card style="margin-bottom:12px"><summary><b>1. Read the key notions</b> <span class=m>(10 min, before the sessions)</span></summary><div class=md style="border:0;padding:0">${md(w.sec.N.join("\n"))}</div></details>`:""}
  <h3 style="margin:14px 0 8px">2. Sessions</h3>${sess}
  ${vids.length?`<details id=wv class=card style="margin:12px 0"><summary><b>Prefer to watch?</b> <span class=m>(${vids.length} videos for this week, FR and EN; tick them as you go)</span></summary>${vids.map(v=>`<label class=vid><input type=checkbox data-vw="${v.id}" data-l="${v.lab}" ${wt[v.id]?"checked":""}><span><a href="${esc(v.u)}" target=_blank>${inl(v.t)}</a> <span class=m>${esc(v.ch)}${v.pl?" · playlist":""}</span> ${v.lg?`<span class=tag>${v.lg}</span>`:""}</span></label>`).join("")}</details>`:""}
  ${ex?`<details id=we class=card style="margin:12px 0"><summary><b>3. Worked example</b> <span class=m>(try it yourself first)</span></summary><div class=md style="border:0;padding:0">${md(ex)}</div></details>`:""}
  <h3 style="margin:14px 0 8px">${ex?4:3}. Check yourself</h3><div class=links>${w.q.length?`<button class=b data-sp=quiz data-w=${w.n}>Quiz this week (${w.q.length} cards)</button>`:""}<button class="b g" data-nt=${w.n}>Write my one-page note</button>${w.voc.length?`<button class="b g" data-sp=vocab>Vocabulary</button>`:""}</div>`}
async function mockLoad(){if(IVD)return;IVD=[];const r=await fetch("/file?p=study%2Finterview.md");if(!r.ok)return;let th="",q=null;
 for(const l of (await r.text()).split(/\r?\n/)){let m;if(m=l.match(/^## (.*)/))th=m[1];else if(m=l.match(/^### (.*)/)){q={th,q:m[1],a:""};IVD.push(q)}else if(q&&l.trim())q.a+=(q.a?" ":"")+l.trim()}}
async function mockPanel(){await mockLoad();const el=$("#spn");if(SP!="mock")return;if(!IVD.length){el.innerHTML="<p class=m>No questions yet: study/interview.md is missing.</p>";return}
 await loadPR();PR.iv??={};const key=x=>{const s=PR.iv[x.q];return !s?0:s.l?2:1};
 if(!IM){IM={deck:shuf(IVD.filter(x=>IT=="all"||x.th==IT)).sort((a,b)=>key(a)-key(b)),i:0,show:false,ok:0,n:0,t0:Date.now()}}
 const c=IM.deck[IM.i],th=[...new Set(IVD.map(x=>x.th))];
 el.innerHTML=`<div class=bar><select id=ivs>${["all",...th].map(t=>`<option value="${esc(t)}" ${IT==t?"selected":""}>${t=="all"?"All themes ("+IVD.length+")":esc(t)}</option>`).join("")}</select>
  <span class=m>This round: ${IM.ok}/${IM.n} good · question ${Math.min(IM.i+1,IM.deck.length)} of ${IM.deck.length}</span></div>`+
  (c?`<div class="card flash"><div class=m>${esc(c.th)}</div><p class=fq>${esc(c.q)}</p>${IM.show?`<p class=fa>${inl(c.a)}</p><div class=m>This is an example: say it in your own words, with your own facts.</div><div class=links><button class=b data-iv=1>✓ Mine was about as good</button><button class="b g" data-iv=0>✗ I need to rehearse</button></div>`
   :`<div class=m>Answer out loud, like in the real interview. <b id=ivt>2:00</b></div><button class=b data-iv=show>Show model answer</button>`}</div>`
   :`<div class="card flash"><p class=fq>Round finished: ${IM.ok}/${IM.n}</p><div class=m>Questions you missed come first next round.</div><button class=b data-iv=again>New round</button></div>`);
 clearInterval(IM.h);if(c&&!IM.show)IM.h=setInterval(()=>{const e=$("#ivt");if(!e)return clearInterval(IM.h);const r=Math.max(0,120-Math.floor((Date.now()-IM.t0)/1000));e.textContent=r?Math.floor(r/60)+":"+String(r%60).padStart(2,"0"):"time's up"},500)}
function studyPanel(){const W=P.W,el=$("#spn"),bl=[...new Set(W.map(w=>w.blk))],cw=curW(),t=today();$("#snews").hidden=SP!="weeks";
 if(SP=="weeks")el.innerHTML=`<div class=blks>${bl.map((b,k)=>`<div><h4 class=bh style="color:${COL[k]}">${k+1}. ${esc(b)}</h4>${W.filter(w=>w.blk==b).map(w=>{const d=w.s.filter(s=>s.done).length,dn=wdone(w);
  return `<div class="card wk ${dn?"done":""} ${w==cw?"now":""}" style="--c:${COL[k]}" data-wp=${w.n}><div class=m>Semaine ${w.n}${dn?" · ✓ done":w==cw?" · now":""}</div><b>${esc(w.title)}</b><div class=mini><b style="width:${w.s.length?100*d/w.s.length:0}%"></b></div><div class=m>${d}/${w.s.length} sessions</div></div>`}).join("")}</div>`).join("")}</div>`;
 if(SP=="videos"){const wt=PR.watched,V=P.V.filter(v=>VF=="all"||!wt[v.id]),labs=[...new Set(P.V.map(v=>v.lab))],lw=l=>l=="Bonus"?"Bonus — Anglais financier":"Semaine "+l.slice(1)+" — "+(W.find(w=>"S"+w.n==l)?.title||""),got=P.V.filter(v=>wt[v.id]).length;
  el.innerHTML=`<div class=bar><span class="chip ${VF=="all"?"on":""}" data-vf=all>All</span><span class="chip ${VF=="new"?"on":""}" data-vf=new>Not watched</span><span class="prog"><i><b style="width:${100*got/P.V.length}%"></b></i>${got}/${P.V.length} watched</span></div>
  <p class=m>Every video in the plan, week by week (the ones in the sessions and the extras). Videos open on YouTube in a new tab; tick them here when you're done. FR = French, EN = English.</p>`+
  labs.map(l=>{const L=V.filter(v=>v.lab==l);return L.length?`<details class=card style="margin-bottom:10px" ${l=="S"+cw.n||l==VO?"open":""}><summary><b>${esc(lw(l))}</b> <span class=m>${L.filter(v=>wt[v.id]).length}/${P.V.filter(v=>v.lab==l).length} watched</span></summary>
   ${L.map(v=>`<label class=vid><input type=checkbox data-vw="${v.id}" data-l="${l}" ${wt[v.id]?"checked":""}><span><a href="${esc(v.u)}" target=_blank>${inl(v.t)}</a> <span class=m>${esc(v.ch)}${v.pl?" · playlist":""}</span> ${v.lg?`<span class=tag>${v.lg}</span>`:""}</span></label>`).join("")}</details>`:""}).join("")||"<p class=m>All watched. Well done!</p>"}
 if(SP=="mock")mockPanel();
 if(SP=="week")weekPanel();
 if(SP=="quiz"){const C=cards(),ok=W.filter(w=>w.q.length);
  if(!QZ){const pick=C.filter(c=>QS=="due"?isDue(c):QS=="all"||(QS=="done"?soFar(c.w):c.w.n==QS));QZ={deck:shuf(pick).sort((a,b)=>(PR.quiz[a.k]?.lv??-1)-(PR.quiz[b.k]?.lv??-1)),i:0,show:false,ok:0,n:0}}
  const c=QZ.deck[QZ.i],s=c&&PR.quiz[c.k];el.innerHTML=`<div class=bar><select id=qs style="max-width:320px">${[["due",`Due for review (${C.filter(isDue).length})`],["done","Weeks so far"],["all","All weeks"],...ok.map(w=>[w.n,"Semaine "+w.n+" — "+w.title])].map(([v,l])=>`<option value="${v}" ${QS==v?"selected":""}>${esc(l)}</option>`).join("")}</select>
   <span class=m>This round: ${QZ.ok}/${QZ.n} right · card ${Math.min(QZ.i+1,QZ.deck.length)} of ${QZ.deck.length}</span></div>`+
  (c?`<div class="card flash"><div class=m>Semaine ${c.w.n} — ${esc(c.w.title)} · ${s?`box ${s.lv}/6`:"new card"}</div><p class=fq>${inl(c.q)}</p>${QZ.show?`<p class=fa>${inl(c.a)}</p><div class=links><button class=b data-qa=1>✓ I got it · next in ${IV[Math.min((s?.lv||0)+1,6)]} day${IV[Math.min((s?.lv||0)+1,6)]>1?"s":""}</button><button class="b g" data-qa=0>✗ Not yet · tomorrow</button></div>`
   :`<button class=b data-qa=show>Show answer</button><div class=m>Answer out loud or on paper first.</div>`}</div>`
   :`<div class="card flash"><p class=fq>${QZ.n?`Round finished: ${QZ.ok}/${QZ.n}`:"Nothing due today ✓"}</p><div class=m>${QZ.n?"":"Cards come back after 1, 3, 7, 14, 30 and 60 days as you get them right. Choose « Weeks so far » to practise anyway."}</div><button class=b data-qa=again>New round</button></div>`)+
  `<p class=m style="text-align:center;margin-top:10px">Spaced repetition: a card you get right moves up a box and comes back later; a card you miss goes back to box 0 and returns tomorrow. Box 4 and above = mastered.</p>`}
 if(SP=="vocab"){if(!VC)VC={L:shuf(W.filter(w=>VS=="all"||soFar(w)).flatMap(w=>w.voc.map(([f,e])=>({f,e,w})))),i:0,show:false,en:false};const v=VC.L[VC.i%VC.L.length];
  el.innerHTML=`<div class=bar><select id=vs><option value=done>Weeks so far</option><option value=all ${VS=="all"?"selected":""}>All weeks</option></select><label class=m><input type=checkbox id=vd ${VC.en?"checked":""}> English first</label><span class=m>Word ${VC.i%VC.L.length+1} of ${VC.L.length}</span></div>
  <div class="card flash"><div class=m>Semaine ${v.w.n} — ${esc(v.w.title)}</div><p class=fq>${esc(VC.en?v.e:v.f)}</p>${VC.show?`<p class=fa>${esc(VC.en?v.f:v.e)}</p><button class=b data-vc=next>Next word</button>`:`<button class=b data-vc=show>Show translation</button>`}</div>
  <details style="margin-top:12px"><summary class=m>See the whole list</summary><table class=md style="margin-top:8px">${VC.L.map(v=>`<tr><td>${esc(v.f)}</td><td>${esc(v.e)}</td></tr>`).join("")}</table></details>`}
 if(SP=="say")el.innerHTML=`<p class=m>One sentence per topic, linking it to your real experience. Learn the ones from the weeks you've finished; say them in your own words.</p>`+W.filter(w=>w.say).map(w=>`<div class="card say" style="${soFar(w)?"":"opacity:.55"}"><div class=m>Semaine ${w.n} — ${esc(w.title)}${soFar(w)?"":" · after you study it"} <button class="b g" data-cp=${w.n}>Copy</button></div>${inl(w.say)}</div>`).join("");
 if(SP=="cases")el.innerHTML=`<p class=m>Exercises with full corrections. Open a case, click <b>Edit</b> and answer under « Mes réponses », then open the correction at the bottom. Case 7 uses a real company: Claude checks it for you.</p><div class=cases>`+
  P.cases.map(c=>`<a class="card wk" style="--c:${colOf(c.wk)};${c.wk>cw.n?"opacity:.6":""}" href="#doc=${encodeURIComponent(c.p)}"><div class=m>After week ${c.wk} · ${esc(c.lvl)}${c.wk>cw.n?" · later":""}</div><b>${esc(c.title)}</b><div class=mini><b style="width:${c.n?100*c.d/c.n:0}%"></b></div><div class=m>${c.d}/${c.n} tasks${c.n&&c.d==c.n?" · ✓ done":""}</div></a>`).join("")+`</div>`;
 if(SP=="notes"){const n=NW??cw.n,p=noteP(n),w=W.find(w=>w.n==n);
  el.innerHTML=`<div class=bar><select id=nw>${W.map(w=>`<option value=${w.n} ${w.n==n?"selected":""}>Semaine ${w.n} — ${esc(w.title)}</option>`).join("")}</select><button class=b id=nsv>Save</button><button class="b g" data-cn=${n}>Ask Claude to check</button><span class=m id=nst></span></div>
  <p class=m>Your one-page sheet for the week: formulas, one example, your interview sentence. It saves when you click outside the box. File: ${p}</p><textarea id=ntx spellcheck=false style="width:100%;height:55vh;font:14px/1.6 Consolas,monospace;padding:12px"></textarea>`;
  fetch("/file?p="+encodeURIComponent(p)).then(r=>r.ok?r.text():`# Fiche — Semaine ${n} — ${w.title}\n\n## Formules\n\n## Exemple chiffré\n\n## À retenir\n\n## Ma phrase d'entretien\n`).then(x=>{$("#ntx").value=x;$("#nst").textContent=""})}
 if(SP=="review"){const L=[...Array(7)].map((_,i)=>addD(-i)),D=PR.days,lg=PR.log.filter(e=>L.includes(e.d)),n=k=>lg.filter(e=>e.k==k).length,qa=n("q1")+n("q0");
  const weak=cards().filter(c=>PR.quiz[c.k]?.miss).sort((a,b)=>(PR.quiz[b.k].miss-PR.quiz[b.k].ok)-(PR.quiz[a.k].miss-PR.quiz[a.k].ok)).slice(0,6),prev=W.filter(w=>w.n<cw.n).slice(-2),due=cards().filter(isDue).length;
  el.innerHTML=`<p class=m>The last 7 days. Do this review every Monday: 15 minutes.</p><div class=stats><div class=stat><b>${L.reduce((a,d)=>a+(D[d]||0),0)}</b><span>focus minutes</span></div><div class=stat><b>${L.filter(d=>d in D).length}/7</b><span>days studied</span></div>
   <div class=stat><b>${n("s")}</b><span>sessions & tasks ticked</span></div><div class=stat><b>${qa}</b><span>quiz cards${qa?` · ${Math.round(100*n("q1")/qa)}% right`:""}</span></div></div>
  <div class=sgrid style="grid-template-columns:1fr 1fr"><div class=card><b>Your weak points</b>${weak.length?`<ul>${weak.map(c=>`<li>${inl(c.q)} <span class=m>(S${c.w.n}, missed ${PR.quiz[c.k].miss}×)</span></li>`).join("")}</ul><button class="b g" data-wk=1>Ask Claude for a revision sheet on these</button>`:`<p class=m>None yet. Answer quiz cards and the ones you miss will show here.</p>`}</div>
  <div class=card><b>Monday routine</b><ul><li>Re-read your notes: ${prev.length?prev.map(w=>`<a href="#" data-nt=${w.n}>Semaine ${w.n}</a>`).join(", "):"(from week 2 on)"}</li><li>Review the cards due: <a href="#" data-sp=quiz data-w=due>${due} card${due==1?"":"s"}</a></li>
   <li>This week: <a href="#" data-go=${cw.n}>Semaine ${cw.n} — ${esc(cw.title)}</a></li><li>20 minutes of <a href="#news">news</a>: save one article and note what it changes for a bank</li>${P.cases.filter(c=>c.wk&&c.wk<=cw.n&&c.d<c.n).map(c=>`<li>Case to finish: <a href="#doc=${encodeURIComponent(c.p)}">${esc(c.title)}</a></li>`).join("")}</ul></div></div>`}}
async function studyNews(){try{if(!N)N=await (await fetch("/api/news")).json();const L=N.filter(i=>i.tags.some(t=>["Banks & credit","Central bank & rates"].includes(t))).slice(0,4);
 if(L.length&&!$("#study").hidden)$("#snews").innerHTML=`<h3 style="font:600 17px Georgia,serif;margin:22px 0 10px">Stay up to date: latest banking news</h3>`+L.map(i=>`<div class=art><div class=m>${esc(i.source)} · ${ago(i.date)}</div><a class=t href="${esc(i.link)}" target=_blank><b>${esc(i.title)}</b></a>
  <div class=links><button class="b g" data-sn="${N.indexOf(i)}">Save</button><button class="b g" data-an="${N.indexOf(i)}">Ask Claude</button></div></div>`).join("")+`<a class=more href="#news">All news →</a>`}catch{}}
$("#study").onclick=async e=>{const d=e.target.closest("[data-go],[data-sp],[data-qa],[data-vc],[data-cp],[data-sn],[data-an],[data-tm],[data-cn],[data-nt],[data-wk],[data-vf],[data-iv],[data-wp],[data-ss],[data-ly],#nsv")?.dataset;if(!d)return;if(e.target.closest("a[href='#']"))e.preventDefault();
 if(d.go)openPlan(+d.go);if(d.vf){VF=d.vf;studyPanel()}if(d.sp){window.speechSynthesis?.cancel();SP=d.sp;if(d.w){QS=d.w;QZ=null}studyDash()}if(d.nt){SP="notes";NW=+d.nt;studyDash()}
 if(d.cp)copy(P.W.find(w=>w.n==d.cp).say.replace(/[«»]/g,"").trim(),"Copied");if(d.sn)toast((await post("/api/savenews",N[d.sn])).out);if(d.an)askNews(N[d.an]);
 if(d.cn)copy(`Relis ma fiche de la semaine ${d.cn} (${noteP(d.cn)}) : corrige les erreurs et dis-moi ce qui manque par rapport à la semaine ${d.cn} de study/plan.md, sans réécrire la fiche à ma place.`);
 if(d.wk)copy("Fais-moi une fiche de révision courte sur ces points où je me trompe (explication simple, un exemple chiffré marocain, une question d'entraînement avec corrigé) :\n"+$("#spn ul").innerText);
 if(e.target.id=="nsv")$("#ntx").dispatchEvent(new Event("change",{bubbles:true}));
 if(d.tm=="go"){T={start:Date.now(),end:Date.now()+25*60000};studyDash()}
 if(d.tm=="stop"){const m=Math.floor((Date.now()-T.start)/60000);T=null;document.title="Job Hunt";if(m)await markDay(m,"t");toast(m?m+" min saved":"Timer stopped");studyDash()}
 if(d.ly){const sy=window.speechSynthesis;sy?.cancel();if(d.ly=="open"){const e=$("#"+d.t);e.open=true;e.scrollIntoView({behavior:"smooth"})}
  else if(d.ly!="stop"){if(!sy)return toast("This browser can't read aloud");const w=P.W.find(x=>x.n==WK),t=document.createElement("div");t.innerHTML=md(w.sec[d.ly].join("\n"));
   const e=$("#"+(d.ly=="N"?"wn":"we"));if(e)e.open=true;toast("Reading aloud…");for(const x of t.querySelectorAll("h1,h2,h3,h4,p,li,tr")){const u=new SpeechSynthesisUtterance(x.textContent.replace(/\s+/g," ").trim());u.lang="fr-FR";u.rate=.95;if(u.text)sy.speak(u)}}}
 if(d.wp){SP="week";WK=+d.wp;studyDash()}
 if(d.ss){T={start:Date.now(),end:Date.now()+d.ss*60000,len:+d.ss,wk:+d.wk,j:+d.j};studyDash()}
 if(d.iv){if(d.iv=="show")IM.show=true;else if(d.iv=="again")IM=null;else{const c=IM.deck[IM.i],s=PR.iv[c.q]??={ok:0,miss:0};d.iv==1?s.ok++:s.miss++;s.l=+d.iv;IM.n++;IM.ok+=+d.iv;IM.i++;IM.show=false;IM.t0=Date.now();markDay(0,"i"+d.iv)}studyPanel()}
 if(d.vc){if(d.vc=="show")VC.show=true;else{VC.i++;VC.show=false;markDay()}studyPanel()}
 if(d.qa){if(d.qa=="show")QZ.show=true;else if(d.qa=="again")QZ=null;else{const c=QZ.deck[QZ.i],s=PR.quiz[c.k]??={lv:0,due:today(),ok:0,miss:0};
  if(d.qa==1){s.ok++;s.lv=Math.min(s.lv+1,6);s.due=addD(IV[s.lv])}else{s.miss++;s.lv=0;s.due=addD(1)}QZ.n++;QZ.ok+=+d.qa;QZ.i++;QZ.show=false;markDay(0,"q"+d.qa)}studyPanel()}};
$("#study").onchange=async e=>{const t=e.target;if(t.id=="ivs"){IT=t.value;IM=null;return studyPanel()}if(t.id=="qs"){QS=t.value;QZ=null;return studyPanel()}if(t.id=="vs"){VS=t.value;VC=null;return studyPanel()}if(t.id=="vd"){VC.en=t.checked;VC.show=false;return studyPanel()}
 if(t.dataset.vw){PR.watched[t.dataset.vw]=t.checked;if(!t.checked)delete PR.watched[t.dataset.vw];VO=t.dataset.l;await markDay(0,t.checked?"v":undefined);return studyPanel()}
 if(t.id=="nw"){NW=+t.value;return studyPanel()}if(t.id=="ntx"){await post("/api/save",{p:noteP(NW??curW().n),text:t.value});markDay(0,"n");$("#nst").textContent="Saved ✓";return}
 if(t.dataset.b==null)return;let k=-1;await post("/api/save",{p:"study/plan.md",text:P.src.replace(BX,(a,p,v)=>++k==t.dataset.b?p+(v=="x"?"[ ]":"[x]"):a)});await markDay(0,"s");toast("Session done ✓ Next one is up");studyView()};
const CF={strong:"Likely fit",check:"Check the notice"};
async function concoursBox(mark){const D=await (await fetch("/api/concours"+(mark=="force"?"?force=1":mark?"?seen=1":""))).json(),n=D.items.filter(i=>!i.seen&&i.fit=="strong").length;
 $("#eb").textContent=n&&!mark?" ("+n+")":"";const e=$("#cc");if(!e)return;
 e.innerHTML=`<div class=bar><b>Concours alerts</b><span class=m>checked ${esc(D.at.replace("T"," "))||"never"} · every 4 h while the app is open</span><span class=sp></span><button class="b g" id=cf>Check now</button></div>
 <p class=m>Public-sector notices from dreamjob.ma matched on your criteria (exam/criteria.json). The notice itself gives the real diploma, age limit and deadline, so open it to confirm, then apply on the ministry's e-recrutement site.</p>
 ${D.items.slice(0,15).map(i=>`<div class=art><span class=tag>${CF[i.fit]}</span>${i.seen?"":" <b style='color:var(--ok)'>new</b>"} <span class=m>${esc(i.date)}</span><a class=t href="${esc(i.link)}" target=_blank>${esc(i.title)}</a><span class=m>${esc(i.why)}</span> <button class="b g" data-prep="${esc(i.link)}" style="padding:2px 9px;font-size:12px;margin-left:6px">Help me prepare</button></div>`).join("")||"<p class=m>Nothing yet.</p>"}`;
 e.onclick=async ev=>{const l=ev.target.dataset.prep;if(!l)return;const i=D.items.find(x=>x.link==l),o=await post("/api/prep",i);navigator.clipboard.writeText(`Lis l'avis de ce concours (${i.link}) : ${i.title}. Vérifie si je remplis les conditions (voir mon profil et mon CV), puis personnalise mon plan ${o.p} : date limite, épreuves, programme, calendrier de révision semaine par semaine jusqu'à l'écrit. Ne change que ce qui est écrit dans l'avis.`);toast("Plan created. Prompt copied: paste it in Claude Code to tailor it");location.hash="#doc="+encodeURIComponent(o.p)};
 $("#cf").onclick=async()=>{toast("Checking…");await concoursBox("force");toast("Done")};if(!mark)setTimeout(()=>concoursBox("seen"),3000)}
async function lfBox(run){const e=$("#lfc");if(!e)return;e.innerHTML="<p class=m>Checking finances.gov.ma…</p>";const D=await (await fetch("/api/lf"+(run?"?run=1":""))).json();
 const st=D.error?"Error: "+esc(D.error):D.status=="not published yet"?"Not published yet":D.final||D.status=="final"?"Adopted text found":D.url?"Draft (projet) found":"Not checked yet";
 e.innerHTML=`<div class=bar><b>Loi de finances 2027</b><span class=m>${st}${D.articles?" · "+D.articles+" articles":""}</span><span class=sp></span><button class="b g" id=lfr>Check / read now</button>${D.file?`<a class="b g" href="#doc=exam%2Flf2027.md">Open the reading</a><button class=b id=lfa>Ask Claude to write the readings</button>`:""}</div>
 <p class=m>The app checks the ministry's publications page every 4 h. When the adopted law appears you get a notification, and the tool splits it into parts, titles and articles (exam/lf2027.md). Needs pdftotext installed to read the PDF.</p>`;
 $("#lfr").onclick=()=>lfBox(true);const a=$("#lfa");if(a)a.onclick=()=>copy("Lis exam/lf2027.md et le PDF dans exam/lf/. Pour chaque titre et chaque article, remplace « _à écrire_ » par une lecture de 3 à 6 lignes en français : ce qui change, qui est concerné, la date d'application, les chiffres clés, et pourquoi c'est important pour le concours de l'administrateur des finances. Commence par un résumé des 10 mesures majeures en haut du fichier. Ne dis que ce qui est dans le texte.")}
const DS=["Le marché du travail et la feuille de route de l'emploi : quelles réponses de politique publique ?","Le projet de réforme de la LOLF 130-13, la réforme fiscale et la rationalisation des dépenses","Les initiatives pour faciliter l'accès des ménages et des entreprises au financement","Les réformes du climat des affaires et les obstacles qui subsistent","Comment maintenir l'équilibre des finances publiques face aux besoins sociaux et économiques croissants ?","Les objectifs et enjeux des dispositions économiques et sociales de la loi de finances 2027","La protection sociale au Maroc : bilan, financement et soutenabilité","La transition digitale de l'administration, la qualité des données et la cybersécurité","La réforme de l'impôt sur le revenu 2027-2031 : objectifs, effets et limites","Le stress hydrique : quelles conséquences économiques et quelles politiques ?","L'investissement privé et la Charte de l'investissement : quel bilan et quelles perspectives ?","Le Mondial 2030 : retombées économiques et coûts pour les finances publiques"];
let MK=null,MI=null;
const fmtT=ms=>{const s=Math.max(0,Math.round(ms/1000));return String(s/60|0).padStart(2,"0")+":"+String(s%60).padStart(2,"0")};
const mkSave=H=>post("/api/save",{p:"exam/mock.json",text:JSON.stringify(H)});
async function mockBox(){const e=$("#mk");if(!e)return;clearInterval(MI);
 const g=u=>fetch(u).then(r=>r.ok?r.json():[]).catch(()=>[]);const[B,H]=await Promise.all([g("/file?p=exam%2Fqcm.json"),g("/file?p=exam%2Fmock.json")]);MK={B,H};
 const q=H.filter(x=>x.kind=="qcm"),tp={};q.forEach(x=>Object.entries(x.topics).forEach(([t,[o,n]])=>{(tp[t]??=[0,0]);tp[t][0]+=o;tp[t][1]+=n}));
 const weak=Object.entries(tp).map(([t,[o,n]])=>[t,Math.round(100*o/n)]).sort((a,b)=>a[1]-b[1]).slice(0,3).map(([t,p])=>t+" "+p+"%").join(", ")||"–";
 e.innerHTML=`<div class=bar><b>Mock exam</b><span class=m>${B.length} QCM questions · ${q.length} QCM taken · ${H.filter(x=>x.kind=="diss").length} dissertations</span></div>
 <p class=m>Same conditions as the written test: no notes, a timer, one attempt. QCM is marked out of 20 (no penalty for wrong answers, pass mark 12). Last QCM scores: ${q.slice(-5).map(x=>x.score.toFixed(1)).join(" · ")||"none yet"}. Weakest topics: ${esc(weak)}.</p>
 <div class=bar><button class=b data-mk=q30>QCM · 30 questions · 60 min</button><button class="b g" data-mk=q15>QCM · 15 questions · 30 min</button><button class=b data-mk=d180>Dissertation · 3 h</button><button class="b g" data-mk=d90>Dissertation · 90 min</button></div>`;
 e.onclick=ev=>{const k=ev.target.dataset.mk;if(!k)return;if(k[0]=="q")mockQcm(+k.slice(1),+k.slice(1)*2);else mockDiss(+k.slice(1))}}
function mockClock(end,done){clearInterval(MI);MI=setInterval(()=>{const t=$("#mkt");if(!t){clearInterval(MI);return}t.textContent=fmtT(end-Date.now());if(Date.now()>=end){clearInterval(MI);done()}},500)}
function mockQcm(n,min){if(MK.B.length<n)n=MK.B.length;const Q=shuf(MK.B).slice(0,n).map(x=>({...x,o:shuf(x.c.map((t,i)=>[t,i==x.a]))}));
 $("#mk").innerHTML=`<div class=bar><b>QCM · ${n} questions</b><span class=sp></span><b id=mkt style="font:600 22px Consolas,monospace"></b><button class=b id=mkd>Submit</button></div>`+
 Q.map((x,i)=>`<div class=art><b>${i+1}. ${esc(x.q)}</b>${x.o.map((o,j)=>`<label style="display:block;margin:4px 0"><input type=radio name=q${i} value=${j}> ${esc(o[0])}</label>`).join("")}</div>`).join("");
 const fin=async()=>{clearInterval(MI);let ok=0;const tp={},bad=[];Q.forEach((x,i)=>{const c=document.querySelector(`input[name=q${i}]:checked`),good=c&&x.o[+c.value][1];(tp[x.t]??=[0,0]);tp[x.t][1]++;if(good){ok++;tp[x.t][0]++}else bad.push([x,c?x.o[+c.value][0]:"(no answer)"])});
  const score=20*ok/n,H=MK.H.concat([{d:new Date().toISOString().slice(0,16),kind:"qcm",n,min,score,topics:tp}]);await mkSave(H);
  $("#mk").innerHTML=`<div class=bar><b>Result: ${ok}/${n} = ${score.toFixed(1)}/20</b><span class=${score>=12?"study":"gap"}>${score>=12?"above the 12/20 pass mark":"below the 12/20 pass mark"}</span><span class=sp></span><button class=b id=mkb>Back</button></div>
  <p class=m>${Object.entries(tp).map(([t,[o,m]])=>esc(t)+" "+o+"/"+m).join(" · ")}</p>
  ${bad.map(([x,a])=>`<div class=art><b>${esc(x.q)}</b><div class=gap>Your answer: ${esc(a)}</div><div class=study>Correct: ${esc(x.c[x.a])}</div><div class=m>${esc(x.e)}</div></div>`).join("")||"<p>Perfect score.</p>"}`;
  $("#mkb").onclick=mockBox};
 $("#mkd").onclick=fin;mockClock(Date.now()+min*60000,fin)}
function mockDiss(min){const S=shuf(DS).slice(0,2);
 $("#mk").innerHTML=`<div class=bar><b>Dissertation · ${min} min</b><span class=sp></span><b id=mkt style="font:600 22px Consolas,monospace"></b><button class=b id=mkd>Finish</button></div>
 <p class=m>Choose one subject, as in the real test. Plan on paper first (10 min), then write: introduction with problem statement, 2 or 3 parts, conclusion, with recent Moroccan figures.</p>
 ${S.map((x,i)=>`<label style="display:block;margin:6px 0"><input type=radio name=ds value=${i} ${i?"":"checked"}> <b>${esc(x)}</b></label>`).join("")}
 <textarea id=mkx style="width:100%;height:50vh;margin-top:8px" placeholder="Write your dissertation here…" spellcheck=false></textarea>`;
 const fin=async()=>{clearInterval(MI);const sub=S[+document.querySelector("input[name=ds]:checked").value],txt=$("#mkx").value,w=txt.trim().split(/\s+/).filter(Boolean).length,
  st=new Date().toISOString().slice(0,16).replace(/[-:T]/g,""),p="exam/dissertations/"+st+".md";
  await post("/api/save",{p,text:`# Dissertation ${st}\n\n**Sujet :** ${sub}\n\n**Durée :** ${min} min · **${w} mots**\n\n${txt}\n`});await mkSave(MK.H.concat([{d:new Date().toISOString().slice(0,16),kind:"diss",min,words:w,file:p}]));
  copy(`Corrige ma dissertation ${p} comme un correcteur du concours d'administrateur des finances : problématique, plan, qualité de l'argumentation, chiffres marocains, expression. Donne une note sur 20, mes trois points forts, mes trois points faibles et un plan amélioré en 10 lignes. Ne réécris pas tout à ma place.`,"Saved and request copied: paste it in Claude Code");
  $("#mk").innerHTML=`<div class=bar><b>Saved: ${w} words</b><span class=sp></span><button class=b id=mkb>Back</button></div><p class=m>File: ${esc(p)}. The correction request is on your clipboard: paste it in Claude Code to get a mark and feedback.</p>`;$("#mkb").onclick=mockBox};
 $("#mkd").onclick=fin;mockClock(Date.now()+min*60000,fin)}
function show(v,s=v){document.querySelectorAll("nav button").forEach(x=>x.classList.toggle("on",x.dataset.v==v));["jobs","find","resume","news","docs","study"].forEach(x=>$("#"+x).hidden=x!=s)}
const go=h=>location.hash==h?route():location.hash=h;
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>{const v=b.dataset.v;if(v=="jobs"){history.replaceState(null,"","/");show("jobs");load()}
 else if(v=="exam")go("#doc=exam%2Fplan.md");else if(["find","resume","news","study"].includes(v))go("#"+v);else{show("docs");docsView()}});
function route(){if(location.hash=="#find")return show("find");if(location.hash=="#resume"){show("resume");return resumeView()}if(location.hash=="#news"){show("news");return newsView()}if(location.hash=="#study"){show("study");return studyView()}const m=location.hash.match(/^#doc=(.+)/);if(m){cur=decodeURIComponent(m[1]);show(cur.startsWith("study/")?"study":cur.startsWith("exam/")?"exam":"docs","docs");docsView()}}
let FR=[],FX=[];
$("#ff").onsubmit=async e=>{e.preventDefault();const q=$("#fq").value.trim(),c=$("#fc").value.trim(),E=encodeURIComponent;
 $("#fx").innerHTML=[["LinkedIn",`https://www.linkedin.com/jobs/search/?keywords=${E(q)}&location=${E(c||"Morocco")}`],["Indeed",`https://ma.indeed.com/jobs?q=${E(q)}&l=${E(c)}`],["Google",`https://www.google.com/search?q=${E("offre emploi "+q+" "+c)}`]].map(([n,u])=>`<a target=_blank href="${u}">${n}</a>`).join("");
 $("#fl").innerHTML="<p class=m>Searching…</p>";const D=await (await fetch(`/api/find?q=${E(q)}&city=${E(c)}`)).json();FR=D.items;FX=D.failed;findList()};
const findList=()=>{const age=+$("#fa").value,src=$("#fs").value,urls=new Set(J.map(r=>r.url)),lim=age?new Date(Date.now()-age*864e5).toISOString().slice(0,10):"";$("#fb").hidden=false;
 const L=FR.map((i,n)=>[i,n]).filter(([i])=>(!src||i.source==src)&&i.date>=lim);
 $("#fl").innerHTML=(FX.length?`<p class=gap>Could not reach: ${FX.join(", ")}</p>`:"")+(L.map(([i,n])=>`<div class=art><div class=m>${i.source} · ${i.date}</div><a class=t href="${esc(i.link)}" target=_blank><b>${esc(i.title)}</b></a>${urls.has(i.link)?"<span class=study>✓ In your list</span>":`<button class="b g" data-add=${n}>Add to my list</button>`}</div>`).join("")||"<p class=m>No results. Try one word, leave the city empty, or widen the date.</p>")};
$("#fb").onchange=findList;
$("#fl").onclick=async e=>{const n=e.target.dataset.add;if(n==null)return;const i=FR[n];toast((await post("/api/add",{title:i.title,url:i.link,company:"",posted:i.date})).out.split("\n")[0]);await load();findList()};
const EXAMPLE="# Your Name\n\n**Job title you want**\n\nyou@example.com · +212 600 000000\nCity, Country · linkedin.com/in/you\n\n## Profil\nTwo lines about you.\n\n## Expérience professionnelle\n\n### Job title — Company\n*Jan 2024 – today*\n- What you did\n\n## Formation\n- **Degree** — School (2023)\n\n## Compétences\n- Excel\n\n## Langues\nArabic · French · English\n";
const aiState=async()=>{const on=(await (await fetch("/api/ai")).json()).on;$("#aiS").textContent="Claude API key, for better tailoring and job search (optional): "+(on?"on":"off");$("#rfl").hidden=!on;if(!on)$("#rfs").checked=false};aiState();
$("#rf").onclick=async()=>{$("#rf").disabled=true;$("#rfo").textContent="Refreshing… this can take a few minutes.";try{$("#rfo").textContent=(await post("/api/refresh",{search:$("#rfs").checked})).out;await load()}catch{$("#rfo").textContent="Refresh did not finish. Check that the app is still running."}$("#rf").disabled=false};
$("#kf").onsubmit=async e=>{e.preventDefault();await post("/api/key",{key:$("#kk").value});$("#kk").value="";aiState();toast("Saved")};
const pdfLinks=on=>{$("#rp").hidden=$("#ra").hidden=!on};
async function resumeView(){if($("#rt").value)return;const r=await fetch("/file?p=resume%2Fmaster.md");$("#rt").value=r.ok?await r.text():EXAMPLE;pdfLinks((await fetch("/file?p=pdf%2Fmy-resume.pdf")).ok)}
$("#rm").onclick=async()=>{const text=$("#rt").value;pdfLinks(false);await post("/api/save",{p:"resume/master.md",text});await post("/api/save",{p:"tailored/my-resume.md",text});toast("Building PDF…");
 const out=(await post("/api/build",{only:"my-resume"})).out;if(out=="my-resume"){pdfLinks(true);toast("PDF ready")}else log(out)};
window.onhashchange=route;load();route();concoursBox(0);
</script></html>"""

if __name__ == "__main__":
    threading.Thread(target=watch, daemon=True).start()
    srv = HTTPServer(("127.0.0.1", PORT), H)
    print(f"Job Hunt running at http://127.0.0.1:{PORT}  (Ctrl+C to stop)")
    if "--no-browser" not in sys.argv: webbrowser.open(f"http://127.0.0.1:{PORT}")
    srv.serve_forever()
