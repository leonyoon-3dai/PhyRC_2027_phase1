"""Offline scheduler, paired criteria, video access and publication checks."""
import http.client
import json
import sys
import threading
import time
import pytest

from . import pair, results, serve
from .results import compare, read, write


def score(points=5, shift=0):
    data = {side: {"rim_mm": 10 + shift, "blue_mm": -40} for side in ("left", "right")}
    return dict(status="done", verified=True, before_sleeve=0, new_first=min(points, 5),
                new_sleeve=points, advance_at=3760, pull_at=3910, step=3941, pull_sets=1,
                pre_release_mm=data, post_release_mm=data, reason="pull_complete")


@pytest.mark.parametrize("b,expected", [
    (score(0, 30), "A"), (score(10), "B"), (score(5), "tie"),
    (score(0, 30.01), "mismatch"), (score() | dict(post_release_mm=None), "unmeasured"),
    (score() | dict(status="blocked"), "incomplete"), (score() | dict(before_sleeve=5), "prior"),
    (score() | dict(pull_sets=0), "unmeasured"), (score() | dict(verified=False), "incomplete"),
    (score() | dict(new_first=0), "unverified")])
def test_decision(b, expected):
    assert compare(dict(A=score(), B=b))["decision"] == expected


def test_live_and_reviewed_outputs(tmp_path, monkeypatch):
    target = results.init_gallery(tmp_path)
    run = tmp_path / "runs" / "n01"
    state = dict(started=time.time(), mode="parallel", lanes={"A":"closed", "B":"closed"}, finished=time.time())
    for key in results.LANES:
        lane = run / key
        lane.mkdir(parents=True)
        movie = lane / "video.mp4"
        movie.write_bytes(b"synthetic")
        write(lane / "result.json", score(0) | dict(video_sha256=results.sha(movie), private="private-data"))
        (lane / "preview.jpg").write_bytes(b"temporary")
    write(run / "pair.json", state)
    row = results.snapshot(run, target, state, final=True)
    assert row["decision"] == "no_gain" and "preview" in row["lanes"]["B"]
    assert "private-data" not in json.dumps(row)
    for step in (1, 2):
        results.update(target, row)
    assert len(read(target / "gallery.json")["pairs"]) == 1
    public = tmp_path / "site"
    public.mkdir()
    write(public / "gallery.json", dict(pairs=[], live=False))
    monkeypatch.setattr(results, "SITE", public)
    results.export(tmp_path, "n01")
    assert not list(public.rglob("*.jpg"))
    assert not read(public / "gallery.json")["live"]
    with pytest.raises(FileExistsError):
        results.export(tmp_path, "n01")
    movie.write_bytes(b"changed")
    with pytest.raises(ValueError, match="digest"):
        results.snapshot(run, tmp_path/"diff", state, final=True, reviewed=True)


@pytest.mark.parametrize("busy", [False, True])
def test_pair_runs_exactly_two(tmp_path, monkeypatch, busy):
    # Actual subprocesses, no simulator. Low-memory B must wait for A.
    def command(base, name, lane):
        path = base / "runs" / name / lane
        fixture = score(5 if lane == "B" else 0)
        return [sys.executable, "-c", """
import hashlib,json,time
from pathlib import Path
p=Path(%r)
p.mkdir()
(p/'preview.jpg').write_bytes(b'x')
(p/'t.tmp').write_text(json.dumps(dict(step=20, updated=time.time())))
(p/'t.tmp').rename(p/'progress.json')
time.sleep(.5)
(p/'video.mp4').write_bytes(b'x')
(p/'result.json').write_text(json.dumps(dict(%r, video_sha256=hashlib.sha256(b'x').hexdigest())))
""" % (str(path), fixture)]
    monkeypatch.setattr(pair, "command", command)
    monkeypatch.setattr(pair, "gpu", lambda: dict(used_mib=30000 if busy else 12000,total_mib=48000))
    assert pair.run(tmp_path, "n01", {}, interval=.025) == 0
    root = tmp_path / "runs" / "n01"
    state = read(root / "pair.json")
    assert state["lanes"] == dict(A="closed", B="closed")
    assert state["mode"] == ("memory_wait" if busy else "parallel")
    assert (state["start_B"] > (root/"A/result.json").stat().st_mtime) is busy
    assert read(root / "summary.json")["decision"] == "B"
    with pytest.raises(FileExistsError):
        pair.run(tmp_path, "n01", {})


def test_serve_private_files_never_exposed(tmp_path):
    with serve.ThreadingHTTPServer(("127.0.0.1", 0), serve.Viewer) as server:
        server.root = results.init_gallery(tmp_path)
        media = server.root / "media/n01"
        media.mkdir(parents=True)
        (media / "A.mp4").write_bytes(b"0123456789")
        (media / "B.mp4").symlink_to(server.root / "gallery.json")
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            con = http.client.HTTPConnection(*server.server_address)
            for path, expected in [("/",200),("/../ready.json",404),("/media/n01/B.mp4",404),
                                   ("/gallery.json",200),("/media/n01/A.mp4",206)]:
                con.request("GET", path, headers={"Range":"bytes=2-4"})
                reply = con.getresponse()
                assert reply.status == expected
                body = reply.read()
                if expected == 206:
                    assert body == b"234"
            con.close()
        finally:
            server.shutdown()
            t.join()
