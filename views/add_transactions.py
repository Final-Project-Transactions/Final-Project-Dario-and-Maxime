import datetime as dt  # -> Ein Werkzeug für Datum und Zeit

import pandas as pd
import streamlit as st

import db  # Maximes Datenbank
from categorize import categorize  # Von der Datei categorize, nimm die Funktion categorize heraus
from cleaning import clean_bank_csv, drop_own_transfers, guess_expenses_negative, read_bank_csv  # Maximes Data Cleaning

user_id = st.session_state["user_id"]  # Notizzettel
st.title("Add transactions")

tab_cash, tab_csv = st.tabs(["Cash expense", "Bank CSV"])  # Der obere Teil Cash oder Bankspesen in CSV

# ---------- Teil A: Eine Barausgabe erfassen ----------
with tab_cash:
    with st.form("cash", clear_on_submit=True):  # Das with sagt alles darunter gehört hinein, clear hier wenn man es abschickt
        date = st.date_input("Date", value=dt.date.today())  # -> daüfr da wenn man es eintippt nimmt es das heutige Datum
        merchant = st.text_input("Where? (e.g. Baeckerei)")  # -> Textfeld welches man eintippen kann. Das where einfach als Hinweis
        amount = st.number_input("Amount (CHF)", min_value=0.0, step=0.05)  # -> kleinster wert bei 0 und immer 5Rp schritte
        category = st.selectbox("Category", db.get_categories())  # -> Kategorien der Datenbank.
        if st.form_submit_button("Add"):
            if amount <= 0:
                st.error("Please enter an amount above 0.")
            else:
                db.add_transaction(user_id, date, merchant, amount, category, source="cash")
                st.success(f"Saved: CHF {amount:.2f} for {category}.")  # -> 2f heisst 2 Stellen nach dem Komma in diesem Fall

# ---------- Teil B: Bank-CSV hochladen ----------
with tab_csv:  # -> Alles innerhalb
    uploaded = st.file_uploader("Bank export (CSV)", type="csv")  # -> Ein Feld zum hochladen und nur CSV Files
    if uploaded is not None:
        sep = st.radio("Separator", [";", ","], horizontal=True)  # Runde Knöpfe und nur eine kann man auswählen kann und sind horizontal-> nebeneinander
        try:
            raw, skipped_lines = read_bank_csv(uploaded, sep)  # Maximes Funktion in cleaning.py
        except Exception:
            st.error("Couldn't read this file. Try the other separator.")
            st.stop()
        if skipped_lines:
            st.caption(f"Skipped {skipped_lines} info lines at the top of the file.")
        st.write("Preview of your file:")  # -> Vorschau einer Datei
        st.dataframe(raw.head(), hide_index=True)  # -> Beim Preview nur die ersten 5 Zeilen sollen gezeigt werden und der index soll nicht gezeigt werden

        # Jede Bank benennt die Spalten anders: der Nutzer ordnet sie zu
        cols = raw.columns.tolist()  # Raw colums Spaltenüberschriften soll daraus eine nomale Liste gemacht werden
        c1, c2, c3 = st.columns(3)  # Webseite soll 3 Spalten nebeneinander
        col_date = c1.selectbox("Date column", cols)
        col_merchant = c2.selectbox("Merchant column", cols)
        col_amount = c3.selectbox("Amount column", cols)  # Selectbox-> für dropdowns

        # Data Cleaning von Maxime (the logic is in cleaning.py)
        if len({col_date, col_merchant, col_amount}) < 3:
            st.warning("Please choose three different columns.")
            st.stop()

        # Most banks write expenses as negative numbers. We guess from the
        # file, and the user can correct it.
        guessed = guess_expenses_negative(raw, col_amount)
        sign = st.radio(
            "In your file, expenses are ...",
            ["negative numbers (e.g. -12.50)", "positive numbers (e.g. 12.50)"],
            index=0 if guessed else 1, horizontal=True,
        )
        # Optional: transfers to your own savings account have your name as
        # merchant. That money is saved, not spent. The name is not stored.
        own_name = ""  # empty name = nothing is left out
        if st.checkbox("Leave out transfers to my own accounts (e.g. to savings)"):
            own_name = st.text_input(
                "Type your name to filter out account transactions",
                placeholder="e.g. Anna Müller",
                help="Rows where this name is the merchant are left out. Upper/lower "
                     "case and middle names don't matter: 'anna müller' also finds "
                     "'ANNA MARIA MÜLLER'. Not saved.",
            )
        df, report = clean_bank_csv(
            raw, col_date, col_merchant, col_amount,
            expenses_negative=sign.startswith("negative"),
        )
        df, report, removed = drop_own_transfers(df, report, own_name)

        # Tell the user which rows were left out and why
        skipped = []
        if report["unreadable"]:
            skipped.append(f"{report['unreadable']} without a readable date")
        if report["no_amount"]:
            skipped.append(f"{report['no_amount']} with no amount in this column (e.g. income)")
        if report["income_or_refund"]:
            skipped.append(f"{report['income_or_refund']} income or refunds")
        if report["zero"]:
            skipped.append(f"{report['zero']} with amount 0")
        if report["future"]:
            skipped.append(f"{report['future']} with a date in the future")
        if report["own_transfer"]:
            skipped.append(f"{report['own_transfer']} transfers to your own accounts")
        if skipped:
            st.caption(f"{report['rows_in_file']} rows in the file. Left out: " + ", ".join(skipped) + ".")
        if not removed.empty:
            with st.expander(f"Show the {len(removed)} transfers to your own accounts"):
                st.dataframe(removed, hide_index=True)

        if df.empty:
            st.error("No expenses found. Check the column choice and the setting above.")
            st.stop()

        st.write("Check the categories and correct them if needed. "
                 "Untick rows that are not spending, e.g. transfers to your own accounts:")
        df.insert(0, "import", True)  # checkbox column: ticked = import this row
        edited = st.data_editor(
            df, hide_index=True,
            column_config={"category": st.column_config.SelectboxColumn(
                "category", options=db.get_categories(), required=True)},
            disabled=["date", "merchant", "amount"],
        )
        chosen = edited[edited["import"]].drop(columns="import")
        if st.button(f"Import {len(chosen)} transactions", disabled=chosen.empty):
            n = db.add_transactions_bulk(user_id, chosen, source="bank")
            st.success(f"{n} transactions saved.")

# Nur als Titel als Platzhalter. Der rest kommt wie später-> Dient dazu, dass wir wissen dass das Login funktioniert
# -> Hier definiert man die Anfang der Webseite
