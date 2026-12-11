"""
smiles_core.py - platform-independent part of SmilesPopup.

  find_smiles(text)      -> ExtractResult (molecules found in messy selected text)
  render_png(mols, ...)  -> PNG bytes (single structure or grid)
  properties_line(mol)   -> short "formula · MW · cLogP · ..." string
  looks_like_smiles(t)   -> stricter test used by clipboard-watch mode
"""
import re
from dataclasses import dataclass, field

import logging
from rdkit import Chem, RDLogger, rdBase
from rdkit.Chem import Descriptors, Crippen, rdMolDescriptors, rdDepictor, Draw
from rdkit.Chem.Draw import rdMolDraw2D

# Route RDKit parse errors into Python logging so we can show them to the user
RDLogger.DisableLog("rdApp.*")
RDLogger.EnableLog("rdApp.error")
rdBase.LogToPythonLogger()


class _LastError(logging.Handler):
    msgs = []

    def emit(self, record):
        _LastError.msgs.append(record.getMessage().strip())


_rdlog = logging.getLogger("rdkit")
_rdlog.handlers = [_LastError()]
_rdlog.propagate = False
_rdlog.setLevel(logging.ERROR)
rdDepictor.SetPreferCoordGen(True)

MAX_GRID = 12

# Characters that can appear in a SMILES string
_SMILES_CHARS = re.compile(r"^[A-Za-z0-9@+\-\[\]()\\/=#$%.:*~]+$")
# Separators commonly found around SMILES in documents, spreadsheets, emails
_SPLIT = re.compile(r"[\s,;|\"'`“”‘’<>{}]+")
# Characters that only show up in SMILES (not in ordinary words)
_SMILES_PUNCT = re.compile(r"[()\[\]=#@+\\/%0-9]")


@dataclass
class Found:
    smiles_in: str          # the token as it appeared
    mol: Chem.Mol
    canonical: str


@dataclass
class ExtractResult:
    found: list = field(default_factory=list)   # list[Found]
    error: str = ""                              # message when nothing usable was found


def _variants(tok):
    """Yield cleaned-up versions of a token to try, most literal first."""
    seen = set()

    def emit(t):
        if t and t not in seen:
            seen.add(t)
            return True
        return False

    t = tok.strip()
    if emit(t):
        yield t
    # trailing sentence punctuation
    t2 = t.rstrip(".,;:!?")
    if emit(t2):
        yield t2
    # unbalanced wrapping parentheses/brackets, e.g. "(CCO)" or "CCO)"
    for t3 in (t2,):
        while t3 and t3[0] in "([" and t3.count("(") + t3.count("[") > t3.count(")") + t3.count("]"):
            t3 = t3[1:]
        while t3 and t3[-1] in ")]" and t3.count(")") + t3.count("]") > t3.count("(") + t3.count("["):
            t3 = t3[:-1]
        if t3 and t3[0] == "(" and t3[-1] == ")":
            t3 = t3[1:-1]
        if emit(t3):
            yield t3
    # "SMILES:CCO" / "smiles=CCO" style prefixes
    m = re.match(r"^(?:smiles|smi|SMILES|SMI)[:=](.+)$", t2)
    if m and emit(m.group(1)):
        yield m.group(1)


def _parse(s):
    """Return (mol, error_message). mol is None on failure."""
    if not s or not _SMILES_CHARS.match(s):
        return None, ""
    _LastError.msgs.clear()
    mol = Chem.MolFromSmiles(s, sanitize=False)
    if mol is None or mol.GetNumAtoms() == 0:
        # only report parse errors for tokens that clearly look like SMILES
        if _SMILES_PUNCT.search(s) and _LastError.msgs:
            msg = next((m for m in _LastError.msgs if "SMILES Parse Error" in m and "Failed parsing" not in m),
                       _LastError.msgs[0])
            msg = re.sub(r"^\[[0-9:]+\]\s*", "", msg)
            return None, msg.replace("SMILES Parse Error: ", "")
        return None, ""
    try:
        Chem.SanitizeMol(mol)
    except Exception as e:  # valence errors, kekulization failures ...
        return None, str(e).strip()
    return mol, ""


def _is_plausible(tok, mol):
    """Filter out ordinary words that happen to be valid SMILES (e.g. 'CO', 'SCN', 'NO')."""
    if _SMILES_PUNCT.search(tok) or not tok.isalpha():
        return True
    # pure letters, e.g. 'CCOCC', 'ClCCl': accept when long enough not to be a word/acronym
    return mol.GetNumHeavyAtoms() >= 4


