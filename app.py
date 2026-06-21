"""ParkSight — Parking-Induced Congestion Intelligence for Bengaluru.

Serving layer: reads only the small precomputed artifacts in data/processed/.
Run locally:   streamlit run app.py
"""
import io
import re
import json
import hashlib
from datetime import datetime
from pathlib import Path

import pandas as pd
import pydeck as pdk
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

try:
    from streamlit_option_menu import option_menu
    HAS_MENU = True
except Exception:
    HAS_MENU = False
try:
    from streamlit_mic_recorder import speech_to_text
    HAS_MIC = True
except Exception:
    HAS_MIC = False
try:
    from streamlit_autorefresh import st_autorefresh
    HAS_AUTOREFRESH = True
except Exception:
    HAS_AUTOREFRESH = False

from src.i18n import LANGS, SPEECH_LANG, t, build_area_vocab, resolve_area

ROOT = Path(__file__).resolve().parent
PROC = ROOT / "data" / "processed"
VIOLET = "#8B5CF6"
GOLD = "#D4AF37"
DONUT_COLORS = ["#8B5CF6", "#22D3EE", "#EC4899", "#6366F1", "#0EA5E9",
                "#F472B6", "#A855F7", "#34D399", "#FB7185", "#818CF8"]

# ---- demo-grade login (self-contained, no fragile dependency) ----
# NOTE: demonstration auth — credentials are shown on the login screen so judges
# can always get in. Production would use a real identity provider. To DISABLE
# the login entirely, comment out the `require_login()` call below.
_USERS = {"admin": "Traffic Admin (BTP)", "officer": "Patrol Officer"}
_PW = {"admin": hashlib.sha256(b"admin123").hexdigest(),
       "officer": hashlib.sha256(b"officer123").hexdigest()}


def require_login():
    if st.session_state.get("authed"):
        return
    # keep the session logged in across theme-switch page reloads (demo only)
    if st.query_params.get("auth") == "1":
        st.session_state.authed = True
        st.session_state.user = "Traffic Admin (BTP)"
        return
    st.markdown(
        "<div style='background:linear-gradient(135deg,#7C3AED,#EC4899);"
        "border-radius:18px;padding:26px 30px;color:#fff;margin-bottom:20px;'>"
        "<div style='font-size:2rem;font-weight:800;'>दृष्टि — DRISHTI</div>"
        "<div style='opacity:0.92;margin-top:4px;'>Digital Real-time Intelligence for "
        "Smart Hotspot &amp; Traffic Insights · हर सड़क पर नज़र, हर सफ़र आसान</div></div>",
        unsafe_allow_html=True)
    st.subheader("🔐 Secure sign-in")
    with st.form("login_form"):
        u = st.text_input("Username")
        p = st.text_input("Password", type="password")
        ok = st.form_submit_button("Sign in")
    if ok:
        if u in _PW and _PW[u] == hashlib.sha256(p.encode()).hexdigest():
            st.session_state.authed = True
            st.session_state.user = _USERS[u]
            st.query_params["auth"] = "1"
            st.rerun()
        st.error("Invalid username or password.")
    st.info("**Demo login** → `admin` / `admin123`  ·  `officer` / `officer123`")
    st.stop()

# sidebar starts open so the nav is always visible
st.set_page_config(page_title="DRISHTI · Bengaluru", page_icon="🚦",
                   layout="wide", initial_sidebar_state="expanded")


# ---------------- data ----------------
@st.cache_data
def load():
    hot = pd.read_parquet(PROC / "hotspots.parquet")
    fc = pd.read_parquet(PROC / "forecast.parquet")
    off = pd.read_parquet(PROC / "offenders.parquet")
    meta = json.loads((PROC / "meta.json").read_text())
    fc = fc.merge(hot[["h3", "location", "junction_name", "cii"]], on="h3", how="left")
    return hot, fc, off, meta


@st.cache_data
def load_trends():
    return pd.read_parquet(PROC / "trends.parquet")


@st.cache_data
def load_byday():
    return pd.read_parquet(PROC / "trends_byday.parquet")


def cii_color(cii):
    x = max(0.0, min(1.0, cii / 100.0))
    g, y, r = (22, 163, 74), (245, 158, 11), (220, 38, 38)
    if x < 0.5:
        f, a, b = x / 0.5, g, y
    else:
        f, a, b = (x - 0.5) / 0.5, y, r
    return [int(a[i] + (b[i] - a[i]) * f) for i in range(3)] + [185]


def cii_to_hex(c):
    r, g, b, _ = cii_color(c)
    return f"rgb({r},{g},{b})"


