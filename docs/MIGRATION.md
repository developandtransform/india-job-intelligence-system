# Migrating the Google Sheet from 16 tabs to 4

**Nothing is converted automatically.** A production run against an un-migrated workbook stops with an explanation and changes nothing. You run the migration once, from your own computer, where your `.env` lives.

## What it does (and does not do)
| It does | It never does |
|---|---|
| Reads every tab and prints a **preview** (counts per tab, jobs to add, duplicates, recovered rows, conflicts, warnings) | Delete a tab or a job row, or modify any old job/statistics tab. (The Company Registry is overwritten in place - see the next section; there is no clear step.) |
| Writes a **local backup** of every tab (CSV + `manifest.json` with row counts and SHA-256) *before* any change - if the backup fails, nothing changes | Overwrite the old job/statistics tabs (*All Jobs*, the view tabs, *Source Statistics*, *System Logs*): they are only **hidden** afterwards and stay in the spreadsheet as an in-sheet backup. **Company Registry and AI Cache have no hidden copy** - see below |
| Creates **Dashboard**, **Jobs**, **Run History**; **rewrites the Company Registry in place** (see below); hides **AI Cache** (its content is not changed) | Touch your manual data: Application Status and Notes are carried over; a status you typed in a view tab is adopted when the master still says New |
| Merges jobs by the stable **Internal Job ID**: duplicates merged without losing data; a job found only in a view tab is rebuilt | Guess about jobs: a status that differs between the master and a view is listed and the master wins (the view tab stays, hidden). **Registry conflicts are different: they BLOCK the migration** |
| **Validates** afterwards by re-reading the sheet: every job present, no duplicate IDs, manual fields equal, every company present | Run twice destructively: the second run adds nothing |

## The Company Registry is rewritten IN PLACE (read this)
Unlike every other tab, the old **Company Registry** worksheet is not kept as a hidden copy: it is the same worksheet before and after. When `--apply` runs, and only if the registry needs changes (old header names, merged duplicates, suggestions, custom columns), the program:

1. writes the local CSV backup (below) and a **journal** (`migration_backup\migration-journal.json`) holding the phase and SHA-256 fingerprints of the original and of the planned registry - if the backup cannot be written, nothing happens;
2. writes the whole new registry in **one single overwrite request** that covers every cell the old registry used (new rows, plus blanks over the leftover old cells). There is **no separate "clear" step**, so this program never leaves the live registry empty between two operations. Per Google's API documentation one request is applied as a whole or not at all; that has not been exercised against a live sheet;
3. re-reads the registry and checks that every populated value is there.

Versions 2.0.0 and 2.0.1 cleared the registry first and then wrote it; that window is gone. (If you ever ran such a version against a real sheet and it stopped, use the recovery below.)

## What a re-run guarantees - and what it does not
A re-run first classifies the registry that is in the sheet **now**, by comparing its content fingerprint with the journal:

| What the sheet holds | What the program does |
|---|---|
| The **original** registry (nothing was written yet) | Continues normally. |
| The **migrated** registry (the write succeeded, a later step was interrupted) | Accepts it and completes the remaining steps. |
| **Anything else** - empty, only some rows, edited by someone, or any state that matches neither - while the journal says the migration was unfinished | **Blocks** (`BLOCKING`, exit code 3). It is never treated as the original. Nothing is written, no new backup is made. |
| An **empty registry and no journal**, but the workbook holds jobs | **Blocks** (it may be the leftover of an interrupted run or an accidental clear). If the registry really was empty, add `--accept-empty-registry`. |

So the guarantee is: *a re-run either continues from a state it recognises or stops and tells you to restore* - it does not guarantee that every interruption can be completed by simply running the command again. Interruptions during the later steps (appending jobs in blocks of up to 400 rows, Run History, layout, hiding the old tabs) are *designed* to be completed by a re-run (jobs are matched by Job ID, tabs are only created when missing) and the post-write validation reports anything wrong, but that is validation, not a guarantee. **Not detectable:** a partly written or edited registry when the journal file is also gone, because there is nothing to compare with; Google's *File > Version history* is then the only recovery.

