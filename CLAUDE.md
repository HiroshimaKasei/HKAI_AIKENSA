@AGENTS.md

## Claude Code specifics

- Shell: prefer the PowerShell tool for `scripts\*.ps1` (Windows PowerShell 5.1: no `&&`, no ternary).
- Run backend tools with `backend\.venv\Scripts\python.exe -m …` (never bare `python`).
- Before finishing a change, run `.\scripts\check.ps1` and report its result honestly.
- Git: commit, merge and push to the branch (`agc` here), never to `main` (AGENTS.md §5 rule 12).
- The legacy repos `..\AIKENSA7GO` and `..\AIKENSA23_GO` are read-only references: never edit them, and
  never copy credentials from their `mysql/id.yaml`.
- `.ps1` files must be saved as UTF-8 **with BOM** and CRLF, or Windows PowerShell misreads Japanese text.
