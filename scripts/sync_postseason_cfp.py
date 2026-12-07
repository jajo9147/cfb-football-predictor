#!/usr/bin/env python3
"""
CFB Prophet - Official CFP Candidates, Conference Championships & Postseason Bracket Sync
Pulls authoritative CFP Selection Committee rankings, AP Top 25 candidates (including non-DB G5 contenders),
official Conference Championship matchups/odds/scores, and official 12-Team CFP Playoff bracket slots
from ESPN & CFBD APIs into data/postseason_cfp.js (mirrored to iOS and Android bundles).
"""

import os
import sys
import re
import json
import datetime
import urllib.request

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEAMS_FILE = os.path.join(ROOT_DIR, 'data', 'teams.js')
OUT_JS = os.path.join(ROOT_DIR, 'data', 'postseason_cfp.js')
OUT_JSON = os.path.join(ROOT_DIR, 'archive', 'cfp_candidates_latest.json')
IOS_OUT_JS = os.path.join(ROOT_DIR, 'ios', 'CFBProphet', 'www', 'data', 'postseason_cfp.js')
ANDROID_OUT_JS = os.path.join(ROOT_DIR, 'android', 'app', 'src', 'main', 'assets', 'www', 'data', 'postseason_cfp.js')

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import cfbd_client
except ImportError:
    cfbd_client = None

ESPN_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/football/college-football/scoreboard"
ESPN_RANKINGS_URL = "https://site.api.espn.com/apis/site/v2/sports/football/college-football/rankings"

ESPN_ID_TO_TEAM_ID = {
    333: 'alabama', 12: 'arizona', 9: 'arizonastate', 68: 'boisestate', 252: 'byu',
    228: 'clemson', 38: 'colorado', 52: 'floridastate', 61: 'georgia', 248: 'houston',
    84: 'indiana', 2294: 'iowa', 97: 'louisville', 99: 'lsu', 2390: 'miami',
    130: 'michigan', 142: 'missouri', 87: 'notredame', 194: 'ohiostate', 201: 'oklahoma',
    145: 'olemiss', 2483: 'oregon', 213: 'pennstate', 2567: 'smu', 2633: 'tennessee',
    251: 'texas', 245: 'texasam', 2641: 'texastech', 30: 'usc', 254: 'utah', 264: 'washington',
    26: 'ucla', 96: 'kentucky', 154: 'wakeforest'
}

ESPN_CONF_ID_MAP = {
    '1': 'ACC',
    '4': 'Big 12',
    '5': 'Big Ten',
    '8': 'SEC',
    '9': 'Pac-12',
    '12': 'Conference USA',
    '15': 'MAC',
    '17': 'Mountain West',
    '18': 'Independent',
    '37': 'Sun Belt',
    '151': 'American',
}

CCG_HEADLINE_MAP = [
    ('sec championship', ('ccg-sec', 'SEC CHAMPIONSHIP', 'SEC')),
    ('big ten championship', ('ccg-b1g', 'BIG TEN CHAMPIONSHIP', 'Big Ten')),
    ('big 12 championship', ('ccg-big12', 'BIG 12 CHAMPIONSHIP', 'Big 12')),
    ('acc championship', ('ccg-acc', 'ACC CHAMPIONSHIP', 'ACC')),
    ('pac-12 championship', ('ccg-pac12', 'PAC-12 CHAMPIONSHIP', 'Pac-12')),
    ('conference usa championship', ('ccg-cusa', 'C-USA CHAMPIONSHIP', 'Conference USA')),
    ('american championship', ('ccg-aac', 'AMERICAN CHAMPIONSHIP', 'American')),
    ('mountain west championship', ('ccg-mwc', 'MOUNTAIN WEST CHAMPIONSHIP', 'Mountain West')),
    ('sun belt championship', ('ccg-sbc', 'SUN BELT CHAMPIONSHIP', 'Sun Belt')),
    ('mac championship', ('ccg-mac', 'MAC CHAMPIONSHIP', 'MAC')),
]


def _fetch_json(url, timeout=12):
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
        'Accept': 'application/json',
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _slugify(name):
    return re.sub(r'[^a-z0-9]', '', (name or '').lower())


