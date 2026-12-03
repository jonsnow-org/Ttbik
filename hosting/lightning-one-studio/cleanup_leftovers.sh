#!/usr/bin/env bash
set -Eeuo pipefail

# Removes leftover training-notebook debris inside the CURRENT Lightning Studio home.
# Dry run by default; pass --yes to delete. Nothing outside $HOME is touched, and the
# serving workspaces of both models are protected by name.

HOME_DIR="${HOME}"
APPLY=0
[[ "${1:-}" == "--yes" ]] && APPLY=1

PROTECTED=("sham-pro-lightning" "nova-lightning" "one-studio" "Ttbik" "computer" "browser")

is_protected() {
  local name="$1"
  for keep in "${PROTECTED[@]}"; do [[ "$name" == "$keep" ]] && return 0; done
  return 1
}

echo "[cleanup] Studio home: $HOME_DIR"
targets=()

# 1. Top-level notebooks and notebook export debris.
while IFS= read -r -d '' f; do targets+=("$f"); done < <(find "$HOME_DIR" -maxdepth 1 -type f -name '*.ipynb' -print0 2>/dev/null)
while IFS= read -r -d '' f; do targets+=("$f"); done < <(find "$HOME_DIR" -maxdepth 1 -type f -name '*.ipynb_checkpoints' -print0 2>/dev/null)

# 2. Known training workspaces that are not a serving workspace.
for name in lightning-training nova-small-training sham sham_factory training notebooks studio-notebooks; do
  path="$HOME_DIR/$name"
  if [[ -e "$path" ]] && ! is_protected "$name"; then targets+=("$path"); fi
done

# 3. Notebook checkpoint directories anywhere except inside a protected workspace.
while IFS= read -r -d '' d; do
  case "$d" in
    "$HOME_DIR"/sham-pro-lightning/*|"$HOME_DIR"/nova-lightning/*|"$HOME_DIR"/Ttbik/*) continue ;;
  esac
  targets+=("$d")
done < <(find "$HOME_DIR" -maxdepth 4 -type d -name '.ipynb_checkpoints' -print0 2>/dev/null)

if [[ ${#targets[@]} -eq 0 ]]; then
  echo "[cleanup] nothing to remove"
  exit 0
fi

for t in "${targets[@]}"; do
  size="$(du -sh "$t" 2>/dev/null | cut -f1 || echo '?')"
  echo "  - $t ($size)"
done

if [[ "$APPLY" != "1" ]]; then
  echo "[cleanup] dry run only. Re-run with --yes to delete the items above."
  exit 0
fi

for t in "${targets[@]}"; do
  rm -rf -- "$t"
  echo "[cleanup] removed $t"
done
echo "[cleanup] done"
