import streamlit as st


def apply_theme():
    st.html('''<style>
    :root { --ac-accent:#9b91ff; }
    .stApp { background:#111218; }
    [data-testid="stHeader"] { background:transparent; pointer-events:none; }
    [data-testid="stHeader"] button { pointer-events:auto; }
    [data-testid="stToolbar"], [data-testid="stToolbar"] * { pointer-events:none!important; }
    [data-testid="stAppDeployButton"], #MainMenu { display:none; }
    [data-testid="stSidebar"] { background:#171820; border-right:1px solid #252734; }
    .stMainBlockContainer { padding:1.3rem 1.6rem 4rem; max-width:1920px; }
    [data-testid="stSidebarContent"] { padding-top:.8rem; }
    h1 { font-size:1.65rem!important; font-weight:650!important; letter-spacing:-.04em; padding-bottom:.35rem!important; }
    h2 { font-size:1.1rem!important; font-weight:600!important; }
    h3 { font-size:.98rem!important; font-weight:600!important; }
    p,li,label { font-size:.88rem; }
    [data-testid="stCaptionContainer"] { color:#999caf; }
    [data-testid="stVerticalBlock"] { gap:.65rem; }
    [data-testid="stVerticalBlockBorderWrapper"] > div { border-color:#2b2d3b!important; border-radius:10px; }
    .stButton button,.stDownloadButton button { min-height:2.2rem; border-radius:7px; font-size:.84rem; }
    [data-testid="stSidebar"] .stButton button { justify-content:flex-start; width:100%; border:0; }
    [data-testid="stSidebar"] button:disabled { background:#2b283e!important; color:#cdc6ff!important; opacity:1!important; }
    [data-testid="stExpander"] { border-color:#2b2d3b; }
    [data-testid="stMetricValue"] { font-size:1.5rem; }
    .st-key-editor-actions { position:sticky; bottom:0; z-index:30; background:#191a24;
        border:1px solid #343645; border-radius:10px; padding:.65rem 1rem; box-shadow:0 -8px 24px #0003; }
    .st-key-editor-inspector { background:#191a22; padding:.8rem; border-radius:10px; }
    .ac-brand { font-size:1.28rem; font-weight:750; letter-spacing:-.05em; margin:.1rem 0; }
    .ac-brand span { color:#9b91ff; }
    .ac-kicker { text-transform:uppercase; font-size:.65rem; letter-spacing:.14em; color:#9396ab; }
    @media(max-width:900px) { .stMainBlockContainer {padding:1rem .75rem 3rem;}
        .st-key-editor-actions {position:static;} }
    </style>''')