def _load_db(path=TEAMS_FILE):
    with open(path, 'r', encoding='utf-8') as f:
        text = f.read()
    m = re.search(r'(?:var|const|let)\s+TEAMS_DATABASE\s*=\s*(\{[\s\S]*?\});\s*(?:if\s*\(typeof module|\Z)', text)
    if not m:
        raise ValueError(f"Could not parse TEAMS_DATABASE from {path}")
    return json.loads(m.group(1))


def _resolve_team_id(db, espn_id=None, name=None, short_name=None):
    if espn_id is not None:
        try:
            mapped = ESPN_ID_TO_TEAM_ID.get(int(espn_id))
            if mapped and mapped in db:
                return mapped
        except (ValueError, TypeError):
            pass
    norms = {_slugify(name), _slugify(short_name)}
    norms.discard('')
    for tid, t in db.items():
        cand = {_slugify(tid), _slugify(t.get('name')), _slugify(t.get('shortName'))}
        if norms & cand:
            return tid
    return None


def _parse_record(rec_str):
    m = re.match(r'^(\d+)-(\d+)', str(rec_str or '').strip())
    if m:
        return int(m.group(1)), int(m.group(2))
    return None, None


def _format_et_dt(utc_str):
    if not utc_str:
        return None, None
    try:
        utc_dt = datetime.datetime.fromisoformat(utc_str.replace('Z', '+00:00'))
        if ZoneInfo:
            et_dt = utc_dt.astimezone(ZoneInfo('America/New_York'))
        else:
            et_dt = utc_dt - datetime.timedelta(hours=5)
        date_str = f"{et_dt.strftime('%b')} {et_dt.day}, {et_dt.year}"
        time_str = f"{et_dt.strftime('%I:%M %p').lstrip('0')} ET"
        return date_str, time_str
    except Exception:
        return None, None


def fetch_latest_rankings():
    """Fetch latest AP Top 25 and latest CFP Selection Committee rankings from ESPN."""
    ap_poll = None
    cfp_poll = None

    try:
        default_data = _fetch_json(ESPN_RANKINGS_URL)
        for rk in default_data.get('rankings', []):
            name = rk.get('name', '')
            if 'AP' in name and not ap_poll:
                ap_poll = rk
            if 'Playoff' in name and not cfp_poll:
                cfp_poll = rk
    except Exception as e:
        print(f"Notice: ESPN default rankings fetch warning: {e}")

    # Check recent weeks descending for Playoff Committee Rankings if not in default feed
    if not cfp_poll:
        for wk in range(16, 9, -1):
            try:
                w_data = _fetch_json(f"{ESPN_RANKINGS_URL}?weeks={wk}")
                cand = next((rk for rk in w_data.get('rankings', []) if 'Playoff' in rk.get('name', '')), None)
                if cand and cand.get('ranks'):
                    cfp_poll = cand
                    break
            except Exception:
                continue

    return ap_poll, cfp_poll


