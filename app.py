import base64
import html
import json
import os
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests
import streamlit as st
import streamlit.components.v1 as components

STORE = "GHAZI IRON STORE SAHUKA"
TAG = "Steel, Cement, Bajri & Hardware Sales"
LOCAL_FILE = "pos_data.json"
TZ = ZoneInfo("Asia/Karachi")

st.set_page_config(page_title="Ghazi Iron Store POS", page_icon="🧱", layout="centered")

# ---------------------------------------------------------------- STORAGE
def default_db():
    prods = [
        ("1", "Cement (Maple Leaf / Bestway)", 1450),
        ("2", "Bajri (Margalla / Sargodha)", 120),
        ("3", "Pipe (PVC / GI)", 350),
        ("4", "Flush Tank / Cistern", 2200),
        ("5", "Sarya (Steel Rebar 60-Grade)", 260),
    ]
    return {
        "seq": 1,
        "csq": 1,
        "products": [{"code": c, "name": n, "rate": r} for c, n, r in prods],
        "customers": [],
        "sales": [],
    }


def gh_cfg():
    """GitHub storage config from Streamlit secrets (optional)."""
    try:
        tok = st.secrets["GITHUB_TOKEN"]
        repo = st.secrets["GITHUB_REPO"]
    except Exception:
        return None
    try:
        branch = st.secrets["GITHUB_BRANCH"]
    except Exception:
        branch = "main"
    try:
        path = st.secrets["GITHUB_PATH"]
    except Exception:
        path = "data/pos_data.json"
    return {"token": tok, "repo": repo, "branch": branch, "path": path}


def gh_headers(cfg):
    return {
        "Authorization": f"Bearer {cfg['token']}",
        "Accept": "application/vnd.github+json",
    }


def gh_url(cfg):
    return f"https://api.github.com/repos/{cfg['repo']}/contents/{cfg['path']}"


def gh_load(cfg):
    r = requests.get(gh_url(cfg), headers=gh_headers(cfg), params={"ref": cfg["branch"]}, timeout=20)
    if r.status_code == 404:
        return None, None
    r.raise_for_status()
    j = r.json()
    data = json.loads(base64.b64decode(j["content"]).decode("utf-8"))
    return data, j["sha"]


def gh_save(cfg, db, retry=True):
    sha = st.session_state.get("gh_sha")
    body = {
        "message": f"POS data update {datetime.now(TZ):%Y-%m-%d %H:%M}",
        "content": base64.b64encode(json.dumps(db, ensure_ascii=False).encode("utf-8")).decode(),
        "branch": cfg["branch"],
    }
    if sha:
        body["sha"] = sha
    r = requests.put(gh_url(cfg), headers=gh_headers(cfg), json=body, timeout=20)
    if r.status_code in (409, 422) and retry:
        _, st.session_state.gh_sha = gh_load(cfg)
        return gh_save(cfg, db, retry=False)
    r.raise_for_status()
    st.session_state.gh_sha = r.json()["content"]["sha"]


def load_db():
    cfg = gh_cfg()
    if cfg:
        try:
            data, sha = gh_load(cfg)
            st.session_state.gh_sha = sha
            if data and data.get("products") is not None:
                return data
        except Exception as e:
            st.session_state.flash = ("error", f"GitHub se data load nahi hua: {e}")
    if os.path.exists(LOCAL_FILE):
        try:
            with open(LOCAL_FILE, encoding="utf-8") as fh:
                d = json.load(fh)
            if d.get("products") is not None:
                return d
        except Exception:
            pass
    return default_db()


def save_db():
    db = st.session_state.db
    try:
        with open(LOCAL_FILE, "w", encoding="utf-8") as fh:
            json.dump(db, fh, ensure_ascii=False)
    except Exception:
        pass
    cfg = gh_cfg()
    if cfg:
        try:
            gh_save(cfg, db)
        except Exception as e:
            st.session_state.flash = ("error", f"GitHub par save nahi hua: {e}")


# ---------------------------------------------------------------- HELPERS
def num(v):
    try:
        return float(v)
    except Exception:
        return 0.0


def m(n):
    s = f"{float(n):,.2f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "Rs. " + s


def g(n):
    n = float(n)
    return str(int(n)) if n == int(n) else str(n)


def esc(s):
    return html.escape(str(s if s is not None else ""))


