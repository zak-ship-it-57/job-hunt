# job-hunt

A small local app for running a job search: a ranked list of offers, statuses and follow-up dates, tailored resumes turned into PDFs, interview prep and a study dashboard. It runs only on your PC and sends nothing anywhere. Python standard library only, no installs.

## Run

```
python app.py      # or double-click start.bat  ->  http://127.0.0.1:8765
python track.py    # fill keyword match, applied_on and follow_up_on in jobs.csv, rebuild jobs.md
python build.py    # tailored/*.md  ->  pdf/ (designed) and pdf/ats/ (plain, for job sites)
```

`build.py` prints PDFs with Microsoft Edge (Windows). Put a photo at `resume/photo.jpg` to include it.

## Your data

Your own files live next to the code and are git-ignored, so they never get committed:

```
jobs.csv          the job list (copy jobs.example.csv to start; status: to review, applied, interview, rejected, offer, closed)
profile.md        what you are looking for
resume/master.md  your full, honest resume in Markdown
tailored/         one resume per offer (<company>-<role>.md, plus -letter.md for cover letters)
prep/  study/     interview prep sheets and study material
```

The job search itself (finding offers, ranking them, writing tailored resumes) is done with Claude Code and a `job-hunt` skill; this repo is the viewer and PDF builder around those files.

## Exam tab (public-sector concours)

- `concours.py` checks the dreamjob.ma public-employment feed every 4 hours while the app is open, scores notices against `exam/criteria.json` (created on first run) and shows a Windows notification for likely fits. `python concours.py` runs one check.
- Each alert has a "Help me prepare" button that creates a preparation checklist in `exam/` and copies a request to paste into Claude Code.
- `lf.py` looks for the Loi de finances 2027 on finances.gov.ma (draft, then the adopted text), splits it into parts, titles and articles and writes `exam/lf2027.md` with a place for a reading under each one. It needs `pdftotext` (poppler) on the PATH.
- Your own plans and readings live in `exam/` and are git-ignored.

## Tray icon

`start.bat` starts Job Hunt with an icon in the Windows notification area: left-click opens the app, right-click offers Open, Open Exam tab, Start with Windows and Quit. `icon.ico` is drawn by `make_icon.py` (standard library only).

## Mock exam

The Exam tab has timed practice: QCM sessions (marked out of 20, pass mark 12, weak topics tracked) and timed dissertations that are saved and can be sent to Claude Code for correction. Questions live in `exam/qcm.json` (your own file, git-ignored) as a list of `{"t": topic, "q": question, "c": [choices], "a": index of the right choice, "e": explanation}`.
