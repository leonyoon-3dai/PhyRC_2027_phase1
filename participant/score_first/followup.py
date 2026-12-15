"""Post-run triage for closed V10 development runs, outside the action path."""
from collections import Counter

ALIGN = "cuff-align"
UNLOAD = "cuff-release"
DIAGONAL = "cuff-diagonal"
VARIANTS = (ALIGN, UNLOAD, DIAGONAL)


def summarize(records):
    """Count one response per probe, even across several occluded decisions."""
    probes, confirmed = {}, set()
    stages = Counter()
    for event in records:
        if event.get("phase", "advance") != "advance":
            continue
        stages[event["decision"]["stage"]] += 1
        evidence = event.get("support_20hz") or {}
        packet = evidence.get("dressing") or {}
        confirmed.update(s for s in ("left", "right") if s+"_exit" in packet.get("confirmed", {}))
        search = packet.get("cuff_search") or {}
        probe = (search.get("response") or {}).get("last_probe")
        if probe:
            probes[probe["start"], probe["end"], probe["side"]] = probe
    rows = list(probes.values())
    return dict(stages=dict(stages), exits=sorted(confirmed), measured=len(rows),
                weak=sum(p.get("weak_blue") is True for p in rows),
                retreats=sum(any(p.get(k) is not None and p[k] <= -12
                                 for k in ("low_mm", "other_low_mm")) for p in rows),
                closer=sum(p.get("centering_mm") is not None and p["centering_mm"] >= 5
                           for p in rows))


def choose(tried, stats=None, review=None, *, first_sleeve=None, repeat_available=False):
    """Return the strategy. The caller separately resolves an unused source/seed.

    A genuine repeat requires a new condition and corroborated passage.
    Missing visual evidence is a reason to change the observation, not a pass.
    """
    if not tried:
        return ALIGN, "두 환경의 첫 후속 시연은 모두 개선 B안으로 시작"
    if not stats or not review or tried[-1] not in VARIANTS:
        raise ValueError("A closed trial and camera review are required")
    corroborated = (set(stats["exits"]) & set(review["confirmed_exits"])
                    if first_sleeve is None else first_sleeve > 0)
    if corroborated and repeat_available:
        return tried[-1], "소매 통과 근거가 있어 새로운 조건에서 같은 전략 재검증"
    # These thresholds route the next experiment only, never the live controller.
    if stats["retreats"]:
        preferred, reason = UNLOAD, "한쪽 밑단이 12mm 이상 후퇴해 반대쪽 장력부터 완화"
    elif stats["measured"] >= 2 and stats["weak"]*2 >= stats["measured"] and not stats["closer"]:
        preferred, reason = DIAGONAL, "여러 번 움직여도 천이 주먹에 가까워지지 않아 높이와 회전 변경"
    elif not stats["stages"].get("sleeve") or not stats["measured"]:
        preferred, reason = UNLOAD, "소매 접근 근거가 부족해 장력과 가려진 시야부터 다시 확인"
    else:
        preferred, reason = UNLOAD, "주먹과 입구의 상대 위치를 다시 확인하며 반대편 당김을 줄여 비교"
    if preferred not in tried:
        return preferred, reason
    for strategy in (DIAGONAL, UNLOAD):
        if strategy not in tried:
            return strategy, "이미 사용한 조건을 제외하고 남은 접근 방식과 비교"
    return None, "같은 조건을 반복하지 않고 다음 후보 설계를 위해 결과 보존"