def find_cust(code):
    code = str(code).strip().lower()
    if not code:
        return None
    for c in st.session_state.db["customers"]:
        if c["code"].lower() == code:
            return c
    return None


def bal(cid, before=None):
    return sum(
        s["due"]
        for s in st.session_state.db["sales"]
        if s["cid"] == cid and (before is None or s["id"] < before)
    )


def flash(kind, msg):
    st.session_state.flash = (kind, msg)


# ---------------------------------------------------------------- STATE
FORM_DEFAULTS = {
    "f_code": "", "f_name": "", "f_phone": "", "f_pcode": "",
    "f_qty": 0.0, "f_rate": 0.0, "f_disc": 0.0, "f_paid": 0.0, "f_newok": False,
}

if "db" not in st.session_state:
    st.session_state.db = load_db()
    st.session_state.bill = []
    st.session_state.show_invoice = None
    st.session_state.ledger = None
    st.session_state.setdefault("tab", "Bill")
    for k, v in FORM_DEFAULTS.items():
        st.session_state[k] = v

db = st.session_state.db


# ---------------------------------------------------------------- CALLBACKS
def reset_form():
    for k, v in FORM_DEFAULTS.items():
        st.session_state[k] = v


def pick_code():
    code = st.session_state.f_code.strip()
    if not code:
        return
    c = find_cust(code)
    if not c:
        flash("error", f"Customer code '{code}' nahi mila.")
        return
    st.session_state.f_name = c["name"]
    st.session_state.f_phone = c["phone"]


def pick_prod():
    p = next((p for p in db["products"] if p["code"] == st.session_state.f_pcode), None)
    if p:
        st.session_state.f_rate = float(p["rate"])


def add_item():
    p = next((p for p in db["products"] if p["code"] == st.session_state.f_pcode), None)
    q, r = num(st.session_state.f_qty), num(st.session_state.f_rate)
    if not p:
        flash("error", "Item select karein.")
        return
    if q <= 0 or r < 0:
        flash("error", "Qty / Rate theek likhein.")
        return
    st.session_state.bill.append(
        {"code": p["code"], "name": p["name"], "qty": q, "rate": r, "total": q * r}
    )
    st.session_state.f_pcode = ""
    st.session_state.f_qty = 0.0
    st.session_state.f_rate = 0.0


def remove_item(i):
    st.session_state.bill.pop(i)


def clear_bill():
    st.session_state.bill = []
    reset_form()


def go_bill_for(c):
    st.session_state.f_code = c["code"]
    st.session_state.f_name = c["name"]
    st.session_state.f_phone = c["phone"]
    st.session_state.ledger = None
    st.session_state.tab = "Bill"


def save_bill(show):
    ss = st.session_state
    bill = ss.bill
    if not bill:
        flash("error", "Bill mein koi item nahi hai.")
        return
    code, name_in, phone = ss.f_code.strip(), ss.f_name.strip(), ss.f_phone.strip()
    c, name = None, "General Customer"
    if code:
        c = find_cust(code)
        if not c:
            flash("error", "Customer code nahi mila.")
            return
        c["name"] = name_in or c["name"]
        c["phone"] = phone
        name = c["name"]
    elif name_in:
        name = name_in
        same = [x for x in db["customers"] if x["name"].lower() == name.lower()]
        if same and not ss.f_newok:
            flash(
                "error",
                f"'{name}' naam ke customer pehle se hain (code: {', '.join(x['code'] for x in same)}). "
                "Purana hai to code likhein, bilkul naya hai to neeche 'Naya customer' tick karein.",
            )
            return
        cid = db["csq"]
        db["csq"] += 1
        c = {
            "id": cid, "code": f"C{cid:04d}", "name": name, "phone": phone,
            "created": datetime.now(TZ).isoformat(),
        }
        db["customers"].append(c)
    sub = sum(i["total"] for i in bill)
    d = min(max(num(ss.f_disc), 0), sub)
    paid = max(num(ss.f_paid), 0)
    due = sub - d - paid
    if not c:
        due = max(0, due)
    s = {
        "id": db["seq"], "cid": c["id"] if c else None, "name": name, "phone": phone,
        "items": list(bill), "sub": sub, "disc": d, "paid": paid, "due": due,
        "date": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
    }
    db["seq"] += 1
    db["sales"].append(s)
    save_db()
    ss.bill = []
    reset_form()
    if show:
        ss.show_invoice = s["id"]
    else:
        flash("success", f"Bill #{s['id']} save ho gaya." + (f" Customer Code: {c['code']}" if c else ""))


