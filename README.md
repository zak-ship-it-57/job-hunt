# job-hunt

A small local app for running a job search: a ranked list of offers, statuses and follow-up dates, tailored resumes turned into PDFs, interview prep and a study dashboard. It runs only on your PC and sends nothing anywhere. Python standard library only, no installs.

## Get it (Windows 64-bit)

1. Download **[job-hunt-windows.zip](https://github.com/zak-ship-it-57/job-hunt/releases/latest/download/job-hunt-windows.zip)**. Python is included, so there is nothing to install.
2. Right-click the ZIP, choose **Extract All**, and put the folder where you want to keep it.
3. Double-click **start.bat**. The app opens at http://127.0.0.1:8765 and an icon appears near the clock.

If Windows warns about `start.bat` because it was downloaded, choose **More info > Run anyway**.

If you download the source code instead, install [Python 3](https://www.python.org/downloads/) first. The `python` commands below need that too.

## Use it

- **Find jobs**: type a job title and a city. It searches three Moroccan job boards (Dreamjob, iJob and Rekrute), adds results to your list in one click (marking the ones already there), filters by site and date, and links the same search on LinkedIn, Indeed and Google. Each offer can also have a closing date, with a reminder a week before.
- **Refresh my offers**: free, it opens each offer you have not dealt with and closes the ones that have clearly ended (some sites block this, so it reports what it could not check). With a Claude API key you can also tick a box to have Claude search the web and score new offers; your resume without name and contact lines, your profile and your offer links are sent to Anthropic, and each search is billed to your API account. Check each result before applying.
- **Tailor resume** (button on each offer): writes a resume and cover letter for that offer. Offline it reorders your resume by the offer's keywords and fills a letter template. If you paste a Claude API key in the My resume tab, Claude writes them instead; then your resume and the offer text are sent to Anthropic (a few cents each). The key stays in settings.json on your PC. Always read the result before sending it.
- **My resume**: fill in the template, press **Save + make PDF**, and you get a designed PDF and a plain one for job sites.
- **Jobs**: set each offer's status; follow-up dates are filled in for you.

### Optional: Claude Code

If you have [Claude Code](https://claude.com/claude-code) (a paid plan or API key), open it in the app's folder and type `/job-hunt`. It searches the web, ranks offers against your profile and writes a separate resume for each one you pick.

The concours alerts, news, job search and exam tools are made for **Morocco**, and the default alert keywords are for **finance**. Change the keywords in `exam/criteria.json` to suit your field.

## Commands

```
python app.py      # start without the tray icon
python track.py    # fill keyword match, applied_on and follow_up_on in jobs.csv, rebuild jobs.md
python build.py    # tailored/*.md  ->  pdf/ (designed) and pdf/ats/ (plain, for job sites)
```

`build.py` prints PDFs with Microsoft Edge. Put a photo at `resume/photo.jpg` to include it.

## Your data

Your own files live next to the code and are git-ignored, so they never get committed:

```
jobs.csv          the job list (created on first start; status: to review, applied, interview, rejected, offer, closed)
profile.md        what you are looking for
resume/master.md  your full, honest resume in Markdown
tailored/         one resume per offer (<company>-<role>.md, plus -letter.md for cover letters)
prep/  study/     interview prep sheets and study material
```

## Exam tab (public-sector concours)

- `concours.py` checks the dreamjob.ma public-employment feed every 4 hours while the app is open, scores notices against `exam/criteria.json` (created on first run) and shows a Windows notification for likely fits. `python concours.py` runs one check.
- Each alert has a "Help me prepare" button that creates a preparation checklist in `exam/` and copies a request to paste into Claude Code.
- `lf.py` looks for the Loi de finances 2027 on finances.gov.ma (draft, then the adopted text), splits it into parts, titles and articles and writes `exam/lf2027.md` with a place for a reading under each one. It needs `pdftotext` (poppler) on the PATH.
- Your own plans and readings live in `exam/` and are git-ignored.

## Tray icon

`start.bat` starts Job Hunt with an icon in the Windows notification area: left-click opens the app, right-click offers Open, Open Exam tab, Start with Windows and Quit. `icon.ico` is drawn by `make_icon.py` (standard library only).

## Mock exam

The Exam tab has timed practice: QCM sessions (marked out of 20, pass mark 12, weak topics tracked) and timed dissertations that are saved and can be sent to Claude Code for correction. Questions live in `exam/qcm.json` (your own file, git-ignored) as a list of `{"t": topic, "q": question, "c": [choices], "a": index of the right choice, "e": explanation}`.
