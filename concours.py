"""Check Moroccan public-sector concours that fit you. Stdlib only.
Run `python concours.py` to check once (notifies on new matches). Criteria: exam/criteria.json (editable)."""
import datetime, email.utils, html, json, re, subprocess, sys, unicodedata, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
STATE, CRIT = ROOT / "exam" / "concours.json", ROOT / "exam" / "criteria.json"
FEED = "https://www.dreamjob.ma/emploi-public/feed/?paged={}"
DEFAULT = {  # all words compared without accents, lowercase
    "strong": ["economie et des finances", "ministere des finances", "administrateur", "inspecteur des finances", "douanes", "tresorerie",
               "impots", "cour des comptes", "bank al-maghrib", "ancfcc", "caisse de depot", "tgr", "dgi", "adii", "cnss", "acaps", "ammc",
               "controleur de gestion", "analyste", "financ", "comptab", "audit"],
    "skip": ["professeur", "enseign", "taalim", "infirmier", "medecin", "sante", "technicien", "adjoint", "agent", "chauffeur", "imam",
             "gardien", "pompier", "police", "militaire", "forces armees", "magistrat", "greffier", "geologue", "veterinaire", "judiciaire", "operateur", "universite", "agriculture", "artisanat"],
    "cities_ok": True}
norm = lambda s: unicodedata.normalize("NFKD", html.unescape(s).lower().replace("’", "'")).encode("ascii", "ignore").decode()

def criteria():
    CRIT.parent.mkdir(exist_ok=True)
    if not CRIT.exists(): CRIT.write_text(json.dumps(DEFAULT, indent=1, ensure_ascii=False), encoding="utf-8")
    return json.loads(CRIT.read_text(encoding="utf-8"))

def load(): return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"at": "", "items": []}

def read_feed(url):
        out = []
        raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (local reader)"}), timeout=15).read().decode("utf-8", "replace")
        for it in re.findall(r"<item>.*?</item>", raw, re.S):
            g = lambda t: html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", (re.search(f"<{t}>(.*?)</{t}>", it, re.S) or [0, ""])[1])).strip()
            try: when = email.utils.parsedate_to_datetime(g("pubDate")).date().isoformat()
            except Exception: when = ""
            out.append({"title": g("title"), "link": g("link"), "date": when, "cats": " ".join(re.findall(r"<category><!\[CDATA\[(.*?)\]\]>", it))})
        return out

def fetch():
    out = []
    for n in (1, 2, 3):
        try: out += read_feed(FEED.format(n))
        except Exception: break
    return out

def judge(it, c):
    t = norm(it["title"]); text = t + " " + norm(it["cats"])
    if not re.match(r"concours|مباراة|recrutement|avis", t) or re.search(r"resultat|convoqu|liste|نتائج|لوائح", t): return None
    if any(re.search(r"\b" + re.escape(k), text) for k in c["skip"]): return None
    hits = [k for k in c["strong"] if re.search(r"\b" + re.escape(k), t)]
    return {"fit": "strong" if hits else "check", "why": ", ".join(hits[:3]) or "check the grade and diploma in the notice"}

def check(notify=True):
    c, st = criteria(), load()
    old = {i["link"]: i for i in st["items"]}
    new = []
    for it in fetch():
        j = judge(it, c)
        if not j or it["link"] in old: continue
        it.update(j, seen=False); old[it["link"]] = it; new.append(it)
    items = sorted(old.values(), key=lambda i: i["date"], reverse=True)[:80]
    STATE.write_text(json.dumps({"at": datetime.datetime.now().isoformat(timespec="minutes"), "items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    strong = [i for i in new if i["fit"] == "strong"]
    if notify and strong: toast(f"{len(strong)} new concours may fit you", strong[0]["title"])
    return new

def toast(title, text):
    ps = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;$n=New-Object Windows.Forms.NotifyIcon;$n.Icon=[Drawing.SystemIcons]::Information;"
          f"$n.Visible=$true;$n.ShowBalloonTip(10000,'{title}','{text.replace(chr(39), '')}','Info');Start-Sleep 11;$n.Dispose()")
    try: subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps], creationflags=0x08000000)
    except Exception: pass

def mark_seen():
    st = load()
    for i in st["items"]: i["seen"] = True
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")

if __name__ == "__main__":
    n = check()
    print(f"{len(n)} new concours")
    for i in n: print(f"[{i['fit']}] {i['date']} {i['title']}\n    {i['link']}")
