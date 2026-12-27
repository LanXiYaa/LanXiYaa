#!/usr/bin/env python3
"""Refresh the auto-generated GitHub stats section of the profile README.

Data source: GitHub public REST + GraphQL API (token via GITHUB_TOKEN).
Only the Python standard library is used.

Usage (from the repo root):  python scripts/update_stats.py
Environment: GITHUB_TOKEN (optional but recommended), PROFILE_LOGIN (default LanXiYaa),
README_PATH (default README.md).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

LOGIN = os.environ.get("PROFILE_LOGIN", "LanXiYaa")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
README = os.environ.get("README_PATH", "README.md")
API = "https://api.github.com"
START_MARK = "<!--START_SECTION:stats-->"
END_MARK = "<!--END_SECTION:stats-->"

LOCAL_TZ = timezone(timedelta(hours=8))
LOCAL_TZ_LABEL = "UTC+8"
BAR_WIDTH = 25
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
TIME_BUCKETS = [
    # name, icon, start hour (inclusive), end hour (exclusive), "person" phrase
    ("Morning", "🌞", 6, 12, "a Morning Person"),
    ("Daytime", "☀️", 12, 18, "a Daytime Person"),
    ("Evening", "🌆", 18, 24, "an Evening Person"),
    ("Night", "🌙", 0, 6, "a Night Owl"),
]


def api_get(path):
    url = path if path.startswith("http") else API + path
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{LOGIN}-profile-stats",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return json.loads(raw.decode("utf-8")) if raw else None


def graphql(query, variables):
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": f"{LOGIN}-profile-stats",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(API + "/graphql", data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("errors"):
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


def get_paged(path):
    """Collect a paginated list endpoint (up to 10 pages of 100 items)."""
    items = []
    sep = "&" if "?" in path else "?"
    for page in range(1, 11):
        chunk = api_get(f"{path}{sep}per_page=100&page={page}")
        if not isinstance(chunk, list) or not chunk:
            break
        items.extend(chunk)
        if len(chunk) < 100:
            break
    return items


def collect(now):
    user = api_get(f"/users/{LOGIN}")
    repos = get_paged(f"/users/{LOGIN}/repos")
    own = [r for r in repos if not r.get("fork")]

    lang_bytes = {}
    commit_times = []
    since = (now - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for repo in own:
        name = repo["name"]
        try:
            langs = api_get(f"/repos/{LOGIN}/{name}/languages") or {}
            for lang, count in langs.items():
                lang_bytes[lang] = lang_bytes.get(lang, 0) + int(count)
        except Exception as exc:  # keep going with the other repositories
            print(f"warning: languages {name}: {exc}", file=sys.stderr)
        try:
            commits = get_paged(f"/repos/{LOGIN}/{name}/commits?author={LOGIN}&since={since}")
            for c in commits:
                commit = c.get("commit") or {}
                date = (commit.get("author") or {}).get("date") or (commit.get("committer") or {}).get("date")
                if date:
                    dt = datetime.fromisoformat(date.replace("Z", "+00:00")).astimezone(LOCAL_TZ)
                    commit_times.append(dt)
        except Exception as exc:
            print(f"warning: commits {name}: {exc}", file=sys.stderr)

    contributions = None
    if TOKEN:
        try:
            data = graphql(
                """
                query($login: String!, $from: DateTime!, $to: DateTime!) {
                  user(login: $login) {
                    contributionsCollection(from: $from, to: $to) {
                      contributionCalendar { totalContributions }
                    }
                  }
                }
                """,
                {
                    "login": LOGIN,
                    "from": datetime(now.year, 1, 1, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "to": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
            )
            contributions = int(
                data["user"]["contributionsCollection"]["contributionCalendar"]["totalContributions"]
            )
        except Exception as exc:
            print(f"warning: contributions: {exc}", file=sys.stderr)

    def search_total(q):
        try:
            res = api_get("/search/issues?q=" + urllib.parse.quote(q) + "&per_page=1")
            return int(res.get("total_count", 0))
        except Exception as exc:
            print(f"warning: search {q}: {exc}", file=sys.stderr)
            return None

    return {
        "user": user,
        "repos": repos,
        "own": own,
        "lang_bytes": lang_bytes,
        "commit_times": commit_times,
        "contributions": contributions,
        "prs": search_total(f"author:{LOGIN} is:pr"),
        "issues": search_total(f"author:{LOGIN} is:issue"),
    }


def pct_bar(pct):
    filled = int(round(pct / 100.0 * BAR_WIDTH))
    filled = max(0, min(BAR_WIDTH, filled))
    return "█" * filled + "░" * (BAR_WIDTH - filled)


def human_bytes(n):
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f} GB"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f} MB"
    if n >= 1_000:
        return f"{n / 1_000:.1f} kB"
    return f"{n} B"


def badge(label, message):
    label_q = urllib.parse.quote(str(label).replace("-", "--"), safe="")
    msg_q = urllib.parse.quote(str(message).replace("-", "--"), safe="")
    return f"![{label}](https://img.shields.io/badge/{label_q}-{msg_q}-blue?style=flat)"


def render(data, now):
    user, own = data["user"], data["own"]
    public_repos = int(user.get("public_repos", len(data["repos"])))
    followers = int(user.get("followers", 0))
    following = int(user.get("following", 0))
    stars = sum(int(r.get("stargazers_count", 0)) for r in own)
    forks_earned = sum(int(r.get("forks_count", 0)) for r in own)
    storage_kb = sum(int(r.get("size", 0)) for r in own)
    storage = human_bytes(storage_kb * 1024)
    lang_bytes = data["lang_bytes"]
    total_commits = len(data["commit_times"])

    badges = []
    if data["contributions"] is not None:
        badges.append(badge("Contributions", data["contributions"]))
    badges += [
        badge("Public Repos", public_repos),
        badge("Stars Earned", stars),
        badge("Followers", followers),
    ]

    out = [" ".join(badges), "", "**🐱 My GitHub Data**", ""]
    facts = [f"📦 {storage} used in GitHub's Storage"]
    if data["contributions"] is not None:
        noun = "Contribution" if data["contributions"] == 1 else "Contributions"
        facts.append(f"🏆 {data['contributions']} {noun} in {now.year}")
    noun = "Commit" if total_commits == 1 else "Commits"
    facts.append(f"🧾 {total_commits} {noun} in the last 12 months")
    noun = "Repository" if public_repos == 1 else "Repositories"
    facts.append(f"📜 {public_repos} Public {noun} ({len(own)} original)")
    noun = "Star" if stars == 1 else "Stars"
    facts.append(f"⭐ {stars} {noun} Earned" + (f" · 🍴 {forks_earned} Forks" if forks_earned else ""))
    noun = "Follower" if followers == 1 else "Followers"
    facts.append(f"👥 {followers} {noun} · {following} Following")
    open_source = []
    if data["prs"] is not None:
        noun = "Pull Request" if data["prs"] == 1 else "Pull Requests"
        open_source.append(f"{data['prs']} {noun}")
    if data["issues"] is not None:
        noun = "Issue" if data["issues"] == 1 else "Issues"
        open_source.append(f"{data['issues']} {noun}")
    if open_source:
        facts.append("🌱 " + " · ".join(open_source) + " opened")
    for i, fact in enumerate(facts):
        if i:
            out.append(">")
        out.append("> " + fact)

    if total_commits:
        hour_counts = {b[0]: 0 for b in TIME_BUCKETS}
        weekday_counts = {d: 0 for d in WEEKDAYS}
        for dt in data["commit_times"]:
            weekday_counts[dt.strftime("%A")] += 1
            for name, _icon, start, end, _phrase in TIME_BUCKETS:
                if start <= dt.hour < end:
                    hour_counts[name] += 1
                    break

        dominant = max(TIME_BUCKETS, key=lambda b: hour_counts[b[0]])
        out += ["", f"**{dominant[1]} I'm {dominant[4]}** · {LOCAL_TZ_LABEL}", "", "```text"]
        for name, icon, _start, _end, _phrase in TIME_BUCKETS:
            n = hour_counts[name]
            pct = n / total_commits * 100
            out.append(f"{icon} {name:<8}{n:>3} commits  {pct_bar(pct)}  {pct:5.2f} %")
        out.append("```")

        best_day = max(WEEKDAYS, key=lambda d: weekday_counts[d])
        out += ["", f"**📅 I'm Most Productive on {best_day}**", "", "```text"]
        for day in WEEKDAYS:
            n = weekday_counts[day]
            pct = n / total_commits * 100
            out.append(f"{day:<9}{n:>3} commits  {pct_bar(pct)}  {pct:5.2f} %")
        out.append("```")

    if lang_bytes:
        total_bytes = sum(lang_bytes.values())
        top = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)[:5]
        out += ["", f"**💻 I Mostly Code in {top[0][0]}**", "", "```text"]
        for lang, size in top:
            pct = size / total_bytes * 100
            out.append(f"{lang:<12}{human_bytes(size):>10}  {pct_bar(pct)}  {pct:5.2f} %")
        out.append("```")

    out += ["", f"_Last updated on {now.strftime('%Y-%m-%d %H:%M')} UTC_"]
    return "\n".join(out)


def main():
    now = datetime.now(timezone.utc)
    with open(README, "r", encoding="utf-8") as fh:
        text = fh.read()
    if START_MARK not in text or END_MARK not in text:
        print(f"error: stats markers not found in {README}", file=sys.stderr)
        return 1
    head, rest = text.split(START_MARK, 1)
    _, tail = rest.split(END_MARK, 1)

    data = collect(now)
    body = render(data, now)
    new_text = f"{head}{START_MARK}\n{body}\n{END_MARK}{tail}"
    with open(README, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(new_text)
    print(
        f"updated {README}: repos={len(data['repos'])} own={len(data['own'])} "
        f"commits={len(data['commit_times'])} contributions={data['contributions']} "
        f"prs={data['prs']} issues={data['issues']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