def open_invoice(i):
    st.session_state.show_invoice = i


def close_invoice():
    st.session_state.show_invoice = None


def save_prod(code, name, rate):
    code, name = code.strip(), name.strip()
    if not code or not name:
        flash("error", "Code aur Naam zaroori hain.")
        return
    p = next((x for x in db["products"] if x["code"] == code), None)
    if p:
        p["name"], p["rate"] = name, rate
    else:
        db["products"].append({"code": code, "name": name, "rate": rate})
    save_db()
    flash("success", "Product save ho gaya.")


def edit_prod(p):
    st.session_state.pc = p["code"]
    st.session_state.pn = p["name"]
    st.session_state.pr = float(p["rate"])


def add_cust():
    n = st.session_state.nn.strip()
    if not n:
        flash("error", "Naam likhein.")
        return
    cid = db["csq"]
    db["csq"] += 1
    db["customers"].append(
        {"id": cid, "code": f"C{cid:04d}", "name": n, "phone": st.session_state.np.strip(),
         "created": datetime.now(TZ).isoformat()}
    )
    save_db()
    st.session_state.nn = ""
    st.session_state.np = ""
    flash("success", f"Customer add ho gaya: C{cid:04d}")


def set_ledger(cid):
    st.session_state.ledger = cid


# ---------------------------------------------------------------- INVOICE
def render_invoice(sid):
    s = next((x for x in db["sales"] if x["id"] == sid), None)
    if not s:
        return
    c = next((x for x in db["customers"] if x["id"] == s["cid"]), None)
    prev = bal(c["id"], s["id"]) if c else 0
    nb = prev + s["due"]
    wa = (
        f"*{STORE}*\nBill #{s['id']} | {s['date']}\nCustomer: {s['name']}"
        + (f" ({c['code']})" if c else "")
        + "\n"
        + "\n".join(f"{i['name']}: {g(i['qty'])} x {g(i['rate'])} = {g(i['total'])}" for i in s["items"])
        + f"\nSubtotal: {g(s['sub'])}\nDiscount: {g(s['disc'])}\nPurana Udhaar: {g(prev)}\nPaid: {g(s['paid'])}\n"
        + f"*{'Advance' if nb < 0 else 'Baqaya'}: {g(abs(nb))}*"
    )
    rows = "".join(
        f"<tr><td>{esc(i['name'])}</td><td class='n'>{g(i['qty'])}</td>"
        f"<td class='n'>{g(i['rate'])}</td><td class='n'>{g(i['total'])}</td></tr>"
        for i in s["items"]
    )
    page = f"""
<style>
body{{font-family:system-ui,Segoe UI,Roboto,sans-serif;margin:0;color:#111}}
.paper{{background:#fff;max-width:640px;margin:auto;padding:14px;border:1px solid #ddd;border-radius:8px}}
table{{width:100%;border-collapse:collapse;font-size:14px}}td,th{{padding:5px 3px;border-bottom:1px solid #ddd;text-align:left}}
.n{{text-align:right}}button{{margin-top:10px;padding:10px 16px;font-size:15px;border:0;border-radius:8px;background:#1565c0;color:#fff;width:100%}}
@media print{{button{{display:none}}}}
</style>
<div class="paper">
<h2 style="text-align:center;margin:0">{STORE}</h2>
<div style="text-align:center;color:#666;font-size:13px">{TAG}</div><hr>
<div style="font-size:14px">Bill #: <b>{s['id']}</b><br>Date: {s['date']}<br>
Customer: <b>{esc(s['name'])}</b> {('(' + c['code'] + ')') if c else ''} {esc(s.get('phone') or '')}</div><br>
<table><tr><th>Item</th><th class="n">Qty</th><th class="n">Rate</th><th class="n">Total</th></tr>{rows}</table>
<div style="text-align:right;margin-top:10px;font-size:14px">Subtotal: {m(s['sub'])}<br>Discount: {m(s['disc'])}<br>
Purana Udhaar: {m(prev)}<br>Paid: {m(s['paid'])}<br>
<b style="font-size:17px">{'Advance Jama' if nb < 0 else 'Baqaya Khata'}: {m(abs(nb))}</b></div>
<p style="text-align:center;color:#666;font-size:13px">Shukriya!</p></div>
<button onclick="window.print()">Print / PDF Save</button>
"""
    st.subheader(f"Bill #{s['id']}")
    components.html(page, height=330 + 32 * len(s["items"]), scrolling=True)
    st.link_button("WhatsApp par bhejein", "https://wa.me/?text=" + quote(wa), use_container_width=True)
    st.button("Band Karein", on_click=close_invoice, use_container_width=True, key="close_inv")


