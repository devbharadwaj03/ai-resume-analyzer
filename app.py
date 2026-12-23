import io, re
from flask import Flask, request, jsonify, render_template, send_file
import pymupdf as fitz
from reportlab.platypus import SimpleDocTemplate, Paragraph
from reportlab.lib.styles import getSampleStyleSheet
from xml.sax.saxutils import escape

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024  # Vercel caps bodies near 4.5 MB

ROLES = {r: s.split(",") for r, s in {
 "Software Developer": "java,python,c++,data structures,algorithms,oop,sql,git",
 "Python Developer": "python,flask,django,sql,rest api,git,oop,pytest",
 "Java Developer": "java,spring boot,oop,sql,hibernate,maven,rest api,git",
 "Frontend Developer": "html,css,javascript,react,typescript,responsive design,git",
 "Backend Developer": "python,node.js,sql,rest api,mongodb,docker,git",
 "Full Stack Developer": "html,css,javascript,react,node.js,sql,rest api,git",
 "Data Analyst": "sql,excel,python,power bi,tableau,statistics,pandas",
 "Data Scientist": "python,statistics,machine learning,pandas,numpy,sql,data visualization",
 "Machine Learning Engineer": "python,machine learning,deep learning,tensorflow,pytorch,scikit-learn,docker",
 "Web Developer": "html,css,javascript,php,sql,responsive design,git",
 "Cybersecurity Analyst": "network security,linux,firewalls,siem,penetration testing,cryptography,python",
 "Cloud Engineer": "aws,azure,linux,docker,kubernetes,terraform,ci/cd,networking"}.items()}
ALIASES = {"javascript": ["js"], "node.js": ["nodejs"], "react": ["reactjs", "react.js"],
 "oop": ["object oriented programming", "object-oriented programming"], "rest api": ["rest apis", "restful"],
 "machine learning": ["ml"], "scikit-learn": ["sklearn"], "aws": ["amazon web services"],
 "data structures": ["dsa"], "power bi": ["powerbi"]}
ALL = sorted({s for v in ROLES.values() for s in v})
SECTIONS = {"Education": "education|academic", "Skills": "skills", "Projects": "projects?",
 "Experience": "experience|internships?", "Certifications": "certifications?|certificates"}
VERBS = "built developed designed implemented created led optimized deployed analyzed automated".split()

def has(term, text):
    return any(re.search(rf"(?<![\w+]){re.escape(t)}(?![\w+])", text) for t in [term, *ALIASES.get(term, [])])

