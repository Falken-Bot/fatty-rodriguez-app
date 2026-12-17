import os
import requests
from datetime import datetime
from zoneinfo import ZoneInfo

SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")

# ESPN Scoreboard and Summary API Path Mappings (WNBA and MLB excluded)
ESPN_SCOREBOARD_ENDPOINTS = {
    "basketball_nba": "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard",
    "icehockey_nhl": "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard",
    "americanfootball_nfl": "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard",
    "americanfootball_ncaaf": "https://site.api.espn.com/apis/site/v2/sports/football/college-football/scoreboard"
}

ESPN_SUMMARY_PATHS = {
    "basketball_nba": ("basketball", "nba"),
    "icehockey_nhl": ("hockey", "nhl"),
    "americanfootball_nfl": ("football", "nfl"),
    "americanfootball_ncaaf": ("football", "college-football")
}

ESPN_CORE_PATHS = {
    "basketball_nba": ("basketball", "nba"),
    "icehockey_nhl": ("hockey", "nhl"),
    "americanfootball_nfl": ("football", "nfl"),
    "americanfootball_ncaaf": ("football", "college-football")
}

SPORT_DISPLAY_NAMES = {
    "basketball_nba": "NBA",
    "icehockey_nhl": "NHL",
    "americanfootball_nfl": "NFL",
    "americanfootball_ncaaf": "NCAAF"
}

def safe_int(val):
    if val is None:
        return None
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return None

def american_to_decimal(odds):
    if odds > 0:
        return (odds / 100) + 1
    else:
        return (100 / abs(odds)) + 1

def decimal_to_american(dec):
    if dec >= 2.0:
        return round((dec - 1) * 100)
    else:
        return round(-100 / (dec - 1))

def calculate_combined_american_odds(odds1_str, odds2_str):
    def parse_odds(o_str):
        clean = o_str.replace('+', '')
        return int(clean)
    
    o1 = parse_odds(odds1_str)
    o2 = parse_odds(odds2_str)
    
    dec1 = american_to_decimal(o1)
    dec2 = american_to_decimal(o2)
    combined_dec = dec1 * dec2
    
    comb_american = decimal_to_american(combined_dec)
    return f"+{comb_american}" if comb_american > 0 else f"{comb_american}"

def get_supabase_endpoint():
    clean_url = SUPABASE_URL.rstrip('/')
    if clean_url.endswith('/rest/v1'):
        return clean_url
    return f"{clean_url}/rest/v1"

def fetch_scoreboard_events(sport_key):
    base_url = ESPN_SCOREBOARD_ENDPOINTS.get(sport_key)
    if not base_url:
        return []
    
    eastern = ZoneInfo('America/New_York')
    today_date_str = datetime.now(eastern).strftime('%Y%m%d')
    url = f"{base_url}?dates={today_date_str}"
    
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        res = requests.get(url, headers=headers, timeout=10)
        if res.status_code == 200:
            return res.json().get("events", [])
        print(f"Error fetching scoreboard for {sport_key} ({res.status_code})")
        return []
    except Exception as e:
        print(f"Failed to reach scoreboard endpoint for {sport_key}: {e}")
        return []

def fetch_summary_odds(sport_key, event_id):
    path_info = ESPN_SUMMARY_PATHS.get(sport_key)
    if not path_info or not isinstance(path_info, tuple) or len(path_info) != 2:
        return None
    
    sport_p, league_p = path_info
    url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_p}/{league_p}/summary?event={event_id}"
    
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        res = requests.get(url, headers=headers, timeout=5)
        if res.status_code == 200:
            data = res.json()
            for key in ["pickcenter", "odds"]:
                items = data.get(key, [])
                for item in items:
                    h_ml = safe_int(item.get("homeTeamOdds", {}).get("moneyLine") or item.get("home", {}).get("moneyLine"))
                    a_ml = safe_int(item.get("awayTeamOdds", {}).get("moneyLine") or item.get("away", {}).get("moneyLine"))
                    if h_ml is not None and a_ml is not None:
                        return h_ml, a_ml
        return None
    except Exception:
        return None

def fetch_core_odds(sport_key, event_id, comp_id=None):
    path_info = ESPN_CORE_PATHS.get(sport_key)
    if not path_info or not isinstance(path_info, tuple) or len(path_info) != 2:
        return None
    
    sport_p, league_p = path_info
    c_id = comp_id if comp_id else event_id
    url = f"https://sports.core.api.espn.com/v2/sports/{sport_p}/leagues/{league_p}/events/{event_id}/competitions/{c_id}/odds"
    
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        res = requests.get(url, headers=headers, timeout=5)
        if res.status_code == 200:
            data = res.json()
            items = data.get("items", [])
            if items:
                for item in items:
                    h_odds = safe_int(item.get("homeTeamOdds", {}).get("moneyLine"))
                    a_odds = safe_int(item.get("awayTeamOdds", {}).get("moneyLine"))
                    if h_odds is not None and a_odds is not None:
                        return h_odds, a_odds
        return None
    except Exception:
        return None

