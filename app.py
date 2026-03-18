import json
import os
import re
import requests
import streamlit as st
import pandas as pd

st.set_page_config(
    page_title="Branch diff reviewer",
    page_icon=":material/compare_arrows:",
    layout="wide",
)

BASE = "https://api.github.com"
CONFIG_PATH = os.path.expanduser("~/.diff-reviewer.json")


def load_config() -> dict:
    try:
        with open(CONFIG_PATH) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_config(data: dict) -> None:
    with open(CONFIG_PATH, "w") as f:
        json.dump(data, f)
    os.chmod(CONFIG_PATH, 0o600)


def _headers(token: str = "") -> dict:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    effective = token or os.getenv("GITHUB_TOKEN", "")
    if effective:
        h["Authorization"] = f"Bearer {effective}"
    return h


def parse_repo(text: str) -> str:
    text = text.strip().rstrip("/")
    m = re.search(r"github\.com/([^/]+/[^/]+?)(?:/.*)?$", text)
    return m.group(1) if m else text


def parse_ref(text: str) -> str:
    text = text.strip()
    m = re.search(r"github\.com/[^/]+/[^/]+/(?:tree|commits|releases/tag)/([^/?#\s]+)", text)
    return m.group(1) if m else text


@st.cache_data(ttl=120, show_spinner=False)
def fetch_compare(owner_repo: str, base: str, head: str, token: str = "") -> dict:
    url = f"{BASE}/repos/{owner_repo}/compare/{base}...{head}"
    resp = requests.get(url, headers=_headers(token), timeout=15)
    resp.raise_for_status()
    return resp.json()


@st.cache_data(ttl=120, show_spinner=False)
def fetch_prs_for_commit(owner_repo: str, sha: str, token: str = "") -> list:
    url = f"{BASE}/repos/{owner_repo}/commits/{sha}/pulls"
    resp = requests.get(url, headers=_headers(token), timeout=15)
    if resp.status_code == 200:
        return resp.json()
    return []


def build_rows(commits: list, owner_repo: str, token: str) -> list[dict]:
    rows = []
    for c in reversed(commits):
        sha = c["sha"]
        prs = fetch_prs_for_commit(owner_repo, sha, token)
        msg_lines = c["commit"]["message"].splitlines()
        msg = msg_lines[0][:100] + ("…" if len(msg_lines[0]) > 100 else "")
        pr_url = prs[0]["html_url"] if prs else ""
        pr_extra = f" +{len(prs)-1} more" if len(prs) > 1 else ""
        avatar = (c.get("author") or {}).get("avatar_url", "")
        rows.append({
            "SHA": c["html_url"],
            "_sha_label": sha[:7],
            "Message": msg,
            "Author": c["commit"]["author"]["name"],
            "Avatar": avatar,
            "Date": c["commit"]["author"]["date"][:10],
            "PR": pr_url,
            "PR label": (f"#{prs[0]['number']}{pr_extra}") if prs else "",
        })
    return rows


for key, default in [("repo", ""), ("base", ""), ("head", ""), ("mode", "Branches"), ("has_results", False), ("first_parent", False)]:
    st.session_state.setdefault(key, default)

with st.sidebar:
    st.title("Branch diff reviewer")
    st.caption("Compare commits between two branches or GitHub URLs.")
    st.space("small")

    cfg = load_config()
    saved_token = cfg.get("github_token", "")

    with st.expander(":material/key: GitHub token", expanded=not bool(saved_token or os.getenv("GITHUB_TOKEN"))):
        token_input = st.text_input(
            "Personal access token",
            value=saved_token,
            type="password",
            placeholder="ghp_…",
            help="Required for private repos. Overrides the GITHUB_TOKEN env var.",
        )
        col_save, col_clear = st.columns(2)
        with col_save:
            if st.button("Save token", use_container_width=True, icon=":material/save:"):
                save_config({**cfg, "github_token": token_input})
                st.toast("Token saved.", icon=":material/check_circle:")
                st.rerun()
        with col_clear:
            if st.button("Clear token", use_container_width=True, icon=":material/delete:"):
                save_config({**cfg, "github_token": ""})
                st.toast("Token cleared.", icon=":material/delete:")
                st.rerun()
        st.caption("[Create a token](https://github.com/settings/tokens) with `repo` scope.")

    effective_token = token_input or os.getenv("GITHUB_TOKEN", "")
    if effective_token:
        source = "saved" if saved_token and token_input == saved_token else "env var" if not token_input else "unsaved"
        st.caption(f":material/lock: Authenticated ({source})", help="Token will be used for API calls.")
    else:
        st.warning("No token — public repos only, 60 req/hr limit.", icon=":material/warning:")

    repo_input = st.text_input("Repository", placeholder="owner/repo  or  full GitHub URL",
                               value=st.session_state.repo)

    mode = st.segmented_control(
        "Compare mode",
        options=["Branches", "Tags"],
        default=st.session_state.mode,
        help="Choose whether to compare branches or tags.",
    )

    if mode == "Branches":
        base_input = st.text_input("Base branch", placeholder="main  or  GitHub tree URL",
                                   value=st.session_state.base)
        head_input = st.text_input("Head branch", placeholder="feature/xyz  or  GitHub tree URL",
                                   value=st.session_state.head)
    else:
        base_input = st.text_input("Base tag", placeholder="v1.0.0  or  GitHub releases/tag URL",
                                   value=st.session_state.base)
        head_input = st.text_input("Head tag", placeholder="v1.1.0  or  GitHub releases/tag URL",
                                   value=st.session_state.head)

    first_parent = st.checkbox(
        "First-parent only",
        value=st.session_state.first_parent,
        help="Show only commits on the direct ancestry chain, excluding commits merged in from other branches.",
    )

    compare_clicked = st.button("Compare", type="primary", use_container_width=True, icon=":material/compare_arrows:")

