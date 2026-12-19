#!/usr/bin/env python3
"""pdfscanner — extrait les mots mis en forme d'un PDF (gras, italique,
majuscules, mots capitalisés hors début de phrase) et les exporte par catégorie,
sans doublons.

Usage :
    pdfscanner                      # choisir un PDF dans ~/Téléchargements
    pdfscanner cours.pdf            # scanner un fichier précis
    pdfscanner ~/Documents/Cours    # choisir un PDF dans ce dossier
    pdfscanner cours.pdf --words    # gras/italique mot par mot (pas d'expressions)
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

try:
    import pymupdf  # PyMuPDF >= 1.24
except ImportError:
    try:
        import fitz as pymupdf  # anciennes versions
    except ImportError:
        sys.exit("PyMuPDF manquant : pip install pymupdf")

# --------------------------------------------------------------------------
# Réglages
# --------------------------------------------------------------------------

PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = PROJECT_DIR / "output"

# Libellés des catégories (en anglais)
CATEGORIES = ("BOLD", "ITALIC", "ALL CAPS", "CAPITALIZED")

# Ponctuation qui marque une fin de phrase : le mot suivant n'est pas retenu
# dans CAPITALIZED. Retirer ":" pour ne s'arrêter qu'aux vrais points.
SENTENCE_END = (".", "!", "?", ":", "•")

# Une taille de police supérieure au corps × ce ratio = titre
HEADING_SIZE_RATIO = 1.08
# Un bloc entièrement gras/italique de moins de N mots = titre
HEADING_MAX_WORDS = 15
# Zone haute/basse de la page où l'on cherche les en-têtes/pieds répétés
MARGIN_RATIO = 0.10
# Au-delà, une suite gras/italique est une phrase (définition…) → ignorée
MAX_TERM_WORDS = 6
MIN_WORD_LEN = 2
# Nombre de PDF proposés quand on choisit dans un dossier
MAX_CHOICES = 20

# Références internes à ignorer (« Fig. 1.2 », « Exercise 1.3 », …)
IGNORE_TERM = re.compile(
    r"^(fig|figure|table|exercise|example|solution|chap|chapter|sect|section|eq)\.?\s*[\d.]+$",
    re.IGNORECASE,
)
IGNORE_WORDS = {"Fig", "Figure", "Chap", "Chapter", "Sect", "Section", "Table",
                "Example", "Exercise", "Solution", "Eq"}

# Caractères retirés autour d'un mot
STRIP_CHARS = "\"'“”‘’«»()[]{}<>.,;:!?•–—…*/\\"
ACRONYM_PLURAL = re.compile(r"^[A-Z]{2,}s$")  # POs, BPMSs
LABEL_NUMBER = re.compile(r"^\d+(\.\d+)*\.?$")    # « 1.2 » dans « Exercise 1.2 »
CAPTION_START = re.compile(r"^(fig\.?|figure|table|listing)\s*\d", re.IGNORECASE)
LEADING_ARTICLE = re.compile(r"^(a|an|the)\s+", re.IGNORECASE)
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T")    # « 2026-01-31T12:00:00Z »
# Mots vides : ignorés quand ils forment un terme à eux seuls (« The », « not »)
STOPWORDS = set("""
    a an the and or but of to in on at by for with without from into as than then so if
    is are was were be been has have had do does did can could must should would
    not no yes it its this that these those he she we you they his her our your their
    what which who why how when where while since every each both all some any also
    called least even only there here
    le la les un une des du de et ou mais en dans sur par pour avec sans ce cet cette ces
    il elle ils elles on nous vous je tu son sa ses leur leurs est sont ne pas plus
    que qui quoi quand comment pourquoi si comme donc alors chaque tout tous toute toutes