# ---------------- theme CSS (theme-AGNOSTIC: adapts to light & dark) ----------------
def inject_css():
    # No hardcoded background/text colours -> the native Light/Dark theme (⋮ menu)
    # stays fully consistent, including tables. Only shape + accent + font here.
    st.markdown("""
    <style>
      @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');
      html, body, [class*="css"], .stApp { font-family:'Plus Jakarta Sans',sans-serif; }
      /* translucent violet glow works over both dark and light backgrounds */
      .stApp { background-image:
        radial-gradient(1000px 520px at 80% -10%, rgba(124,77,255,0.16), transparent 60%); }
      footer { visibility:hidden; }          /* keep the header so the ⋮ menu + sidebar toggle work */
      .block-container { padding-top:1.6rem; }
      h1,h2,h3,h4 { font-weight:700; letter-spacing:-0.01em; }
      [data-testid="stMetric"] {
        background:rgba(212,175,55,0.07); border:1px solid rgba(212,175,55,0.45);
        border-radius:16px; padding:16px 18px;
        box-shadow:0 8px 30px rgba(160,120,20,0.10); backdrop-filter:blur(8px); }
      .stButton button, .stDownloadButton button {
        background:linear-gradient(135deg,#7C3AED,#A855F7); color:#fff;
        border:none; border-radius:10px; font-weight:600; }
      .stTextInput input, [data-baseweb="select"] > div {
        border:1px solid rgba(139,92,246,0.35) !important; border-radius:10px; }
    </style>""", unsafe_allow_html=True)


# ---------------- voice ----------------
def play_tts(text, lang_code):
    """Reliable, multilingual TTS via gTTS (plays an MP3). Browser fallback if offline."""
    try:
        from gtts import gTTS
        buf = io.BytesIO()
        gTTS(text=text, lang=lang_code).write_to_fp(buf)
        st.audio(buf.getvalue(), format="audio/mp3", autoplay=True)
        return True
    except Exception:
        loc = {"en": "en-IN", "hi": "hi-IN", "kn": "kn-IN"}.get(lang_code, "en-IN")
        safe = json.dumps(text)
        components.html(f"""<script>
            const u=new SpeechSynthesisUtterance({safe});u.lang="{loc}";
            window.speechSynthesis.cancel();window.speechSynthesis.speak(u);</script>""",
                        height=0)
        return False


def parse_command(text):
    low = (text or "").lower().strip()
    out = {"speak": any(w in low for w in ["read", "speak", "say", "aloud", "tell",
                                           "ಮಾತ", "ಓದ", "बोल", "पढ"])}
    # which language to SPEAK the answer in (overrides the UI language)
    if any(w in low for w in ["hindi", "हिंदी", "हिन्दी", "हिंदी में"]):
        out["say_lang"] = "hi"
    elif any(w in low for w in ["kannada", "ಕನ್ನಡ", "kannad"]):
        out["say_lang"] = "kn"
    elif "english" in low:
        out["say_lang"] = "en"
    m = re.search(r"(?:top|ಮೇಲಿನ|शीर्ष)\s*(\d+)", low)
    if m:
        out["topn"] = max(5, min(50, int(m.group(1))))
    if any(w in low for w in ["worst", "high impact", "critical", "severe",
                              "ಕೆಟ್ಟ", "खराब", "गंभीर"]):
        out["min_cii"] = 80
    return out


def speak_summary(rows, say_lang, n):
    """Build a spoken summary of the top-n zones in the requested language."""
    rows = rows.head(n)
    if say_lang == "hi":
        parts = [f"शीर्ष {len(rows)} क्षेत्र।"]
        for i, (_, r) in enumerate(rows.iterrows(), 1):
            parts.append(f"{i}. {r['location'].split(',')[0]}, "
                         f"सी आई आई {r['cii']:.0f}, {int(r['n_violations'])} उल्लंघन।")
        return " ".join(parts)
    if say_lang == "kn":
        parts = [f"ಮೇಲಿನ {len(rows)} ಪ್ರದೇಶಗಳು."]
        for i, (_, r) in enumerate(rows.iterrows(), 1):
            parts.append(f"{i}. {r['location'].split(',')[0]}, "
                         f"ಸಿ ಐ ಐ {r['cii']:.0f}, {int(r['n_violations'])} ಉಲ್ಲಂಘನೆ.")
        return " ".join(parts)
    nums = ["one", "two", "three", "four", "five", "six", "seven", "eight"]
    parts = [f"Top {len(rows)} zones."]
    for i, (_, r) in enumerate(rows.iterrows()):
        label = nums[i] if i < len(nums) else str(i + 1)
        parts.append(f"{label}: {r['location'].split(',')[0]}, "
                     f"C I I {r['cii']:.0f}, {int(r['n_violations'])} violations.")
    return " ".join(parts)


