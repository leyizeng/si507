"""Streamlit interface for JD Fulfillment Explorer.

    streamlit run app.py

Home page: an order lookup and one headline number per interaction mode, each
with a magnifier button that opens that mode's page. All numbers come from
jdfx.dashboard and jdfx.analysis; this file only lays them out.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from jdfx import analysis, dashboard
from jdfx.index import OrderStore
from jdfx.loader import load_orders

FIRST_DAY, LAST_DAY = date(2018, 3, 1), date(2018, 3, 31)
PAGES = ("Home", "Overdue orders", "Stage bottlenecks", "Order value")

st.set_page_config(page_title="JD Fulfillment Explorer", layout="wide")


# ---- data, loaded once per server ---------------------------------------------

@st.cache_resource(show_spinner="Loading 486,928 orders and building indexes ...")
def get_store() -> OrderStore:
    return OrderStore(load_orders())


@st.cache_resource(show_spinner="Computing headline numbers ...")
def get_headline(_store: OrderStore) -> dict:
    return dashboard.headline(_store)


@st.cache_resource(show_spinner="Ranking warehouses ...")
def get_stage_table(_store: OrderStore, region, min_n: int) -> list:
    orders = analysis.filter_region(_store.by_id.values(), region)
    return analysis.warehouse_stage_table(orders, min_n)


@st.cache_resource(show_spinner="Attributing overdue orders ...")
def get_attribution(_store: OrderStore, region) -> dict:
    orders = analysis.filter_region(_store.by_id.values(), region)
    return {"att": analysis.attribute_overdue(orders), "bench": analysis.network_stage_p50(orders)}


@st.cache_resource(show_spinner="Comparing value bins ...")
def get_value(_store: OrderStore, bins: int) -> dict:
    return analysis.value_vs_delivery(_store.by_id.values(), bins)


def go(page: str) -> None:
    st.session_state.page = page


def pct(x) -> str:
    return "n/a" if x is None else f"{x:.1%}"


REGION_LABELS = {"All shipping": None, "Same region": "same", "Cross region": "cross"}


# ---- pages ------------------------------------------------------------------------

def home(store: OrderStore) -> None:
    st.title("JD Fulfillment Explorer")
    st.caption("JD.com orders delivered by JD Logistics, March 2018 · late = arrived after "
               "JD's own promise deadline")

    query = st.text_input("🔍 Look up an order by ID", placeholder="e.g. fea09b4ee6")
    if query:
        show_order(store, query.strip())

    # Home shows one number per mode in plain words; method notes live on the detail pages.
    h = get_headline(store)
    top_stage = max(h["largest_excess_share"], key=h["largest_excess_share"].get)
    cols = st.columns(3)
    with cols[0]:
        st.metric("Late deliveries", pct(h["overdue_rate"]))
        st.caption(f"{pct(h['peak_overdue_rate'])} on peak days")
        st.button("🔍 Explore overdue orders", on_click=go, args=("Overdue orders",))
    with cols[1]:
        st.metric("Biggest delay stage", top_stage.replace("_", " ").capitalize())
        st.caption(f"in {pct(h['largest_excess_share'][top_stage])} of late orders")
        st.button("🔍 Explore stage bottlenecks", on_click=go, args=("Stage bottlenecks",))
    with cols[2]:
        bins = h["value_bins"]
        if bins:
            cheapest, others = bins[0], bins[1:]
            other_rate = sum(b["late_rate"] for b in others) / len(others) if others else None
            st.metric(f"Late rate, orders under ¥{cheapest['amount_max']:.0f}",
                      pct(cheapest["late_rate"]))
            st.caption(f"vs. about {pct(other_rate)} for pricier orders")
        st.button("🔍 Explore order value", on_click=go, args=("Order value",))


def show_order(store: OrderStore, order_id: str) -> None:
    order = store.get(order_id)  # dict index: O(1)
    if order is None:
        st.warning(f"No order with ID {order_id}.")
        return
    info = dashboard.order_detail(order)
    status = {True: "late", False: "on time", None: "not judged"}[info["overdue"]]
    st.subheader(f"Order {info['order_id']} · {status}")
    c = st.columns(4)
    c[0].metric("Amount paid", f"¥{info['amount']:.2f}")
    c[1].metric("Promise", "none" if info["promise_days"] is None else f"{info['promise_days']} day(s)")
    c[2].metric("Deadline", str(info["deadline"] or "—"))
    c[3].metric("Delivered", str(info["delivered"] or "—"))
    st.write(f"{info['type']} · warehouse {info['warehouse']} → region {info['destination']} "
             f"· ordered {info['ordered']}")
    if info["stages"]:
        st.write("Hours per stage: " + ", ".join(
            f"{k.replace('_', ' ')} {v:.0f}" for k, v in info["stages"].items()))
    st.dataframe(pd.DataFrame(info["lines"]), hide_index=True)
    if info["packages"]:
        st.dataframe(pd.DataFrame(info["packages"]), hide_index=True)


def overdue_page(store: OrderStore) -> None:
    st.header("Overdue orders")
    c = st.columns([2, 1, 1])
    days = c[0].date_input("Order dates", (date(2018, 3, 8), date(2018, 3, 8)),
                           min_value=FIRST_DAY, max_value=LAST_DAY)
    if not isinstance(days, tuple) or len(days) != 2:
        st.info("Pick a start and an end date.")
        return
    first, last = days
    warehouses = ["All"] + sorted(store.by_warehouse)
    dc = c[1].selectbox("Warehouse", warehouses)
    region = REGION_LABELS[c[2].selectbox("Shipping", list(REGION_LABELS))]

    orders = dashboard.filter_orders(store, first, last, None if dc == "All" else dc, region)
    judged = [o for o in orders if o.is_overdue is not None]
    late = [o for o in judged if o.is_overdue]
    m = st.columns(3)
    m[0].metric("Orders in selection", f"{len(orders):,}")
    m[1].metric("Late", f"{len(late):,}")
    m[2].metric("Late rate", pct(len(late) / len(judged) if judged else None))

    daily = pd.DataFrame(dashboard.daily_overdue(orders))
    if len(daily) > 1:
        st.line_chart(daily.set_index("date")["rate"], y_label="late rate")
    if late and dc == "All":
        per_dc = pd.Series({w: sum(1 for o in late if o.dc_ori == w)
                            for w in {o.dc_ori for o in late}}).sort_values(ascending=False)
        st.bar_chart(per_dc.head(15), x_label="warehouse", y_label="late orders")
    st.dataframe(pd.DataFrame(dashboard.overdue_table(orders)), hide_index=True)

    with st.expander("Why this is fast: time index vs. linear scan"):
        t = dashboard.time_query(store, first, last)
        st.write(f"Finding the {t['k']:,} orders in this date range among {t['n']:,}: "
                 f"binary search on the time index took **{t['index_ms']:.2f} ms**, "
                 f"checking every order took **{t['scan_ms']:.2f} ms**. "
                 f"Same result: {t['same_result']}.")


def stage_page(store: OrderStore) -> None:
    st.header("Stage bottlenecks")
    c = st.columns(2)
    region = REGION_LABELS[c[0].radio("Compare warehouses on", list(REGION_LABELS), horizontal=True)]
    min_n = c[1].slider("Flag warehouses with fewer orders than", 50, 1000, analysis.DEFAULT_MIN_N, 50)

    data = get_attribution(store, region)
    att, bench = data["att"], data["bench"]
    st.subheader("Which stage shows the largest excess duration among late orders?")
    shares = pd.Series({k.replace("_", " "): v / att["attributed"]
                        for k, v in att["largest_excess_counts"].items()}) if att["attributed"] else pd.Series()
    st.bar_chart(shares, y_label="share of late orders")
    st.caption("Each late order is counted under the stage that exceeds its benchmark the most. "
               "This is a heuristic attribution, not proof of cause. Benchmark (median hours): "
               + ", ".join(f"{k.replace('_', ' ')} {v:.0f}" for k, v in bench.items()))

    st.subheader("Warehouses, slowest first")
    table = pd.DataFrame(get_stage_table(store, region, min_n))
    if table.empty:
        st.info("No orders in this selection.")
        return
    show = table[["dc", "n", "low_sample", "total_p50", "total_p90", "warehouse_vs_network",
                  "linehaul_vs_network", "last_mile_vs_network"]].rename(columns={
        "dc": "warehouse", "warehouse_vs_network": "warehouse ×benchmark",
        "linehaul_vs_network": "linehaul ×benchmark", "last_mile_vs_network": "last mile ×benchmark"})
    st.dataframe(show, hide_index=True)
    st.caption("×benchmark = the warehouse's median for that stage divided by the benchmark. "
               "Low-sample warehouses are ranked but should not be compared statistically.")


def value_page(store: OrderStore) -> None:
    st.header("Order value vs. delivery time")
    st.caption("Low-value orders are late more often. A larger share of them are third-party "
               "orders shipped by JD Logistics, which are late more often too; this is an "
               "association, not a proven cause. Delivery hours barely differ by value: the "
               "rank-based effect size below is small.")
    bins = st.slider("Number of equal-size value bins", 3, 10, 5)
    result = get_value(store, bins)

    st.subheader("Late rate by order value")
    # zero-padded group number first, so the text labels sort in value order
    overall = pd.DataFrame([{"value group": f"{e['bin']:02d}: ¥{e['amount_min']:.0f}–{e['amount_max']:.0f}",
                             "late rate": e["overdue_rate"]} for e in result["bins"]])
    st.bar_chart(overall, x="value group", y="late rate")
    cheap, rest = result["bins"][0], result["bins"][1:]
    st.write(f"Cheapest group (¥{cheap['amount_min']:.0f}–{cheap['amount_max']:.0f}): "
             f"**{pct(cheap['overdue_rate'])}** late; the other groups: "
             + ", ".join(pct(e["overdue_rate"]) for e in rest) + ".")

    st.subheader("Split by same-region and cross-region shipping")
    rows = []
    for e in result["bins"]:
        for key, label in (("same_region", "same region"), ("cross_region", "cross region")):
            cell = e[key]
            rows.append({"bin": e["bin"], "amount ¥": f"{e['amount_min']:.0f}–{e['amount_max']:.0f}",
                         "shipping": label, "orders": cell["n"], "median hours": cell["p50_hours"],
                         "P90 hours": cell["p90_hours"], "late rate": cell["overdue_rate"]})
    df = pd.DataFrame(rows)
    st.bar_chart(df, x="bin", y="late rate", color="shipping", stack=False)
    st.dataframe(df, hide_index=True)
    for key, t in result["tests"].items():
        st.write(f"**{key.replace('_', ' ')}**: Kruskal-Wallis H = {t['H']:.0f}, p = {t['p']:.1e}, "
                 f"rank-based effect size ε² = {t['epsilon_squared']:.3f} (small).")


# ---- layout ---------------------------------------------------------------------------

store = get_store()
if "page" not in st.session_state:
    st.session_state.page = "Home"
st.sidebar.radio("Page", PAGES, key="page")

{"Home": home, "Overdue orders": overdue_page,
 "Stage bottlenecks": stage_page, "Order value": value_page}[st.session_state.page](store)