def _build_candidate_from_espn_team(team_obj, db, sp_map, conf_map=None, record_summary='', ap_rank=None, cfp_rank=None):
    espn_id = team_obj.get('id')
    loc = (team_obj.get('location') or team_obj.get('shortDisplayName') or '').strip()
    mascot = (team_obj.get('name') or '').strip()
    display_name = (team_obj.get('displayName') or f"{loc} {mascot}".strip() or loc).strip()
    short_name = (team_obj.get('shortDisplayName') or loc or display_name).strip()
    abbr = (team_obj.get('abbreviation') or short_name[:4].upper()).strip()

    tid = _resolve_team_id(db, espn_id=espn_id, name=display_name, short_name=short_name)
    if tid and tid in db:
        t = db[tid]
        w, l = _parse_record(record_summary)
        if w is None:
            sched = t.get('schedule', [])
            w = sum(1 for g in sched if g.get('isFinal') and (g.get('actualScoreUt', 0) > g.get('actualScoreOpp', 0)))
            l = sum(1 for g in sched if g.get('isFinal') and (g.get('actualScoreUt', 0) < g.get('actualScoreOpp', 0)))
        conf_id = str(team_obj.get('conferenceId') or '')
        conf = ESPN_CONF_ID_MAP.get(conf_id) or (conf_map or {}).get(str(espn_id or '')) or t.get('conference')
        return {
            'id': tid,
            'espnId': int(espn_id) if espn_id else None,
            'name': t.get('name', display_name),
            'shortName': t.get('shortName', short_name),
            'abbr': t.get('abbr', abbr),
            'logoUrl': t.get('logoUrl') or team_obj.get('logo') or f"https://a.espncdn.com/i/teamlogos/ncaa/500/{espn_id}.png",
            'colors': t.get('colors') or {'primary': '#1E293B', 'secondary': '#E2E8F0', 'accent': '#38BDF8'},
            'conference': conf,
            'wins': w,
            'losses': l,
            'record': f"{w}-{l}",
            'apRank': ap_rank or t.get('apRank', 'NR'),
            'cfpRank': cfp_rank,
            'baseSpRating': float(t.get('baseSpRating', 10.0)),
            'stadium': t.get('stadium', 'Campus Stadium'),
            'stadiumCity': t.get('stadiumCity', 'On Campus'),
            'starPlayer': t.get('starPlayer', ''),
            'isTracked': True,
        }

    # Non-DB candidate (e.g., Liberty, San Diego State, UTSA, New Mexico, Florida, Duke)
    slug = _slugify(short_name or display_name)
    w, l = _parse_record(record_summary)
    if w is None:
        w, l = 0, 0
    conf_id = str(team_obj.get('conferenceId') or '')
    conf = (
        ESPN_CONF_ID_MAP.get(conf_id)
        or (conf_map or {}).get(str(espn_id or ''))
        or (conf_map or {}).get(loc.lower())
        or (conf_map or {}).get(short_name.lower())
        or 'FBS'
    )
    sp_entry = sp_map.get(short_name.lower()) or sp_map.get(loc.lower()) or sp_map.get(display_name.lower()) or {}
    sp_rating = float(sp_entry.get('rating', 0.0)) if sp_entry else 0.0

    primary = f"#{team_obj.get('color')}" if team_obj.get('color') else '#1E293B'
    secondary = f"#{team_obj.get('alternateColor')}" if team_obj.get('alternateColor') else '#E2E8F0'
    logo = team_obj.get('logo') or (f"https://a.espncdn.com/i/teamlogos/ncaa/500/{espn_id}.png" if espn_id else '')

    return {
        'id': slug,
        'espnId': int(espn_id) if espn_id else None,
        'name': display_name,
        'shortName': short_name,
        'abbr': abbr,
        'logoUrl': logo,
        'colors': {'primary': primary, 'secondary': secondary, 'accent': primary},
        'conference': conf,
        'wins': w,
        'losses': l,
        'record': f"{w}-{l}",
        'apRank': ap_rank or 'NR',
        'cfpRank': cfp_rank,
        'baseSpRating': round(sp_rating, 1),
        'stadium': f"{short_name} Stadium",
        'stadiumCity': 'Campus Site',
        'starPlayer': '',
        'isTracked': False,
    }