# ---------------- plotly helpers (let theme="streamlit" adapt to light/dark) ----------------
def _layout(fig, height=240, title=None):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=36 if title else 8, b=8),
                      title=dict(text=title, font=dict(size=14)) if title else None,
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      showlegend=False)
    return fig


def line_chart(daily, title, mark_last=False):
    fig = go.Figure(go.Scatter(x=daily["label"], y=daily["value"], mode="lines",
                               line=dict(color=VIOLET, width=2.5), fill="tozeroy",
                               fillcolor="rgba(139,92,246,0.22)"))
    if mark_last and len(daily):
        row = daily.iloc[-1]
        fig.add_trace(go.Scatter(x=[row["label"]], y=[row["value"]], mode="markers",
                                 marker=dict(color="#F472B6", size=13)))
    fig.update_xaxes(showgrid=False)
    return _layout(fig, title=title)


def bar_chart(d, title, ramp=False):
    colors = [cii_to_hex(v / (max(d["value"]) or 1) * 100) for v in d["value"]] if ramp else VIOLET
    fig = go.Figure(go.Bar(x=d["label"], y=d["value"], marker_color=colors))
    fig.update_xaxes(showgrid=False)
    return _layout(fig, title=title)


def rainbow_gauge(value, title):
    stops = [(0.0, (34, 211, 238)), (0.4, (52, 211, 153)),
             (0.7, (250, 204, 21)), (1.0, (244, 114, 182))]

    def lerp(tt):
        for i in range(len(stops) - 1):
            t0, c0 = stops[i]
            t1, c1 = stops[i + 1]
            if tt <= t1:
                f = (tt - t0) / (t1 - t0 + 1e-9)
                return tuple(int(c0[j] + (c1[j] - c0[j]) * f) for j in range(3))
        return stops[-1][1]

    seg = 28
    steps = [{"range": [i / seg * 100, (i + 1) / seg * 100],
              "color": f"rgb{lerp((i + 0.5) / seg)}"} for i in range(seg)]
    fig = go.Figure(go.Indicator(
        mode="gauge+number", value=value, number={"suffix": "%", "font": {"size": 38}},
        gauge={"axis": {"range": [0, 100], "tickwidth": 0},
               "bar": {"color": "rgba(255,255,255,0)"}, "borderwidth": 0, "steps": steps}))
    return _layout(fig, height=250, title=title)


# ---------------- gradient KPI card + donut ----------------
def sparkline_svg(series, color, w=120, h=36):
    if not series or len(series) < 2:
        return ""
    mn, mx = min(series), max(series)
    rng = (mx - mn) or 1
    pts = " ".join(
        f"{i/(len(series)-1)*w:.1f},{h - (v-mn)/rng*(h-7) - 4:.1f}"
        for i, v in enumerate(series))
    last = pts.split()[-1]
    return (f"<svg width='{w}' height='{h}' viewBox='0 0 {w} {h}' "
            f"preserveAspectRatio='none'><polyline points='{pts}' fill='none' "
            f"stroke='{color}' stroke-width='2' stroke-linecap='round' "
            f"stroke-linejoin='round'/><circle cx='{last.split(',')[0]}' "
            f"cy='{last.split(',')[1]}' r='2.6' fill='{color}'/></svg>")


def bars_svg(vals, colors, w=120, h=36):
    mx = max(vals) or 1
    bw = w / (len(vals) * 1.7)
    gap = bw * 0.7
    rects = "".join(
        f"<rect x='{i*(bw+gap)+gap:.1f}' y='{h-(v/mx)*(h-5)-2:.1f}' width='{bw:.1f}' "
        f"height='{(v/mx)*(h-5):.1f}' rx='2' fill='{colors[i]}'/>"
        for i, v in enumerate(vals))
    return f"<svg width='{w}' height='{h}' viewBox='0 0 {w} {h}'>{rects}</svg>"


