"""
summary_stats.py - summary statistics of the generated (fake) users.

Lives in the subfolder sum_stats_users/ of the project. Run it from the project
folder, with the venv active:
    python sum_stats_users/summary_stats.py                    # reads the live data from Neon
    python sum_stats_users/summary_stats.py --from-generator   # rebuilds the same data with
                                                               # generate_data.py, no database
(It finds generate_data.py and .streamlit/secrets.toml one folder up, so it also
works when started from inside sum_stats_users/.)

It writes to the folder sum_stats_users/summary_output/:
    report.html       all tables + 2 figures on one page (open it in a browser)
    A_overall.csv     overall distribution of spending per user and month
    B_household.csv   by household type
    B_persona.csv     by persona (only if the personas could be matched)
    C_categories.csv  category shares by household type, next to BFS HABE 2022
    D_social.csv      friendships and groups
    D_groups.csv      group sizes

What is analysed:
  - only the 150 fake users from generate_data.py (all inserted in ONE database
    transaction, so they share the same created_at as the "demo" user). Real test
    accounts and later sign-ups are left out.
  - only the simulation period START-END (Nov 2025 - Oct 2026). Later test entries
    (e.g. the demo transaction in Nov 2026) are left out.
  - the unit is the USER: total spending / number of months = CHF per user per month.

Like generate_data.py, this is a script for the report, not part of the app, so it
has its own SQL instead of going through db.py. It only reads, it never writes.
"""

import argparse
import random
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px

# This script lives in a subfolder (sum_stats_users/). The project root is one
# level up: that is where generate_data.py and .streamlit/secrets.toml are.
HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
sys.path.insert(0, str(PROJECT_ROOT))     # so that "import generate_data" works

import generate_data as gd

START, END = gd.START, gd.END
N_MONTHS = len(list(gd.months(START, END)))          # 12
OUT = HERE / "summary_output"                        # output next to this script
SECRETS = PROJECT_ROOT / ".streamlit" / "secrets.toml"

# Fixed colour per category: same colour in every chart (as planned for the app).
CATEGORIES = ["Housing", "Health", "Groceries", "Restaurants", "Transport",
              "Leisure", "Clothing", "Communication", "Other"]
COLORS = dict(zip(CATEGORIES, px.colors.qualitative.Safe))

# BFS HABE 2022, mean per household (2.08 persons), CHF/month, table T1,
# mapped to our categories exactly as in the docstring of generate_data.py.
# Health includes the basic insurance premiums (660), because the generator
# books premiums under Health. Without this the comparison would not be fair.
HABE_2022 = {
    "Groceries": 629 + 92,          # food & non-alcoholic drinks + alcohol & tobacco
    "Restaurants": 540,
    "Clothing": 172,
    "Housing": 1374,
    "Other": 207 + 307,             # household goods + other goods & services
    "Health": 221 + 660,            # out of pocket + basic insurance premiums
    "Transport": 761,
    "Communication": 163,
    "Leisure": 484,
}


# ----------------------------------------------------------------------
# 1. Loading the data
#    Both loaders return the same 4 DataFrames:
#      users       [user_id, username, household_type, persona]
#      monthly     [user_id, month, category, total, n_tx]
#      friendships [user_id, friend_id, status]
#      groups      [group, user_id]
# ----------------------------------------------------------------------
def load_from_db():
    from sqlalchemy import create_engine, text

    engine = create_engine(gd.read_db_url(SECRETS))
    with engine.connect() as con:
        users = pd.read_sql(text("""
            SELECT id AS user_id, username, household_type
            FROM users
            WHERE created_at = (SELECT created_at FROM users WHERE username = 'demo')
        """), con)
        params = {"ids": users["user_id"].tolist(), "start": START, "end": END}

        monthly = pd.read_sql(text("""
            SELECT user_id, date_trunc('month', date)::date AS month, category,
                   SUM(amount)::float AS total, COUNT(*) AS n_tx
            FROM transactions
            WHERE user_id = ANY(:ids) AND date BETWEEN :start AND :end
            GROUP BY 1, 2, 3
        """), con, params=params)

        friendships = pd.read_sql(text("""
            SELECT user_id, friend_id, status
            FROM friendships
            WHERE user_id = ANY(:ids) AND friend_id = ANY(:ids)
        """), con, params=params)

        groups = pd.read_sql(text("""
            SELECT g.name AS "group", gm.user_id
            FROM group_members gm JOIN user_groups g ON g.id = gm.group_id
            WHERE gm.user_id = ANY(:ids)
        """), con, params=params)

    users["persona"] = match_personas(users["username"])
    return users, monthly, friendships, groups