### Recovery: restore the original registry from the backup
Use this whenever the preview says the registry matches neither the original nor the migrated version (or is empty), or you simply want the original registry back. In PowerShell, in the project folder:
```powershell
# 1. PREVIEW: verifies the backup's checksum and shows row counts. Changes nothing.
python main.py migrate-sheet --restore-registry "migration_backup\sheet-backup-<time>"
# 2. RESTORE: one overwrite request over every cell in use, then a read-back comparison with the CSV.
python main.py migrate-sheet --restore-registry "migration_backup\sheet-backup-<time>" --apply --confirm RESTORE
# 3. Preview again; it must now show no BLOCKING item, then apply as usual.
python main.py migrate-sheet
python main.py migrate-sheet --apply --confirm MIGRATE
```
The restore **refuses** (and changes nothing) if `manifest.json` is missing, the CSV's SHA-256 does not match it, or the confirmation word is not exactly `RESTORE`; if the read-back after writing differs from the CSV it stops with an error and you should use *File > Version history*. The folder to use is printed in the blocking message and recorded in the journal (`backup_folder`). The restored registry has the original (old) header names; the next migration upgrades them again. Dropdowns and formatting of the tab are not touched by either step; if you re-created the tab yourself run `python main.py setup-sheet`.

**No populated registry value is discarded silently.** The plan is built before anything is written, and the program **refuses to apply** (and writes no backup and changes nothing) while any of these exist - the preview lists them as `BLOCKING`:

* **Conflicting duplicates.** Rows whose names normalise to the same company (`Flex`, `Flex Ltd`, `FLEX (India)`) are merged only if every non-empty field agrees. Different non-empty *Classification*, *Founding Year* (or *Founded Year*), *Employee Count*, *Evidence URL*, *Verification Status*, *Verified By*, *Suggested Classification* or any custom column block the migration, naming the sheet rows and both values. The program never picks "the first row".
* **Rows with data but no usable company name.**
* **Data in a column without a header**, or the same column twice (old and new spelling count as one column).

What is merged automatically because nothing is lost: an empty field is filled from the duplicate; *Notes* are joined with ` | `; a different spelling of the name is kept in Notes (`also listed as: ...`); two different *Last Updated* dates keep the later one and write the earlier one into Notes. *Normalised Company Name* is recomputed (it is derived from the name).

**Custom columns** you added to the old registry (for example *Sector*) are **kept**: they are appended after the standard columns, with their values, and the daily run does not touch them.

To resolve a block: edit the Company Registry tab (keep one value, or move the other into Notes; give a nameless row a name or delete it), then run `python main.py migrate-sheet` again. For your exported workbook the preview reports **0 blocking items**, 897 companies, 0 duplicates and no custom columns (see `docs/FORENSIC_AUDIT.md`).

