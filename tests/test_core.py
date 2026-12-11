"""Quick checks of SMILES extraction. Run: python tests/test_core.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from smiles_core import find_smiles, render_png, properties_line, looks_like_smiles  # noqa: E402

TOFA = "C[C@@H]1CCN(C(=O)CC#N)C[C@@H]1N(C)c1ncnc2[nH]ccc12"
CASES = [
    ("CC(=O)Oc1ccccc1C(=O)O", ["CC(=O)Oc1ccccc1C(=O)O"]),
    ("  'CC(=O)Oc1ccccc1C(=O)O'\r\n", ["CC(=O)Oc1ccccc1C(=O)O"]),
    ("Tofacitinib: C[C@@H]1CCN(C[C@@H]1N(C)c1ncnc2[nH]ccc12)C(=O)CC#N.", [TOFA]),
    ("SMILES\tCCO\r\nNAME\tethanol", ["CCO"]),
    ("(CC(=O)O),", ["CC(=O)O"]),
    ("smiles:CCN(CC)CC", ["CCN(CC)CC"]),
    ("CCO |$;;$|", ["CCO"]),
    ("CC(C)(C)OC(=O)N1CCC(CC1)Nc1nc2ccc\ncc2c(=O)n1C",
     ["Cn1c(NC2CCN(C(=O)OC(C)(C)C)CC2)nc2ccccc2c1=O"]),
    ("CC(=O)Nc1ccc(O)cc1, CC(C)Cc1ccc(cc1)C(C)C(=O)O",
     ["CC(=O)Nc1ccc(O)cc1", "CC(C)Cc1ccc(C(C)C(=O)O)cc1"]),
    ("the CO and NO levels were high", []),
    ("c1ccccc", []),
    ("C(C)(C)(C)(C)C", []),
]

fails = 0
for text, want in CASES:
    got = [f.canonical for f in find_smiles(text).found]
    if got != want:
        fails += 1
        print(f"FAIL {text!r}: got {got}, want {want}")
assert "unclosed ring" in find_smiles("c1ccccc").error
assert looks_like_smiles("CC(=O)O") and not looks_like_smiles("Aspirin")
r = find_smiles(TOFA)
assert render_png([r.found[0].mol])[:4] == b"\x89PNG"
assert properties_line(r.found[0].mol).startswith("C16H20N6O")
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
