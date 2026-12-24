# Portfolio Tracker: rules for every session

Static site showing real trades and the reasoning behind them, in **percentages only**. This repo is public.

## 1. Never leak private data
- The Wealthsimple export, the deposit settings and `journal.yaml` live in `../portfolio-tracker-private`, outside this repo. Read them from there. Never copy them, their rows, or any share count, cash amount, deposit figure or portfolio value into this repo, including tests, comments, docs, logs and commit messages.
- Tests use invented numbers.
- `tools/leak_check.py` runs before every commit and push, through hooks in `.git/hooks`. After any fresh clone, run `sh tools/install_hooks.sh` before anything else. Never use `--no-verify`, never weaken the check, never edit `.gitignore` to let a data file in. If it blocks something, stop and ask Tarun.
- Commits use the GitHub no-reply address, never a real email.
- **First push:** only after Tarun has seen the full list of public files, the leak check result and the site, and said yes in chat.
- **Every later push:** run the leak check on the full history first, read the diff yourself, and tell Tarun what is going public.

## 2. No assumptions
- If you're unsure about anything that changes a number, what is shown, or what is public, stop that piece and ask Tarun. Carry on with work that doesn't depend on the answer.
- Sub-agents raise questions to the supervisor, who asks Tarun in one place.
- Give a short update when each stage finishes: data, screens, review, ready to publish.

## 3. Who writes what
- `../portfolio-tracker-private/journal.yaml` holds Tarun's words. Only what `build.py` puts in `site/data.json` is public. Only the interview session writes it. Never invent, improve or fill in a reason, thesis or verdict. A missing one shows as "rationale missing".
- `DATA_FORMAT.md` is the agreement between the data script and the site. Change it before changing either side.
