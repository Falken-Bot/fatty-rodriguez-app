import os
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()

ESPN_SCOREBOARD_ENDPOINTS = {
    "NBA": "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
    "NHL": "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard",
    "NFL": "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard",
    "NCAAF": "https://site.api.espn.com/apis/site/v2/sports/football/college-football/scoreboard",
}

ESPN_SUMMARY_PATHS = {
    "NBA": ("basketball", "nba"),
    "NHL": ("hockey", "nhl"),
    "NFL": ("football", "nfl"),
    "NCAAF": ("football", "college-football"),
}


def get_supabase_endpoint():
    base = SUPABASE_URL.rstrip("/")
    if base.endswith("/rest/v1"):
        return base
    return f"{base}/rest/v1"


def american_to_decimal(odds_val):
    if odds_val > 0:
        return (odds_val / 100.0) + 1.0
    return (100.0 / abs(odds_val)) + 1.0


def parse_american_odds(odds_str):
    if odds_str is None:
        return None
    s = str(odds_str).strip().upper()
    if s == "EVEN":
        return 100
    try:
        return int(s.replace("+", ""))
    except ValueError:
        return None


def format_american_odds(odds_val):
    return f"+{odds_val}" if odds_val > 0 else str(odds_val)


def calculate_combined_american_odds(odds1_str, odds2_str):
    o1 = parse_american_odds(odds1_str)
    o2 = parse_american_odds(odds2_str)
    if o1 is None or o2 is None:
        return "N/A"
    combined_dec = american_to_decimal(o1) * american_to_decimal(o2)
    if combined_dec >= 2.0:
        american = round((combined_dec - 1.0) * 100)
    else:
        american = round(-100.0 / (combined_dec - 1.0))
    return f"+{american}" if american > 0 else str(american)


def fetch_scoreboard_events(sport_key):
    url = ESPN_SCOREBOARD_ENDPOINTS.get(sport_key)
    if not url:
        return []
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        res = requests.get(url, headers=headers, timeout=10)
        if res.status_code == 200:
            return res.json().get("events", []) or []
    except Exception as e:
        print(f"Error fetching {sport_key} scoreboard: {e}")
    return []


def filter_games_for_today(events):
    eastern = ZoneInfo("America/New_York")
    today_str = datetime.now(eastern).strftime("%Y-%m-%d")
    filtered = []
    for ev in events:
        raw_date = ev.get("date", "")
        if not raw_date:
            continue
        try:
            dt_utc = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
            dt_et = dt_utc.astimezone(eastern)
            if dt_et.strftime("%Y-%m-%d") == today_str:
                filtered.append(ev)
        except Exception:
            continue
    return filtered


def extract_team_record_summary(competitor):
    records = competitor.get("records", [])
    if not isinstance(records, list):
        return ""
    for rec in records:
        name = (rec.get("name") or rec.get("type") or "").lower()
        summary = rec.get("summary")
        if summary and ("overall" in name or "total" in name or name == ""):
            return summary
    for rec in records:
        if rec.get("summary"):
            return rec.get("summary")
    return ""


def extract_even_money_candidates(events, sport_key):
    candidates = []
    for ev in events:
        event_id = ev.get("id", "")
        competitions = ev.get("competitions", []) or []
        if not competitions:
            continue
        comp = competitions[0]
        competitors = comp.get("competitors", []) or []
        if len(competitors) < 2:
            continue

        home_comp = next((c for c in competitors if c.get("homeAway") == "home"), competitors[0])
        away_comp = next((c for c in competitors if c.get("homeAway") == "away"), competitors[1])

        home_team = home_comp.get("team", {}).get("displayName", "Home")
        away_team = away_comp.get("team", {}).get("displayName", "Away")
        home_rec = extract_team_record_summary(home_comp)
        away_rec = extract_team_record_summary(away_comp)
        matchup = f"{away_team} @ {home_team}"

        odds_list = comp.get("odds", []) or []
        if not odds_list:
            continue
        odds_obj = odds_list[0] or {}
        home_ml = (odds_obj.get("homeTeamOdds") or {}).get("moneyLine")
        away_ml = (odds_obj.get("awayTeamOdds") or {}).get("moneyLine")

        sides = [
            (home_team, home_ml, home_rec, away_rec),
            (away_team, away_ml, away_rec, home_rec),
        ]
        for team_name, ml_raw, sel_rec, opp_rec in sides:
            odds_val = parse_american_odds(ml_raw)
            if odds_val is None:
                continue
            if -130 <= odds_val <= 130:
                even_dist = abs(odds_val - 100) if odds_val > 0 else abs(abs(odds_val) - 100)
                candidates.append({
                    "event_id": event_id,
                    "sport_key": sport_key,
                    "sport_name": sport_key,
                    "matchup": matchup,
                    "selected_team": team_name,
                    "selected_record": sel_rec,
                    "opponent_record": opp_rec,
                    "odds_val": odds_val,
                    "selected_odds": format_american_odds(odds_val),
                    "even_distance": even_dist,
                })
    return candidates