def match_personas(usernames):
    """The database only stores household_type ('single' = young professional OR
    commuter). generate_data.make_users() is deterministic with the same seed and
    runs before any transaction is drawn, so it gives back the same
    username -> persona mapping. Used only if ALL usernames match."""
    generated = gd.make_users(random.Random(gd.SEED), len(usernames))
    mapping = {u["username"]: u["persona"] for u in generated}
    if set(usernames) != set(mapping):
        print("WARNING: usernames do not match the generator -> no persona table.")
        return pd.Series([None] * len(usernames), index=usernames.index)
    return usernames.map(mapping)


def load_from_generator(n_users=150):
    """Same steps and order as generate_data.main() -> same data as in Neon."""
    rng = random.Random(gd.SEED)
    users_raw = gd.make_users(rng, n_users)
    tx = pd.DataFrame([{"user_id": i, **t}
                       for i, u in enumerate(users_raw)
                       for t in gd.make_transactions(rng, u)])
    friendships = gd.make_friendships(rng, users_raw)
    groups = gd.make_groups(rng, users_raw)

    users = pd.DataFrame([{"user_id": i, "username": u["username"],
                           "household_type": u["household_type"], "persona": u["persona"]}
                          for i, u in enumerate(users_raw)])
    tx["month"] = pd.to_datetime(tx["date"]).dt.to_period("M").dt.to_timestamp()
    monthly = (tx.groupby(["user_id", "month", "category"])["amount"]
                 .agg(total="sum", n_tx="count").reset_index())
    friendships = pd.DataFrame(friendships, columns=["user_id", "friend_id", "status"])
    groups = pd.DataFrame([{"group": name, "user_id": m}
                           for name, _, members in groups for m in sorted(set(members))])
    return users, monthly, friendships, groups


# ----------------------------------------------------------------------
# 2. One row per user: CHF per month
# ----------------------------------------------------------------------
def per_user_table(users, monthly):
    totals = monthly.groupby("user_id")["total"].sum() / N_MONTHS
    per_user = users.set_index("user_id").join(totals.rename("chf_month"))
    per_user["chf_month"] = per_user["chf_month"].fillna(0)   # users without spending
    return per_user.reset_index()


# ----------------------------------------------------------------------
# 3. The tables
# ----------------------------------------------------------------------
def q(p):
    """Quantile function with a readable name, for .agg()."""
    f = lambda x: x.quantile(p)
    f.__name__ = f"p{int(p * 100)}"
    return f


STATS = ["count", "mean", "median", "std", q(.10), q(.25), q(.75), q(.90), "min", "max"]


def table_overall(per_user):
    s = per_user["chf_month"]
    t = s.agg(STATS).to_frame("All users").T
    t["mean - median"] = t["mean"] - t["median"]
    t["skew"] = s.skew()
    return t


def table_by(per_user, column):
    t = per_user.groupby(column)["chf_month"].agg(STATS)
    t["share of users %"] = 100 * t["count"] / t["count"].sum()
    return t.sort_values("median")


def table_categories(users, monthly, type_order):
    df = monthly.merge(users[["user_id", "household_type"]], on="user_id")
    by_type = df.pivot_table(index="category", columns="household_type",
                             values="total", aggfunc="sum")
    shares = 100 * by_type / by_type.sum()
    shares = shares[type_order]
    shares["All users"] = 100 * df.groupby("category")["total"].sum() / df["total"].sum()
    habe = pd.Series(HABE_2022)
    shares["HABE 2022"] = 100 * habe / habe.sum()
    shares["All users - HABE (pp)"] = shares["All users"] - shares["HABE 2022"]
    # mean CHF per user and month, so readers also see levels, not only shares
    n_users = users["user_id"].nunique()
    shares["All users CHF/month"] = df.groupby("category")["total"].sum() / n_users / N_MONTHS
    return shares.loc[[c for c in CATEGORIES if c in shares.index]]


