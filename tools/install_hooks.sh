#!/bin/sh
# Hooks go inside .git/hooks, not the working tree: git silently skips missing hooks,
# and a deleted or switched file must never turn the leak check off.
# If leak_check.py itself is missing, the hook fails and blocks.
set -e
cd "$(git rev-parse --show-toplevel)"
git config --unset core.hooksPath || true
printf '#!/bin/sh\nexec python tools/leak_check.py --staged\n' > .git/hooks/pre-commit
printf '#!/bin/sh\nexec python tools/leak_check.py --history\n' > .git/hooks/pre-push
chmod +x .git/hooks/pre-commit .git/hooks/pre-push
echo "Leak check hooks installed."