def _delta(series, lower_is_better=True):
    if not series or len(series) < 14:
        return ""
    k = min(30, len(series) // 2)
    recent = sum(series[-k:]) / k
    prior = sum(series[-2 * k:-k]) / k
    if prior == 0:
        return ""
    pct = (recent - prior) / prior * 100
    up = pct >= 0
    good = (not up) if lower_is_better else up
    color = "#34D399" if good else "#F87171"
    return (f"<span style='color:{color};font-weight:600;'>{'▲' if up else '▼'} "
            f"{abs(pct):.1f}%</span> <span style='opacity:0.55;font-size:0.72rem;'>"
            f"vs prev {k}d</span>")


def kpi_card(icon, label, value, accent=VIOLET, series=None, viz="spark",
             sub=None, lower_is_better=True):
    if viz == "bars" and series:
        chart = bars_svg(series, ["rgba(170,170,190,0.30)", accent])
    elif series:
        chart = sparkline_svg(series, accent)
    else:
        chart = ""
    delta = sub if sub else _delta(series, lower_is_better)
    delta_html = (f"<div style='font-size:0.78rem;margin-top:7px;'>{delta}</div>"
                  if delta else "")
    st.markdown(
        f"<div style='background:rgba(139,92,246,0.06);"
        f"border:1px solid rgba(139,92,246,0.28);border-radius:16px;"
        f"padding:16px 18px;height:152px;box-shadow:0 6px 20px rgba(80,40,160,0.10);'>"
        f"<div style='display:flex;justify-content:space-between;align-items:flex-start;'>"
        f"<div style='width:36px;height:36px;border-radius:10px;background:{accent}26;"
        f"display:flex;align-items:center;justify-content:center;font-size:18px;'>{icon}</div>"
        f"<div>{chart}</div></div>"
        f"<div style='font-size:0.82rem;opacity:0.7;margin-top:10px;'>{label}</div>"
        f"<div style='font-size:1.9rem;font-weight:800;line-height:1.1;'>{value}</div>"
        f"{delta_html}</div>", unsafe_allow_html=True)


def donut(labels, values, title):
    fig = go.Figure(go.Pie(labels=list(labels), values=list(values), hole=0.62,
                           marker=dict(colors=DONUT_COLORS), textinfo="percent",
                           textfont=dict(color="#fff", size=12), sort=True))
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=42, b=10),
                      title=dict(text=title, font=dict(size=14)),
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      legend=dict(orientation="v", x=1, y=0.5, font=dict(size=11)))
    return fig


def active_theme():
    """Active theme ('light'/'dark'); defaults to dark on first run / older Streamlit."""
    try:
        tp = st.context.theme.type
        return tp if tp in ("light", "dark") else "dark"
    except Exception:
        return "dark"


# ==================== APP ====================
inject_css()
require_login()        # comment this line out to disable the login gate
hot, fc, off, meta = load()
THEME = active_theme()
ACCENT = "#FACC15" if THEME == "dark" else "#2563EB"   # gold text -> yellow (dark) / blue (light)
area_vocab = build_area_vocab(hot)
hot["fill"] = hot["cii"].apply(cii_color)
mm = meta["model_metrics"]

NAV_KEYS = ["tab_map", "tab_ops", "tab_trends", "tab_rank", "tab_off", "tab_fc"]
NAV_ICONS = ["geo-alt-fill", "broadcast", "graph-up", "list-check",
             "exclamation-triangle-fill", "magic"]