def find_smiles(text):
    """Find all SMILES in a piece of selected text."""
    res = ExtractResult()
    if not text or not text.strip():
        res.error = "Nothing selected and the clipboard has no text."
        return res
    text = text.strip()
    # CXSMILES extension block: "CCO |$;;$|" -> drop the |...| part
    text = re.sub(r"\s\|[^|]*\|", " ", text)

    tokens = [t for t in _SPLIT.split(text) if t]
    found, seen, errors = [], set(), []
    for tok in tokens:
        first_err = None
        for v in _variants(tok):
            mol, err = _parse(v)
            if mol is not None:
                can = Chem.MolToSmiles(mol)
                if can not in seen:
                    seen.add(can)
                    found.append(Found(v, mol, can))
                first_err = None
                break
            if err:
                first_err = (v, err)
        if first_err:
            errors.append(first_err)

    # When several candidates were found, drop word-like ones ("CO", "C" ...)
    # Ordinary words that happen to be valid SMILES ('CO', 'NO', 'SCN') are dropped unless
    # they were the only thing selected.
    if len(tokens) > 1:
        strong = [f for f in found if _is_plausible(f.smiles_in, f.mol)]
        found = strong or [f for f in found if f.mol.GetNumHeavyAtoms() >= 3]

    # Nothing parsed: maybe a long SMILES wrapped over several lines (PDFs, emails)
    if not found and "\n" in text:
        joined = re.sub(r"\s+", "", text)
        for v in _variants(joined):
            mol, err = _parse(v)
            if mol is not None:
                found.append(Found(v, mol, Chem.MolToSmiles(mol)))
                break
            if err and not errors:
                errors.append((v, err))

    res.found = found[:MAX_GRID]
    if not found:
        if errors:
            tok, err = errors[0]
            short = tok if len(tok) <= 60 else tok[:57] + "..."
            res.error = f"Looks like SMILES but RDKit rejects it:\n{short}\n{err}"
        else:
            short = text if len(text) <= 60 else text[:57] + "..."
            res.error = f"No valid SMILES found in:\n{short}"
    return res


def looks_like_smiles(text):
    """Strict check for clipboard-watch mode: the whole clipboard is one plausible SMILES."""
    if not text:
        return False
    t = text.strip()
    if len(t) < 5 or len(t) > 2000 or any(c.isspace() for c in t):
        return False
    mol, _ = _parse(t)
    return mol is not None and _is_plausible(t, mol) and mol.GetNumHeavyAtoms() >= 3


def _prep(mol):
    m = Chem.Mol(mol)
    try:
        rdDepictor.Compute2DCoords(m)
    except Exception:
        pass
    try:
        from rdkit.Chem import rdCIPLabeler
        rdCIPLabeler.AssignCIPLabels(m)
    except Exception:
        pass
    return m


def _single_size(mol, scale):
    n = mol.GetNumHeavyAtoms()
    if n <= 15:
        w, h = 340, 260
    elif n <= 40:
        w, h = 440, 330
    elif n <= 80:
        w, h = 560, 420
    else:
        w, h = 700, 520
    return int(w * scale), int(h * scale)


def render_png(mols, scale=1.0, legends=None):
    """Render one molecule, or a grid of several, to PNG bytes."""
    mols = [_prep(m) for m in mols]
    if len(mols) == 1:
        w, h = _single_size(mols[0], scale)
        d = rdMolDraw2D.MolDraw2DCairo(w, h)
        o = d.drawOptions()
        o.addStereoAnnotation = True
        o.bondLineWidth = max(1, round(2 * scale))
        o.fixedFontSize = -1
        o.minFontSize = int(11 * scale)
        o.padding = 0.06
        rdMolDraw2D.PrepareAndDrawMolecule(d, mols[0])
        d.FinishDrawing()
        return d.GetDrawingText()
    per_row = 3 if len(mols) > 4 else 2
    sub = (int(260 * scale), int(210 * scale))
    o = rdMolDraw2D.MolDrawOptions()
    o.addStereoAnnotation = True
    o.bondLineWidth = max(1, round(2 * scale))
    o.legendFontSize = int(14 * scale)
    o.minFontSize = int(10 * scale)
    img = Draw.MolsToGridImage(mols, molsPerRow=per_row, subImgSize=sub,
                               legends=legends or [str(i + 1) for i in range(len(mols))],
                               drawOptions=o, returnPNG=True)
    return img


def properties_line(mol):
    formula = rdMolDescriptors.CalcMolFormula(mol)
    mw = Descriptors.MolWt(mol)
    clogp = Crippen.MolLogP(mol)
    tpsa = rdMolDescriptors.CalcTPSA(mol)
    hbd = rdMolDescriptors.CalcNumHBD(mol)
    hba = rdMolDescriptors.CalcNumHBA(mol)
    return (f"{formula}   MW {mw:.1f}   cLogP {clogp:.2f}   TPSA {tpsa:.0f}   "
            f"HBD {hbd}  HBA {hba}   HA {mol.GetNumHeavyAtoms()}")


def mol_block(mol):
    return Chem.MolToMolBlock(_prep(mol))
