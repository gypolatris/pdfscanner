#!/usr/bin/env bash
# Installe pdfscanner dans le dossier où se trouve ce script.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

[[ -d "$DIR/.venv" ]] || python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install --quiet -r "$DIR/requirements.txt"
echo "Dépendances installées dans $DIR/.venv"

# Ajoute l'alias, ou remplace l'ancien s'il existe déjà.
ALIAS_LINE="alias pdfscanner='\"$DIR/.venv/bin/python\" \"$DIR/pdfscanner.py\"'"
for rc in "$HOME/.bashrc" "$HOME/.zshrc" "$HOME/.config/fish/config.fish"; do
    [[ -f "$rc" ]] || continue
    if grep -q "^alias pdfscanner[= ]" "$rc"; then
        sed -i --follow-symlinks "/^alias pdfscanner[= ]/d" "$rc"
        printf '%s\n' "$ALIAS_LINE" >> "$rc"
    else
        printf '\n# pdfscanner\n%s\n' "$ALIAS_LINE" >> "$rc"
    fi
    echo "Alias configuré dans $rc"
done

echo "Terminé. Ouvre un nouveau terminal, puis lance : pdfscanner fichier.pdf"