with st.sidebar:
    st.markdown(
        "<div style='display:flex;align-items:center;gap:11px;margin:2px 0 14px 0;'>"
        "<div style='width:42px;height:42px;border-radius:12px;"
        "background:linear-gradient(135deg,#7C3AED,#EC4899);color:#fff;font-weight:800;"
        "font-size:23px;display:flex;align-items:center;justify-content:center;"
        "box-shadow:0 4px 16px rgba(124,77,255,0.45);'>D</div>"
        "<div><div style='font-weight:800;font-size:1.18rem;line-height:1.05;'>DRISHTI</div>"
        "<div style='font-size:0.7rem;opacity:0.6;letter-spacing:0.02em;'>"
        "दृष्टि · Bengaluru Traffic Police</div></div></div>",
        unsafe_allow_html=True)
    if st.session_state.get("user"):
        lo1, lo2 = st.columns([2, 1])
        lo1.markdown(
            f"<div style='background:rgba(139,92,246,0.12);border-radius:10px;"
            f"padding:7px 11px;font-size:0.82rem;'>👤 <b>{st.session_state['user']}</b>"
            f"</div>", unsafe_allow_html=True)
        if lo2.button("Log out", use_container_width=True):
            st.session_state.clear()
            st.query_params.clear()
            st.rerun()
    st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
    lang_label = st.selectbox("🌐 " + t("language", "en"), list(LANGS.keys()))
    lang = LANGS[lang_label]
    st.markdown("<div style='font-size:0.7rem;font-weight:700;letter-spacing:0.08em;"
                "opacity:0.45;margin:10px 0 2px 2px;'>NAVIGATION</div>",
                unsafe_allow_html=True)
    labels = [re.sub(r"^[^\w]+", "", t(k, lang)).strip() for k in NAV_KEYS]
    if HAS_MENU:
        choice = option_menu(
            None, labels, icons=NAV_ICONS, default_index=0,
            styles={"container": {"background-color": "transparent", "padding": "2px 0"},
                    "icon": {"color": "#9B8FC2", "font-size": "15px"},
                    "nav-link": {"color": "#9B8FC2", "font-size": "14px",
                                 "border-radius": "10px", "margin": "3px 0",
                                 "--hover-color": "rgba(139,92,246,0.15)"},
                    "nav-link-selected": {"background-color": VIOLET, "color": "#fff",
                                          "font-weight": "600"}})
    else:
        st.caption("⚠️ run `pip install -r requirements.txt` for the icon nav")
        choice = st.radio("Navigate", labels, label_visibility="collapsed")
    section = NAV_KEYS[labels.index(choice)]

    st.divider()
    st.markdown("<div style='font-size:0.72rem;font-weight:700;letter-spacing:0.06em;"
                "opacity:0.5;margin-bottom:6px;'>🎨 THEME</div>", unsafe_allow_html=True)
    _cur = st.query_params.get("theme", "system")
    _keep = "auth=1&" if st.session_state.get("authed") else ""
    _seg = [("system", "◐", "System"), ("light", "☀", "Light"), ("dark", "🌙", "Dark")]
    _html = ("<div style='display:flex;gap:4px;background:rgba(139,92,246,0.10);"
             "border:1px solid rgba(139,92,246,0.25);border-radius:11px;padding:4px;'>")
    for _val, _ic, _lab in _seg:
        _active = (_cur == _val)
        _href = "?" + _keep + ("" if _val == "system" else f"theme={_val}")
        _href = _href.rstrip("&") or "?"
        _style = ("background:#8B5CF6;color:#fff;box-shadow:0 2px 8px rgba(139,92,246,0.4);"
                  if _active else "color:#9B8FC2;")
        _html += (f"<a href='{_href}' target='_self' style='flex:1;text-align:center;"
                  f"padding:7px 2px;border-radius:8px;text-decoration:none;line-height:1.25;"
                  f"font-size:0.7rem;font-weight:600;{_style}'>"
                  f"<div style='font-size:1.05rem;'>{_ic}</div>{_lab}</a>")
    _html += "</div>"
    st.markdown(_html, unsafe_allow_html=True)
    st.divider()
    if "history" not in st.session_state:
        st.session_state.history = []
    st.markdown("**" + t("history", lang) + "**")
    if st.session_state.history:
        for h in reversed(st.session_state.history[-8:]):
            st.caption(f"• {h['q']}  _( {h['t']} )_")
        if st.button(t("clear_history", lang)):
            st.session_state.history = []
            st.rerun()
    else:
        st.caption(t("no_history", lang))
    st.markdown(
        f"<div style='margin-top:14px;background:rgba(52,211,153,0.10);"
        f"border:1px solid rgba(52,211,153,0.3);border-radius:12px;padding:10px 12px;"
        f"font-size:0.76rem;'>🟢 <b>Live</b> · {meta['n_cells']:,} zones monitored<br>"
        f"<span style='opacity:0.65;'>Forecast MAE {mm['valid_mae']} · "
        f"↓{mm.get('improvement_pct','')}% vs baseline</span></div>",
        unsafe_allow_html=True)

# ----- header + KPIs (always) -----
st.markdown(
    "<h1 style='line-height:1.55;margin:0 0 2px 0;padding-top:0.14em;font-size:2.55rem;"
    "font-weight:800;letter-spacing:-0.01em;'>दृष्टि — DRISHTI</h1>",
    unsafe_allow_html=True)
st.markdown(
    f"<div style='color:{ACCENT};font-weight:600;font-size:1.02rem;'>"
    "Digital Real-time Intelligence for Smart Hotspot &amp; Traffic Insights</div>",
    unsafe_allow_html=True)
st.caption("हर सड़क पर नज़र, हर सफ़र आसान  ·  "
           f"Bengaluru · {meta['date_range'][0]} → {meta['date_range'][1]} · "
           f"{meta['n_records']:,} violations · {meta['n_cells']:,} zones")

sp = meta.get("kpi_sparks", {})
kc = st.columns(4)
with kc[0]:
    kpi_card("🚗", t("kpi_violations", lang), f"{meta['n_records']:,}",
             accent="#8B5CF6", series=sp.get("violations"))
with kc[1]:
    kpi_card("📍", t("kpi_zones", lang), f"{meta['n_cells']:,}",
             accent="#22D3EE", series=sp.get("zones"))
with kc[2]:
    kpi_card("🔥", t("kpi_high", lang), f"{int((hot.cii >= 70).sum()):,}",
             accent=ACCENT, series=sp.get("peak"))
with kc[3]:
    bl = mm.get("baseline_lag7_mae", 1.0)
    kpi_card("🎯", t("kpi_mae", lang), mm["valid_mae"], accent="#34D399",
             series=[bl, mm["valid_mae"]], viz="bars",
             sub=(f"<span style='color:#34D399;font-weight:600;'>↓ "
                  f"{mm['improvement_pct']}% vs baseline</span>"
                  if mm.get("improvement_pct") else None))
st.write("")

