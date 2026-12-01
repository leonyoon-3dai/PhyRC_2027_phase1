"""Build an owner-private, offline daily Atlas gallery from its published camera evidence.

Use --date YYYY-MM-DD (Korea Standard Time). Add --publish-from SNAPSHOT_SHA
to publish on the separate gallery-YYYY-MM-DD branch of the private dataset.
The owner Site credential is read from --site-token-file or ATLAS_SITE_TOKEN.
"""
import argparse
from datetime import date, datetime
from hashlib import file_digest, sha256
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import posixpath
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from zipfile import ZipFile, ZipInfo
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from participant.ops import atlas_gallery as gallery, publish_atlas_gallery as source

TZ = ZoneInfo('Asia/Seoul')
REPO = 'leonayoon/phyrc-dressing-atlas'
STYLE = """
*{box-sizing:border-box}body{margin:0;background:#eff2f3;color:#182b33;font:16px/1.55 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere}
main{max-width:1120px;margin:auto;padding:32px 20px 56px}h1{font-size:clamp(1.65rem,4vw,2.4rem);margin:.2em 0}h2,h3,p{margin:.3em 0}
a{color:#155868;text-underline-offset:.18em}a:focus-visible{outline:3px solid #d75c23;outline-offset:3px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:15px;margin-top:24px}
section,.detail{background:#fff;padding:16px;border-radius:12px;border:1px solid #cdd6d8}article+article{border-top:1px solid #cdd6d8;padding-top:12px;margin-top:16px}
.poster,.film{width:100%;height:auto;display:block;background:#14252b;border-radius:6px}.poster{margin:.65em 0}
.film{max-width:768px;margin:1em auto}.muted{color:#52626b}.detail{margin-top:16px}dl{margin:.8em 0;display:grid;grid-template-columns:max-content 1fr;gap:.3em .8em}
dt{font-weight:650}dd{margin:0}nav{display:flex;flex-wrap:wrap;gap:20px} @media(max-width:500px){main{padding:18px 12px}dl{display:block}dd{margin-bottom:.5em}}
"""


def json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2).encode()


def document(title, content, prefix=''):
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)}</title>'
            f'<link rel="stylesheet" href="{prefix}gallery.css"></head><body><main>{content}</main></body></html>')