# ---------------------------------------------------------------- VIEWS
def view_bill():
    ss = st.session_state
    c = find_cust(ss.f_code)
    bill = ss.bill
    sub = sum(i["total"] for i in bill)
    d = min(max(num(ss.f_disc), 0), sub)
    prev = bal(c["id"]) if c else 0
    tot = sub - d + prev

    with st.container(border=True):
        st.markdown("**Customer**")
        st.text_input("Customer Code (purana customer)", key="f_code", placeholder="C0001", on_change=pick_code)
        a, b = st.columns(2)
        a.text_input("Naam", key="f_name")
        b.text_input("Phone", key="f_phone")
        if c:
            st.caption(f"Customer: **{c['name']}** | Purana udhaar: {m(prev)}")
        else:
            st.caption("Purane customer ka code likhein. Naya: sirf naam. Khali = General Customer.")
            if ss.f_name.strip() and any(
                x["name"].lower() == ss.f_name.strip().lower() for x in db["customers"]
            ):
                st.warning("Is naam ka customer pehle se hai. Code likhein, ya naya banana ho to tick karein.")
                st.checkbox("Bilkul NAYA customer banao", key="f_newok")

    with st.container(border=True):
        st.markdown("**Item Add Karein**")
        opts = [""] + [p["code"] for p in db["products"]]
        lab = {p["code"]: f"{p['code']} - {p['name']} ({g(p['rate'])})" for p in db["products"]}
        st.selectbox("Item", opts, key="f_pcode", format_func=lambda x: lab.get(x, "-- select --"), on_change=pick_prod)
        a, b = st.columns(2)
        a.number_input("Qty / Weight", min_value=0.0, step=1.0, key="f_qty")
        b.number_input("Rate (Rs)", min_value=0.0, step=1.0, key="f_rate")
        st.button("Add Item", on_click=add_item, use_container_width=True, type="primary")

    with st.container(border=True):
        st.markdown("**Current Order**")
        if not bill:
            st.caption("Koi item nahi.")
        for i, it in enumerate(bill):
            x, y, z = st.columns([5, 3, 1.4])
            x.markdown(f"{esc(it['name'])}  \n<small>{g(it['qty'])} x {g(it['rate'])}</small>", unsafe_allow_html=True)
            y.markdown(f"**{m(it['total'])}**")
            z.button("✕", key=f"rm{i}", on_click=remove_item, args=(i,))

    with st.container(border=True):
        a, b = st.columns(2)
        a.number_input("Discount (Rs)", min_value=0.0, step=1.0, key="f_disc")
        b.number_input("Paid Amount", min_value=0.0, step=1.0, key="f_paid")
        fb = tot - num(ss.f_paid)
        if not c:
            fb = max(0, fb)
        st.markdown(
            f"Subtotal: **{m(sub)}**  \nPurana Udhaar: **{m(prev)}**  \n### Kul Raqam: {m(tot)}"
        )
        if fb < 0:
            st.success(f"Advance Jama: {m(abs(fb))}")
        else:
            st.error(f"Baqaya Khata: {m(abs(fb))}")
        st.button("Save Record", on_click=save_bill, args=(False,), use_container_width=True, type="primary")
        st.button("Save + Bill Dekhein / Print", on_click=save_bill, args=(True,), use_container_width=True)
        st.button("Clear", on_click=clear_bill, use_container_width=True)


def view_stock():
    with st.container(border=True):
        st.markdown("**Product Add / Update**")
        a, b = st.columns(2)
        code = a.text_input("Code", key="pc")
        rate = b.number_input("Rate", min_value=0.0, step=1.0, key="pr")
        name = st.text_input("Naam", key="pn")
        st.button("Save / Update", on_click=save_prod, args=(code, name, rate), use_container_width=True, type="primary")
    with st.container(border=True):
        st.markdown("**Products**")
        for p in db["products"]:
            a, b, c2 = st.columns([5, 3, 2])
            a.markdown(f"**{esc(p['code'])}** {esc(p['name'])}")
            b.markdown(f"**{m(p['rate'])}**")
            c2.button("Edit", key=f"ep{p['code']}", on_click=edit_prod, args=(p,))


