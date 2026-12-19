# pdfscanner

Extrait les mots-clés d'un PDF à partir de leur mise en forme, pour repérer vite le vocabulaire important d'un cours ou d'un livre.

Le script range les termes dans quatre catégories :

| Catégorie | Contenu |
|---|---|
| `BOLD` | mots et expressions en gras |
| `ITALIC` | mots et expressions en italique |
| `ALL CAPS` | mots en majuscules, dont les acronymes |
| `CAPITALIZED` | mots avec une majuscule, hors début de phrase |

Chaque terme apparaît une seule fois par catégorie, dans l'ordre du document, avec toutes les pages où il se trouve. Les titres, légendes, en-têtes, pieds de page, blocs de code et mots vides isolés (« the », « not », « les ») sont ignorés.

## Installation

Il faut Python 3 et `git`, sous Linux.

```bash
git clone https://github.com/gypolatris/pdfscanner.git
cd pdfscanner
bash install.sh
```

`install.sh` crée un environnement virtuel dans le dossier, y installe PyMuPDF et ajoute un alias `pdfscanner` à ton shell (bash, zsh ou fish). Ouvre ensuite un nouveau terminal.

Sans alias :

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python pdfscanner.py cours.pdf
```

## Utilisation

```bash
pdfscanner                    # choisir un PDF dans le dossier Téléchargements
pdfscanner cours.pdf          # scanner un fichier précis
pdfscanner ~/Documents/Cours  # choisir un PDF dans ce dossier
```

| Option | Effet |
|---|---|
| `-o DOSSIER` | change le dossier d'export (par défaut : `output/`) |
| `--words` | donne le gras et l'italique mot par mot, sans expressions |
| `--code` | scanne aussi les blocs de code, reconnus à leur police à chasse fixe |
| `--json` | exporte aussi le résultat en JSON |
| `-q` | n'affiche pas le résultat dans le terminal |

Le résultat est écrit dans `output/<nom du PDF>_keywords.txt`, par exemple pour deux pages de notes sur les réseaux :

```text
== BOLD (3) ==
routeur (p. 1, 2)
TCP (p. 1)
DNS (p. 2)

== ITALIC (2) ==
three-way handshake (p. 1)
IPv6 (p. 2)

== ALL CAPS (5) ==
TCP (p. 1, 2)
UDP (p. 1)
OSI (p. 1)
IP (p. 1, 2)
DNS (p. 2)

== CAPITALIZED (4) ==
Internet (p. 1)
Vinton (p. 1)
Cerf (p. 1)
IPv6 (p. 2)
```

## Limites

- Un PDF scanné en image ne donne rien : le script lit le texte et les polices, il ne fait pas de reconnaissance de caractères.
- Les titres sont repérés surtout par leur taille. Sur une mise en page inhabituelle, ajuste les réglages en haut de `pdfscanner.py`, comme `HEADING_SIZE_RATIO` ou `HEADING_MAX_WORDS`.
- Les numéros de page sont ceux du PDF, pas ceux imprimés dans le livre.

## Licence

[AGPL-3.0](LICENSE), comme la version libre de [PyMuPDF](https://github.com/pymupdf/PyMuPDF), dont ce projet dépend.