def table_social(users, friendships, groups):
    acc = friendships[friendships["status"] == "accepted"]
    # every friendship is stored once -> count it for both people
    ends = pd.concat([acc["user_id"], acc["friend_id"]])
    degree = ends.value_counts().reindex(users["user_id"], fill_value=0)
    social = pd.DataFrame({"value": {
        "users": len(users),
        "friendships (all)": len(friendships),
        "  accepted": len(acc),
        "  pending": int((friendships["status"] == "pending").sum()),
        "pending share %": 100 * (friendships["status"] == "pending").mean(),
        "friends per user: mean": degree.mean(),
        "friends per user: median": degree.median(),
        "friends per user: max": degree.max(),
        "users without friends": int((degree == 0).sum()),
        "groups": groups["group"].nunique(),
    }})
    group_sizes = groups.groupby("group")["user_id"].nunique().rename("members").to_frame()
    return social, group_sizes, degree


# ----------------------------------------------------------------------
# 4. The two figures
# ----------------------------------------------------------------------
def figure_box(per_user, type_order):
    fig = px.box(per_user, x="household_type", y="chf_month", points="all",
                 category_orders={"household_type": type_order},
                 hover_data=["username"],
                 labels={"household_type": "Household type",
                         "chf_month": "CHF per month"},
                 title="Spending per user and month by household type "
                       "(box = median and quartiles, dashed line = mean)")
    fig.update_traces(boxmean=True, jitter=0.4, marker_size=4)
    fig.update_layout(template="plotly_white", yaxis_tickformat=",",
                      separators=".'")          # Swiss style: 14'000
    return fig


def figure_shares(cat_table, type_order):
    cols = type_order + ["All users", "HABE 2022"]
    long = (cat_table[cols].reset_index()
            .melt(id_vars="category", var_name="group", value_name="share"))
    fig = px.bar(long, x="group", y="share", color="category",
                 category_orders={"category": CATEGORIES, "group": cols},
                 color_discrete_map=COLORS,
                 labels={"group": "", "share": "Share of spending (%)", "category": "Category"},
                 title="Spending by category (share of total), compared with BFS HABE 2022")
    fig.update_traces(texttemplate="%{y:.0f}", textposition="inside", textangle=0)
    fig.update_layout(template="plotly_white", barmode="stack", yaxis_range=[0, 100],
                      uniformtext_minsize=10, uniformtext_mode="hide",  # no labels in tiny segments
                      legend_traceorder="reversed")                     # legend in stack order
    return fig


# ----------------------------------------------------------------------
# Output
# ----------------------------------------------------------------------
def chf(x):
    """1234.5 -> 1'235 (Swiss thousands separator)."""
    return f"{x:,.0f}".replace(",", "'")


def fmt_stats(t):
    """Format a statistics table for the report: CHF without decimals, the rest readable."""
    out = t.copy().astype(object)
    for col in t.columns:
        if col == "count":
            out[col] = t[col].map(lambda v: f"{v:.0f}")
        elif col == "skew":
            out[col] = t[col].map(lambda v: f"{v:.2f}")
        elif col.endswith("%"):
            out[col] = t[col].map(lambda v: f"{v:.0f}")
        else:
            out[col] = t[col].map(chf)
    return out


def fmt_social(t):
    return t["value"].map(lambda v: f"{v:.1f}" if isinstance(v, float) and v % 1 else f"{v:.0f}") \
            .to_frame("value")