def filter_games_for_today(events):
    eastern = ZoneInfo('America/New_York')
    today_str = datetime.now(eastern).strftime('%Y-%m-%d')
    today_games = []

    for event in events:
        date_str = event.get("date")
        if not date_str:
            continue
        try:
            dt = datetime.fromisoformat(date_str.replace('Z', '+00:00')).astimezone(eastern)
            game_date_str = dt.strftime('%Y-%m-%d')
            if game_date_str == today_str:
                today_games.append(event)
        except Exception:
            continue

    return today_games

def extract_competitor_record(competitor):
    records = competitor.get("records") or []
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
    sport_name = SPORT_DISPLAY_NAMES.get(sport_key, sport_key.upper())

    for event in events:
        event_id = event.get("id")
        competitions = event.get("competitions", [])
        if not competitions or not event_id:
            continue
        
        comp = competitions[0]
        comp_id = comp.get("id", event_id)
        competitors = comp.get("competitors", [])
        if len(competitors) != 2:
            continue

        home_team, away_team = None, None
        home_record, away_record = "", ""
        for c in competitors:
            team_name = c.get("team", {}).get("displayName")
            rec_summary = extract_competitor_record(c)
            if c.get("homeAway") == "home":
                home_team = team_name
                home_record = rec_summary
            else:
                away_team = team_name
                away_record = rec_summary

        if not home_team or not away_team:
            continue

        home_odds, away_odds = None, None

        # Tier 1: Scoreboard competition-level odds payload
        odds_list = comp.get("odds", [])
        for provider_odds in odds_list:
            h_ml = safe_int(provider_odds.get("homeTeamOdds", {}).get("moneyLine"))
            a_ml = safe_int(provider_odds.get("awayTeamOdds", {}).get("moneyLine"))
            if h_ml is not None and a_ml is not None:
                home_odds = h_ml
                away_odds = a_ml
                break

        # Tier 2: Summary Endpoint lookup
        if home_odds is None or away_odds is None:
            odds_tuple = fetch_summary_odds(sport_key, event_id)
            if odds_tuple:
                home_odds, away_odds = odds_tuple

        # Tier 3: Core API endpoint lookup
        if home_odds is None or away_odds is None:
            odds_tuple = fetch_core_odds(sport_key, event_id, comp_id)
            if odds_tuple:
                home_odds, away_odds = odds_tuple

        # Tier 4: Competitor-level odds/lines fallback
        if home_odds is None or away_odds is None:
            h_val, a_val = None, None
            for c in competitors:
                is_home = (c.get("homeAway") == "home")
                for line_obj in c.get("odds", []) or c.get("lines", []):
                    val = safe_int(line_obj.get("moneyLine") or line_obj.get("odds"))
                    if val is not None:
                        if is_home:
                            h_val = val
                        else:
                            a_val = val
            if h_val is not None and a_val is not None:
                home_odds = h_val
                away_odds = a_val

        if home_odds is None or away_odds is None:
            continue

        matchup_str = f"{away_team} @ {home_team}"

        # INDEPENDENT SIDE CORRIDOR FILTER (-130 to +130): Check each side separately
        if -130 <= home_odds <= 130:
            dist_home = abs(home_odds - 100) if home_odds > 0 else abs(abs(home_odds) - 100)
            candidates.append({
                "event_id": event_id,
                "sport_key": sport_key,
                "sport_name": sport_name,
                "matchup": matchup_str,
                "home_team": home_team,
                "away_team": away_team,
                "home_record": home_record,
                "away_record": away_record,
                "home_odds": home_odds,
                "away_odds": away_odds,
                "selected_team": home_team,
                "selected_record": home_record,
                "opponent_record": away_record,
                "selected_odds": f"+{home_odds}" if home_odds > 0 else str(home_odds),
                "odds_val": home_odds,
                "even_distance": dist_home
            })

        if -130 <= away_odds <= 130:
            dist_away = abs(away_odds - 100) if away_odds > 0 else abs(abs(away_odds) - 100)
            candidates.append({
                "event_id": event_id,
                "sport_key": sport_key,
                "sport_name": sport_name,
                "matchup": matchup_str,
                "home_team": home_team,
                "away_team": away_team,
                "home_record": home_record,
                "away_record": away_record,
                "home_odds": home_odds,
                "away_odds": away_odds,
                "selected_team": away_team,
                "selected_record": away_record,
                "opponent_record": home_record,
                "selected_odds": f"+{away_odds}" if away_odds > 0 else str(away_odds),
                "odds_val": away_odds,
                "even_distance": dist_away
            })

    return candidates

