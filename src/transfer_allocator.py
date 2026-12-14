# -*- coding: utf-8 -*-
"""물류센터·이송일자 자동 배정 모듈 — 2027년 입고 기준.

입고 규칙은 해마다 바뀔 수 있다. 이 파일의 설정(CAPA, 성수기, 센터 조건, 공휴일, 모델 목록 파일)은
2027년 입고 기준(2026-12-14 사용자 확정)이다. 다른 해의 규칙은 이 파일을 복사해 설정을 바꿔 쓴다.

인보이스 자동화가 이송 정보에 새 행을 넣을 때 A열(이송일자)과 B열(물류센터)을 정한다.
업무 규칙은 사용자 답변(2026-12-14)과 학습용 실적(2025-01~2026-12, 컨테이너 7,748대)을 따른다.

  1. 광주공장 대상이면 센터는 '광주공장', 이송일자는 '미정'. 관리자가 수기로 입력하고 CAPA 계산에서도 뺀다.
  2. 벤더 L이거나 화성 전용 모델이 하나라도 실린 컨테이너는 화성(청원리)으로 간다.
  3. 일반 컨테이너는 신규통합을 먼저 채우고, 자리가 없으면 같은 날 옥천센터로 보낸다(P·Bulk 공통).
     Bulk는 일용직이 하역하므로 센터별로 하루 4~5대씩 묶고, 오늘로부터 2일 뒤부터만 잡는다. Bulk를 P보다 먼저 배정한다.
     같은 B/L에 같은 모델의 P 컨테이너가 BULK_SPLIT_MIN대 이상이면(대량) 신규통합과 옥천센터에 나눠 배정한다.
  4. 이송 가능일은 수입신고(ETA 다음 영업일) 다음 영업일이다. 보통 ETA+2일이고,
     ETA가 금·토·일이면 월요일 신고 → 화요일부터 이송.
  5. 배정은 이송마감일(ETA + F/T - 1)이 빠른 컨테이너부터 한다.
     마감 안에 자리가 없으면 마감을 넘기더라도 가장 빠른 날에 넣는다.
  6. 하루 CAPA는 실적 평균값이며 목표치로 쓴다.
     CAPA는 E열 Size(컨테이너 대수)로 세고, 같은 컨테이너가 B/L 두 개로 나뉘어도 1대로 센다.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

# ───────────────────────── 설정 (관리자가 고치는 곳) ─────────────────────────

RULE_YEAR = 2027                    # 이 규칙이 적용되는 입고 연도

CENTER_SINGYU = "신규통합"
CENTER_OKCHEON = "옥천센터"
CENTER_HWASEONG = "화성(청원리)"
CENTER_GWANGJU = "광주공장"
UNDECIDED = "미정"

PEAK_MONTHS = {4, 5, 6, 7}          # 성수기
# 이송 가능일(2026-12-14 13:03 수정): ETA 다음 영업일에 수입신고, 그다음 영업일부터 이송.
#   ETA 월 → 신고 화 → 이송 수 (= ETA+2)
#   ETA 금·토·일 → 신고 월 → 이송 화 / 공휴일도 같은 방식으로 건너뜀
CUSTOMS_DAYS_AFTER_ETA = 1          # 수입신고: ETA 다음 날(영업일로 맞춤)
TRANSFER_DAYS_AFTER_CUSTOMS = 1     # 이송: 수입신고 다음 날(영업일로 맞춤)

# 하루 CAPA (P, Bulk, 합계): 2025~2026년 실적(컨테이너 7,748대) 기준.
#  - P: 그 센터가 P를 받은 날의 평균. Bulk: 사용자 규칙(하루 4~5대)에 따라 5.
#  - 합계: P와 Bulk가 같은 날 함께 들어온 날의 평균 합계(2026-12-14 사용자 요청).
#    합계는 P와 Bulk가 같은 날 섞일 때만 적용한다. P만 들어오는 날은 P 칸만 본다.
#  - 옥천·화성은 섞인 날이 적어(옥천 7일, 화성 8일) 표본이 작다. 화성은 두 시즌을 합쳐 계산했다.
CAPA = {
    "비수기": {CENTER_SINGYU: (10, 5, 13), CENTER_OKCHEON: (7, 5, 12), CENTER_HWASEONG: (4, 5, 6)},
    "성수기": {CENTER_SINGYU: (14, 5, 18), CENTER_OKCHEON: (9, 5, 13), CENTER_HWASEONG: (4, 5, 6)},
}
# 최대 CAPA (P, Bulk, 합계): 같은 기준의 상위 10% 수준(90번째 백분위).
# 평균 CAPA로는 이송마감일 안에 자리가 없을 때만 이 값까지 늘려서 쓴다.
CAPA_MAX = {
    "비수기": {CENTER_SINGYU: (16, 5, 19), CENTER_OKCHEON: (10, 5, 15), CENTER_HWASEONG: (7, 5, 10)},
    "성수기": {CENTER_SINGYU: (21, 5, 23), CENTER_OKCHEON: (12, 5, 15), CENTER_HWASEONG: (7, 5, 10)},
}

# Bulk: 일용직(외주)이 하역한다. 입고 이틀 전에 사람을 구하므로 센터별 하루 4~5대로 묶는다.
BULK_MIN = 4                        # Bulk를 받는 날은 최소 4대
BULK_MAX = 5                        # 하루 최대 5대
BULK_NOTICE_DAYS = 2                # 오늘로부터 2일 뒤부터 Bulk 배정 가능(일용직 섭외)
BULK_SMALL_AT_DEADLINE = True       # 4대가 더 모이지 않으면 마감 전 마지막 영업일에 1~3대라도 배정(사용자 확정)

# P와 Bulk가 같은 날 섞이면 센터의 하루 합계 CAPA를 지킨다(True).
# 합계 값은 실적에서 P·Bulk가 함께 들어온 날의 합계로 정했다. False면 P와 Bulk를 따로 센다.
PB_SHARE_TOTAL = True

# 대량 분할: 같은 B/L·같은 모델의 P 컨테이너가 이 대수 이상이면 옥천센터로 일부를 나눈다.
BULK_SPLIT_MIN = 5
OKCHEON_SHARE = 0.4                 # 대량일 때 옥천센터 몫(실적 36~44%)

# 채널 지정 센터(2026-12-14 11:42): 채널이 '온라인'인 행이 하나라도 실린 컨테이너는 모두 신규통합.
# 옥천·화성으로 넘기지 않는다(신규통합이 차면 최대 CAPA, 그래도 없으면 다음 날). 광주공장 대상은 광주공장이 우선.
# 온라인 입고 우선순위(11:46): ① 화성 전용 모델(화성_전용모델.txt)이면 화성 ② 그 외는 모두 신규통합(벤더 L이어도)
CHANNEL_CENTERS = {"온라인": "신규통합"}

# 옥천센터: 벤더 C만 받는다(2026-12-14 확인). Bulk도 받을 수 있다.
OKCHEON_VENDORS = {"C"}
# 벤더 C가 아닌 컨테이너: True면 신규통합으로 마감을 못 맞출 때만 옥천, False면 옥천 불가
OKCHEON_OTHER_VENDORS_LAST_RESORT = True
# 신규통합에서 모두 처리할 수 있는 계열. 신규통합으로는 마감을 못 맞출 때만 옥천센터로 보낸다.
OKCHEON_LAST_RESORT_PREFIXES = ("CSV-", "PLX-")

# 실내기·실외기 1:1 세트: 한 B/L 안에서 실외기만 실린 컨테이너와 실내기만 실린 컨테이너는 짝을 지어 같은 센터로 보낸다.
# 모델명 끝 글자 O = 실외기, I = 실내기. 짝 기준 = 모델 2~4번째 글자 + 숫자 앞 3자리 (예: AARP-0071…O ↔ DARP-0071…I, AAMQ-0651…O ↔ DAMQ-0653…I)
SET_PAIRING = True
SET_MODEL_PATTERN = re.compile(r"^[A-Z]([A-Z]{3})-(\d{3})\d[A-Z0-9]*([OI])$")

# 화성(청원리): 벤더와 전용 모델.
# 전용 모델은 이 파일과 같은 폴더의 '화성_전용모델.txt'(한 줄에 모델 하나, # 뒤는 메모)에서 읽는다.
# 파일이 없으면 아래 기본 목록을 쓴다.
HWASEONG_MODELS_FILE = Path(__file__).with_name("화성_전용모델.txt")
HWASEONG_VENDORS = {"L"}
# 아래 51개는 2025~2026년 실적에서 화성으로 간 비율이 80% 이상인 모델이다.
HWASEONG_MODELS = {
    "AAMB-0702WXSDO", "AAMQ-1102XVSXO", "AAMQ-1452XVSXO", "AAWC-0061YAWSD",
    "CARTON_BOX_6PY_VWRAC", "CARTON_BOX_CDHC-140AYLLOYH", "CARTON_BOX_CDHC-160AYLLOYH", "CARTON_BOX_CDHC-340AAMWOYH",
    "CDHB-180AXLWOXH", "CDHB-200AXLWLXH", "CDHB-200AXLWOXH", "CDHB-200AXLWPXH",
    "CDHB-200AXLWWXH", "CDHC-080AONWOYH", "CDHC-080BONWOYH", "CDHC-120AONLOXH",
    "CDHC-120AUNLOXH", "CDHC-120AUNWOXH", "CDHC-140AYLLEYH", "CDHC-140AYLLOYH",
    "CDHC-160AYLLEYH", "CDHC-160AYLLOYH", "CDHC-200ACLWOYH", "CDHC-200AOLLOXH",
    "CDHC-200AOLWOXH", "CDHC-200AULLOXH", "CDHC-200AULWOXH", "CDHC-200AYMLOYH",
    "CDHC-340AAMWOYH", "CDHD-230ACLWOWH", "CDHD-250ACLWOWH", "CDHD-270ACLWOWH",
    "CDHD-290ACLWOWH", "CPV-Q0908DO", "CW-105YB1", "CW-60YB1",
    "CW-90YB1", "Carton_Box", "DAPB-0090IDWSD", "DAWC-0061YAWSD",
    "EAMB-0702QDWSDI", "EAMB-0705QAWMDI", "EAMB-0772QDWSDI", "EAWC-0061YAWSD",
    "JAWB-0061YAWSD", "JAWC-0061YAWSD", "OAPB-0090IDWSD", "OAPB-0090JDWSD",
    "OAWB-0061YAWSD", "OAWC-0061YAWSD", "RAWC-0061YAWSD",
}


def _read_model_file(path):
    raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp949")          # 메모장 ANSI 저장
    models = set()
    for line in text.splitlines():
        m = line.split("#", 1)[0].strip()
        if m:
            models.add(m)
    return models


def load_hwaseong_models(path=None):
    """화성 전용 모델 파일을 읽어 HWASEONG_MODELS를 바꾼다. 파일이 없으면 기본 목록을 그대로 둔다."""
    global HWASEONG_MODELS
    path = Path(path) if path else HWASEONG_MODELS_FILE
    if path.exists():
        HWASEONG_MODELS = _read_model_file(path)
    return HWASEONG_MODELS


def load_gwangju_models(path=None):
    """광주 전용 모델 파일을 읽어 GWANGJU_MODELS를 바꾼다. 파일이 없으면 빈 목록."""
    global GWANGJU_MODELS
    path = Path(path) if path else GWANGJU_MODELS_FILE
    GWANGJU_MODELS = _read_model_file(path) if path.exists() else set()
    return GWANGJU_MODELS

# 광주공장 전용 모델: '광주_전용모델.txt'(한 줄에 모델 하나). 여기 적은 모델이 하나라도 실린 컨테이너는
# 광주공장 / 이송일 '미정'(관리자 수기 입력). 물량이 많은 시기에 잠시 넣었다가 빼는 용도.
GWANGJU_MODELS_FILE = Path(__file__).with_name("광주_전용모델.txt")
GWANGJU_MODELS: set = set()

# 광주공장: 하역항이 광양이거나, 실린 품목이 모두 아래 이름으로 시작하는 경우
GWANGJU_PORTS = {"KWANGYANG", "GWANGYANG"}
GWANGJU_ITEM_PREFIXES = ("서비스자재", "SAMPLE", "RUA-")

# 공휴일(주말 제외). 매년 확인해서 고칠 것.
HOLIDAYS = {date.fromisoformat(d) for d in (
    "2025-01-01", "2025-01-27", "2025-01-28", "2025-01-29", "2025-01-30", "2025-03-03",
    "2025-05-01", "2025-05-05", "2025-05-06", "2025-06-03", "2025-06-06", "2025-08-15",
    "2025-10-03", "2025-10-06", "2025-10-07", "2025-10-08", "2025-10-09", "2025-12-25",
    "2026-01-01", "2026-02-16", "2026-02-17", "2026-02-18", "2026-03-02", "2026-05-01",
    "2026-05-05", "2026-05-25", "2026-06-03", "2026-07-17", "2026-08-17", "2026-09-24",
    "2026-09-25", "2026-10-05", "2026-10-09", "2026-12-25",
    "2027-01-01", "2027-02-08", "2027-02-09", "2027-03-01", "2027-05-01", "2027-05-05",
    "2027-05-13", "2027-08-16", "2027-09-14", "2027-09-15", "2027-09-16", "2027-10-04",
    "2027-10-11", "2027-12-27",
)}

SEARCH_DAYS = 120                   # 자리를 찾는 최대 일수

load_hwaseong_models()
load_gwangju_models()


# ───────────────────────── 자료 형식 ─────────────────────────

@dataclass
class Container:
    """배정 단위: B/L + Container-No. 이송 정보의 여러 행이 하나의 컨테이너가 된다."""
    key: tuple                      # (B/L, Container-No)
    ctype: str | None               # 'P' 또는 'Bulk' (L열 벌크)
    eta: date | None
    free_time: int | None           # U열 F/T
    vendor: str | None
    port: str | None
    models: list[str] = field(default_factory=list)
    counts: int = 1                 # E열 Size 개수(CAPA 대수). 분할 B/L의 짝은 0
    deadline: date | None = None    # 이송마감일
    qty: dict = field(default_factory=dict)   # 모델별 수량(실내기·실외기 세트 판단용)
    po_qty: dict = field(default_factory=dict)  # (PO, 모델)별 수량. PO가 같으면 B/L이 달라도 세트로 묶는다
    channels: list = field(default_factory=list)  # N열 채널(행마다 다를 수 있음)
    force_center: str | None = None   # 사용자가 B열에 센터를 이미 적은 경우(날짜만 배정)

    def __post_init__(self):
        if self.deadline is None and self.eta and self.free_time is not None:
            self.deadline = self.eta + timedelta(days=int(self.free_time) - 1)


@dataclass
class Result:
    transfer_date: date | str       # 날짜 또는 '미정'
    center: str
    reason: str
    late: bool = False              # 이송마감일을 넘겼는지


# ───────────────────────── 보조 함수 ─────────────────────────

def _d(x) -> date | None:
    if x is None or x == "" or (isinstance(x, float) and math.isnan(x)):
        return None
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return None


def is_workday(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS


def next_workday(d: date) -> date:
    while not is_workday(d):
        d += timedelta(days=1)
    return d


def customs_date(eta: date) -> date:
    """수입신고 가능일: ETA 다음 영업일."""
    return next_workday(eta + timedelta(days=CUSTOMS_DAYS_AFTER_ETA))


def earliest_transfer(eta: date) -> date:
    """이송 가능일: 수입신고 다음 영업일. 예) ETA 토요일 → 신고 월요일 → 이송 화요일."""
    return next_workday(customs_date(eta) + timedelta(days=TRANSFER_DAYS_AFTER_CUSTOMS))


def season(d: date) -> str:
    return "성수기" if d.month in PEAK_MONTHS else "비수기"


def type_index(ctype: str | None) -> int:
    return 1 if (ctype or "").strip().upper() in ("B", "BULK") else 0


def fixed_center(c: Container) -> tuple[str | None, str]:
    """지정 센터와 그 이유. 일반 컨테이너는 (None, '')."""
    items = [m for m in c.models if m]
    if (c.port or "").upper() in GWANGJU_PORTS or (
            items and all(str(m).startswith(GWANGJU_ITEM_PREFIXES) for m in items)):
        return CENTER_GWANGJU, "광주공장 대상(수기 입력)"
    hit = [m for m in items if m in GWANGJU_MODELS]
    if hit:
        return CENTER_GWANGJU, f"광주공장: 전용 모델 {hit[0]}(수기 입력)"
    hw_model = next((m for m in items if m in HWASEONG_MODELS), None)
    channel = next((ch for ch in (c.channels or []) if ch in CHANNEL_CENTERS), None)
    if channel:
        # 온라인 입고 우선순위(2026-12-14 11:46): ① 화성 전용 모델이면 화성 ② 그 외는 모두 신규통합(벤더 L이어도)
        if hw_model:
            return CENTER_HWASEONG, f"채널 {channel} + 화성 전용 모델 {hw_model}"
        return CHANNEL_CENTERS[channel], f"채널 {channel}: {CHANNEL_CENTERS[channel]} 지정"
    if (c.vendor or "") in HWASEONG_VENDORS:
        return CENTER_HWASEONG, f"화성: 벤더 {c.vendor}"
    if hw_model:
        return CENTER_HWASEONG, f"화성: 전용 모델 {hw_model}"
    return None, ""


def okcheon_level(c: Container) -> int:
    """옥천센터 허용 수준. 0 = 불가, 1 = 신규통합으로 마감을 못 맞출 때만, 2 = 가능.

    벤더 C가 아니면 OKCHEON_OTHER_VENDORS_LAST_RESORT에 따라 1(마감 위험 시만) 또는 0(불가).
    CSV-·PLX- 계열은 1.
    """
    if (c.vendor or "") not in OKCHEON_VENDORS:
        return 1 if OKCHEON_OTHER_VENDORS_LAST_RESORT else 0
    if c.models and all(str(m).startswith(OKCHEON_LAST_RESORT_PREFIXES) for m in c.models):
        return 1
    return 2


def set_sides(c: Container) -> dict:
    """{(PO, 짝 기준): 실외기 수량 - 실내기 수량}. PO가 없으면 B/L로 묶는다. 실내기·실외기 모델이 없으면 빈 dict."""
    out = defaultdict(float)
    src = c.po_qty or {(None, m): q for m, q in (c.qty or {}).items()}
    for (po, m), q in src.items():
        x = SET_MODEL_PATTERN.match(str(m))
        if x:
            grp = f"PO:{po}" if po else f"BL:{c.key[0]}"
            out[(grp, x.group(1) + "-" + x.group(2))] += q if x.group(3) == "O" else -q
    return {k: v for k, v in out.items() if v}


def set_bundles(containers: list[Container]) -> dict:
    """같은 PO(없으면 같은 B/L) 안에서 실외기만 / 실내기만 실린 컨테이너를 수량대로 짝지어 묶음 번호를 준다.
    B/L이 달라도 PO가 같으면 짝이 된다. {key: 묶음 번호}"""
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    by_pair = defaultdict(lambda: ([], []))          # (PO, 짝 기준) -> (실외기 목록, 실내기 목록)
    for c in sorted(containers, key=lambda c: (c.eta or date.max, str(c.key))):
        for k, v in set_sides(c).items():
            (by_pair[k][0] if v > 0 else by_pair[k][1]).append([c.key, abs(v)])
    for outs, ins in by_pair.values():               # 도착 순서대로 수량을 맞춰 짝짓기
        i = j = 0
        while i < len(outs) and j < len(ins):
            parent[find(outs[i][0])] = find(ins[j][0])
            q = min(outs[i][1], ins[j][1])
            outs[i][1] -= q
            ins[j][1] -= q
            if outs[i][1] <= 0:
                i += 1
            if ins[j][1] <= 0:
                j += 1
    groups = defaultdict(list)
    for x in list(parent):
        groups[find(x)].append(x)
    out = {}
    for root, members in groups.items():
        if len(members) > 1:
            for m in members:
                out[m] = root
    return out


# ───────────────────────── 배정기 ─────────────────────────

class Allocator:
    def __init__(self, capa=None, capa_max=None):
        self.capa = capa or CAPA
        self.capa_max = capa_max or CAPA_MAX
        self.used = defaultdict(lambda: [0, 0])          # (날짜, 센터) -> [P, Bulk]

    def book_existing(self, d, center, ctype, n=1):
        """SCM에 이미 배정된 컨테이너를 사용량에 넣는다(사람이 입력한 것 포함)."""
        d = _d(d)
        if d and center in self.capa["비수기"] and n:
            self.used[(d, center)][type_index(ctype)] += n

    def free(self, d: date, center: str, t: int, table=None) -> int:
        p, b, tot = (table or self.capa)[season(d)][center]
        u = self.used[(d, center)]
        own = (b if t else p) - u[t]
        if not PB_SHARE_TOTAL or u[1 - t] == 0:     # 다른 유형이 없는 날은 합계를 보지 않음
            return max(0, own)
        return max(0, min(own, tot - u[0] - u[1]))

    def _scan(self, start, end, centers, t, n, table):
        d = start
        for _ in range(SEARCH_DAYS):
            if end and d > end:
                break
            if is_workday(d):
                for cen in centers:
                    if n == 0 or self.free(d, cen, t, table) > 0:
                        return d, cen
            d += timedelta(days=1)
        return None, None

    def _place(self, start: date, deadline: date | None, centers: list[str], t: int, n: int, fallback=None):
        """자리 찾기.
        1차: 이송가능일~이송마감일 사이에서 평균 CAPA 안에 들어가는 가장 빠른 날(centers).
        1-2차: fallback이 있으면 같은 기간에 fallback 센터까지 넓혀 찾는다(예: CSV·PLX → 옥천).
        2차: 그래도 없으면 최대 CAPA까지 허용해 가장 빠른 날(마감을 넘길 수 있음).
        같은 날에는 센터 순서대로 다음 센터까지 확인한다.
        """
        d, cen = (None, None)
        if deadline is None or deadline >= start:
            d, cen = self._scan(start, deadline, centers, t, n, self.capa)
            if d is None and fallback:
                d, cen = self._scan(start, deadline, fallback, t, n, self.capa)
        if d is None:
            d, cen = self._scan(start, None, fallback or centers, t, n, self.capa_max)
        if d is not None:
            self.used[(d, cen)][t] += n
        return d, cen

    # ── Bulk: 일용직 하역이라 센터별 하루 BULK_MIN~BULK_MAX대로 묶어서 배정 ──
    def _bulk_room(self, d, cen):
        _, _, tot = self.capa_max[season(d)][cen]
        u = self.used[(d, cen)]
        if not PB_SHARE_TOTAL or u[0] == 0:
            return max(0, BULK_MAX - u[1])
        return max(0, min(BULK_MAX - u[1], tot - u[0] - u[1]))

    @staticmethod
    def _bulk_ok_at(c, cen, d):
        """Bulk 컨테이너 c를 d날 cen에 넣을 수 있는지(옥천: 벤더 C만, CSV·PLX는 마감 전 마지막 영업일에만)."""
        if cen != CENTER_OKCHEON:
            return True
        lvl = okcheon_level(c)
        if lvl == 2:
            return True
        return lvl == 1 and bool(c.deadline) and next_workday(d + timedelta(days=1)) > c.deadline

    def _allocate_bulk(self, items, centers, today, out):
        """items: [(Container, 이유)]. centers 순서로 센터를 채운다.

        - 새로 여는 Bulk 날은 BULK_MIN대 이상일 때만 연다. 이미 Bulk가 잡힌 날(기존 배정 포함)은 BULK_MAX까지 더 넣을 수 있다.
        - 일용직은 입고 BULK_NOTICE_DAYS일 전에 구하므로, today가 주어지면 today + BULK_NOTICE_DAYS일 이후에만 배정한다.
        - 모인 대수가 BULK_MIN에 못 미치면 다음 날까지 기다려 뒤에 오는 컨테이너와 묶는다.
          마감 전 마지막 영업일이 되면(BULK_SMALL_AT_DEADLINE) 모자라도 그날 배정한다.
        - 모인 대수가 BULK_MAX를 넘으면 영업일 며칠에 고르게 나눈다(6대 → 3+3, 7대 → 4+3, 11대 → 4+4+3).
          나누고 남은 몫은 다음 영업일에 BULK_MIN보다 적어도 배정한다.
        """
        pend = sorted(items, key=lambda x: (x[0].deadline or date.max, x[0].eta, str(x[0].key)))
        startof = {c.key: earliest_transfer(c.eta) for c, _ in pend}
        if not pend:
            return
        d = min(startof.values())
        first_ok = today + timedelta(days=BULK_NOTICE_DAYS) if today else None
        carry = {}                                   # 나눠 입고의 남은 몫: key -> 이 날부터 4대 미만 허용
        for _ in range(SEARCH_DAYS * 3):
            if not pend:
                break
            if is_workday(d) and (first_ok is None or d >= first_ok):
                avail = [x for x in pend if startof[x[0].key] <= d]
                for cen in centers:
                    if not avail:
                        break
                    room = self._bulk_room(d, cen)
                    if room <= 0:
                        continue
                    others = [x for x in avail if not self._bulk_ok_at(x[0], cen, d)]
                    avail = [x for x in avail if self._bulk_ok_at(x[0], cen, d)]
                    if not avail:
                        avail = others
                        continue
                    opened = self.used[(d, cen)][1] > 0
                    total = sum(c.counts for c, _ in avail)
                    # 오늘 넣을 대수: 이미 열린 날은 남은 자리만큼, 새로 여는 날은 고르게 나눈 첫 몫
                    if opened or total <= BULK_MAX:
                        target = room
                    else:
                        k = math.ceil(total / BULK_MAX)
                        target = min(room, math.ceil(total / k))
                    take, units = 0, 0                  # 대수(Size 개수) 기준
                    for c, _ in avail:
                        if units + c.counts > target:
                            break
                        take += 1
                        units += c.counts
                    dl = avail[0][0].deadline
                    urgent = BULK_SMALL_AT_DEADLINE and dl and next_workday(d + timedelta(days=1)) > dl
                    carried = any(carry.get(c.key, date.max) <= d for c, _ in avail[:take])
                    splitting = not opened and total > BULK_MAX     # 6대 이상을 고르게 나누는 첫 몫
                    if take == 0 or (not opened and units < BULK_MIN and not (urgent or carried or splitting)):
                        avail = avail + others
                        continue
                    for item in avail[:take]:
                        c, why = item
                        if not opened and (splitting or carried):
                            why = f"{why} (나눠 입고 {units}대)"
                        elif not opened and units < BULK_MIN:
                            why = f"{why} (마감 전 마지막 영업일이라 Bulk {units}대)"
                        self.used[(d, cen)][1] += c.counts
                        out[c.key] = Result(d, cen, why, bool(c.deadline and d > c.deadline))
                        pend.remove(item)
                    rest = avail[take:]
                    avail = rest + others
                    # 고르게 나눈 날의 남은 몫은 다음 영업일부터 4대 미만이어도 배정
                    if not opened and total > BULK_MAX:
                        nxt = next_workday(d + timedelta(days=1))
                        for c, _ in rest:
                            carry.setdefault(c.key, nxt)
                        if sum(c.counts for c, _ in rest) < BULK_MIN:
                            avail = others              # 4대 미만 몫은 같은 날 옥천이 아니라 다음 영업일로
            d += timedelta(days=1)
        for c, why in pend:
            out[c.key] = Result(UNDECIDED, centers[0] if len(centers) == 1 else UNDECIDED,
                                f"Bulk {BULK_MIN}대 모이기를 기다리는 중")

    def allocate(self, containers: list[Container], today: date | None = None, known=None) -> dict:
        """컨테이너 목록을 배정해 {key: Result}로 돌려준다.

        today: 배정하는 날(운영 시 오늘 날짜). Bulk는 today + BULK_NOTICE_DAYS일 이후로만 잡는다.
               None이면(과거 실적 재현) 이 제한을 두지 않는다.
        known: 이미 센터가 정해진 컨테이너 [(Container, 센터)]. 배정하지 않고,
               실내기·실외기 짝을 맞출 때 기준으로만 쓴다(예: 먼저 들어온 실외기가 옥천이면 실내기도 옥천).
        """
        out = {}
        todo = []
        partners = []
        for c in containers:
            if c.force_center:
                cen, why = c.force_center, f"사용자 지정 센터 {c.force_center}"
            else:
                cen, why = fixed_center(c)
            if cen == CENTER_GWANGJU:
                out[c.key] = Result(UNDECIDED, CENTER_GWANGJU, why)
            elif c.eta is None:
                out[c.key] = Result(UNDECIDED, cen or UNDECIDED, "ETA 없음")
            elif c.counts == 0:
                partners.append((c, cen, why))
            else:
                todo.append((c, cen, why))

        # 1) Bulk 먼저: 날짜를 묶어야 해서 P보다 먼저 자리를 잡는다
        bulk_fixed = defaultdict(list)              # 지정 센터(화성, 채널 지정 등)별 Bulk
        for c, cen, why in todo:
            if type_index(c.ctype) == 1 and cen:
                bulk_fixed[cen].append((c, why))
        bulk_gen = [(c, "Bulk: 신규통합 우선") for c, cen, why in todo if type_index(c.ctype) == 1 and not cen]
        for cen, items in bulk_fixed.items():
            self._allocate_bulk(items, [cen], today, out)
        self._allocate_bulk(bulk_gen, [CENTER_SINGYU, CENTER_OKCHEON], today, out)
        todo = [x for x in todo if type_index(x[0].ctype) == 0]

        # 대량 묶음: 같은 B/L·같은 대표 모델의 일반 P 컨테이너
        groups = defaultdict(list)
        for c, cen, _ in todo:
            if cen is None and c.counts and okcheon_level(c) == 2:
                groups[(c.key[0], c.models[0] if c.models else "")].append(c.key)
        okc_quota = {}
        for g, keys in groups.items():
            if len(keys) >= BULK_SPLIT_MIN:
                okc_quota[g] = round(len(keys) * OKCHEON_SHARE)

        # 2) P: 이송마감일이 빠른 순서
        known = known or []
        bundle = set_bundles([c for c, _, _ in todo] + [c for c, _ in known]) if SET_PAIRING else {}
        bundle_center = {}                          # 세트 묶음 -> 먼저 정해진 센터
        for c, center in known:                     # 이미 배정된 짝이 있으면 그 센터
            if c.key in bundle and center in (CENTER_SINGYU, CENTER_OKCHEON, CENTER_HWASEONG):
                bundle_center.setdefault(bundle[c.key], center)
        for c, cen, _ in todo:                      # 지정 센터(화성·채널) 컨테이너의 짝은 그 센터
            if cen and c.key in bundle:
                bundle_center.setdefault(bundle[c.key], cen)
        todo.sort(key=lambda x: (x[0].deadline or date.max, x[0].eta, str(x[0].key)))
        for c, cen, why in todo:
            t = 0
            start = earliest_transfer(c.eta)
            fallback = None
            b = bundle.get(c.key)
            if cen:
                centers = [cen]
            elif b is not None and b in bundle_center:
                centers = [bundle_center[b]]
                why = "실내기·실외기 세트: 짝 컨테이너와 같은 센터"
            else:
                lvl = okcheon_level(c)
                g = (c.key[0], c.models[0] if c.models else "")
                if lvl == 0:
                    centers, why = [CENTER_SINGYU], f"일반 P: 신규통합(옥천은 벤더 {'/'.join(sorted(OKCHEON_VENDORS))}만)"
                elif lvl == 1:
                    centers, fallback = [CENTER_SINGYU], [CENTER_SINGYU, CENTER_OKCHEON]
                    why = "일반 P: 신규통합 우선(벤더 C 외·CSV·PLX는 마감을 못 맞출 때만 옥천)"
                elif okc_quota.get(g, 0) > 0:
                    centers = [CENTER_OKCHEON, CENTER_SINGYU]
                    okc_quota[g] -= 1
                    why = f"대량({len(groups[g])}대) 분할"
                else:
                    centers = [CENTER_SINGYU, CENTER_OKCHEON]
                    why = "일반 P: 신규통합 우선"
            d, chosen = self._place(start, c.deadline, centers, t, c.counts, fallback)
            if d is None:
                out[c.key] = Result(UNDECIDED, cen or UNDECIDED, f"{SEARCH_DAYS}일 안에 자리 없음")
                continue
            if b is not None:
                bundle_center.setdefault(b, chosen)
            late = bool(c.deadline and d > c.deadline)
            out[c.key] = Result(d, chosen, why, late)

        # 3) 분할 B/L의 짝(같은 컨테이너, Size 없음): 짝 컨테이너와 같은 날·같은 센터
        #    LCL 등 실제 컨테이너 번호가 없는 건은 CAPA 없이 이송가능일에 신규통합(지정 센터가 있으면 그 센터)
        by_cntr = {}
        for k, v in out.items():
            if k[1] not in (None, "", "LCL") and isinstance(v.transfer_date, date):
                by_cntr.setdefault(k[1], v)
        for c, cen, why in partners:
            r = by_cntr.get(c.key[1]) if c.key[1] not in (None, "", "LCL") else None
            if r is not None:
                out[c.key] = Result(r.transfer_date, cen or r.center, "분할 B/L: 같은 컨테이너와 같이", r.late)
            else:
                d = earliest_transfer(c.eta)
                out[c.key] = Result(d, cen or CENTER_SINGYU, "LCL·대수 없음: 이송가능일 배정(CAPA 제외)")
        return out


# ───────────────────────── SCM 이송 정보 행 → 컨테이너 ─────────────────────────

def containers_from_rows(rows: list[dict]) -> list[Container]:
    """이송 정보 행(dict: 열 이름 -> 값)을 컨테이너로 묶는다.

    필요한 열: 'B/L-No', 'Container-No', 'Size', 'Item-Number', 'ETA', '벌크', 'Ven.', '하역항', 'F/T'.
    분할 B/L(같은 컨테이너, 다른 B/L)의 짝은 Size가 없으므로 CAPA 0대로 세고 유형은 짝에서 가져온다.
    """
    groups: dict[tuple, list[dict]] = {}
    for r in rows:
        groups.setdefault((r.get("B/L-No"), r.get("Container-No")), []).append(r)
    type_by_cntr = {}
    for (bl, cn), rs in groups.items():
        for r in rs:
            if r.get("벌크"):
                type_by_cntr[cn] = r["벌크"]
    out = []
    for (bl, cn), rs in groups.items():
        sizes = [r.get("Size") for r in rs if r.get("Size") not in (None, "")]
        if cn in (None, "", "LCL") or any(s in ("LCL", "AIR") for s in sizes):
            n = 0
        else:
            n = len(sizes)
        first = rs[0]
        ft = first.get("F/T")
        try:
            ft = int(ft)
        except (TypeError, ValueError):
            ft = None
        models, qty, po_qty, channels = [], defaultdict(float), defaultdict(float), []
        for r in rs:
            ch = r.get("채널")
            ch = str(ch).strip() if ch not in (None, "") else ""
            if ch and ch not in channels:
                channels.append(ch)
            m = r.get("Item-Number")
            m = str(m).strip() if m not in (None, "") else None     # 모델명 앞뒤 공백·탭 제거
            if m and m not in models:
                models.append(str(m))
            if m:
                try:
                    q = float(r.get("수량") or 0)
                except (TypeError, ValueError):
                    q = 0.0
                qty[m] += q
                po = r.get("PO#")
                po = str(po).strip() if po not in (None, "") else ""
                if po.endswith(".0"):
                    po = po[:-2]
                po_qty[(po or None, m)] += q
        ctype = next((r.get("벌크") for r in rs if r.get("벌크")), None) or type_by_cntr.get(cn)
        out.append(Container(key=(bl, cn), ctype=ctype, eta=_d(first.get("ETA")), free_time=ft,
                             vendor=first.get("Ven."), port=first.get("하역항"), models=models, counts=n,
                             qty=dict(qty), po_qty=dict(po_qty), channels=channels))
    return out