# ----- voice / command bar (always) -----
st.subheader("🎙️ " + t("voice_nav", lang))
cv1, cv2 = st.columns([3, 1])
with cv1:
    typed = st.text_input(t("ask", lang), placeholder=t("placeholder", lang))
spoken = None
with cv2:
    st.write("")
    if HAS_MIC:
        spoken = speech_to_text(language=SPEECH_LANG.get(lang, "en-IN"),
                                start_prompt=t("speak", lang), stop_prompt=t("stop", lang),
                                just_once=True, use_container_width=True, key="stt")
mic_status = ("🎤 mic ready (use Chrome, allow the mic, stay online)" if HAS_MIC
              else "⚠️ mic component missing — run `pip install -r requirements.txt`")
st.caption(mic_status + "  ·  🔊 read-aloud works in English / Kannada / Hindi")

query = spoken or typed
if query:
    cmd = parse_command(query)
    res = hot.copy()
    area = resolve_area(query, lang, area_vocab)
    if area:
        res = res[res["location"].str.contains(re.escape(area), case=False, na=False)]
    if "min_cii" in cmd:
        res = res[res["cii"] >= cmd["min_cii"]]
    res = res.head(cmd.get("topn", 10))
    st.session_state.history.append(
        {"q": query, "t": datetime.now().strftime("%H:%M"), "lang": lang,
         "area": area or "", "results": len(res)})
    tag = f" → {area}" if area else ""
    st.markdown(f"**{t('understood', lang)}:** _{query}_{tag} ({len(res)})")
    st.dataframe(res[["cii_rank", "cii", "location", "junction_name", "n_violations",
                      "top_violation"]].rename(columns={
        "cii_rank": "Rank", "cii": "CII", "location": "Location",
        "junction_name": "Junction", "n_violations": "Violations",
        "top_violation": "Top violation"}), use_container_width=True, hide_index=True)
    if len(res):
        say_lang = cmd.get("say_lang", lang)        # query language overrides UI language
        speak_n = min(len(res), cmd.get("topn", 3), 8)
        summary = speak_summary(res, say_lang, speak_n)
        lang_name = {"en": "English", "hi": "Hindi", "kn": "Kannada"}[say_lang]
        if cmd.get("speak"):
            play_tts(summary, say_lang)
        if st.button(f"🔊 Read aloud ({lang_name})", key="read_btn"):
            play_tts(summary, say_lang)

st.divider()

# ==================== sections ====================
if section == "tab_map":
    min_cii = st.slider(t("min_cii", lang), 0, 100, 40, 5)
    view = hot[hot.cii >= min_cii]
    st.caption(f"{len(view):,} / {len(hot):,}")
    layer = pdk.Layer("H3HexagonLayer", view, pickable=True, filled=True, extruded=True,
                      get_hexagon="h3", get_fill_color="fill",
                      get_elevation="cii", elevation_scale=18, opacity=0.55)
    st.pydeck_chart(pdk.Deck(
        layers=[layer],
        initial_view_state=pdk.ViewState(latitude=12.97, longitude=77.59, zoom=11, pitch=45),
        map_style="dark",
        tooltip={"html": "<b>CII {cii}</b> (rank #{cii_rank})<br/>{location}<br/>"
                         "<b>{n_violations}</b> violations · <b>{active_days}</b> days<br/>"
                         "Top: {top_violation}"},
    ), use_container_width=True, height=560)

