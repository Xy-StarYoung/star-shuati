# Star Quiz Tool · User Manual (English)

[简体中文](使用说明.md) · **English**

An **offline quiz shell**: the app ships with no questions. Everything comes from files you import
(JSON / Excel / Word / PDF / TXT). Swapping banks never touches your progress.

The app is a **folder-based build** (onedir): extract it, then double-click `Star刷题工具.exe`.
First launch takes 1–3 seconds; subsequent launches are usually around 1 second. To put it on the
desktop, right-click the exe → **Send to → Desktop (create shortcut)** — do not drag the exe out on
its own, it needs the `_internal` folder next to it.

All data lives next to the exe (`config.json`, `banks/`, `progress/`, `backups/`). No registry
writes: copy the whole folder and you take your banks and progress with you.

---

## 1. Installation

1. Extract `StarShuati_v1.0.0_Windows_x64.zip` anywhere, e.g. `D:\Tools\StarQuiz\`.
2. Open the folder and double-click `Star刷题工具.exe`.
3. Optional: right-click the exe → **Send to → Desktop (create shortcut)**.

**Move the folder as a whole.** `_internal` next to the exe holds the runtime; missing a single file
prevents startup. To switch PCs, copy the entire folder.

## 2. Upgrading from an older version

Whether you used a single-file exe or an older folder build, the data sits in the same place: `banks/`
(banks), `progress/` (progress) and `config.json` (UI settings) next to the exe.

To move to v1.0.0:

1. Extract the new folder **somewhere else** (don't overwrite the old one — keep a way back).
2. Copy `banks/`, `progress/` and `config.json` from the old folder into the new one, next to the exe.
3. Launch the app: banks, mistakes, favourites and scores are all back.

Easier: in the old version, **Settings → About → Export backup…**, then **Import backup…** in the new
one (see section 12).

No `banks/` folder means you never imported a bank — just import again. `config.json` is optional;
without it the new version regenerates defaults (120% UI scaling, 180 px sidebar).

> `tiku.db` is no longer used (removed back in v2.0.2, and the compatibility code is gone in
> v1.0.0). If your old folder still has one, delete it.

## 3. First run (three steps)

1. Double-click `Star刷题工具.exe`.
2. The home page shows "no bank yet" with three buttons:
   - **Import bank file** — pick a `star-bank` `.json`;
   - **Import from document** — convert Excel / Word / PDF / TXT;
   - **Format help** — see what the JSON looks like and download a blank template.
3. Once validation passes, the bank becomes current; practice, exams and charts all use it.

## 4. Importing from Excel / Word / PDF / TXT

No hand-written JSON needed. **Question banks → Import from document** (top right) or **+ Convert
from Excel / Word / PDF / TXT** (bottom of the list) open the same wizard:

**① Choose file → ② Review → ③ Import**

- **Step 1:** drop the file into the dashed box, or click **Choose file…**.
  Supported: `.xlsx / .xlsm / .csv / .docx / .pdf / .txt / .md`.
- **Step 2:** the app shows a table (type / question / answer / note). Each row is colour-coded:
  - **OK** — ready to import;
  - **Needs review** — importable but possibly off (e.g. type not recognised, assumed single choice);
  - **Error** — hard problems such as a missing answer; this row will not be imported.
  Click the answer cell to edit it in place, then import. The footer reads "N questions · M
  importable".
- **Step 3:** click **Import N questions** — it becomes the current bank. You can also **Export
  JSON** first to inspect or share it.

**Best document shape** (highest recognition rate): one question per row, with clear headers
`question | A | B | C | D | answer | analysis`. Put letters in the answer column (e.g. `AB` for
multiple choice); for true/false, options are `对` / `错`. **Download template** in the wizard gives
you a sample (Excel or plain text).

Per-format notes:

- **Excel / CSV** — tabular, most reliable.
- **Word** — both table-based and text-block layouts are recognised.
- **PDF** — no structure; matched by text patterns for numbering/options/answers, so **always review
  every row**. Scanned (image-only) PDFs yield no text.
- **TXT** — see section 5; best to separate questions with blank lines.

## 5. Importing plain text (TXT)

A single `.txt` can be a bank — write it in Notepad and drop it into the wizard:

```
1. Which task can ModelArts perform?
A. Model deployment
B. Model management
C. Model training
D. All of the above
Answer: D
Analysis: ModelArts covers training, deployment and management.

