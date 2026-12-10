"""Find the Loi de finances 2027 on finances.gov.ma (draft now, final once adopted), split it into
its parts, titles and articles, and write exam/lf2027.md with an empty "Lecture" under each one.
Needs `pdftotext` (poppler) on the PATH to read the PDF. Run `python lf.py` to check once."""
import html, json, re, shutil, subprocess, unicodedata, urllib.request
from pathlib import Path

ROOT = Path(__file__).parent
DIR, STATE, OUT = ROOT / "exam" / "lf", ROOT / "exam" / "lf" / "state.json", ROOT / "exam" / "lf2027.md"
PUB = "https://www.finances.gov.ma/fr/lbc/Pages/publications0.aspx"
norm = lambda s: unicodedata.normalize("NFKD", html.unescape(s).lower().replace("’", "'")).encode("ascii", "ignore").decode()
state = lambda: json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}

def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (local reader)"}), timeout=60).read()

def find():
    """-> (url, final) of the best 'Corps de la Loi de Finances 2027' link, or None."""
    page = get(PUB).decode("utf-8", "replace"); best = None
    for href, label in re.findall(r'<a[^>]*href="([^"]+\.pdf)"[^>]*>([^<]*)</a>', page):
        t = norm(label)
        if re.search(r"corps d\w* (projet de )?loi de finances (n. ?\d+-\d+ )?(pour l.annee budgetaire )?2027|corps d\w* (projet de )?loi de finances 2027", t):
            final = "projet" not in t
            if best is None or (final and not best[1]): best = (href.replace("http://", "https://"), final)
    return best

def text(pdf):
    exe = shutil.which("pdftotext")
    if not exe: raise RuntimeError("pdftotext not found (install poppler) to read the PDF")
    subprocess.run([exe, "-enc", "UTF-8", str(pdf), str(pdf.with_suffix(".txt"))], check=True)
    return pdf.with_suffix(".txt").read_text(encoding="utf-8", errors="replace").replace("\r", "")

ART = re.compile(r"^(?!«)(.{0,70}?)\s*\bArticle (premier|\d+(?: (?:bis|ter|quater))?)\s*$")
CGI = re.compile(r"^«\s*Article\s+([\dA-Za-z\- ]+?)\s*\.\s*[–-]\s*(.{0,90})")
def parse(txt):
    L = [l.strip() for l in txt.split("\n")]
    out, ctx, i = [], {"partie": "", "titre": "", "section": ""}, 0
    first = next((k for k, l in enumerate(L) if l.startswith("PREMIERE PARTIE")), 0)
    for i in range(first, len(L)):
        l = L[i]
        if re.match(r"^(PREMIERE|DEUXIEME) PARTIE", l) and not l.startswith("PREMIERE PARTIE :") and "RECETTES" not in l: ctx.update(partie=l.title(), titre="", section=""); nxt = L[i+1] if i+1 < len(L) else ""; ctx["partie"] += (" : " + nxt.capitalize()) if nxt.isupper() else ""
        elif re.match(r"^TITRE (PREMIER|II|III)\b", l): ctx.update(titre=(l + " " + (L[i+1] if len(l) < 12 else "")).strip(), section="")
        elif re.match(r"^[IVX]+\. ?[–-] [A-ZÉÈÀÂÊÔÇ’' ,\-]{5,}$", l): ctx["section"] = l
        elif m := ART.match(l):
            if out and re.search(r"^Chapitre", " ".join(L[i:i+3])): break
            pre = m[1].strip()
            j = i - 1
            while j > 0 and not L[j]: j -= 1
            head = pre if pre else L[j] if j > 0 and len(L[j]) < 80 and not re.search(r"[.;:]$|^«|^[IVX]+\. ?[–-]|^(TITRE|PREMIERE|DEUXIEME)", L[j]) and not L[j].isupper() else ""
            if head and (not head[0].isupper() or head.endswith("»") or head.startswith("Article")): head = ""
            body, k = [], i + 1
            while k < len(L) and not ART.match(L[k]) and not re.match(r"^(TITRE|DEUXIEME PARTIE|PREMIERE PARTIE)", L[k]) and not re.match(r"^Chapitre\b", L[k]) and len(body) < 4000:
                body.append(L[k]); k += 1
            body = [b for b in body if b]
            out.append({"n": m[2], "ctx": dict(ctx), "head": head, "text": " ".join(b for b in body if not b.startswith("«"))[:700],
                        "cgi": [(c[1], c[2]) for b in body if (c := CGI.match(b))]})
    return out

def md(arts, final):
    kind = "Loi de finances" if final else "Projet de loi de finances"
    o = [f"# {kind} 2027 : titres et lecture\n", f"Source : finances.gov.ma, {'texte adopté' if final else 'PROJET (le texte final peut différer)'}. Extrait automatiquement : "
         "chaque article a son début de texte, puis une ligne **Lecture** à remplir (demande à Claude avec le bouton « Ask Claude » de l'onglet Exam).\n"]
    last = None
    for a in arts:
        c = a["ctx"]
        key = (c["partie"], c["titre"], c["section"])
        if key != last:
            o.append(f"\n## {c['partie']} · {c['titre']}\n" if (last is None or key[:2] != last[:2]) else ""); 
            if c["section"]: o.append(f"### {c['section']}\n")
            last = key
        o.append(f"#### Article {a['n']}{' : ' + a['head'] if a['head'] else ''}\n")
        o.append(f"> {a['text'] or '(voir le texte)'}\n")
        if a["cgi"]: o.append("Articles des codes modifiés (impôts, douanes, taxes) :\n" + "\n".join(f"- art. {n} : {t}" for n, t in a["cgi"]) + "\n")
        o.append("**Lecture :** _à écrire_\n")
    return "\n".join(x for x in o if x)

def run(force=False):
    f = find()
    if not f: return {"status": "not published yet"}
    url, final = f; st = state(); DIR.mkdir(parents=True, exist_ok=True)
    if not force and st.get("url") == url and OUT.exists(): return {"status": "final" if final else "draft", "url": url, "new": False}
    pdf = DIR / ("lf2027.pdf" if final else "plf2027.pdf"); pdf.write_bytes(get(url))
    arts = parse(text(pdf))
    if OUT.exists() and st.get("url") != url:
        keep = OUT.with_name("lf2027-projet.md" if st.get("final") is not True else "lf2027-ancien.md")
        keep.unlink(missing_ok=True); OUT.rename(keep)
    if not OUT.exists() or st.get("url") != url: OUT.write_text(md(arts, final), encoding="utf-8")
    STATE.write_text(json.dumps({"url": url, "final": final, "articles": len(arts)}), encoding="utf-8")
    return {"status": "final" if final else "draft", "url": url, "new": True, "articles": len(arts)}

if __name__ == "__main__":
    print(run())