def run_head_to_head_metrics(candidate):
    h_odds = candidate["odds_val"]
    dec = american_to_decimal(h_odds)
    prob = (1.0 / dec) * 100.0

    base_score = 50.0
    corridor_bonus = 3.5
    sweet_spot_bonus = 4.0 if -115 <= h_odds <= 105 else 0.0
    prob_bonus = round(prob * 0.1, 2)
    total_score = round(base_score + corridor_bonus + sweet_spot_bonus + prob_bonus, 2)

    candidate["dec_odds"] = round(dec, 3)
    candidate["implied_prob"] = round(prob, 1)
    candidate["metric_score"] = total_score
    return candidate


def fetch_summary_handicap_bits(sport_key, event_id, team_name):
    path_info = ESPN_SUMMARY_PATHS.get(sport_key)
    if not path_info or not event_id:
        return []

    sport_p, league_p = path_info
    url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_p}/{league_p}/summary?event={event_id}"
    headers = {"User-Agent": "Mozilla/5.0"}
    bits = []

    try:
        res = requests.get(url, headers=headers, timeout=6)
        if res.status_code != 200:
            return bits
        data = res.json()

        for group in data.get("leaders", []) or []:
            cat = group.get("displayName") or group.get("shortDisplayName") or "Leader"
            for team_block in group.get("leaders", []) or []:
                t_info = team_block.get("team", {})
                t_label = (t_info.get("displayName") or t_info.get("shortDisplayName") or "").lower()
                if team_name.lower() in t_label or t_label in team_name.lower():
                    top_list = team_block.get("leaders", []) or []
                    if top_list:
                        athlete = top_list[0].get("athlete", {}).get("displayName")
                        val = top_list[0].get("displayValue")
                        if athlete and val:
                            bits.append(f"{cat} leader: {athlete} ({val})")
                            break

        team_injuries = []
        for inj_group in data.get("injuries", []) or []:
            t_label = (inj_group.get("team", {}).get("displayName") or "").lower()
            if team_name.lower() in t_label or t_label in team_name.lower():
                for entry in (inj_group.get("injuries", []) or [])[:3]:
                    player = entry.get("athlete", {}).get("displayName")
                    status = entry.get("status") or entry.get("type", {}).get("description")
                    if player and status:
                        team_injuries.append(f"{player} ({status})")
        if team_injuries:
            bits.append("Injuries: " + ", ".join(team_injuries))
    except Exception:
        pass

    return bits


def build_handicap_paragraph(leg, role_label):
    if not leg:
        return "No third candidate available in the -130 to +130 corridor."

    team = leg["selected_team"]
    odds = leg["selected_odds"]
    matchup = leg["matchup"]
    sport = leg["sport_name"]
    prob = round((1.0 / american_to_decimal(leg["odds_val"])) * 100.0, 1)

    rec_str = f" ({leg['selected_record']})" if leg.get("selected_record") else ""
    opp_rec_str = f" ({leg['opponent_record']})" if leg.get("opponent_record") else ""
    extra_bits = fetch_summary_handicap_bits(leg["sport_key"], leg.get("event_id"), team)

    parts = [
        f"{team}{rec_str} is priced at {odds} ({prob}% implied win probability) in a {sport} matchup ({matchup}{opp_rec_str})."
    ]
    if extra_bits:
        parts.append("ESPN notes: " + "; ".join(extra_bits) + ".")
    if role_label == "DROPPED":
        parts.append("Distilled out of the final 2-leg card after cross-sport/metric ranking.")

    return " ".join(parts)