def _parse_espn_event_game(ev, game_id, title, conference, db, sp_map, conf_map, ap_rank_by_espn_id, cfp_rank_by_espn_id):
    comps = ev.get('competitions', [{}])[0]
    competitors = comps.get('competitors', [])
    h_comp = next((c for c in competitors if c.get('homeAway') == 'home'), competitors[0] if len(competitors) > 0 else None)
    a_comp = next((c for c in competitors if c.get('homeAway') == 'away'), competitors[1] if len(competitors) > 1 else None)
    if not h_comp or not a_comp:
        return None

    def _comp_to_team(comp):
        t_obj = comp.get('team', {})
        eid = str(t_obj.get('id') or '')
        if t_obj.get('location') == 'TBD' or eid in ('', '-1', '-2'):
            return None
        rec = next((r.get('summary') for r in comp.get('records', []) if r.get('type') == 'total'), '')
        return _build_candidate_from_espn_team(
            t_obj, db, sp_map, conf_map=conf_map,
            record_summary=rec,
            ap_rank=ap_rank_by_espn_id.get(eid),
            cfp_rank=cfp_rank_by_espn_id.get(eid),
        )

    team_a = _comp_to_team(h_comp)
    team_b = _comp_to_team(a_comp)

    venue_obj = comps.get('venue', {})
    addr = venue_obj.get('address', {})
    venue_name = venue_obj.get('fullName') or ''
    city = addr.get('city', '')
    state_code = addr.get('state', '')
    location = f"{city}, {state_code}".strip(', ') if (city or state_code) else ''

    utc_str = ev.get('date')
    date_str, kickoff_et = _format_et_dt(utc_str)
    if not comps.get('timeValid'):
        kickoff_et = 'TBD'

    tv_name = 'TBD'
    b_list = comps.get('broadcasts', [])
    if b_list and b_list[0].get('names'):
        raw_tv = str(b_list[0]['names'][0]).strip()
        tv_name = 'FOX' if raw_tv.lower() == 'fox' else raw_tv

    odds_list = comps.get('odds', [])
    vegas_spread = None
    over_under = None
    odds_provider = 'CFB Prophet Projected'
    if odds_list:
        odd = odds_list[0]
        if odd.get('spread') is not None:
            vegas_spread = float(odd['spread'])
            odds_provider = odd.get('provider', {}).get('name', 'DraftKings')
        if odd.get('overUnder') is not None:
            over_under = float(odd['overUnder'])

    status_type = ev.get('status', {}).get('type', {})
    is_final = bool(status_type.get('completed', False))
    actual_a = None
    actual_b = None
    winner_id = None
    if is_final and team_a and team_b:
        try:
            actual_a = int(h_comp.get('score', 0))
            actual_b = int(a_comp.get('score', 0))
            winner_id = team_a['id'] if actual_a > actual_b else team_b['id']
        except (ValueError, TypeError):
            pass

    notes = [n.get('headline', '') for n in comps.get('notes', []) if n.get('headline')]

    return {
        'id': game_id,
        'espnEventId': str(ev.get('id') or ''),
        'title': title,
        'conference': conference,
        'headline': notes[0] if notes else title,
        'teamA': team_a,
        'teamB': team_b,
        'stadium': venue_name,
        'location': location,
        'venue': f"{venue_name} ({location})" if venue_name and location else (venue_name or location),
        'utc': utc_str,
        'date': date_str,
        'kickoffTime': kickoff_et,
        'tv': tv_name,
        'vegasSpread': vegas_spread,
        'overUnder': over_under,
        'oddsProvider': odds_provider,
        'isFinal': is_final,
        'actualScoreA': actual_a,
        'actualScoreB': actual_b,
        'winnerId': winner_id,
    }