def clock(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError('Missing time zone in campaign ledger')
    return stamp.astimezone(TZ)


def daily_catalog(raw, ledger, day):
    published, attempts = source.parse_catalog(raw)
    selected = {}
    for row in ledger['completed']:
        if row.get('status') != 'closed' or gallery.technical_only(row) or clock(row['updated_at']).date() != day:
            continue
        rid = row['run_id']
        if rid not in attempts:
            raise ValueError(f'{rid}: closed attempt is missing from published gallery')
        a = attempts[rid]
        if (not a.get('gif') or not a.get('poster') or a.get('first') != 0 or a.get('last') != row['step']
                or a.get('frames') != a['last'] + 1 or (a.get('width'), a.get('height')) != gallery.SIZE):
            raise ValueError(f'{rid}: missing or inconsistent full-resolution camera media')
        if a['scoreValid'] and (row.get('evaluation_valid') is not True or a['score'] != row['score']):
            raise ValueError(f'{rid}: score differs from campaign ledger')
        if rid in selected:
            raise ValueError(f'{rid}: duplicate ledger closeout')
        selected[rid] = {'started_at': row['started_at'], 'closed_at': row['updated_at']}
    if not selected:
        raise ValueError(f'No closed attempts on {day} KST')
    rows = [{k: v for k, v in a.items() if k != 'mp4'} for rid, a in attempts.items() if rid in selected]
    names = {a[key][6:] for a in rows for key in ('gif', 'poster')}
    catalog = gallery.ordered_catalog(rows, {n: published['assets'][n] for n in names})
    source.parse_catalog(json_bytes(catalog))
    return catalog, selected


def render(day, catalog, times):
    groups, pages = [], {}
    for demo in catalog['demos']:
        number, cards = demo['number'], []
        for a in demo['attempts']:
            rid = a['id']
            attempt = int(source.RUN.fullmatch(rid)[2])
            title = f'시연 {number} · 시도 {attempt}'
            score = f"{a['score']:g}/50점" if a['scoreValid'] else '평가 미확정'
            start, stop = (clock(times[rid][k]) for k in ('started_at', 'closed_at'))
            period = f'{start:%m.%d %H:%M:%S} – {stop:%m.%d %H:%M:%S} KST'
            page = f'attempts/{rid}.html'
            cards.append(f'<article id="{rid}"><a href="{page}"><img class="poster" loading="lazy" src="{a["poster"]}" '
                         f'alt="{title} 종료 장면, 전체 GIF 재생"><strong>시도 {attempt} 전체 재생</strong></a> · {score}'
                         f'<p class="muted">{period}</p><p>{escape(a["end"])}</p></article>')
            details = [('최종 점수', score), ('기록 시간', period), ('시작 조건', a['start']), ('종료 사유', a['end']),
                       ('영상', f'스텝 {a["first"]}–{a["last"]} · {a["frames"]}프레임 · 768×552 · 20 fps')]
            if a.get('observation'):
                details.append(('최종 관측', a['observation']))
            meta = ''.join(f'<dt>{k}</dt><dd>{escape(v)}</dd>' for k, v in details)
            pages[page] = document(title, f'<nav><a href="../index.html#{rid}">갤러리 목록</a>'
                                   f'<a href="../{a["gif"]}">GIF 원본</a></nav><h1>{title}</h1>'
                                   f'<img class="film" src="../{a["gif"]}" alt="{title} 5분할 전체 영상">'
                                   f'<div class="detail"><dl>{meta}</dl></div>', '../')
        groups.append(f'<section><h2>시연 {number}</h2>{"".join(cards)}</section>')
    heading = f'{day} 종료 시연 갤러리'
    pages['index.html'] = document(heading, f'<header><h1>{heading}</h1><p>시연 {len(catalog["demos"])}개 · '
                                   f'종료 기록 {len(times)}건 · 한국시간 기준</p></header>'
                                   f'<div class="grid">{"".join(groups)}</div>')
    return pages


def get_media(client, folder, name, metadata, caches):
    for directory in caches:
        candidate = directory / name
        if candidate.is_file() and not candidate.is_symlink() and gallery.digest(candidate) == metadata:
            return candidate
    target = folder / name
    with client.request('GET', source.MEDIA + name) as response, target.open('wb') as output:
        source.require_status(response, {200}, 'Read gallery ' + name)
        if int(response.headers.get('Content-Length', -1)) != metadata['size']:
            raise ValueError(f'{name}: response size differs from catalog')
        shutil.copyfileobj(response, output, 1024 * 1024)
    if gallery.digest(target) != metadata:
        raise ValueError(f'{name}: response digest differs from catalog')
    return target


def zip_entry(day, name):
    entry = ZipInfo(name, (day.year, day.month, day.day, 0, 0, 0))
    entry.external_attr = 0o100644 << 16
    return entry


def build(day, client, ledger_path, output):
    from PIL import Image
    with client.request('GET', source.CATALOG) as response:
        source.require_status(response, {200}, 'Read published gallery catalog')
        raw = response.read(source.MAX_CATALOG + 1)
    ledger_bytes = ledger_path.read_bytes()
    catalog, times = daily_catalog(raw, json.loads(ledger_bytes), day)
    pages = render(day, catalog, times)
    texts = {k: v.encode() for k, v in pages.items()}
    texts.update({'gallery.css': STYLE.encode(), 'source-catalog.json': raw, 'catalog.json': json_bytes(catalog)})
    manifest = dict(date=str(day), timezone='Asia/Seoul', selection='campaign closeout date', attempts=times,
                    campaign_sha256=sha256(ledger_bytes).hexdigest(),
                    source_catalog_sha256=sha256(raw).hexdigest(),
                    files={k: {'sha256': sha256(v).hexdigest(), 'size': len(v)} for k, v in texts.items()})
    manifest['files'].update({'media/' + n: v for n, v in catalog['assets'].items()})
    texts['manifest.json'] = json_bytes(manifest)
    output.parent.mkdir(parents=True, exist_ok=True)
    caches = sorted((ROOT / 'output/atlas-ops').glob('gallery-*/media'))
    _, attempts = source.parse_catalog(texts['catalog.json'])
    with TemporaryDirectory(dir=output.parent) as temp:
        folder = Path(temp)
        bundle = folder / 'archive.zip'
        with ZipFile(bundle, 'w') as z:
            for name, data in sorted(texts.items()):
                z.writestr(zip_entry(day, name), data)
            for name, metadata in sorted(catalog['assets'].items()):
                local = get_media(client, folder, name, metadata, caches)
                rid = source.ASSET.fullmatch(name)[1]
                if name.endswith('.gif'):
                    gallery.verify_video(local, attempts[rid]['frames'])
                else:
                    with Image.open(local) as poster:
                        if poster.format != 'JPEG' or poster.size != tuple(n // 2 for n in gallery.SIZE):
                            raise ValueError(f'{name}: unexpected poster format or dimensions')
                        poster.verify()
                with local.open('rb') as src, z.open(zip_entry(day, 'media/' + name), 'w') as dest:
                    shutil.copyfileobj(src, dest, 1024 * 1024)
        verify(bundle)
        bundle.chmod(0o600)
        bundle.replace(output)


class OfflineLinks(HTMLParser):
    def __init__(self, page, members):
        super().__init__()
        self.page = page
        self.members = members
        self.targets = set()

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'base', 'iframe'):
            raise ValueError(f'{self.page}: unexpected {tag} element')
        for key, url in attrs:
            if key not in ('href', 'src'):
                continue
            parts = urlsplit(url)
            target = posixpath.normpath(posixpath.join(posixpath.dirname(self.page), parts.path))
            if parts.scheme or parts.netloc or parts.path.startswith('/') or target not in self.members:
                raise ValueError(f'{self.page}: link does not address a local archive member')
            self.targets.add(target)


def verify(path):
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        expected = manifest['files']
        if sorted(archive.namelist()) != sorted([*expected, 'manifest.json']):
            raise ValueError('ZIP contents differ from manifest')
        for name, meta in expected.items():
            with archive.open(name) as f:
                if archive.getinfo(name).file_size != meta['size'] or file_digest(f, 'sha256').hexdigest() != meta['sha256']:
                    raise ValueError(f'{name}: archived bytes differ from manifest')
        catalog, rows = source.parse_catalog(archive.read('catalog.json'))
        _, original = source.parse_catalog(archive.read('source-catalog.json'))
        if manifest['source_catalog_sha256'] != expected['source-catalog.json']['sha256'] or set(rows) != set(manifest['attempts']):
            raise ValueError('Archive catalog provenance differs')
        for rid, row in rows.items():
            if row != {k: v for k, v in original[rid].items() if k != 'mp4'}:
                raise ValueError(f'{rid}: bundled entry differs from published catalog')
        if any(expected['media/' + name] != meta for name, meta in catalog['assets'].items()):
            raise ValueError('Bundled media checksums differ from catalog')
        index = OfflineLinks('index.html', expected)
        index.feed(archive.read('index.html').decode())
        for rid, row in rows.items():
            page = f'attempts/{rid}.html'
            viewer = OfflineLinks(page, expected)
            viewer.feed(archive.read(page).decode())
            if page not in index.targets or row['poster'] not in index.targets or row['gif'] not in viewer.targets:
                raise ValueError(f'{rid}: missing offline gallery link')


def publish(path, day, base):
    from huggingface_hub import HfApi, hf_hub_download
    api = HfApi()
    info = api.dataset_info(REPO, revision=base, expand=['private', 'sha'])
    if info.private is not True or info.sha != base:
        raise ValueError('Expected a pinned private dataset revision')
    branch = f'gallery-{day}'
    name = f'exports/{day}/atlas-offline-gallery.zip'
    api.create_branch(REPO, branch=branch, revision=base, repo_type='dataset', exist_ok=True)
    tip = api.dataset_info(REPO, revision=branch, expand=['sha']).sha
    digest = gallery.digest(path)
    matches = api.get_paths_info(REPO, [name], repo_type='dataset', revision=tip)
    if not matches or matches[0].lfs is None or matches[0].lfs.sha256 != digest['sha256']:
        result = api.upload_file(path_or_fileobj=path, path_in_repo=name, repo_id=REPO, repo_type='dataset',
                                 revision=branch, parent_commit=tip, commit_message=f'Archive verified offline gallery for {day}')
        tip = result.oid
    remote, = api.get_paths_info(REPO, [name], repo_type='dataset', revision=tip)
    if remote.size != digest['size'] or remote.lfs is None or remote.lfs.sha256 != digest['sha256']:
        raise ValueError('Remote archive metadata differs')
    downloaded = Path(hf_hub_download(REPO, name, repo_type='dataset', revision=tip, force_download=True))
    if gallery.digest(downloaded) != digest:
        raise ValueError('Downloaded archive differs')
    verify(downloaded)
    print(json.dumps(dict(path=name, branch=branch, revision=tip, **digest)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', required=True, type=date.fromisoformat)
    parser.add_argument('--ledger', type=Path, default=ROOT / 'output/atlas/campaign.json')
    parser.add_argument('--site-token-file', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--publish-from', metavar='SNAPSHOT_SHA')
    args = parser.parse_args()
    token = args.site_token_file.read_text().strip() if args.site_token_file else source.credentials(False)
    if not token:
        parser.error('Site credential required')
    path = args.output or ROOT / 'output/atlas-ops/exports' / str(args.date) / 'atlas-offline-gallery.zip'
    build(args.date, source.Observatory(token), args.ledger, path)
    print(f'{path}: {gallery.digest(path)}', flush=True)
    if args.publish_from:
        publish(path, args.date, args.publish_from)


if __name__ == '__main__':
    main()