""".split())


# --------------------------------------------------------------------------
# Modèle
# --------------------------------------------------------------------------

@dataclass
class Token:
    raw: str          # morceau de texte tel quel (ponctuation incluse)
    bold: bool
    italic: bool
    block: int        # identifiant global du bloc (paragraphe)
    line_end: bool    # dernier morceau de sa ligne
    heading: bool     # fait partie d'un titre / en-tête → ignoré
    page: int         # numéro de page du PDF (1 = première page)

    @property
    def word(self) -> str:
        return strip_term(self.raw)

    @property
    def ends_sentence(self) -> bool:
        tail = self.raw.rstrip("\"'”’»)]")
        return tail.endswith(SENTENCE_END) or self.raw == "•"


def clean_text(text: str) -> str:
    """Ligatures (ﬁ → fi), espaces insécables, etc."""
    return unicodedata.normalize("NFKC", text)


def strip_term(text: str) -> str:
    """Retire la ponctuation autour d'un terme sans casser ses parenthèses :
    « depthLimit(3). » → « depthLimit(3) », « User(id: » → « User »."""
    term = text.strip(STRIP_CHARS + " -")
    rest = text[text.find(term) + len(term):]
    while term.count("(") > term.count(")"):
        if ")" not in rest:
            return strip_term(term[:term.rindex("(")])
        end = rest.index(")") + 1
        term, rest = term + rest[:end], rest[end:]
    return term


def is_mono(span: dict) -> bool:
    """Police à chasse fixe, utilisée pour le code."""
    font = span["font"].lower()
    return bool(span["flags"] & 8) or any(k in font for k in ("mono", "courier", "consol", "menlo"))


def span_style(span: dict) -> tuple[bool, bool]:
    font = span["font"].lower()
    bold = bool(span["flags"] & 16) or any(k in font for k in ("bold", "black", "heavy", "semibold"))
    italic = bool(span["flags"] & 2) or any(k in font for k in ("italic", "oblique"))
    return bold, italic


# --------------------------------------------------------------------------
# Extraction
# --------------------------------------------------------------------------

def body_font_size(doc) -> float:
    """Taille de police la plus fréquente (pondérée par caractères) = texte courant."""
    sizes = Counter()
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    sizes[round(span["size"], 1)] += len(span["text"].strip())
    return sizes.most_common(1)[0][0] if sizes else 10.0


def mostly_mono(doc) -> bool:
    """Vrai si tout le document est en chasse fixe : ce n'est alors pas du code."""
    chars = Counter()
    for page in doc:
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    chars[is_mono(span)] += len(span["text"].strip())
    return chars[True] > chars[False]


def normalise_line(text: str) -> str:
    return re.sub(r"\d+", "#", text).strip().lower()


def repeated_margin_lines(doc) -> set[str]:
    """En-têtes / pieds de page : lignes en marge qui reviennent sur ≥ 3 pages."""
    seen = Counter()
    for page in doc:
        h = page.rect.height
        found = set()
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                y0, y1 = line["bbox"][1], line["bbox"][3]
                if y1 < h * MARGIN_RATIO or y0 > h * (1 - MARGIN_RATIO):
                    text = "".join(s["text"] for s in line["spans"])
                    if text.strip():
                        found.add(normalise_line(text))
        seen.update(found)
    threshold = min(3, max(2, len(doc) // 2))
    return {t for t, n in seen.items() if n >= threshold}


def extract_tokens(doc, keep_code: bool = False) -> list[Token]:
    body = body_font_size(doc)
    margins = repeated_margin_lines(doc)
    keep_code = keep_code or mostly_mono(doc)
    tokens: list[Token] = []
    block_id = 0

    for page_no, page in enumerate(doc, 1):
        for block in page.get_text("dict")["blocks"]:
            lines = block.get("lines", [])
            if not lines:
                continue
            block_id += 1
            spans = [s for l in lines for s in l["spans"] if s["text"].strip()]
            if not spans:
                continue

            # Titre : bloc court entièrement gras/italique, ou police plus grande
            all_styled = all(any(span_style(s)) for s in spans)
            n_words = sum(len(s["text"].split()) for s in spans)
            # Bloc de code : ignoré. Le code cité dans une phrase est gardé.
            if not keep_code and n_words > 3 and all(is_mono(s) for s in spans):
                continue
            block_text = clean_text("".join(s["text"] for s in spans)).strip()
            is_caption = any(span_style(spans[0])) and bool(CAPTION_START.match(block_text))
            block_heading = (all_styled and n_words <= HEADING_MAX_WORDS) or is_caption

            for li, line in enumerate(lines):
                text = "".join(s["text"] for s in line["spans"])
                line_skip = normalise_line(text) in margins
                # Titre en tête de bloc (ex. encadré « RELATED DISCIPLINES »)
                line_spans = [s for s in line["spans"] if s["text"].strip()]
                if (li == 0 and len(lines) > 1 and line_spans
                        and all(any(span_style(s)) for s in line_spans)
                        and len(text.split()) <= HEADING_MAX_WORDS):
                    line_skip = True

                line_tokens: list[Token] = []
                for span in line["spans"]:
                    bold, italic = span_style(span)
                    big = span["size"] > body * HEADING_SIZE_RATIO
                    # les tirets longs séparent deux mots (« Ford–Mazda »)
                    for raw in re.split(r"[\s–—]+", clean_text(span["text"])):
                        if not raw:
                            continue
                        line_tokens.append(Token(
                            raw=raw, bold=bold, italic=italic, block=block_id,
                            line_end=False, heading=block_heading or big or line_skip, page=page_no,
                        ))
                if line_tokens:
                    line_tokens[-1].line_end = True
                    tokens.extend(line_tokens)

    return merge_hyphenation(tokens)


def merge_hyphenation(tokens: list[Token]) -> list[Token]:
    """Recolle les mots coupés en fin de ligne : « improv- » + « ing »."""
    out: list[Token] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        if (t.line_end and t.raw.endswith("-") and len(t.raw) > 1 and nxt
                and nxt.raw[:1].islower() and nxt.block == t.block):
            out.append(Token(t.raw[:-1] + nxt.raw, t.bold, t.italic, t.block,
                             nxt.line_end, t.heading, t.page))
            i += 2
        else:
            out.append(t)
            i += 1
    return out


# --------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------

class OrderedSet:
    """Ensemble sans doublon (insensible à la casse), dans l'ordre d'apparition.
    Garde la première graphie et toutes les pages où le terme apparaît."""

    def __init__(self):
        self._items: dict[str, tuple[str, list[int]]] = {}

    def add(self, term: str, page: int):
        term = strip_term(re.sub(r"\s+", " ", term))
        term = LEADING_ARTICLE.sub("", term)
        term = re.sub(r"['’]s$", "", term)  # possessif : Ford’s → Ford
        if not term or not re.search(r"[A-Za-zÀ-ÿ]", term) or IGNORE_TERM.match(term):
            return
        if len(term) < MIN_WORD_LEN or TIMESTAMP.match(term):
            return
        _, pages = self._items.setdefault(term.casefold(), (term, []))
        if page not in pages:
            pages.append(page)

    def items(self) -> list[tuple[str, list[int]]]:
        return list(self._items.values())

    def __len__(self):
        return len(self._items)


def is_all_caps(word: str) -> bool:
    letters = [c for c in word if c.isalpha()]
    if len(letters) < MIN_WORD_LEN:
        return False
    return all(c.isupper() for c in letters) or bool(ACRONYM_PLURAL.match(word))


def is_capitalized(word: str) -> bool:
    return (len(word) >= MIN_WORD_LEN and word[0].isupper()
            and not is_all_caps(word) and word not in IGNORE_WORDS
            and word.casefold() not in STOPWORDS)


def styled_runs(tokens: list[Token], attr: str) -> list[tuple[str, int]]:
    """Regroupe les mots consécutifs de même style en expressions."""
    runs: list[tuple[str, int]] = []
    current: list[str] = []
    start_page = 0

    def flush():
        if current:
            runs.append((" ".join(current), start_page))
            current.clear()

    prev_block = None
    for t in tokens:
        if t.heading or not getattr(t, attr) or t.block != prev_block:
            flush()
        prev_block = t.block
        if t.heading or not getattr(t, attr):
            continue
        if t.word:
            if not current:
                start_page = t.page
            current.append(t.word)
        # une fin de phrase coupe l'expression
        if t.raw.rstrip("\"'”’)").endswith((";", ".", ":", "!", "?")):
            flush()
    flush()
    return runs


def classify(tokens: list[Token], split_words: bool) -> dict[str, OrderedSet]:
    result = {c: OrderedSet() for c in CATEGORIES}

    for cat, attr in (("BOLD", "bold"), ("ITALIC", "italic")):
        for run, page in styled_runs(tokens, attr):
            words = run.split()
            if IGNORE_TERM.match(run) or all(w in IGNORE_WORDS or LABEL_NUMBER.match(w) for w in words):
                continue
            if len(words) > MAX_TERM_WORDS:
                continue  # phrase entière (définition, citation) → pas un mot-clé
            if split_words:
                for w in words:
                    if w.casefold() not in STOPWORDS:
                        result[cat].add(w, page)
            elif run.casefold() not in STOPWORDS:
                result[cat].add(run, page)

    after_sentence_end = True  # le premier mot du document commence une phrase
    prev_block = None
    for t in tokens:
        if t.heading:
            after_sentence_end = True  # le texte après un titre commence une phrase
            continue
        if t.block != prev_block:
            after_sentence_end = True  # nouveau paragraphe = nouvelle phrase
            prev_block = t.block
        w = t.word
        # étiquette en gras (« Exercise 1.1 », note « 1 ») : la suite commence une phrase
        if LABEL_NUMBER.match(t.raw) and (t.bold or after_sentence_end):
            after_sentence_end = True
            continue
        if w:
            if is_all_caps(w):
                result["ALL CAPS"].add(w, t.page)
            elif is_capitalized(w) and not after_sentence_end:
                result["CAPITALIZED"].add(w, t.page)
        if t.raw.strip(STRIP_CHARS) or t.ends_sentence:
            after_sentence_end = t.ends_sentence

    return result


# --------------------------------------------------------------------------
# Choix du fichier, export
# --------------------------------------------------------------------------

def downloads_dir() -> Path:
    try:
        out = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True)
        p = Path(out.stdout.strip())
        if out.returncode == 0 and p.is_dir():
            return p
    except FileNotFoundError:
        pass
    for name in ("Téléchargements", "Downloads"):
        p = Path.home() / name
        if p.is_dir():
            return p
    return Path.home()


def pick_pdf(folder: Path) -> Path:
    pdfs = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"]
    pdfs = sorted(pdfs, key=lambda p: p.stat().st_mtime, reverse=True)[:MAX_CHOICES]
    if not pdfs:
        sys.exit(f"Aucun PDF dans {folder}")
    if len(pdfs) == 1:
        return pdfs[0]
    print(f"PDF dans {folder} (du plus récent au plus ancien) :")
    for i, p in enumerate(pdfs, 1):
        print(f"  {i:2d}. {p.name}")
    choice = input("Numéro [1] : ").strip() or "1"
    if not choice.isdecimal() or not 1 <= int(choice) <= len(pdfs):
        sys.exit("Choix invalide.")
    return pdfs[int(choice) - 1]


def read_tokens(pdf: Path, keep_code: bool) -> list[Token]:
    """Ouvre le PDF et en extrait les mots, ou quitte avec un message clair."""
    try:
        doc = pymupdf.open(pdf)
    except (pymupdf.FileDataError, pymupdf.EmptyFileError):
        sys.exit(f"PDF illisible ou endommagé : {pdf}")
    with doc:
        if doc.needs_pass:
            sys.exit(f"PDF protégé par un mot de passe : {pdf}")
        tokens = extract_tokens(doc, keep_code)
    if not tokens:
        sys.exit(f"Aucun texte trouvé (PDF scanné en image ?) : {pdf}")
    return tokens


def render_txt(pdf: Path, result: dict[str, OrderedSet]) -> str:
    parts = [f"# {pdf.name}\n"]
    for cat in CATEGORIES:
        items = result[cat].items()
        parts.append(f"\n== {cat} ({len(items)}) ==")
        parts.extend(f"{term} (p. {', '.join(map(str, pages))})" for term, pages in items)
    return "\n".join(parts) + "\n"


def main():
    ap = argparse.ArgumentParser(
        prog="pdfscanner",
        description="Extrait les mots en gras, italique, majuscules et capitalisés d'un PDF.",
    )
    ap.add_argument("target", nargs="?", help="PDF ou dossier (défaut : Téléchargements)")
    ap.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT_DIR,
                    help=f"dossier d'export (défaut : {DEFAULT_OUTPUT_DIR})")
    ap.add_argument("--words", action="store_true",
                    help="gras/italique mot par mot au lieu d'expressions")
    ap.add_argument("--code", action="store_true",
                    help="scanner aussi les blocs de code (ignorés par défaut)")
    ap.add_argument("--json", action="store_true", help="exporter aussi en JSON")
    ap.add_argument("-q", "--quiet", action="store_true", help="ne pas afficher le résultat")
    args = ap.parse_args()

    target = Path(args.target).expanduser() if args.target else downloads_dir()
    pdf = pick_pdf(target) if target.is_dir() else target
    if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
        sys.exit(f"Pas un PDF : {pdf}")

    result = classify(read_tokens(pdf, args.code), args.words)

    args.output.mkdir(parents=True, exist_ok=True)
    txt = render_txt(pdf, result)
    out_txt = args.output / f"{pdf.stem}_keywords.txt"
    out_txt.write_text(txt, encoding="utf-8")
    if args.json:
        data = {cat: dict(result[cat].items()) for cat in CATEGORIES}
        (args.output / f"{pdf.stem}_keywords.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    if not args.quiet:
        print(txt)
    counts = ", ".join(f"{c}: {len(result[c])}" for c in CATEGORIES)
    print(f"→ {out_txt}  ({counts})")


if __name__ == "__main__":
    main()
