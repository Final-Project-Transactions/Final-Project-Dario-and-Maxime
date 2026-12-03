"""Tests for own_name_mask and drop_own_transfers in cleaning.py.
Made-up data only. Run from the project root:  python test_own_transfers.py
"""
import datetime as dt

import pandas as pd

from cleaning import drop_own_transfers, own_name_mask

# --- own_name_mask ---------------------------------------------------------
merchants = pd.Series([
    "Anna Maria Müller",  # middle name (UBS transfer to savings)  -> match
    "ANNA MUELLER",       # upper case, umlaut written as UE        -> match
    "Müller, Anna",       # surname first, comma                    -> match
    "Muller Anna",        # umlaut dropped, no E                    -> NO (known limit)
    "Müller, Roman",      # same surname, other person              -> no
    "Anna Bernasconi",    # same first name, other person           -> no
    "MUELLERANNA",        # not separate words                      -> no
    "XXXX XXXX XXXX 1234",  # payment to own card: stays in         -> no
    "Revolut Bank UAB",   # top-up of Revolut: stays in             -> no
    "Coop-1098 ZH",       #                                         -> no
    "Unknown",            #                                         -> no
])
expected = [True, True, True, False, False, False, False, False, False, False, False]

assert own_name_mask(merchants, "Anna Müller").tolist() == expected
assert own_name_mask(merchants, "Frau Anna Müller").tolist() == expected  # title ignored
assert own_name_mask(merchants, "müller anna").tolist() == expected       # order and case irrelevant
assert not own_name_mask(merchants, "").any()
assert not own_name_mask(merchants, None).any()
assert not own_name_mask(merchants, "Frau").any()  # only a title -> nothing

# Bank writes the name in capitals with two middle names; user types it in
# lower case, with extra spaces, or in capitals
bank = pd.Series(["ANNA MARIA LUISA MÜLLER", "Anna Maria Luisa Mueller", "MÜLLER, ANNA MARIA LUISA"])
for typed in ["anna müller", "  Anna   Müller ", "ANNA MUELLER", "Anna Luisa Müller"]:
    assert own_name_mask(bank, typed).all(), typed
assert not own_name_mask(bank, "Anna Müller-Meier").any()  # a different surname

# --- drop_own_transfers ----------------------------------------------------
clean = pd.DataFrame({
    "date": [dt.date(2026, 11, d) for d in (3, 5, 7)],
    "merchant": ["Coop-1098 ZH", "Anna Maria Müller", "Migros"],
    "amount": [12.50, 500.00, 30.10],
    "category": ["Groceries", "Other", "Groceries"],
})
report = {"rows_in_file": 6, "kept": 3, "unreadable": 1, "no_amount": 1,
          "income_or_refund": 1, "zero": 0, "future": 0}

kept, new_report, removed = drop_own_transfers(clean, report, "Anna Müller")

assert kept["merchant"].tolist() == ["Coop-1098 ZH", "Migros"]
assert list(kept.columns) == ["date", "merchant", "amount", "category"]
assert kept.index.tolist() == [0, 1]
assert removed["merchant"].tolist() == ["Anna Maria Müller"]
assert new_report["kept"] == 2 and new_report["own_transfer"] == 1
assert report["kept"] == 3  # the original report is not changed
counts = sum(v for k, v in new_report.items() if k != "rows_in_file")
assert counts == new_report["rows_in_file"]  # still adds up

# Empty name (text field left empty) -> nothing removed, report consistent
kept2, report2, removed2 = drop_own_transfers(clean, report, "")
assert len(kept2) == 3 and removed2.empty and report2["own_transfer"] == 0

print("All own-transfer tests passed.")