2. Which statements about Pangu are correct?
A. Supports Chinese
B. Text only
C. Cannot be fine-tuned
Answer: AB
```

Four rules:

- Question numbering `1.` `1、` `1)` all work; numbering is optional if blank lines separate
  questions.
- Options start with `A.` `A、` `A)`, one per line.
- Answers: `答案：A` (multiple: `答案：ABD`; true/false: `答案：对` / `答案：错`; when options are
  对/错, `答案：A` also works). Explanations: `解析：…`, optional.
- **Leave one blank line between questions.**

Also supported: lines starting with `#` or `//` are skipped as comments (handy for notes at the top);
encoding is auto-detected (UTF-8, UTF-8 with BOM, UTF-16, GBK, Big5).

> The parser accepts Chinese markers (`答案`, `解析`, `对`/`错`) by design — that is the format this
> tool targets. Chinese column headers and answer markers work in every import format.

## 6. Command-line batch conversion

Convert a batch of files, or script it, without opening the GUI:

```
Star刷题工具.exe --doc2bank bank.xlsx
      → writes bank.json next to the source file

Star刷题工具.exe --doc2bank bank.txt -o D:\out\my_bank.json
      → explicit output path

Star刷题工具.exe --doc2bank bank.pdf --check
      → parse only, print the result, write nothing

--name "Bank name"   overrides the bank name (defaults to the file name)
```

Import the produced JSON via **+ Import bank file**. CLI mode opens no window and does not bind the
API port, so it can run alongside a running instance.

**No output visible?** The build is a windowed executable, so the console may stay empty. Every
conversion is appended to `star_shuati.log` next to the exe — open it in Notepad and scroll to the
bottom (successes and failures both logged).

## 7. Question bank format (star-bank v1)

One JSON file is one bank. Minimal working example:

```json
{
  "schema": "star-bank",
  "schema_version": 1,
  "name": "My bank",
  "questions": [
    { "type": "single", "title": "Question",
      "options": [{"label": "A", "text": "Option 1"},
                  {"label": "B", "text": "Option 2"}],
      "answer": ["A"] }
  ]
}
```

Types:

| `type` | Meaning | Rules |
|---|---|---|
| `single` | single choice | ≥2 options, exactly one answer |
| `multiple` | multiple choice | ≥1 answer, order irrelevant |
| `judge` | true/false | `options` may be omitted; answer `对` or `错` |
| `blank` | fill in the blank | answers as an array, in blank order |

Fields:

- Required: `schema`, `schema_version`, `questions`.
- Optional: `name`, `description` (defaults to the file name).
- Per question, optional: `id`, `analysis`, `tags` (`id` defaults to a hash of question + options).

Full spec: [题库格式.md](题库格式.md) (bilingual).

## 8. Interface: sidebar and pages

Six items in the left column, click to switch:

| Page | Contents |
|---|---|
| **Home** | today's activity, type distribution, 7-day and 30-day activity, shortcuts |
| **Question banks** | import / switch / rename / export / delete |
| **Practice** | sequential, random, mistakes only, favourites only, AI-generated exam, by type |
| **Mock exam** | random paper, timed, history and trend |
| **Mistakes** | wrong answers sorted by error count, re-practise separately |
| **Favourites** | everything you starred |

The sidebar can be dragged wider (150–420 px) or collapsed to icons with the **‹** button at the top.
Each item has its own colour, and icons are rendered at the screen's scale factor so they stay sharp
on HiDPI displays.

The narrow strip on top is a custom title bar: drag it to move the window; the three buttons on the
right are minimise / maximise / close, matching Windows 11 Explorer's hover behaviour (the close
button turns red). Resize from any edge or corner; snapping still works.

> Since v1.0.0 the window is locked to 3:2 and the maximise button is hidden (maximising stretches
> the window to the screen ratio, which clips content). Use **Settings → Appearance → Window** preset
> resolutions for more room.

## 9. Quiz page: question left, answer card right

Practice and mock exams share one quiz page since v1.0.0:

