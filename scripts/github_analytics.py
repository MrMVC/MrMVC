"""Generate a public, aggregate-only GitHub analytics SVG."""
import datetime as dt
import html
import json
import os
import pathlib
import sys
import urllib.request
from collections import Counter

LOGIN = "MrMVC"
UTC = dt.timezone.utc
COLORS = ("#A855F7", "#38BDF8", "#D946EF", "#818CF8", "#2DD4BF")

def request(path, payload=None):
    token = os.environ["GITHUB_TOKEN"]
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        "https://api.github.com" + path, data=data,
        headers={"Authorization": "Bearer " + token,
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json",
                 "User-Agent": "MrMVC-Analytics",
                 "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)

def graphql(query, **variables):
    result = request("/graphql", {"query": query, "variables": variables})
    if result.get("errors") or not result.get("data"):
        raise RuntimeError("GitHub GraphQL request failed; retaining previous card.")
    return result["data"]["user"]

def streaks(days, today):
    longest = current = 0
    run = 0
    previous = None
    for date in sorted(d for d, n in days.items() if n > 0 and d <= today):
        run = run + 1 if previous and date == previous + dt.timedelta(days=1) else 1
        longest = max(longest, run)
        previous = date
    if previous in (today, today - dt.timedelta(days=1)):
        current = run
    return current, longest

def collect(now):
    account = graphql("""query($login:String!){
      user(login:$login){createdAt repositories(privacy:PUBLIC,ownerAffiliations:[OWNER]){totalCount}}
    }""", login=LOGIN)
    created = dt.datetime.fromisoformat(account["createdAt"].replace("Z", "+00:00"))
    totals = Counter()
    days = {}
    for year in range(created.year, now.year + 1):
        start = max(created, dt.datetime(year, 1, 1, tzinfo=UTC))
        end = min(now, dt.datetime(year, 12, 31, 23, 59, 59, tzinfo=UTC))
        if end <= start:
            continue
        result = graphql("""query($login:String!,$from:DateTime!,$to:DateTime!){
          user(login:$login){contributionsCollection(from:$from,to:$to){
            totalCommitContributions totalPullRequestContributions
            restrictedContributionsCount
            contributionCalendar{weeks{contributionDays{date contributionCount}}}
          }}
        }""", login=LOGIN, **{"from":start.isoformat(), "to":end.isoformat()})["contributionsCollection"]
        totals["commits"] += result["totalCommitContributions"]
        totals["prs"] += result["totalPullRequestContributions"]
        totals["restricted"] += result["restrictedContributionsCount"]
        for week in result["contributionCalendar"]["weeks"]:
            for day in week["contributionDays"]:
                date = dt.date.fromisoformat(day["date"])
                if start.date() <= date <= end.date():
                    days[date] = day["contributionCount"]
    totals["contributions"] = sum(days.values())
    totals["current"], totals["longest"] = streaks(days, now.date())
    totals["repos"] = account["repositories"]["totalCount"]
    languages = Counter()
    cursor = None
    while True:
        page = graphql("""query($login:String!,$cursor:String){
          user(login:$login){repositories(first:50,after:$cursor,privacy:PUBLIC,
          ownerAffiliations:[OWNER],isFork:false){
            nodes{isPrivate languages(first:100){edges{size node{name}}}}
            pageInfo{hasNextPage endCursor}
          }}
        }""", login=LOGIN, cursor=cursor)["repositories"]
        for repo in page["nodes"]:
            if not repo["isPrivate"]:
                for edge in repo["languages"]["edges"]:
                    languages[edge["node"]["name"]] += edge["size"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]
    return totals, languages

def render(totals, languages, today):
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="418" viewBox="0 0 760 418" role="img" aria-labelledby="title desc">',
             '<title id="title">MrMVC Developer Analytics</title>',
             '<desc id="desc">Aggregate GitHub activity and public repository languages.</desc>',
             '<defs><linearGradient id="accent"><stop stop-color="#A855F7"/><stop offset="1" stop-color="#D946EF"/></linearGradient><pattern id="grid" width="24" height="24" patternUnits="userSpaceOnUse"><path d="M24 0H0V24" fill="none" stroke="#A855F7" stroke-opacity=".055"/></pattern></defs>',
             '<rect x="1" y="1" width="758" height="416" rx="18" fill="#09070F" stroke="#30213F"/>',
             '<rect x="2" y="2" width="756" height="414" rx="17" fill="url(#grid)"/>',
             '<rect x="24" y="24" width="4" height="44" rx="2" fill="url(#accent)"/>']
    def text(x, y, value, size=13, color="#BDAACB", weight=400, anchor="start"):
        parts.append(f'<text x="{x}" y="{y}" font-family="Segoe UI, Arial, sans-serif" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{html.escape(str(value))}</text>')
    text(40, 43, "MrMVC / Developer Analytics", 23, "#E9D5FF", 700)
    text(40, 64, "ACCOUNT HISTORY  /  GITHUB-VISIBLE ACTIVITY", 10, "#A855F7", 600)
    text(734, 42, "LIVE DATA", 10, "#C084FC", 600, "end")
    metrics = [("Total contributions", "contributions"), ("Visible commits", "commits"),
               ("Public repositories", "repos"), ("Visible pull requests", "prs"),
               ("Current streak", "current"), ("Longest streak", "longest")]
    for i, (label, key) in enumerate(metrics):
        x = 24 + (i % 3) * 241
        y = 86 + (i // 3) * 79
        parts.append(f'<rect x="{x}" y="{y}" width="230" height="70" rx="10" fill="#120D1C" stroke="#2B1D3B"/>')
        text(x+13, y+20, label, 12)
        val = f"{totals[key]:,}" + (" d" if key in ("current", "longest") else "")
        text(x+13, y+50, val, 25, "#E9D5FF", 700)
    text(24, 268, "MOST USED LANGUAGES", 11, "#C084FC", 700)
    text(736, 268, "PUBLIC REPOSITORIES ONLY · BY CODE BYTES", 9, "#BDAACB", 400, "end")
    ordered = languages.most_common(5)
    total_bytes = sum(languages.values())
    if total_bytes:
        other = total_bytes - sum(n for _, n in ordered)
        if other:
            ordered.append(("Other", other))
        pos = 24.0
        for i, (_, count) in enumerate(ordered):
            w = 712 * count / total_bytes
            color = COLORS[i] if i < len(COLORS) else "#51445F"
            parts.append(f'<rect x="{pos:.3f}" y="281" width="{w:.3f}" height="8" fill="{color}"/>')
            pos += w
        for i, (name, count) in enumerate(ordered):
            x = 24 + (i % 3) * 241
            y = 312 + (i // 3) * 23
            color = COLORS[i] if i < len(COLORS) else "#51445F"
            parts.append(f'<circle cx="{x+5}" cy="{y-4}" r="4" fill="{color}"/>')
            text(x+15, y, name[:22], 12, "#E9D5FF", 500)
            text(x+222, y, f"{100*count/total_bytes:.1f}%", 11, "#BDAACB", 400, "end")
    else:
        text(24, 312, "No public language data available.")
    parts.append('<path d="M24 354H736" stroke="#30213F"/>')
    text(24, 374, "Contribution totals include anonymized private activity when exposed by GitHub.", 11)
    text(24, 393, "Commit/PR counts reflect visible contribution records; streaks use calendar days.", 10)
    text(736, 393, f"UTC {today.isoformat()}", 10, "#A855F7", 600, "end")
    parts.append("</svg>")
    return "\n".join(parts) + "\n"

def main():
    if "--self-test" in sys.argv:
        import xml.etree.ElementTree as ET
        today = dt.date(2026, 12, 6)
        assert streaks({today-dt.timedelta(days=i):1 for i in (1,2,4,5,6)},today) == (2,3)
        assert streaks({today-dt.timedelta(days=2):1},today) == (0,1)
        assert streaks({},today) == (0,0)
        sample = render(Counter(contributions=7,commits=4,prs=1,repos=2,current=2,longest=3), Counter({"A&B":60,"Python":40}), today)
        ET.fromstring(sample)
        assert "A&amp;B" in sample
        print("Analytics self-test passed.")
        return
    now = dt.datetime.now(UTC)
    totals, languages = collect(now)
    output = pathlib.Path("assets/github-analytics.svg")
    output.parent.mkdir(exist_ok=True)
    temporary = output.with_suffix(".tmp")
    temporary.write_text(render(totals, languages, now.date()), encoding="utf-8")
    temporary.replace(output)
    print("Analytics SVG generated successfully.")

if __name__ == "__main__":
    main()