def analyze(raw, role):
    text = re.sub(r"[ \t]+", " ", raw.lower())
    heads = {k: re.search(rf"(?m)^\W*(?:[a-z]+ )?(?:{p})\b.{{0,25}}$", text) for k, p in SECTIONS.items()}
    body = ""
    for k in ("Projects", "Experience"):
        if heads[k]:
            later = [m.start() for m in heads.values() if m and m.start() > heads[k].start()]
            body += text[heads[k].end():min(later, default=len(text))]
    req = ROLES[role]
    found = [s for s in ALL if has(s, text)]
    matched = [s for s in req if s in found]
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", raw)
    phone = re.search(r"(?:\+91[\s-]?)?\b\d{5}[\s-]?\d{5}\b", raw)
    verbs = [v for v in VERBS if has(v, body)]
    numbers = bool(re.search(r"\d+\s?%|\d+\+|\b\d+ (?:users|records|students)", body))
    # Keywords = role skills shown in use inside projects/experience
    used = [s for s in req if has(s, body)]
    parts = [("Skill match", 50, len(matched) / len(req)),
             ("Skills used in projects/experience", 20, len(used) / len(req)),
             ("Section completeness", 15, sum(map(bool, heads.values())) / 5),
             ("Project and experience quality", 15, (bool(body.strip()) + min(len(verbs), 3) / 3 + numbers) / 3)]
    breakdown = [{"name": n, "max": w, "points": round(w * r, 1)} for n, w, r in parts]
    lines = [l.strip() for l in raw.splitlines() if l.strip()]
    first = lines[0] if lines else ""
    name = first if re.fullmatch(r"[A-Za-z.'-]+( [A-Za-z.'-]+){1,3}", first) and first.lower() not in ("curriculum vitae", "professional summary") else "Unavailable"
    low = raw.lower()
    starts = sorted(m.start() for p in SECTIONS.values() for m in [re.search(rf"(?m)^\W*(?:[a-z]+ )?(?:{p})\b.{{0,25}}$", low)] if m)
    details = {}
    for k, p in SECTIONS.items():
        m = re.search(rf"(?m)^\W*(?:[a-z]+ )?(?:{p})\b.{{0,25}}$", low)
        details[k] = raw[m.end():min([s for s in starts if s > m.start()], default=len(raw))].strip()[:600] if m else ""
        details[k] = details[k] or "Unavailable"
    words = len(raw.split())
    checks = {"Email": bool(email), "Phone": bool(phone), **{k: bool(v) for k, v in heads.items()},
              "Length (250 to 900 words)": 250 <= words <= 900}
    tips = [f"If you genuinely know them, add: {', '.join(s for s in req if s not in matched)}."] if len(matched) < len(req) else []
    tips += [f"Add or fix: {k}. Only include what is true." for k, ok in checks.items() if not ok]
    if len(verbs) < 3: tips.append("Start project bullets with action verbs such as built or designed.")
    if not numbers: tips.append("Add real, measurable results to your projects.")
    return {"role": role, "score": round(sum(b["points"] for b in breakdown)), "breakdown": breakdown,
            "matched": matched, "missing": [s for s in req if s not in matched],
            "additional": [s for s in found if s not in req], "checks": checks, "tips": tips,
            "details": details, "contact": {"Name": name, "Email": email.group() if email else "Unavailable", "Phone": phone.group() if phone else "Unavailable"}}

def read_upload():
    f, role = request.files.get("resume"), request.form.get("role")
    if role not in ROLES: raise ValueError("Choose a job role.")
    if not f or not f.filename.lower().endswith(".pdf"): raise ValueError("Upload a PDF file.")
    data = f.read()
    if not data.startswith(b"%PDF"): raise ValueError("This file is not a valid PDF.")
    try:
        with fitz.open(stream=data, filetype="pdf") as d: text = "\n".join(p.get_text() for p in d)
    except Exception: raise ValueError("This PDF is corrupted or locked.")
    if len(text.strip()) < 50: raise ValueError("No readable text found. Scanned PDFs are not supported (no OCR).")
    return analyze(text, role)

@app.get("/")
def home(): return render_template("index.html", roles=ROLES)

@app.post("/analyze")
def do_analyze():
    try: return jsonify(read_upload())
    except ValueError as e: return jsonify(error=str(e)), 400

@app.post("/report")
def report():
    try: r = read_upload()
    except ValueError as e: return jsonify(error=str(e)), 400
    s, buf = getSampleStyleSheet(), io.BytesIO()
    flow = [Paragraph("AI Resume Analyzer | Team 14", s["Title"]),
            Paragraph(f"{r['role']}: {r['score']}/100", s["Heading1"])]
    for title, lines in [("Score breakdown", [f"{b['name']}: {b['points']}/{b['max']}" for b in r["breakdown"]]),
        ("Matched skills", r["matched"]), ("Missing skills", r["missing"]),
        ("Resume checks", [f"{k}: {'Found' if v else 'Needs attention'}" for k, v in r["checks"].items()]),
        ("Recommendations", r["tips"])]:
        flow.append(Paragraph(title, s["Heading2"]))
        flow += [Paragraph(escape(x), s["Normal"]) for x in lines or ["None"]]
    flow.append(Paragraph("Indicative score only, not an official ATS result.", s["Italic"]))
    SimpleDocTemplate(buf).build(flow); buf.seek(0)
    return send_file(buf, mimetype="application/pdf", as_attachment=True, download_name="resume-report.pdf")

@app.errorhandler(413)
def too_big(e): return jsonify(error="File is larger than 4 MB."), 413

if __name__ == "__main__": app.run()