elif section == "tab_ops":
    st.subheader("🚨 Live operations — congestion alerts & enforcement")
    st.caption("⚠️ Simulated live feed: historical hotspots replayed as real-time alerts. "
               "In production this is driven by live ANPR / e-challan feeds, with push "
               "notifications to field officers and control-room displays.")

    thr = st.slider("Trigger an alert when CII ≥", 50, 100, 75, 5)
    alerts = (hot[hot.cii >= thr].sort_values("cii", ascending=False)
              .head(20).reset_index(drop=True))

    def rec_action(c):
        if c >= 88:
            return "🚨 Deploy patrol + initiate towing"
        if c >= 78:
            return "⚠️ On-spot enforcement / challan drive"
        return "👁 Monitor + advisory signage"
    alerts["Recommended action"] = alerts["cii"].apply(rec_action)

    if st.checkbox("🔴 Live mode (auto-refresh)") and HAS_AUTOREFRESH and len(alerts):
        n = st_autorefresh(interval=2500, key="ops")
        latest = alerts.iloc[n % len(alerts)]
        st.markdown(
            "<div style='background:linear-gradient(135deg,#EF4444,#EC4899);"
            "border-radius:14px;padding:14px 18px;color:#fff;font-weight:600;'>"
            f"🔴 LIVE · {datetime.now().strftime('%H:%M:%S')} · "
            f"{latest['location'].split(',')[0]} · CII {latest['cii']:.0f} · "
            f"{latest['Recommended action']}</div>", unsafe_allow_html=True)
        st.write("")

    m = st.columns(3)
    m[0].metric("Active alerts", len(alerts))
    m[1].metric("Critical (CII ≥ 88)", int((alerts.cii >= 88).sum()))
    m[2].metric("Zones monitored", f"{len(hot):,}")

    st.dataframe(alerts[["cii_rank", "cii", "location", "junction_name", "n_violations",
                         "top_violation", "Recommended action"]].rename(columns={
        "cii_rank": "Rank", "cii": "CII", "location": "Location",
        "junction_name": "Junction", "n_violations": "Violations",
        "top_violation": "Top violation"}),
        use_container_width=True, hide_index=True, height=340)

    st.markdown("#### 🚓 Impose a regulatory action")
    if "dispatch_log" not in st.session_state:
        st.session_state.dispatch_log = []
    e1, e2 = st.columns(2)
    zone = e1.selectbox("Zone", alerts["location"].tolist() if len(alerts) else ["—"])
    act = e2.selectbox("Action", ["Deploy patrol", "Issue no-parking enforcement",
                                  "Tow & fine", "Install signage / barricade",
                                  "Escalate to control room", "Mark resolved"])
    if st.button("📨 Dispatch action"):
        st.session_state.dispatch_log.insert(0, {
            "Time": datetime.now().strftime("%H:%M:%S"),
            "Officer": st.session_state.get("user", "—"),
            "Zone": zone.split(",")[0], "Action": act})
        st.success(f"Dispatched: {act} → {zone.split(',')[0]}")
    if st.session_state.dispatch_log:
        st.markdown("**Dispatch log — this session**")
        st.dataframe(pd.DataFrame(st.session_state.dispatch_log),
                     use_container_width=True, hide_index=True, height=200)

elif section == "tab_trends":
    tr = load_trends()
    byday = load_byday()
    daily = tr[tr.kind == "daily"].sort_values("order").reset_index(drop=True)
    DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

    cursor = None
    live = st.checkbox(t("live_replay", lang), value=False)
    if live and HAS_AUTOREFRESH:
        n = st_autorefresh(interval=1200, key="replay")
        cursor = n % len(daily)
        row = daily.iloc[cursor]
        lc1, lc2 = st.columns(2)
        lc1.metric("Replay day", row["label"])
        lc2.metric("Violations that day", int(row["value"]))
    elif live and not HAS_AUTOREFRESH:
        st.caption("Install `streamlit-autorefresh` to enable live replay.")

    if cursor is not None:
        # cumulative time-lapse for the line + animated bars
        rday = daily.iloc[cursor]["label"]
        dline = daily.iloc[:cursor + 1]
        bh = (byday[(byday.dim == "hour") & (byday.date <= rday)]
              .groupby("key")["value"].sum().reset_index())
        bh.columns = ["label", "value"]
        bh["order"] = bh["label"].astype(int)
        hourly = bh.sort_values("order")
        dd = dline.copy()
        dd["dow"] = pd.to_datetime(dd["label"]).dt.dayofweek
        bw = dd.groupby("dow")["value"].sum().reindex(range(7), fill_value=0)
        dow = pd.DataFrame({"label": DOW, "value": bw.values, "order": range(7)})
        line = line_chart(dline, t("t_daily", lang), mark_last=True)
    else:
        hourly = tr[tr.kind == "hourly"].sort_values("order")
        dow = tr[tr.kind == "dow"].sort_values("order")
        line = line_chart(daily, t("t_daily", lang))

    veh = tr[tr.kind == "vehicle"].sort_values("value", ascending=False)
    vtype = tr[tr.kind == "vtype"].sort_values("value", ascending=False)

    st.plotly_chart(line, use_container_width=True)
    r1 = st.columns(2)
    with r1[0]:
        st.plotly_chart(bar_chart(hourly, t("t_hourly", lang), ramp=True), use_container_width=True)
    with r1[1]:
        st.plotly_chart(bar_chart(dow, t("t_dow", lang)), use_container_width=True)
    r2 = st.columns(2)
    with r2[0]:
        st.plotly_chart(donut(veh["label"], veh["value"], t("t_vehicle", lang)),
                        use_container_width=True)
    with r2[1]:
        st.plotly_chart(donut(vtype["label"], vtype["value"], t("t_vtype", lang)),
                        use_container_width=True)
    g = st.columns([1, 2, 1])
    with g[1]:
        conc = round(hot.head(100)["n_violations"].sum() / meta["n_records"] * 100, 1)
        st.plotly_chart(rainbow_gauge(conc, t("t_gauge", lang)), use_container_width=True)