## What the local CSV backup preserves - and what it does not
`migration_backup\sheet-backup-<time>\` holds one CSV per worksheet (including hidden ones) and `manifest.json`.

**Preserved:** every worksheet's header and data rows as the **values Google Sheets displays** (UTF-8 text), so all job, registry, statistics, log and AI-cache content can be rebuilt; per file the row count and a SHA-256 checksum (this detects later damage to the backup files; it does not compare them with the live sheet).

**Not preserved:** formulas (only their displayed result); number/date formats and the original cell types (everything is text); cell formatting and colours; dropdowns (data validation); conditional formatting; filter views and basic filters; charts; cell notes/comments; protected ranges; column widths, hidden columns and frozen rows; tab order, colours and hidden/visible state; named ranges; trailing blank rows/columns; Google's version history. The CSVs are a data backup, not a copy of the spreadsheet's look.

`System Logs` are not copied (they were debug noise); only the *alert* records are, so alert de-duplication continues. The tab itself stays, hidden.

## Step by step (PowerShell, in the project folder)
```powershell
# 0. make sure your local .env has GOOGLE_SHEET_ID and the service account (same as for the daily run).
#    Do NOT use `python main.py check` first: on a workbook that still has the old layout it stops with "old 16-tab layout ... run the migration"
#    and exits with an error (by design; it changes nothing). The preview below is the connectivity test.
python main.py migrate-sheet               # 1. PREVIEW - changes nothing; read the numbers
python main.py migrate-sheet --apply --confirm MIGRATE     # 2. do it (backup is written to .\migration_backup\sheet-backup-<time>\)
python main.py registry-suggest            # 3. optional preview: seed suggestions for registry rows
python main.py registry-suggest --apply
```
`--confirm MIGRATE` is required: without that exact word nothing is changed. Use `--backup-dir D:\somewhere` to choose the backup folder.

Expected numbers for the workbook you uploaded (1,125 data rows in *All Jobs*, 897 registry rows) are listed in `docs/FORENSIC_AUDIT.md`. After applying you should see: `MIGRATION VERIFIED`.

## About `python main.py check`
* **Before migrating** (old 16-tab workbook): it connects, then refuses with the message *"This workbook still has the old 16-tab layout"* and exits with code 1. It writes nothing. An error there is expected; it does prove that your credentials and sheet sharing work.
* **After migrating:** it succeeds (`Google Sheets OK`). On a workbook that has neither layout it would create the four tabs, so only run it on the intended spreadsheet.
* **If a migration was interrupted** after the new *Jobs* tab was created, the workbook no longer counts as "legacy", so `check` and the daily run would start repairing tabs instead of stopping. Do not run them. Run `python main.py migrate-sheet` (preview): if it shows a `BLOCKING` item about the Company Registry follow *Recovery* above; otherwise `--apply --confirm MIGRATE` again.

## After migrating
* Open the sheet: tabs are Dashboard, Jobs, Company Registry, Run History. Legacy tabs are hidden (right-click the tab bar > *Show all sheets* if you want to look).
* Then update the GitHub `APP_ENV_FILE` secret only if you changed `.env` (see the release notes) and run the **manual** workflow in `dry-run` first.
* When you are satisfied (a few days), you may delete the hidden legacy tabs yourself. The program never does.

## Rollback / recovery
1. **Nothing in the old tabs was changed**, so the simplest rollback is: delete the new tabs *Dashboard*, *Jobs*, *Run History*, unhide the old tabs, and use the previous program version.
2. The tab modified in place is **Company Registry** (overwritten in one request; no hidden copy). Preferred: `python main.py migrate-sheet --restore-registry <backup folder> --apply --confirm RESTORE` (see *Recovery*). Manual alternative: restore it from `migration_backup\sheet-backup-<time>\Company Registry.csv` (File > Import > *Replace current sheet*, or *Replace data at selected cell* on A1), or via *File > Version history*. Verify the CSV against `manifest.json` (SHA-256) first. Dropdowns/formatting of that tab were not cleared, but a CSV import may not restore them: run `python main.py setup-sheet` afterwards. **AI Cache** was only hidden, its values were not touched.
3. If validation printed problems, send the lines to me/your helper; the preview + backup make it safe to re-run after a fix (the migration is idempotent).
4. Google Sheets also keeps *File > Version history* of the spreadsheet - an independent recovery path.

## Notes
* After a *successful* migration, re-running `migrate-sheet --apply` is a no-op: it only adds jobs that are not in *Jobs* yet and adopts manual values that are still at their default. For interrupted runs see *What a re-run guarantees*.
* The migration was tested against synthetic workbooks on a mocked Google API and **replayed offline against your exported workbook**. It has **not** been run against your live spreadsheet - the preview is your first real check.