def sync_postseason_cfp(db=None, sp_map=None):
    if db is None:
        db = _load_db(TEAMS_FILE)

    if sp_map is None:
        sp_map = {}
        if cfbd_client:
            try:
                sp_map = cfbd_client.get_sp_ratings(2026)
            except Exception as e:
                print(f"Notice: CFBD SP+ fetch warning in sync_postseason_cfp: {e}")

    conf_map = {}
    if cfbd_client:
        try:
            fbs_teams = cfbd_client.fetch_cfbd_endpoint('/teams/fbs', {'year': 2026}, 'fbs_teams_2026')
            for ft in fbs_teams or []:
                c_name = ft.get('conference') or ''
                if c_name == 'American Athletic':
                    c_name = 'American'
                elif c_name == 'FBS Independents':
                    c_name = 'Independent'
                if c_name:
                    if ft.get('id'):
                        conf_map[str(ft['id'])] = c_name
                    if ft.get('school'):
                        conf_map[ft['school'].lower()] = c_name
        except Exception as e:
            print(f"Notice: CFBD FBS conference fetch warning: {e}")

    print("\n🏅 SYNCING OFFICIAL CFP CANDIDATES, CONFERENCE CHAMPIONSHIPS & BRACKET...")

    ap_poll, cfp_poll = fetch_latest_rankings()

    ap_rank_by_espn_id = {}
    ap_top25 = []
    if ap_poll:
        for r in ap_poll.get('ranks', []):
            t_obj = r.get('team', {})
            eid = str(t_obj.get('id') or '')
            rn = r.get('current')
            if eid and rn:
                ap_rank_by_espn_id[eid] = f"#{rn} AP"
        for o in ap_poll.get('others', []):
            t_obj = o.get('team', {})
            eid = str(t_obj.get('id') or '')
            if eid and eid not in ap_rank_by_espn_id:
                ap_rank_by_espn_id[eid] = 'RV'

    cfp_rank_by_espn_id = {}
    cfp_rankings_list = []
    cfp_week = None
    cfp_date = None
    if cfp_poll:
        cfp_week = cfp_poll.get('occurrence', {}).get('number')
        cfp_date = cfp_poll.get('date')
        for r in cfp_poll.get('ranks', []):
            t_obj = r.get('team', {})
            eid = str(t_obj.get('id') or '')
            rn = r.get('current')
            if eid and rn:
                cfp_rank_by_espn_id[eid] = int(rn)
                cand = _build_candidate_from_espn_team(
                    t_obj, db, sp_map, conf_map=conf_map,
                    record_summary=r.get('recordSummary', ''),
                    ap_rank=ap_rank_by_espn_id.get(eid),
                    cfp_rank=int(rn),
                )
                cfp_rankings_list.append({
                    'rank': int(rn),
                    'previous': r.get('previous'),
                    'record': r.get('recordSummary', cand['record']),
                    **cand
                })
        print(f"  • Loaded CFP Committee Week {cfp_week} Rankings ({len(cfp_rankings_list)} teams)")

    # Build unified candidates map (DB teams + CFP ranked + AP ranked + CCG teams)
    candidates_by_id = {}

    def _upsert_candidate(c):
        if not c or not c.get('id'):
            return
        cid = c['id']
        if cid in candidates_by_id:
            existing = candidates_by_id[cid]
            if c.get('cfpRank') is not None:
                existing['cfpRank'] = c['cfpRank']
            if c.get('apRank') and c['apRank'] != 'NR':
                existing['apRank'] = c['apRank']
            if c.get('conference') and c['conference'] != 'FBS':
                # Trust ESPN's live conferenceId (e.g., Boise State -> Pac-12)
                existing['conference'] = c['conference']
            if c.get('wins') or c.get('losses'):
                existing['wins'] = c['wins']
                existing['losses'] = c['losses']
                existing['record'] = c['record']
        else:
            candidates_by_id[cid] = c

    # Seed from DB
    for tid, t in db.items():
        sched = t.get('schedule', [])
        w = sum(1 for g in sched if g.get('isFinal') and (g.get('actualScoreUt', 0) > g.get('actualScoreOpp', 0)))
        l = sum(1 for g in sched if g.get('isFinal') and (g.get('actualScoreUt', 0) < g.get('actualScoreOpp', 0)))
        espn_id = next((eid for eid, m_tid in ESPN_ID_TO_TEAM_ID.items() if m_tid == tid), None)
        eid_str = str(espn_id) if espn_id else ''
        # 2026 realignment: Boise State is in Pac-12 (conferenceId=9 on ESPN)
        conf = 'Pac-12' if tid == 'boisestate' else t.get('conference', 'FBS')
        _upsert_candidate({
            'id': tid,
            'espnId': espn_id,
            'name': t.get('name'),
            'shortName': t.get('shortName'),
            'abbr': t.get('abbr'),
            'logoUrl': t.get('logoUrl'),
            'colors': t.get('colors'),
            'conference': conf,
            'wins': w,
            'losses': l,
            'record': f"{w}-{l}",
            'apRank': ap_rank_by_espn_id.get(eid_str) or t.get('apRank', 'NR'),
            'cfpRank': cfp_rank_by_espn_id.get(eid_str),
            'baseSpRating': float(t.get('baseSpRating', 10.0)),
            'stadium': t.get('stadium', 'Campus Stadium'),
            'stadiumCity': t.get('stadiumCity', 'On Campus'),
            'starPlayer': t.get('starPlayer', ''),
            'isTracked': True,
        })

    if ap_poll:
        for r in ap_poll.get('ranks', []):
            t_obj = r.get('team', {})
            eid = str(t_obj.get('id') or '')
            cand = _build_candidate_from_espn_team(
                t_obj, db, sp_map, conf_map=conf_map,
                record_summary=r.get('recordSummary', ''),
                ap_rank=f"#{r.get('current')} AP",
                cfp_rank=cfp_rank_by_espn_id.get(eid),
            )
            _upsert_candidate(cand)
            ap_top25.append({'rank': r.get('current'), **cand})

    for item in cfp_rankings_list:
        _upsert_candidate(item)

    # Fetch Official Conference Championship Games (Dec 4-6, 2026)
    ccg_by_id = {}
    for d_str in ('20261204', '20261205', '20261206'):
        try:
            sb = _fetch_json(f"{ESPN_SCOREBOARD_URL}?dates={d_str}&groups=80&limit=200")
            for ev in sb.get('events', []):
                comps = ev.get('competitions', [{}])[0]
                headline = ' '.join(n.get('headline', '') for n in comps.get('notes', [])).lower()
                matched = next((meta for kw, meta in CCG_HEADLINE_MAP if kw in headline), None)
                if not matched:
                    continue
                ccg_id, ccg_title, ccg_conf = matched
                parsed = _parse_espn_event_game(ev, ccg_id, ccg_title, ccg_conf, db, sp_map, conf_map, ap_rank_by_espn_id, cfp_rank_by_espn_id)
                if parsed:
                    ccg_by_id[ccg_id] = parsed
                    _upsert_candidate(parsed.get('teamA'))
                    _upsert_candidate(parsed.get('teamB'))
        except Exception as e:
            print(f"Notice: ESPN CCG scoreboard fetch warning ({d_str}): {e}")

    print(f"  • Loaded {len(ccg_by_id)} official Conference Championship games from ESPN")

    # Fetch Official Postseason / 12-Team CFP Bracket (seasontype=3)
    cfp_games = {}
    fr_idx = 1
    try:
        post_sb = _fetch_json(f"{ESPN_SCOREBOARD_URL}?seasontype=3&groups=80&limit=100")
        for ev in post_sb.get('events', []):
            comps = ev.get('competitions', [{}])[0]
            notes = ' | '.join(n.get('headline', '') for n in comps.get('notes', []))
            low = notes.lower()
            slot_id = None
            slot_title = notes or ev.get('name', 'CFP Game')
            if 'first round' in low:
                slot_id = f"playoff-fr{fr_idx}"
                fr_idx += 1
            elif 'fiesta bowl' in low:
                slot_id = 'playoff-qf-fiesta'
            elif 'cotton bowl' in low and 'quarterfinal' in low:
                slot_id = 'playoff-qf-cotton'
            elif 'rose bowl' in low:
                slot_id = 'playoff-qf-rose'
            elif 'peach bowl' in low:
                slot_id = 'playoff-qf-peach'
            elif 'orange bowl' in low:
                slot_id = 'playoff-sf-orange'
            elif 'sugar bowl' in low:
                slot_id = 'playoff-sf-sugar'
            elif 'national championship' in low:
                slot_id = 'playoff-natty'

            if slot_id:
                parsed = _parse_espn_event_game(ev, slot_id, slot_title, 'CFP', db, sp_map, conf_map, ap_rank_by_espn_id, cfp_rank_by_espn_id)
                if parsed:
                    # Capture playoff seed metadata if ESPN includes curatedRank on competitors
                    competitors = comps.get('competitors', [])
                    seeds_in_game = []
                    for comp in competitors:
                        seed_val = comp.get('curatedRank', {}).get('current')
                        tid_match = _resolve_team_id(db, espn_id=comp.get('team', {}).get('id'), name=comp.get('team', {}).get('displayName'))
                        if seed_val and seed_val <= 12:
                            seeds_in_game.append(int(seed_val))
                        if parsed.get('teamA') and comp.get('homeAway') == 'home' and seed_val and seed_val <= 12:
                            parsed['teamA']['playoffSeed'] = int(seed_val)
                        if parsed.get('teamB') and comp.get('homeAway') == 'away' and seed_val and seed_val <= 12:
                            parsed['teamB']['playoffSeed'] = int(seed_val)
                        if tid_match and parsed.get('teamA') and parsed['teamA'].get('id') == tid_match:
                            _upsert_candidate(parsed['teamA'])
                        if tid_match and parsed.get('teamB') and parsed['teamB'].get('id') == tid_match:
                            _upsert_candidate(parsed['teamB'])
                    # Canonical First Round slot assignment by seed pairing (5v12 -> fr1, 6v11 -> fr2, 7v10 -> fr3, 8v9 -> fr4)
                    if slot_id.startswith('playoff-fr') and seeds_in_game:
                        min_seed = min(seeds_in_game)
                        canonical_fr = {5: 'playoff-fr1', 6: 'playoff-fr2', 7: 'playoff-fr3', 8: 'playoff-fr4'}.get(min_seed)
                        if canonical_fr:
                            slot_id = canonical_fr
                            parsed['id'] = canonical_fr
                    cfp_games[slot_id] = parsed
    except Exception as e:
        print(f"Notice: ESPN postseason CFP fetch warning: {e}")

    # Determine if official 12-team CFP bracket is released (all 4 first-round games have real teams)
    fr_games = [cfp_games.get(f"playoff-fr{i}") for i in range(1, 5)]
    qf_games = [cfp_games.get(k) for k in ('playoff-qf-fiesta', 'playoff-qf-cotton', 'playoff-qf-rose', 'playoff-qf-peach')]
    bracket_released = all(g and g.get('teamA') and g.get('teamB') for g in fr_games)

    official_seeds = []
    if bracket_released:
        seed_map = {}
        for g in fr_games + qf_games:
            if not g:
                continue
            for side in ('teamA', 'teamB'):
                tm = g.get(side)
                if tm and tm.get('playoffSeed'):
                    seed_map[int(tm['playoffSeed'])] = tm
        if len(seed_map) >= 12:
            official_seeds = [seed_map[i] for i in range(1, 13)]
        else:
            # Derive seeds from FR matchups + QF top-4 byes if curatedRank omitted
            seen_ids = set()
            for g in qf_games + fr_games:
                if not g:
                    continue
                for side in ('teamA', 'teamB'):
                    tm = g.get(side)
                    if tm and tm['id'] not in seen_ids:
                        seen_ids.add(tm['id'])
                        official_seeds.append(tm)
            official_seeds.sort(key=lambda x: x.get('cfpRank') or 99)
            for idx, s in enumerate(official_seeds[:12]):
                s['playoffSeed'] = idx + 1
            official_seeds = official_seeds[:12]

    print(f"  • Official CFP Bracket Released: {bracket_released} ({len(cfp_games)} CFP slots tracked)")

    payload = {
        'generatedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'season': 2026,
        'apWeek': ap_poll.get('occurrence', {}).get('number') if ap_poll else None,
        'cfpWeek': cfp_week,
        'cfpDate': cfp_date,
        'cfpRankings': cfp_rankings_list,
        'apTop25': ap_top25,
        'cfpCandidates': candidates_by_id,
        'conferenceChampionships': {
            'p4': {k: ccg_by_id[k] for k in ('ccg-sec', 'ccg-b1g', 'ccg-big12', 'ccg-acc') if k in ccg_by_id},
            'g5': [ccg_by_id[k] for k in ('ccg-pac12', 'ccg-cusa', 'ccg-aac', 'ccg-mwc', 'ccg-sbc', 'ccg-mac') if k in ccg_by_id],
            'allGames': ccg_by_id,
        },
        'officialCfpBracket': {
            'isReleased': bracket_released,
            'seeds': official_seeds,
            'games': cfp_games,
        },
    }

    os.makedirs(os.path.dirname(OUT_JS), exist_ok=True)
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)

    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(payload, f, indent=2)

    js_header = (
        "// AUTO-GENERATED BY scripts/sync_postseason_cfp.py\n"
        "// Official CFP Committee Rankings, CFP Candidates, Conference Championships & Bracket Slots\n"
    )
    js_body = f"{js_header}var CFP_POSTSEASON_DATA = {json.dumps(payload, indent=2)};\nif (typeof module !== 'undefined' && module.exports) {{ module.exports = CFP_POSTSEASON_DATA; }}\n"

    for dest in (OUT_JS, IOS_OUT_JS, ANDROID_OUT_JS):
        if os.path.exists(os.path.dirname(dest)) or dest == OUT_JS:
            with open(dest, 'w', encoding='utf-8') as f:
                f.write(js_body)
            print(f"💾 Updated CFP postseason dataset: {dest}")

    return payload


if __name__ == '__main__':
    sync_postseason_cfp()