- **Left:** question and options. The top row shows type, index, correct/wrong counts and, during an
  exam, the countdown. Top right holds **mark** and **☆** (favourite).
- **Right:** answer sheet, legend, and **Submit** (exam) / **Exit practice** (practice).

The right column no longer contains any widgets — the old session timer, group stats, streak, daily
goal and pomodoro cards are gone. Its only job is showing which questions are answered. The
corresponding settings section is gone too.

Answer-sheet colours: green = correct, red = wrong, blue = current, grey = unanswered, yellow corner
= marked. The legend and submit/exit buttons stay pinned to the bottom of the card regardless of
whether the bank has 30 or 100 questions.

**Mock exams run in immersive mode:** the sidebar collapses, the answer sheet fills the right side,
and **← Exit exam** appears top left. Exiting asks for confirmation and auto-submits the paper.

If you prefer a single column, **Settings → Quiz → Quiz page layout** still offers single column vs.
question-left/answer-right, stored separately for practice and exams. In single-column mode the
answer sheet collapses into an **Answer sheet N/M** button that opens a drawer.

## 10. Where the statistics went

The old **Statistics** page is gone; its content is split across three pages:

- **Home** — type distribution, accuracy, today's count, weekly streak, 7-day bar chart, 30-day
  heatmap.
- **Practice** — mastery: per-type accuracy, mistake mastery, review suggestions.
- **Mock exam** — average / count / best score, history, trend.

## 11. Settings

Five categories on the left; changes apply immediately:

| Category | Contents |
|---|---|
| **Appearance** | theme (system / light / dark), home layout (dashboard / minimal), scaling and window presets, background colour and home illustration |
| **Banks** | current bank info and export |
| **AI** | base URL, API key, model, timeout |
| **Quiz** | quiz page layout, daily goal |
| **About** | version, disclaimer, contact, feature list, backup & restore, data locations |

Only the right pane scrolls; the category list stays fixed. **Open data folder** at the top right
jumps to the app directory.

## 12. Backup, restore and data locations

**Where:** Settings → About → **Backup & restore**.

- **Export backup…** — choose a location and get a zip (default name `刷题备份-YYYYMMDD_HHMM.zip`)
  containing banks, progress and UI settings, plus a `manifest.json` recording version, timestamp and
  bank count. **Your AI key is never written into the backup**, so the zip is safe to share.
- **Import backup…** — after picking a zip the app shows which version and when it was exported;
  only after confirmation does it overwrite local data. Before overwriting it automatically saves the
  current data to `backups/` (named like `shufly-backup-before-import-<time>.zip`) so you can roll
  back. Restart the app after importing.

**Where data lives:** Settings → About → **Data locations**, four rows each with open and copy:

| Row | Path | Contents |
|---|---|---|
| Banks | `banks/` | imported banks, one json per bank |
| Progress | `progress/` | mistakes, favourites, practice progress, exam scores |
| App data | app root | config and overall data |
| Log | `star_shuati.log` | read this when something goes wrong |

Long paths are elided in the middle (drive letter and last segment kept); hover to see the full path.

Manual migration also works: copy `banks/`, `progress/` and `config.json` next to the new exe. The
backup zip is better for machine migrations and rollbacks.

## 13. FAQ

