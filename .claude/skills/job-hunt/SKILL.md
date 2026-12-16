---
name: job-hunt
description: Personal job-search assistant. Use when the user wants to look for a job, shares their resume/CV, asks to find job offers, tailor their resume for a job, or wants a list of matching jobs. Interviews the user, searches the web for real openings, ranks them, and writes a tailored resume per offer.
---

# Job hunt

The workspace is this project's folder (the one with `app.py`). Write nowhere else. All the personal files below are git-ignored.

```
resume/original.*               the user's resume as given (never edit it)
resume/master.md                full, honest resume in Markdown (the source of truth)
resume/photo.jpg                optional photo for the PDFs
profile.md                      what the user wants (from the interview)
jobs.csv                        the job list the app shows
tailored/<company>-<role>.md    one resume per offer worth applying to
```

## Resume format

`build.py` reads resumes by line position, so `master.md` and every tailored resume must start exactly like this:

```
# Full Name

**Headline**

email · phone
city · link

## Profile
```

Then `##` sections, `###` for each job or degree, `*dates*` alone on the next line, and `-` bullets. Sections named Skills, Languages, Certifications (or Compétences, Langues) go in the sidebar of the designed PDF.

## 1. Read the resume

- If `profile.md` and `resume/master.md` exist, read them and ask only whether anything changed, then go to step 3.
- Otherwise ask for the resume (a path to .pdf/.docx/.md, or pasted text). Copy it to `resume/original.*` and read it.
- Write `resume/master.md`: same facts, clean structure.

## 2. Interview

Ask in small rounds (2–4 questions each, 3 rounds at most). Skip what the resume already answers. Cover: target roles and roles to avoid; city, country, remote or on-site, relocation; contract type and seniority; salary (optional); working languages; industries to avoid; strengths to lead with; start date and deal-breakers.

Save the answers to `profile.md`, show a 5-line summary and confirm before searching.

## 3. Search

- Search the web with several title × location × job-board combinations that suit the user's country.
- Open promising postings and read the real requirements. List only offers you actually saw; never invent one. Drop offers that are older than about 30 days or closed. If a site refuses automated access, don't work around it.
- Aim for 10–20 offers.

## 4. Rank and list

Score each offer 0–100 against the profile and resume. Add rows to `jobs.csv`, keeping its existing header:

`score,title,company,location,remote,contract,salary,posted,url,why_fit,gaps,status,tailored_resume,keywords,match,applied_on,follow_up_on,notes`

`status` starts as `to review`. `keywords` holds the posting's key terms separated by `;`. Leave `match`, `applied_on` and `follow_up_on` empty: `python track.py` fills them and rebuilds `jobs.md`. Never duplicate a URL or overwrite the user's status and notes.

Show the top 10 in chat and ask which ones to write resumes for.

## 5. Tailor resumes

For each chosen offer write `tailored/<company>-<role>.md` from `master.md`:

- Rewrite the summary for the role, put the most relevant experience and skills first, and use the posting's keywords only where the user really has that skill.
- Keep it to 1–2 pages, in the posting's language.
- Never invent experience, degrees, dates, titles, numbers or skills. List what's missing as gaps and ask.
- If asked, write a cover letter `tailored/<company>-<role>-letter.md`: name on line 1, contact details on line 2, then the text.

Fill `tailored_resume` in `jobs.csv`, then run `python build.py` for the PDFs and `python track.py`. Remind the user to review each resume before sending.

## Rules

- The resume is the user's word; only reorganize and rephrase it.
- Personal data stays in this folder. Search with role, skill and location terms only, never names, emails or phone numbers.
- Never apply, email or create accounts for the user.
