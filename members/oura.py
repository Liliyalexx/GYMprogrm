"""Oura Ring connection for Fuel (OAuth2, per member).

Each client connects their OWN Oura account (Liliya and Bella each have a
ring). Tokens are stored server-side in OuraConnection and are never
rendered into a template or written to logs.

Setup (one-time, by the site owner): create an OAuth application at
https://cloud.ouraring.com/oauth/applications with redirect URI
https://gymprogrm.org/members/nutrition/oura/callback/ and set the
OURA_CLIENT_ID / OURA_CLIENT_SECRET environment variables on Railway.
Until those exist, configured() is False and Fuel shows a plain note
instead of a dead Connect button.

API: authorize https://cloud.ouraring.com/oauth/authorize
     token     https://api.ouraring.com/oauth/token
     data      https://api.ouraring.com/v2/usercollection/...
Scopes requested: daily (sleep/activity/readiness summaries) + workout.
"""

import json
import secrets
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from django.conf import settings

AUTHORIZE_URL = 'https://cloud.ouraring.com/oauth/authorize'
TOKEN_URL = 'https://api.ouraring.com/oauth/token'
API_BASE = 'https://api.ouraring.com/v2/usercollection'
SCOPES = 'daily workout'


def configured():
    return bool(getattr(settings, 'OURA_CLIENT_ID', '')
                and getattr(settings, 'OURA_CLIENT_SECRET', ''))


def redirect_uri(request):
    return request.build_absolute_uri('/members/nutrition/oura/callback/')


def authorize_url(request):
    """Authorize URL + the state nonce to stash in the session."""
    state = secrets.token_urlsafe(24)
    params = {
        'response_type': 'code',
        'client_id': settings.OURA_CLIENT_ID,
        'redirect_uri': redirect_uri(request),
        'scope': SCOPES,
        'state': state,
    }
    return AUTHORIZE_URL + '?' + urllib.parse.urlencode(params), state


def _post_token(data):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(
        TOKEN_URL, data=body,
        headers={'Content-Type': 'application/x-www-form-urlencoded'})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _store_tokens(member, payload):
    from .models import OuraConnection
    expires_at = None
    if payload.get('expires_in'):
        expires_at = (datetime.now(timezone.utc)
                      + timedelta(seconds=int(payload['expires_in'])))
    connection, _ = OuraConnection.objects.update_or_create(
        member=member,
        defaults={
            'access_token': payload['access_token'],
            'refresh_token': payload.get('refresh_token', ''),
            'scope': payload.get('scope', ''),
            'expires_at': expires_at,
        })
    return connection


def exchange_code(request, member, code):
    """Authorization code -> tokens. Returns the OuraConnection."""
    payload = _post_token({
        'grant_type': 'authorization_code',
        'code': code,
        'redirect_uri': redirect_uri(request),
        'client_id': settings.OURA_CLIENT_ID,
        'client_secret': settings.OURA_CLIENT_SECRET,
    })
    return _store_tokens(member, payload)


def _refresh(connection):
    payload = _post_token({
        'grant_type': 'refresh_token',
        'refresh_token': connection.refresh_token,
        'client_id': settings.OURA_CLIENT_ID,
        'client_secret': settings.OURA_CLIENT_SECRET,
    })
    return _store_tokens(connection.member, payload)


def _get(connection, path, params):
    url = '%s/%s?%s' % (API_BASE, path, urllib.parse.urlencode(params))
    req = urllib.request.Request(
        url, headers={'Authorization': 'Bearer ' + connection.access_token})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode('utf-8')).get('data') or []


def sync_member(member, days=7):
    """Pull the last `days` of Oura summaries into OuraDay rows.

    Returns (True, '') or (False, plain-English error). Never raises and
    never includes tokens in the error text.
    """
    from .models import OuraConnection, OuraDay
    connection = OuraConnection.objects.filter(member=member).first()
    if connection is None:
        return False, 'Oura is not connected yet.'
    if (connection.expires_at and connection.refresh_token
            and connection.expires_at <= datetime.now(timezone.utc)):
        try:
            connection = _refresh(connection)
        except Exception:
            return False, 'Oura connection expired — please reconnect Oura.'

    end = date.today()
    start = end - timedelta(days=days - 1)
    params = {'start_date': start.isoformat(), 'end_date': end.isoformat()}
    try:
        activity = _get(connection, 'daily_activity', params)
        readiness = _get(connection, 'daily_readiness', params)
        daily_sleep = _get(connection, 'daily_sleep', params)
        sleep = _get(connection, 'sleep', params)
        workouts = _get(connection, 'workout', params)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, ('Oura needs permission again — please reconnect. '
                           '(An active Oura membership is required for API data.)')
        return False, 'Oura could not be reached right now. Try Sync again later.'
    except Exception:
        return False, 'Oura could not be reached right now. Try Sync again later.'

    by_day = {}

    def row(day):
        return by_day.setdefault(day, {'steps': None, 'sleep_minutes': None,
                                       'sleep_score': None,
                                       'readiness_score': None, 'workouts': []})

    for entry in activity:
        if entry.get('day'):
            row(entry['day'])['steps'] = entry.get('steps')
    for entry in readiness:
        if entry.get('day'):
            row(entry['day'])['readiness_score'] = entry.get('score')
    for entry in daily_sleep:
        if entry.get('day'):
            row(entry['day'])['sleep_score'] = entry.get('score')
    for entry in sleep:  # sleep periods carry the actual duration
        day = entry.get('day')
        seconds = entry.get('total_sleep_duration')
        if day and seconds:
            r = row(day)
            r['sleep_minutes'] = (r['sleep_minutes'] or 0) + int(seconds) // 60
    for entry in workouts:
        start_dt = entry.get('start_datetime') or ''
        day = start_dt[:10]
        if not day:
            continue
        minutes = None
        try:
            began = datetime.fromisoformat(start_dt.replace('Z', '+00:00'))
            ended = datetime.fromisoformat(
                (entry.get('end_datetime') or '').replace('Z', '+00:00'))
            minutes = int((ended - began).total_seconds()) // 60
        except ValueError:
            pass
        row(day)['workouts'].append({
            'activity': (entry.get('activity') or 'workout').replace('_', ' '),
            'minutes': minutes,
            'calories': entry.get('calories'),
        })

    for day_str, values in by_day.items():
        try:
            day = date.fromisoformat(day_str)
        except ValueError:
            continue
        OuraDay.objects.update_or_create(
            member=member, date=day, defaults=values)
    connection.last_synced_at = datetime.now(timezone.utc)
    connection.save(update_fields=['last_synced_at'])
    return True, ''