**Double-clicking does nothing / it flashes and closes.**
Make sure you extracted the zip first (don't run the exe from inside the archive), then check
`star_shuati.log` next to the exe — the last lines state the reason.

**Windows says "Windows protected your PC" the first time.**
Files downloaded from the internet carry a mark of the web. Click **More info → Run anyway**; it
only appears once.

**My banks/progress disappeared after upgrading.**
They're still next to the old exe. Copy the old `banks/` and `progress/` folders next to the new exe
(see section 2).

**Can I copy just the exe to another PC?**
No. This is a folder build; copy the whole folder.

**Safest way to move to a new PC?**
Export backup on the old machine, extract the app on the new one, import the backup, restart. The
backup includes banks and progress, not the AI key.

**Does importing a backup overwrite my current banks?**
Yes. That's why the app snapshots current data into `backups/` first — import that zip to roll back.

**The window won't move / I can't find a title bar.**
Drag the narrow strip at the top; resize from any edge. The window is locked to 3:2, so use
**Settings → Appearance → Window** presets for a larger window.

**How do I give up in the middle of an exam?**
Click **← Exit exam** top left; confirm and the paper is submitted automatically, answered questions
still count.

**What happens if time runs out?**
The paper is submitted automatically when the countdown hits zero, with a notice on the result page.

**"N unanswered questions" when submitting?**
N questions are blank; they count as wrong and go into the mistake book. Cancel and fill them in via
the grey cells on the answer sheet if you prefer.

**TXT import recognised nothing.**
Most likely missing blank lines between questions. Also check the answer line is `答案：A` (full-width
or half-width colon both fine, but the word 答案 is required).

**Some true/false answers show as unrecognised.**
Judgement answers must be 对 / 错 / 正确 / 错误 / √ / × — or A / B when options are 对/错. Sentences
like "is correct" are not recognised.

**Can it skip chapter headings like "一、选择题"?**
Yes, those are skipped, and decimal starts such as "3.1 skip" are not treated as question 3.

**PDF import is missing half of a question.**
PDF extraction reads the text stream; complex layouts (columns, tables, images) can break lines.
Run `--check` first, or save the PDF as Word/Excel and import that.

**Import reports "question N …".**
Fix that row's fields: usually fewer than 2 options, an answer not among the options, or a
true/false answer written as true/false instead of 对/错 or A/B.

**I deleted the original bank file — is it still usable?**
Yes. Importing copies the questions into the app directory; the original is only recorded as the
source.

**Text is too small / I want a bigger UI.**
Settings → Appearance → Scaling. Drag **UI scaling** (100–150%, in 5% steps), applied on release, no
restart. For larger text only, drag **Font size**.

**I set 150% but the UI barely changed.**
The app multiplies system scaling by app scaling with a 220% cap. On a 4K display already at 200%,
in-app 120% folds to 110% — the effective value is shown under the slider.

**Sidebar too wide / too narrow.**
Drag its right edge (default 180 px, range 150–420 px, double-click to reset), or collapse it with
the **‹** button. Width and collapsed state persist.

**Where did the widgets on the right of the quiz page go?**
Removed in v1.0.0; the space went to the question and the answer sheet.

**The sidebar vanished during a mock exam.**
That's immersive mode; it returns when the exam ends or you exit.

**How do I switch the home page to minimal?**
Settings → Appearance → Home layout. Minimal is one line plus four shortcuts; switch back to
dashboard anytime. The choice is stored in `config.json`.

**The font still looks like Microsoft YaHei.**
The app prefers the bundled Source Han Sans in `assets/fonts/`, falling back to YaHei if missing.
Check `_internal/assets/fonts/` contains the `.otf` files, and look for a `font family loaded: …`
line in `star_shuati.log`.

**Bold text still looks blurry.**
v1.0.0 ships a subset real bold weight (not synthetic), 0.46 MB. If the whole UI looks washed out,
check for system-wide effects such as Magnifier or High Contrast.

**The UI got smaller/larger after enabling DPI awareness.**
With DPI awareness the UI is drawn at real pixels, so on a 100% display it looks a bit tighter. Use
**Settings → Appearance → UI scaling** (default 120%) to compensate.

**Can I turn DPI awareness off?**
Yes: set `ui.window_dpi_aware` to `false` in `config.json` and the app falls back to letting Windows
stretch the window (blurrier but same dimensions as before).

**Coloured fringes on text?**
That's Windows ClearType sub-pixel antialiasing; the app follows the system setting.

**Can I disable page animations?**
Transitions are a fixed 260 ms fade. Lower **UI scaling** if they feel distracting.

**Sidebar buttons flash on startup — is it stuck?**
That's the entrance animation (26 ms stagger, ~0.4 s total); nothing persists afterwards.

**Where's the statistics page?**
Removed; the data moved to Home, Practice and Mock exam (section 10).

**Maximum bank size?**
20 MB per file; for document conversion, keep it under about 5,000 questions per run.

## 14. Uninstalling

The app writes nothing to the registry or system directories. Delete the folder to uninstall.

Leftovers from older versions (safe to delete, unrelated to this build): `banks/`, `progress/`,
`config.json`, `tiku.db` next to an old exe, and the temp directories extracted by old single-file
builds (Windows cleans those up).