elif section == "tab_rank":
    topn = st.slider(t("top_n_zones", lang), 5, 50, 20, 5)
    cols = ["cii_rank", "cii", "location", "junction_name", "police_station",
            "n_violations", "active_days", "persistence", "peak_share", "top_violation"]
    tbl = hot[cols].head(topn).copy()
    tbl["persistence"] = (tbl["persistence"] * 100).round(0).astype(int).astype(str) + "%"
    tbl["peak_share"] = (tbl["peak_share"] * 100).round(0).astype(int).astype(str) + "%"
    st.dataframe(tbl.rename(columns={
        "cii_rank": "Rank", "cii": "CII", "location": "Location",
        "junction_name": "Nearest junction", "police_station": "Police station",
        "n_violations": "Violations", "active_days": "Active days",
        "persistence": "Persistence", "peak_share": "Peak share",
        "top_violation": "Top violation"}),
        use_container_width=True, hide_index=True, height=520)
    st.download_button(t("dl_priorities", lang), hot[cols].head(topn).to_csv(index=False),
                       "enforcement_priorities.csv", mime="text/csv")

elif section == "tab_off":
    s = meta.get("offender_summary", {})
    o1, o2, o3 = st.columns(3)
    o1.metric(t("repeat_offenders", lang), f"{s.get('repeat_offenders', 0):,}")
    o2.metric(t("share_violations", lang), f"{s.get('repeat_share_pct', 0)}%")
    o3.metric(t("worst_vehicle", lang), f"{s.get('worst_count', 0)}")

    st.markdown("##### Offender intelligence")
    cc = st.columns(2)
    with cc[0]:
        topo = off.head(12)
        st.plotly_chart(bar_chart(
            pd.DataFrame({"label": topo["vehicle_number"], "value": topo["n_violations"]}),
            "Top 12 offenders · violations", ramp=True), use_container_width=True)
    with cc[1]:
        vt = off.groupby("vehicle_type").size().sort_values(ascending=False)
        st.plotly_chart(donut(vt.index.tolist(), vt.values.tolist(),
                              "Offenders by vehicle type"), use_container_width=True)
    zh = off.groupby("n_zones").size().reset_index(name="cnt").sort_values("n_zones")
    st.plotly_chart(bar_chart(
        pd.DataFrame({"label": zh["n_zones"].astype(str) + " zone(s)", "value": zh["cnt"]}),
        "Spatial spread · how many distinct zones each offender hits"),
        use_container_width=True)

    q = st.text_input(t("search_vehicle", lang), key="off_search")
    view = off
    if q:
        view = off[off["vehicle_number"].str.contains(q, case=False, na=False)
                   | off["top_location"].str.contains(q, case=False, na=False)]
    n_off = st.slider(t("top_n_off", lang), 5, 100, 25, 5, key="off_n")
    st.dataframe(view.head(n_off)[["rank", "vehicle_number", "n_violations", "n_zones",
                                   "vehicle_type", "top_location", "first_seen",
                                   "last_seen"]].rename(columns={
        "rank": "Rank", "vehicle_number": "Vehicle (anon.)", "n_violations": "Violations",
        "n_zones": "Zones hit", "vehicle_type": "Type", "top_location": "Most-seen location",
        "first_seen": "First seen", "last_seen": "Last seen"}),
        use_container_width=True, hide_index=True, height=460)
    st.download_button(t("dl_offenders", lang), view.head(n_off).to_csv(index=False),
                       "repeat_offenders.csv", mime="text/csv", key="off_dl")

elif section == "tab_fc":
    day = fc["forecast_for"].iat[0]
    st.caption(f"{day}")
    topf = fc.head(25).copy()
    fc_layer = pdk.Layer("ScatterplotLayer", topf, pickable=True, get_position="[lon, lat]",
                         get_radius="pred_intensity * 6 + 60",
                         get_fill_color="[244, 114, 182, 160]")
    st.pydeck_chart(pdk.Deck(
        layers=[fc_layer],
        initial_view_state=pdk.ViewState(latitude=12.97, longitude=77.59, zoom=11, pitch=0),
        map_style="dark",
        tooltip={"html": "Risk #{risk_rank} · {pred_intensity}<br/>{location}"},
    ), use_container_width=True, height=520)
    st.dataframe(topf[["risk_rank", "location", "junction_name",
                       "pred_intensity", "cii"]].rename(columns={
        "risk_rank": "Risk rank", "location": "Location", "junction_name": "Nearest junction",
        "pred_intensity": "Predicted intensity", "cii": "Current CII"}),
        use_container_width=True, hide_index=True)

st.divider()
st.caption(f"CII = severity-weighted volume (45%) + persistence (30%) + peak "
           f"concentration (25%), amplified near junctions. Forecast: LightGBM, "
           f"MAE {mm['valid_mae']} ({mm['improvement_pct']}% better than baseline).")