def run_head_to_head_metrics(candidate):
    h_odds = candidate["odds_val"]
    score = 50.0
    score += 3.5

    if -115 <= h_odds <= 105:
        score += 4.0

    dec = american_to_decimal(h_odds)
    prob = (1 / dec) * 100
    score += prob * 0.1

    candidate["metric_score"] = round(score, 2)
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

        for group in data.get("leaders") or []:
            cat = group.get("displayName") or group.get("shortDisplayName") or "Leader"
            for team_block in group.get("leaders") or []:
                t_label = ((team_block.get("team") or {}).get("displayName") or "").lower()
                if team_name.lower() in t_label or t_label in team_name.lower():
                    top_list = team_block.get("leaders") or []
                    if top_list:
                        athlete = (top_list[0].get("athlete") or {}).get("displayName")
                        val = top_list[0].get("displayValue")
                        if athlete and val:
                            bits.append(f"{cat} leader: {athlete} ({val})")
                            break

        team_injuries = []
        for inj_group in data.get("injuries") or []:
            t_label = ((inj_group.get("team") or {}).get("displayName") or "").lower()
            if team_name.lower() in t_label or t_label in team_name.lower():
                for entry in (inj_group.get("injuries") or [])[:3]:
                    player = (entry.get("athlete") or {}).get("displayName")
                    status = entry.get("status") or (entry.get("type") or {}).get("description")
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
    prob = round((1 / american_to_decimal(leg["odds_val"])) * 100, 1)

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

def save_parlay_to_supabase(leg1, leg2, dropped_leg, h1="", h2="", h3=""):
    eastern = ZoneInfo('America/New_York')
    event_date = datetime.now(eastern).strftime('%Y-%m-%d')
    endpoint = get_supabase_endpoint()

    check_url = f"{endpoint}/bets?event_date=eq.{event_date}&select=id"
    get_headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}"
    }
    try:
        existing_res = requests.get(check_url, headers=get_headers)
        if existing_res.status_code == 200:
            records = existing_res.json()
            if records:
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
    combined_sport_label = f"{leg1['sport_name']} / {leg2['sport_name']}"
    combined_matchup_label = f"{leg1['matchup']} / {leg2['matchup']}"
    combined_odds_str = calculate_combined_american_odds(leg1['selected_odds'], leg2['selected_odds'])

    url = f"{endpoint}/bets"
    post_headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "return=minimal"
    }
    data = {
        "event_date": event_date,
        "sport": combined_sport_label,
        "matchup": combined_matchup_label,
        "odds": combined_odds_str,
        "pick": full_pick_payload,
        "wager_amount": 2.00,
        "status": "pending"
    }

    try:
        res = requests.post(url, json=data, headers=post_headers)
        if res.status_code in [200, 201]:
            print("Successfully saved daily even-money parlay to Supabase.")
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

        candidates = extract_even_money_candidates(today_events, sport)
        all_candidates.extend(candidates)

    if not all_candidates:
        print("No active pick candidates found within the strict even-money corridor (-130 to +130).")
        return

    all_candidates.sort(key=lambda x: x["even_distance"])
    print(f"Extracted {len(all_candidates)} strict even-money candidate pick(s). Running head-to-head metric engine...")

    evaluated_candidates = [run_head_to_head_metrics(c) for c in all_candidates]
    evaluated_candidates.sort(key=lambda x: x["metric_score"], reverse=True)

    leg1 = evaluated_candidates[0]
    leg2 = None
    dropped_leg = None

    # STRICT CROSS-SPORT RULE: Leg 2 MUST be from a different sport than Leg 1
    for c in evaluated_candidates[1:]:
        if c["matchup"] == leg1["matchup"]:
            continue
        if c["sport_key"] != leg1["sport_key"]:
            leg2 = c
            break

    if not leg2:
        print("Error: No valid cross-sport second leg found within the even-money corridor. Same-sport parlays are strictly prohibited. Aborting.")
        return

    # Select Dropped Leg (must be distinct from both leg1 and leg2)
    for c in evaluated_candidates[1:]:
        if c["matchup"] == leg1["matchup"] or c["matchup"] == leg2["matchup"]:
            continue
        dropped_leg = c
        break

    print("\n--- TODAY'S LOCKED PARLAY ---")
    print(f"Leg 1: {leg1['sport_name']} - {leg1['matchup']} -> Pick: {leg1['selected_team']} ({leg1['selected_odds']}) [Metric Score: {leg1['metric_score']}]")
    print(f"Leg 2: {leg2['sport_name']} - {leg2['matchup']} -> Pick: {leg2['selected_team']} ({leg2['selected_odds']}) [Metric Score: {leg2['metric_score']}]")
    if dropped_leg:
        print(f"Distilled Leg 3: {dropped_leg['sport_name']} - {dropped_leg['matchup']} -> Pick: {dropped_leg['selected_team']} ({dropped_leg['selected_odds']})")
    else:
        print("Distilled Leg 3: No third candidate available")

    h1 = build_handicap_paragraph(leg1, "LEG1")
    h2 = build_handicap_paragraph(leg2, "LEG2")
    h3 = build_handicap_paragraph(dropped_leg, "DROPPED")

    save_parlay_to_supabase(leg1, leg2, dropped_leg, h1, h2, h3)

if __name__ == "__main__":
    main()