def save_parlay_to_supabase(leg1, leg2, dropped_leg, h1, h2, h3):
    eastern = ZoneInfo("America/New_York")
    event_date = datetime.now(eastern).strftime("%Y-%m-%d")
    endpoint = get_supabase_endpoint()

    check_url = f"{endpoint}/bets?event_date=eq.{event_date}&select=id"
    get_headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
    }
    try:
        existing_res = requests.get(check_url, headers=get_headers, timeout=10)
        if existing_res.status_code == 200 and existing_res.json():
            print(f"Parlay for {event_date} already exists in Supabase. Skipping duplicate insertion.")
            return
    except Exception as e:
        print(f"Exception checking existing records: {e}")

    l1_str = f"LEG1: {leg1['sport_name']} | {leg1['matchup']} | Pick: {leg1['selected_team']} ({leg1['selected_odds']})"
    l2_str = f"LEG2: {leg2['sport_name']} | {leg2['matchup']} | Pick: {leg2['selected_team']} ({leg2['selected_odds']})"
    if dropped_leg:
        l3_str = f"DROPPED: {dropped_leg['sport_name']} | {dropped_leg['matchup']} | Pick: {dropped_leg['selected_team']} ({dropped_leg['selected_odds']})"
    else:
        l3_str = "DROPPED: No third candidate available"

    full_pick_payload = (
        f"{l1_str} || {l2_str} || {l3_str} "
        f"|| HANDICAP1: {h1} || HANDICAP2: {h2} || HANDICAP3: {h3}"
    )

    data = {
        "event_date": event_date,
        "sport": f"{leg1['sport_name']} / {leg2['sport_name']}",
        "matchup": f"{leg1['matchup']} / {leg2['matchup']}",
        "odds": calculate_combined_american_odds(leg1["selected_odds"], leg2["selected_odds"]),
        "pick": full_pick_payload,
        "wager_amount": 2.00,
        "status": "pending",
    }

    url = f"{endpoint}/bets"
    post_headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal",
    }
    try:
        res = requests.post(url, json=data, headers=post_headers, timeout=10)
        if res.status_code in (200, 201):
            print("Successfully saved daily even-money parlay with ESPN handicap notes to Supabase.")
        else:
            print(f"Failed saving to Supabase ({res.status_code}): {res.text}")
    except Exception as e:
        print(f"Exception writing to Supabase: {e}")


def main():
    print("Initiating Independent-Side Even-Money Scan...")
    all_candidates = []

    for sport in list(ESPN_SCOREBOARD_ENDPOINTS.keys()):
        raw_events = fetch_scoreboard_events(sport)
        today_events = filter_games_for_today(raw_events)
        print(f"Found {len(today_events)} active today game(s) for {sport}")
        all_candidates.extend(extract_even_money_candidates(today_events, sport))

    if not all_candidates:
        print("No active pick candidates found within the strict even-money corridor (-130 to +130).")
        return

    all_candidates.sort(key=lambda x: x["even_distance"])
    evaluated_candidates = [run_head_to_head_metrics(c) for c in all_candidates]
    evaluated_candidates.sort(key=lambda x: x["metric_score"], reverse=True)

    leg1 = evaluated_candidates[0]
    leg2 = None
    dropped_leg = None

    for c in evaluated_candidates[1:]:
        if c["matchup"] == leg1["matchup"]:
            continue
        if c["sport_key"] != leg1["sport_key"]:
            leg2 = c
            break

    if not leg2:
        print("Error: No valid cross-sport second leg found within the even-money corridor. Aborting.")
        return

    for c in evaluated_candidates[1:]:
        if c["matchup"] == leg1["matchup"] or c["matchup"] == leg2["matchup"]:
            continue
        dropped_leg = c
        break

    print("Fetching post-pick ESPN handicap writeups...")
    h1 = build_handicap_paragraph(leg1, "LEG1")
    h2 = build_handicap_paragraph(leg2, "LEG2")
    h3 = build_handicap_paragraph(dropped_leg, "DROPPED")

    save_parlay_to_supabase(leg1, leg2, dropped_leg, h1, h2, h3)


if __name__ == "__main__":
    main()
