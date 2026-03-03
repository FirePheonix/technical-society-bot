import logging
import os
from dataclasses import dataclass

import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

LEETCODE_GQL = "https://leetcode.com/graphql"
CODEFORCES_RATING_API = "https://codeforces.com/api/user.rating"

# Eligibility thresholds — configurable via .env
MIN_LC_SOLVED   = int(os.getenv("MIN_LC_SOLVED",   100))
MIN_LC_CONTESTS = int(os.getenv("MIN_LC_CONTESTS",   2))
MIN_CF_CONTESTS = int(os.getenv("MIN_CF_CONTESTS",   2))

# Shared session with browser-like User-Agent (LeetCode blocks plain Python UA)
_SESSION = requests.Session()
_SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Content-Type": "application/json",
    "Referer": "https://leetcode.com",
})


@dataclass
class Stats:
    lc_solved:   int = 0
    lc_contests: int = 0
    cf_contests: int = 0
    lc_error:    str | None = None
    cf_error:    str | None = None

    @property
    def fetch_succeeded(self) -> bool:
        return self.lc_error is None and self.cf_error is None


def fetch_lc_solved(username: str) -> int:
    """Return total accepted submissions across all difficulties."""
    query = """
    query userPublicProfile($username: String!) {
      matchedUser(username: $username) {
        submitStats: submitStatsGlobal {
          acSubmissionNum {
            difficulty
            count
          }
        }
      }
    }
    """
    resp = _SESSION.post(
        LEETCODE_GQL,
        json={"query": query, "variables": {"username": username}},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()

    matched = data.get("data", {}).get("matchedUser")
    if matched is None:
        raise ValueError(f"LeetCode user '{username}' not found")

    for entry in matched.get("submitStats", {}).get("acSubmissionNum", []):
        if entry.get("difficulty") == "All":
            return int(entry["count"])
    return 0


def fetch_lc_contests(username: str) -> int:
    """Return the number of LeetCode contests attended."""
    query = """
    query userContestRankingInfo($username: String!) {
      userContestRanking(username: $username) {
        attendedContestsCount
      }
    }
    """
    resp = _SESSION.post(
        LEETCODE_GQL,
        json={"query": query, "variables": {"username": username}},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()

    ranking = data.get("data", {}).get("userContestRanking")
    if ranking is None:
        return 0  # user never participated in contests
    return int(ranking.get("attendedContestsCount", 0))


def fetch_cf_contests(handle: str) -> int:
    """Return the number of Codeforces rated contests attended."""
    resp = requests.get(
        CODEFORCES_RATING_API,
        params={"handle": handle},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()

    if data.get("status") != "OK":
        comment = data.get("comment", "Unknown error")
        raise ValueError(f"Codeforces API error for '{handle}': {comment}")

    return len(data.get("result", []))


def fetch_all_stats(lc_username: str, cf_handle: str) -> Stats:
    """
    Fetch all stats, capturing exceptions into Stats.lc_error / Stats.cf_error
    so the caller can produce a user-friendly message without crashing.
    """
    stats = Stats()

    try:
        stats.lc_solved = fetch_lc_solved(lc_username)
        logger.info("LC solved for %s: %d", lc_username, stats.lc_solved)
    except Exception as exc:
        logger.warning("fetch_lc_solved failed for %s: %s", lc_username, exc)
        stats.lc_error = str(exc)
        return stats  # no point fetching contests if user not found

    try:
        stats.lc_contests = fetch_lc_contests(lc_username)
        logger.info("LC contests for %s: %d", lc_username, stats.lc_contests)
    except Exception as exc:
        logger.warning("fetch_lc_contests failed for %s: %s", lc_username, exc)
        stats.lc_error = str(exc)

    try:
        stats.cf_contests = fetch_cf_contests(cf_handle)
        logger.info("CF contests for %s: %d", cf_handle, stats.cf_contests)
    except Exception as exc:
        logger.warning("fetch_cf_contests failed for %s: %s", cf_handle, exc)
        stats.cf_error = str(exc)

    return stats


def check_eligibility(stats: Stats) -> bool:
    return (
        stats.lc_solved   >= MIN_LC_SOLVED
        and stats.lc_contests >= MIN_LC_CONTESTS
        and stats.cf_contests >= MIN_CF_CONTESTS
    )


def build_result_message(lc_username: str, cf_handle: str, stats: Stats) -> str:
    lines = ["*Eligibility Check Result*\n"]

    lines.append(f"LeetCode: {lc_username}")
    if stats.lc_error:
        lines.append(f"  Error: {stats.lc_error}")
    else:
        lc_ok = "✓" if stats.lc_solved   >= MIN_LC_SOLVED   else "✗"
        ct_ok = "✓" if stats.lc_contests >= MIN_LC_CONTESTS else "✗"
        lines.append(f"  Solved:   {stats.lc_solved} (need {MIN_LC_SOLVED}) {lc_ok}")
        lines.append(f"  Contests: {stats.lc_contests} (need {MIN_LC_CONTESTS}) {ct_ok}")

    lines.append(f"\nCodeforces: {cf_handle}")
    if stats.cf_error:
        lines.append(f"  Error: {stats.cf_error}")
    else:
        cf_ok = "✓" if stats.cf_contests >= MIN_CF_CONTESTS else "✗"
        lines.append(f"  Contests: {stats.cf_contests} (need {MIN_CF_CONTESTS}) {cf_ok}")

    if stats.fetch_succeeded:
        eligible = check_eligibility(stats)
        if eligible:
            lines.append("\nVerdict: *ELIGIBLE* ✓")
            lines.append("You are eligible. Admin will add you to group.")
        else:
            lines.append("\nVerdict: *NOT ELIGIBLE* ✗")
            lines.append("Please meet the minimum criteria and try again.")
    else:
        lines.append("\nCould not determine eligibility due to fetch errors.")

    return "\n".join(lines)