st.header("Commit diff", anchor=False)

if compare_clicked:
    st.session_state.repo = repo_input
    st.session_state.base = base_input
    st.session_state.head = head_input
    st.session_state.mode = mode or "Branches"
    st.session_state.first_parent = first_parent
    st.session_state.has_results = True

if not st.session_state.has_results:
    st.caption("Fill in the sidebar and click **Compare** to see commits.")
    st.stop()

owner_repo = parse_repo(st.session_state.repo)
base_ref = parse_ref(st.session_state.base)
head_ref = parse_ref(st.session_state.head)
mode = st.session_state.mode

if not owner_repo or not base_ref or not head_ref:
    label = "branches" if mode == "Branches" else "tags"
    st.error(f"Please fill in repository and both {label}.", icon=":material/error:")
    st.stop()

with st.spinner("Fetching commits…"):
    try:
        data = fetch_compare(owner_repo, base_ref, head_ref, effective_token)
    except requests.HTTPError as e:
        st.error(f"GitHub API error: {e.response.status_code} — {e.response.json().get('message', '')}", icon=":material/error:")
        st.stop()
    except Exception as e:
        st.error(f"Request failed: {e}", icon=":material/error:")
        st.stop()

commits = data.get("commits", [])

if st.session_state.first_parent:
    fp_shas = set()
    for c in commits:
        parents = c.get("parents", [])
        if len(parents) <= 1:
            fp_shas.add(c["sha"])
        elif parents and parents[0]["sha"] in fp_shas:
            fp_shas.add(c["sha"])
    commits = [c for c in commits if c["sha"] in fp_shas]
status = data.get("status", "")
ahead_by = data.get("ahead_by", 0)
behind_by = data.get("behind_by", 0)

col1, col2, col3 = st.columns(3)
col1.metric("Commits ahead", ahead_by, help=f"{head_ref} ahead of {base_ref}")
col2.metric("Commits behind", behind_by, help=f"{head_ref} behind {base_ref}")
col3.metric("Status", status)

st.space("small")

if not commits:
    st.success("Branches are identical — no commits to show.", icon=":material/check_circle:")
    st.stop()

st.subheader(f"{len(commits)} commit{'s' if len(commits) != 1 else ''}", anchor=False)
st.caption(f"`{owner_repo}` · `{base_ref}` → `{head_ref}`")

with st.spinner("Loading PR associations…"):
    rows = build_rows(commits, owner_repo, effective_token)

df = pd.DataFrame(rows)

st.dataframe(
    df[["Avatar", "SHA", "Message", "Author", "Date", "PR"]],
    use_container_width=True,
    hide_index=True,
    column_config={
        "Avatar": st.column_config.ImageColumn("", width=40),
        "SHA": st.column_config.LinkColumn(
            "SHA",
            display_text=r"https://github\.com/.+/commit/([a-f0-9]{7})",
            width="small",
        ),
        "Message": st.column_config.TextColumn("Message", width="large"),
        "Author": st.column_config.TextColumn("Author", width="medium"),
        "Date": st.column_config.DateColumn("Date", format="YYYY-MM-DD", width="small"),
        "PR": st.column_config.LinkColumn(
            "PR",
            display_text=r"https://github\.com/.+/pull/(\d+)",
            width="small",
        ),
    },
)
