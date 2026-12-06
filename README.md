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
