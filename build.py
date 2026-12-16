"""Turn tailored/*.md resumes into designed PDFs in pdf/, plus plain one-column
PDFs in pdf/ats/ for job-site uploads (screening software reads them reliably).
Usage: python build.py            (all resumes)
       python build.py cih        (only files whose name contains 'cih')
Edit the .md, re-run. Put a photo at resume/photo.jpg to include it."""
import base64, html, pathlib, re, subprocess, sys, time

ROOT = pathlib.Path(__file__).parent
EDGE = next(p for p in [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"] if pathlib.Path(p).exists())
SIDE = {"Compétences", "Langues", "Certifications", "Skills", "Languages"}

CSS = """
@page { size: A4; margin: 0 }
* { box-sizing: border-box }
body { margin: 0; font: 9.6pt/1.45 'Segoe UI', Arial, sans-serif; color: #2b2b2b }
.page { display: grid; grid-template-columns: 64mm 1fr; min-height: 297mm }
aside { background: #1f2a37; color: #e8ecf1; padding: 14mm 7mm 10mm }
main { padding: 14mm 11mm 10mm 10mm }
.photo { width: 34mm; height: 34mm; border-radius: 50%; object-fit: cover; display: block; margin: 0 auto 6mm; border: 2px solid #c9a227 }
h1 { font: 600 23pt/1.1 Georgia, serif; margin: 0; color: #1f2a37 }
.title { color: #b08a1e; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; font-size: 10pt; margin: 2mm 0 6mm }
h2 { font: 600 11pt Georgia, serif; color: #1f2a37; border-bottom: 1.5px solid #c9a227; padding-bottom: 1mm; margin: 6mm 0 2.5mm }
aside h2 { color: #c9a227; border-color: #3b4a5c; margin-top: 7mm }
aside h2:first-of-type { margin-top: 0 }
h3 { font-size: 10pt; margin: 3.5mm 0 0; color: #1f2a37 }
.date { color: #8a8f96; font-size: 8.8pt; margin-bottom: 1mm }
ul { margin: 1mm 0 0; padding-left: 4.5mm }
li { margin: .6mm 0 }
aside ul { padding-left: 0; list-style: none }
aside li { margin: 1.6mm 0 }
aside strong { color: #fff; display: block }
p { margin: 1mm 0 }
.contact div { margin: 1.4mm 0; word-break: break-word }
"""
ATS_CSS = """
@page { size: A4; margin: 10mm 14mm }
body { font: 9.8pt/1.3 Arial, sans-serif; color: #000 }
h1 { font-size: 18pt; margin: 0 } h2 { font-size: 11.5pt; margin: 3.5mm 0 1mm; border-bottom: 1px solid #000 }
h3 { font-size: 10pt; margin: 2mm 0 0 } p, ul { margin: 1mm 0 } li { margin: .5mm 0 }
"""
ORDER = ["Profil", "Profile", "Expérience professionnelle", "Experience", "Compétences", "Skills"]

def inline(s):
    s = html.escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    return re.sub(r"\*(.+?)\*", r"<em>\1</em>", s)

def block(lines):
    out, inlist = [], False
    for l in lines:
        if l.startswith("- "):
            if not inlist: out.append("<ul>"); inlist = True
            out.append(f"<li>{inline(l[2:])}</li>")
            continue
        if inlist: out.append("</ul>"); inlist = False
        if l.startswith("### "):
            t = l[4:]
            out.append(f"<h3>{inline(t)}</h3>")
        elif re.fullmatch(r"\*[^*].*\*", l):
            out.append(f"<div class=date>{inline(l[1:-1])}</div>")
        elif l.strip():
            out.append(f"<p>{inline(l)}</p>")
    if inlist: out.append("</ul>")
    return "\n".join(out)

def render(md):
    lines = md.splitlines()
    name = lines[0].lstrip("# ")
    title = lines[2].strip("*")
    contact = [c.strip() for c in lines[4].split("·")] + [c.strip() for c in lines[5].split("·")]
    sections, cur = {}, None
    for l in lines[6:]:
        if l.startswith("## "): cur = l[3:]; sections[cur] = []
        elif cur: sections[cur].append(l)
    photo = ROOT / "resume" / "photo.jpg"
    img = f'<img class=photo src="data:image/jpeg;base64,{base64.b64encode(photo.read_bytes()).decode()}">' if photo.exists() else ""
    side = "<h2>Contact</h2><div class=contact>" + "".join(f"<div>{inline(c)}</div>" for c in contact) + "</div>"
    side += "".join(f"<h2>{s}</h2>{block(v)}" for s, v in sections.items() if s in SIDE).replace("</strong> — ", "</strong>")
    main = "".join(f"<h2>{s}</h2>{block(v)}" for s, v in sections.items() if s not in SIDE)
    return (f"<!doctype html><meta charset=utf-8><title>{name}</title><style>{CSS}</style>"
            f"<div class=page><aside>{img}{side}</aside><main><h1>{inline(name)}</h1>"
            f"<div class=title>{inline(title)}</div>{main}</main></div>")

def ats(md):
    """Single column, standard headings, no colors or images."""
    lines = md.splitlines()
    sections, cur = {}, None
    for l in lines[6:]:
        if l.startswith("## "): cur = l[3:]; sections[cur] = []
        elif cur: sections[cur].append(l)
    keys = sorted(sections, key=lambda s: ORDER.index(s) if s in ORDER else len(ORDER))
    body = "".join(f"<h2>{s}</h2>{block(sections[s])}" for s in keys)
    return (f"<!doctype html><meta charset=utf-8><title>{lines[0][2:]}</title><style>{ATS_CSS}</style>"
            f"<h1>{inline(lines[0][2:])}</h1><p><strong>{inline(lines[2].strip('*'))}</strong></p>"
            f"<p>{inline(lines[4])}<br>{inline(lines[5])}</p>{body}")

def letter(md):
    """Cover letter: name + contact header (first two lines), then the text."""
    lines = md.splitlines()
    return (f"<!doctype html><meta charset=utf-8><style>{ATS_CSS.replace('9.8pt/1.3', '10.5pt/1.5')}"
            "@page{margin:22mm} p{margin:0 0 3.5mm} .h{border-bottom:2px solid #c9a227;padding-bottom:3mm;margin-bottom:8mm}</style>"
            f"<div class=h><h1 style='font-family:Georgia'>{inline(lines[0])}</h1>{inline(lines[1])}</div>{block(lines[2:])}")

def pdf(html_text, h, target):
    h.write_text(html_text, encoding="utf-8")
    target.unlink(missing_ok=True)
    subprocess.run([EDGE, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={target}", h.as_uri()], check=True, capture_output=True)
    for _ in range(150):   # Edge can return before the file is on disk
        if target.exists(): return
        time.sleep(0.2)
    sys.exit(f"Edge did not write {target}")

out = ROOT / "pdf"; (out / "ats").mkdir(parents=True, exist_ok=True)
tmp = ROOT / "pdf" / "_html"; tmp.mkdir(exist_ok=True)
for md in sorted((ROOT / "tailored").glob("*.md")):
    if len(sys.argv) > 1 and sys.argv[1] not in md.stem: continue
    text = md.read_text(encoding="utf-8")
    if md.stem.endswith("-letter"):
        pdf(letter(text), tmp / (md.stem + ".html"), out / (md.stem + ".pdf")); print(md.stem); continue
    pdf(render(text), tmp / (md.stem + ".html"), out / (md.stem + ".pdf"))
    pdf(ats(text), tmp / (md.stem + "-ats.html"), out / "ats" / (md.stem + ".pdf"))
    print(md.stem)