def view_cust():
    ss = st.session_state
    if ss.ledger is not None:
        return view_ledger()
    q = st.text_input("Search: code / naam / phone", key="cs").lower()
    L = [c for c in db["customers"] if not q or q in (c["code"] + c["name"] + c["phone"]).lower()]
    with st.container(border=True):
        if not L:
            st.caption("Koi customer nahi.")
        for c in L:
            b = bal(c["id"])
            x, y, z = st.columns([5, 3, 2])
            x.markdown(f"**{esc(c['name'])}**  \n<small>{c['code']} {esc(c['phone'])}</small>", unsafe_allow_html=True)
            y.markdown(f":{'red' if b > 0 else 'green'}[**{m(b)}**]")
            z.button("Khata", key=f"lg{c['id']}", on_click=set_ledger, args=(c["id"],))
    with st.container(border=True):
        st.markdown("**Naya Customer**")
        a, b = st.columns(2)
        a.text_input("Naam", key="nn")
        b.text_input("Phone", key="np")
        st.button("Add", on_click=add_cust, use_container_width=True, type="primary")


def view_ledger():
    ss = st.session_state
    c = next(x for x in db["customers"] if x["id"] == ss.ledger)
    S = [s for s in db["sales"] if s["cid"] == c["id"]][::-1]
    b = bal(c["id"])
    st.button("← Wapas", on_click=set_ledger, args=(None,))
    with st.container(border=True):
        st.markdown(f"**{esc(c['name'])}** ({c['code']}) {esc(c['phone'])}")
        (st.error if b > 0 else st.success)(f"{'Baqaya' if b >= 0 else 'Advance'}: {m(abs(b))}")
        st.button("Is customer ka bill banayein", on_click=go_bill_for, args=(c,), use_container_width=True, type="primary")
    with st.container(border=True):
        st.markdown("**Bills**")
        if not S:
            st.caption("Koi bill nahi.")
        for s in S:
            x, y, z = st.columns([5, 3, 2])
            x.markdown(f"**#{s['id']}** {s['date']}  \n<small>Total {m(s['sub'] - s['disc'])} | Paid {m(s['paid'])}</small>", unsafe_allow_html=True)
            y.markdown(f":{'red' if s['due'] > 0 else 'green'}[**{m(s['due'])}**]")
            z.button("Dekhein", key=f"inv{s['id']}", on_click=open_invoice, args=(s["id"],))


def do_restore(raw):
    try:
        d = json.loads(raw)
        if "products" not in d or "sales" not in d:
            raise ValueError
    except Exception:
        flash("error", "Backup text/file theek nahi hai.")
        return
    d.setdefault("customers", [])
    d.setdefault("seq", max([s["id"] for s in d["sales"]] + [0]) + 1)
    d.setdefault("csq", max([c["id"] for c in d["customers"]] + [0]) + 1)
    st.session_state.db = d
    save_db()
    flash("success", "Restore ho gaya.")


def view_rep():
    ss = st.session_state
    day = st.date_input("Tareekh", value=datetime.now(TZ).date(), key="rday").isoformat()
    S = [s for s in db["sales"] if s["date"].startswith(day)]
    t = lambda f: sum(f(s) for s in S)
    with st.container(border=True):
        st.metric("Total Sale", m(t(lambda s: s["sub"] - s["disc"])))
        a, b, c = st.columns(3)
        a.metric("Wasool", m(t(lambda s: s["paid"])))
        b.metric("Udhaar", m(t(lambda s: s["due"])))
        c.metric("Bills", len(S))
    with st.container(border=True):
        st.markdown("**Is din ke bills**")
        if not S:
            st.caption("Koi bill nahi.")
        for s in S[::-1]:
            x, y, z = st.columns([5, 3, 2])
            x.markdown(f"**#{s['id']}** {esc(s['name'])}  \n<small>{s['date']}</small>", unsafe_allow_html=True)
            y.markdown(f"**{m(s['sub'] - s['disc'])}**")
            z.button("Dekhein", key=f"ri{s['id']}", on_click=open_invoice, args=(s["id"],))
    with st.container(border=True):
        st.markdown("**Backup (zaroori!)**")