def write_report(sections, figures, n_tx, source):
    css = """
      body {font-family: system-ui, sans-serif; max-width: 1100px; margin: 2em auto; color: #222}
      table {border-collapse: collapse; margin: .5em 0 1.5em; font-size: 14px}
      th, td {padding: 4px 10px; border-bottom: 1px solid #ddd; text-align: right}
      th:first-child, td:first-child {text-align: left}
      thead th {border-bottom: 2px solid #333}
      .note {color: #555; font-size: 13px}
    """
    html = [f"<html><head><meta charset='utf-8'><title>Summary statistics</title>"
            f"<style>{css}</style></head><body>",
            "<h1>Summary statistics of the generated users</h1>",
            f"<p class='note'>Simulated data from generate_data.py (seed {gd.SEED}), "
            f"{START:%d.%m.%Y} - {END:%d.%m.%Y} ({N_MONTHS} months), "
            f"{n_tx:,} transactions, source: {source}. "
            "Unit: total spending per user divided by the number of months (CHF). "
            "Budgets are anchored to published means (BFS HABE 2022, Zurich rents 2026, "
            "health premiums 2026, ZVV/SBB prices); the spread between users is our own "
            "assumption. The ~3 % 'big spenders' (x2.5) were added on purpose, so "
            "mean &gt; median is a design choice, not a finding.</p>"]
    for title, table, note in sections:
        html.append(f"<h2>{title}</h2>")
        if note:
            html.append(f"<p class='note'>{note}</p>")
        html.append(table.to_html(border=0, index_names=False))
    for i, fig in enumerate(figures):
        # the first figure embeds plotly.js (works offline), the second reuses it
        html.append(fig.to_html(full_html=False, include_plotlyjs=(i == 0)))
    html.append("</body></html>")
    (OUT / "report.html").write_text("\n".join(html), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Summary statistics of the fake users.")
    parser.add_argument("--from-generator", action="store_true",
                        help="rebuild the data with generate_data.py instead of reading Neon")
    args = parser.parse_args()

    if args.from_generator:
        users, monthly, friendships, groups = load_from_generator()
        source = "rebuilt with generate_data.py (not read from the database)"
    else:
        users, monthly, friendships, groups = load_from_db()
        source = "Neon database"

    n_tx = int(monthly["n_tx"].sum())
    print(f"Users: {len(users)}   transactions: {n_tx:,}   "
          f"(expected: 150 users, ~94,500 transactions)")
    if len(users) != 150:
        print("WARNING: not 150 users - check the created_at filter in load_from_db().")

    per_user = per_user_table(users, monthly)
    type_order = (per_user.groupby("household_type")["chf_month"].median()
                  .sort_values().index.tolist())

    t_a = table_overall(per_user)
    t_b = table_by(per_user, "household_type")
    t_p = table_by(per_user, "persona") if per_user["persona"].notna().all() else None
    t_c = table_categories(users, monthly, type_order)
    t_d, t_groups, _ = table_social(users, friendships, groups)

    # ---- CSV files (rounded numbers, not formatted) ----------------------
    OUT.mkdir(exist_ok=True)
    t_a.round(2).to_csv(OUT / "A_overall.csv")
    t_b.round(2).to_csv(OUT / "B_household.csv")
    if t_p is not None:
        t_p.round(2).to_csv(OUT / "B_persona.csv")
    t_c.round(2).to_csv(OUT / "C_categories.csv")
    t_d.to_csv(OUT / "D_social.csv")
    t_groups.to_csv(OUT / "D_groups.csv")

    # ---- console ---------------------------------------------------------
    with pd.option_context("display.width", 200, "display.max_columns", 20,
                           "display.float_format", "{:,.1f}".format):
        print("\nA  Overall (CHF per user and month)\n", t_a)
        print("\nB  By household type\n", t_b)
        if t_p is not None:
            print("\nB2 By persona\n", t_p)
        print("\nC  Category shares (%)\n", t_c)
        print("\nD  Social\n", t_d, "\n", t_groups)

    # ---- HTML report -----------------------------------------------------
    sections = [
        ("A. Overall distribution (CHF per user and month)", fmt_stats(t_a), ""),
        ("B. By household type", fmt_stats(t_b),
         "'single' = young professionals and commuters. Sorted by median."),
    ]
    if t_p is not None:
        sections.append(("B2. By persona", fmt_stats(t_p),
                         "Personas matched from generate_data.py (same seed)."))
    c_fmt = t_c.copy()
    c_fmt = c_fmt.astype(object)
    for col in t_c.columns:
        c_fmt[col] = t_c[col].map(chf if col.endswith("CHF/month") else
                                  (lambda v: f"{v:+.1f}") if col.endswith("(pp)") else
                                  (lambda v: f"{v:.1f}"))
    sections += [
        ("C. Spending by category (% of total)", c_fmt,
         "Columns = share of each category in the total spending of that group (pooled). "
         "HABE 2022 = BFS mean household (2.08 persons), mapped to our categories, with the "
         "basic health insurance premiums (CHF 660) added to Health because the generator "
         "books them there. Compare shares, not CHF: HABE is per household of 2.08 persons."),
        ("D. Social layer", fmt_social(t_d),
         "Friendships between the fake users only. Each friendship counts for both people."),
        ("Group sizes", t_groups,
         "Members among the fake users. Groups were changed in the app after the generator run, "
         "so the live numbers can differ from the generator's."),
    ]
    figures = [figure_box(per_user, type_order), figure_shares(t_c, type_order)]
    write_report(sections, figures, n_tx, source)
    print(f"\nSaved: {OUT / 'report.html'} and the CSV files in {OUT}/")


if __name__ == "__main__":
    main()
