"""
views/edit_sidebar.py - sidebar panel to change the MERCHANT or CATEGORY of
transactions that are ticked in the "All transactions" table (My spending).

This file is NOT a page: it is not listed in app.py, so it never shows up in
the menu. A page imports it and calls show_edit_sidebar() once per run:

    from views.edit_sidebar import show_edit_sidebar

    selected = edited[edited["select"]]           # ticked rows of the data editor
    if show_edit_sidebar(selected, df, user_id):  # True = something was saved
        st.session_state["editor_version"] += 1   # clear the ticks
        st.rerun()                                # reload with the new data

Project rules kept:
- No SQL here. Saving goes through db.update_transactions() in db.py.
- A user can only change their OWN transactions (db.py checks user_id again).
- Only merchant and category can be changed. Date and amount stay as imported.
"""

import pandas as pd
import streamlit as st

import db

# Text of the success message. It is kept in session_state because the page
# calls st.rerun() after saving, which would otherwise wipe the message.
_MSG_KEY = "edit_sidebar_msg"


def _name(merchant):
    """Merchant for display. Cash entries can have an empty merchant."""
    return merchant if merchant else "(no merchant)"


def show_edit_sidebar(selected, all_transactions, user_id):
    """Draw the edit panel in the sidebar.

    selected          rows ticked in the data editor
                      (needs the columns id, date, merchant, amount, category)
    all_transactions  ALL transactions of the user, used for "apply to all
                      transactions from this merchant" (also outside the
                      period chosen on the page)
    user_id           the logged-in user

    Returns True if something was saved (the page then resets the table and
    reruns), otherwise False.
    """
    with st.sidebar:
        st.divider()
        st.subheader("Edit transactions")

        # Message from the last save (shown once, then removed)
        if _MSG_KEY in st.session_state:
            st.success(st.session_state.pop(_MSG_KEY))

        if selected.empty:
            st.caption("Tick rows in **All transactions** (column *select*) "
                       "to change their merchant or category here.")
            return False

        # ---------- Part A: show what is selected ----------
        ids = [int(i) for i in selected["id"]]       # numpy int -> Python int
        merchants = selected["merchant"].fillna("")  # NULL in the DB -> ""
        categories = selected["category"].fillna("")

        st.write(f"**{len(ids)} selected** · CHF {selected['amount'].sum():,.2f}")
        # Small read-only table. Values are turned into text first, so dates
        # look Swiss and merchant names with * or _ aren't read as markdown.
        overview = pd.DataFrame({
            "date": pd.to_datetime(selected["date"]).dt.strftime("%d.%m.%Y"),
            "merchant": merchants.map(_name),
            "CHF": selected["amount"].map(lambda a: f"{a:,.2f}"),
            "category": categories,
        })
        st.dataframe(overview, hide_index=True, height=min(35 * len(ids) + 38, 220))

        # If all ticked rows share one merchant / one category, pre-fill it
        one_merchant = merchants.iloc[0] if merchants.nunique() == 1 else None
        one_category = categories.iloc[0] if categories.nunique() == 1 else None
        options = db.get_categories()

        # ---------- Part B: the form ----------
        # The selection is part of the keys: a widget with a key keeps its old
        # value even if `value` changes. With the selection in the key, a new
        # selection gets new widgets, filled with the new merchant/category.
        # (hash of a tuple of numbers is the same on every rerun.)
        sig = abs(hash(tuple(sorted(ids))))

        with st.form(f"edit_form_{sig}"):
            new_merchant = st.text_input(
                "Merchant",
                value=one_merchant or "",
                placeholder="(keep the current merchants)",
                help="Leave empty to keep the merchant names as they are.",
                key=f"edit_merchant_{sig}",
            )
            new_category = st.selectbox(
                "Category",
                options,
                index=options.index(one_category) if one_category in options else None,
                placeholder="(keep the current categories)",
                key=f"edit_category_{sig}",
            )

            # Only offered if all ticked rows have the same merchant and
            # there are more transactions from it than are ticked.
            apply_all = False
            if one_merchant is not None:
                same = all_transactions["merchant"].fillna("") == one_merchant
                n_same = int(same.sum())
                if n_same > len(ids):
                    apply_all = st.checkbox(
                        f"Apply to all {n_same} transactions from "
                        f"`{_name(one_merchant)}` (all months)",
                        key=f"edit_all_{sig}",
                    )

            submitted = st.form_submit_button("Save changes", type="primary")

        if not submitted:
            return False

        # ---------- Part C: work out what really changes, then save ----------
        if apply_all:
            targets = all_transactions[
                all_transactions["merchant"].fillna("") == one_merchant]
        else:
            targets = selected

        # Same clean-up as in cleaning.py: no spaces at the ends, single spaces
        new_merchant = " ".join(new_merchant.split())

        # None = "keep as it is". Only write what is actually different.
        set_merchant = None
        if new_merchant and (targets["merchant"].fillna("") != new_merchant).any():
            set_merchant = new_merchant
        set_category = None
        if new_category and (targets["category"].fillna("") != new_category).any():
            set_category = new_category

        if set_merchant is None and set_category is None:
            st.info("Nothing to change.")
            return False

        db.update_transactions(
            [int(i) for i in targets["id"]], user_id,
            merchant=set_merchant, category=set_category,
        )

        changes = []
        if set_merchant is not None:
            changes.append(f"merchant → `{set_merchant}`")
        if set_category is not None:
            changes.append(f"category → {set_category}")
        st.session_state[_MSG_KEY] = (
            f"Updated {len(targets)} transaction(s): " + ", ".join(changes) + "."
        )
        return True
