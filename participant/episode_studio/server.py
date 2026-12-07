"""Loopback HTTP bridge for the private Episode Studio Site."""

import argparse
import asyncio
import hmac
import json
from pathlib import Path
import re

from aiohttp import web

from participant.ops.manual_episodes import CommandError, ControlConflict, DEFAULT_ROOT, ManualEpisodes


async def state(request):
    def snapshot():
        store = request.app['episode_store']
        status = store.status()
        last = status.get('last_saved') or {}
        episode_id = last.get('id') or last.get('episode_id')
        if isinstance(episode_id, str) and re.fullmatch(r'episode-[0-9a-f]{32}', episode_id):
            receipt = store.root / 'uploaded' / (episode_id + '.json')
            try:
                data = json.loads(receipt.read_bytes())
                if data.get('episode_id') == episode_id and re.fullmatch(r'[0-9a-f]{40}', data.get('revision', '')):
                    status['last_saved_backup'] = 'verified'
            except (OSError, ValueError, TypeError, AttributeError):
                pass
            status.setdefault('last_saved_backup', 'pending')
        return status

    status = await asyncio.to_thread(snapshot)
    return web.json_response(status)


async def events(request):
    since = int(request.match_info.get('after', request.query.get('after', '0')))
    items = await asyncio.to_thread(request.app['episode_store'].events, since, 100)
    return web.json_response({'events': items})


async def submit(request):
    payload = await request.json()
    if not isinstance(payload, dict) or set(payload) != {'text', 'request_id'}:
        raise CommandError('명령과 요청 ID가 필요합니다.')
    result = await asyncio.to_thread(request.app['episode_store'].submit, payload['text'], payload['request_id'])
    return web.json_response(result, status=202)


async def submit_control(request):
    payload = await request.json()
    result = await asyncio.to_thread(request.app['episode_store'].submit_control, payload)
    return web.json_response(result, status=202)


async def frame(request):
    route = request.match_info
    version = f"{route['episode']}:{route['revision']}" if 'episode' in route else request.query.get('v')
    path = await asyncio.to_thread(request.app['episode_store'].frame, route['camera'], version)
    return web.FileResponse(path, headers={'Content-Type': 'image/jpeg'})


@web.middleware
async def protected(request, handler):
    key = request.headers.get('X-PhyRC-Episode-Key', '')
    if not key or not key.isascii() or not hmac.compare_digest(key, request.app['episode_origin_key']):
        return web.json_response({'error': '접근을 확인할 수 없습니다.'}, status=404)
    try:
        response = await handler(request)
    except ControlConflict as exc:
        response = web.json_response({'error': str(exc)}, status=409)
    except CommandError as exc:
        response = web.json_response({'error': str(exc)}, status=400)
    except (ValueError, TypeError):
        response = web.json_response({'error': '명령 또는 조회 형식을 확인하세요.'}, status=400)
    except FileNotFoundError:
        response = web.json_response({'error': '카메라 프레임을 준비하고 있습니다.'}, status=404)
    response.headers['Cache-Control'] = 'private, no-store'
    return response


def make_app(store, key):
    if len(key) < 32 or not key.isascii():
        raise ValueError('A random Episode Studio origin key is required.')
    app = web.Application(middlewares=[protected], client_max_size=8192)
    app['episode_store'] = store
    app['episode_origin_key'] = key
    app.add_routes([
        web.get('/api/state', state), web.get('/api/events', events), web.get(r'/api/events/{after:[0-9]{1,17}}', events),
        web.post('/api/chat', submit), web.post('/api/control', submit_control), web.get('/api/frame/{camera}', frame),
        web.get(r'/api/frame/{episode:episode-[0-9a-f]{32}}/{revision:[1-9][0-9]{0,9}}/{camera}', frame),
    ])
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=DEFAULT_ROOT)
    parser.add_argument('--port', type=int, default=8785)
    parser.add_argument('--origin-key', type=Path, default=Path.home()/'.config/phyrc/episode-origin-key')
    args = parser.parse_args()
    web.run_app(make_app(ManualEpisodes(args.root), args.origin_key.read_text().strip()),
                host='127.0.0.1', port=args.port, access_log=None)


if __name__ == '__main__':
    main()
