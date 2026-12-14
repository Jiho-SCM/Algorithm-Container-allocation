"""노트북들이 함께 쓰는 데이터 읽기·정리·그래프 도구."""
from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import transfer_allocator as ta  # noqa: E402

DATA = ROOT / "data" / "raw"
FIG = ROOT / "reports" / "figures"
FIG.mkdir(parents=True, exist_ok=True)

CENTERS = ["신규통합", "옥천센터", "화성(청원리)", "광주공장"]
CENTER_COLORS = {"신규통합": "#257de0", "옥천센터": "#f47230", "화성(청원리)": "#00b894", "광주공장": "#878787"}
YEAR_COLORS = {2025: "#f47230", 2026: "#257de0"}
SOURCE = "출처: 2025·2026 컨테이너 이송 실적"
SEED = 42


# ───────────────────────── 그래프 기본값 ─────────────────────────
def setup_plot():
    from matplotlib import font_manager
    names = {f.name for f in font_manager.fontManager.ttflist}
    for cand in ("Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans CJK JP"):
        if cand in names:
            matplotlib.rcParams["font.family"] = cand
            break
    matplotlib.rcParams.update({
        "axes.unicode_minus": False, "figure.dpi": 110, "savefig.dpi": 130, "axes.spines.top": False,
        "axes.spines.right": False, "axes.grid": True, "grid.color": "#e7e7e7", "grid.linewidth": 0.8,
        "axes.axisbelow": True, "axes.titlesize": 12, "axes.titleweight": "bold", "font.size": 10,
    })


def save(fig, name: str, source: bool = True):
    """reports/figures/<name>.png 로 저장. 오른쪽 아래에 출처를 적는다."""
    if source:
        fig.text(0.99, 0.005, SOURCE, ha="right", va="bottom", fontsize=7.5, color="#878787")
    fig.savefig(FIG / f"{name}.png", bbox_inches="tight")


# ───────────────────────── 데이터 읽기 ─────────────────────────
DATE_COLS = ["ETA", "ETD", "수입신고일", "이송마감일"]


def load_rows(year: int) -> pd.DataFrame:
    """이송 정보(2026) / 이송 계획(2025) 원본 행."""
    df = pd.read_csv(DATA / f"transfer_{year}.csv", encoding="utf-8-sig", low_memory=False)
    df["row"] = df.index + 2                       # 엑셀 행 번호
    df["year"] = year
    df["date"] = pd.to_datetime(df["이송일자"], errors="coerce")
    for c in DATE_COLS:
        if c in df:
            df[c] = pd.to_datetime(df[c], errors="coerce")
    df["Item-Number"] = df["Item-Number"].astype("string").str.strip()
    df["Size"] = df["Size"].replace({"2OGP": "20GP", "20FT": "20GP"})
    return df


def _join(s):
    return "|".join(sorted({str(x) for x in s.dropna()}))


def containers(df: pd.DataFrame) -> pd.DataFrame:
    """행 → 컨테이너(B/L + Container-No) 단위. counts = Size가 적힌 행 수(CAPA 대수)."""
    g = df.groupby(["B/L-No", "Container-No"], dropna=False, sort=False)
    c = g.agg(row=("row", "first"), year=("year", "first"), date=("date", "first"),
              center=("물류센터", "first"), size=("Size", "first"), counts=("Size", "count"),
              typ=("벌크", lambda s: next((x for x in s if x in ("P", "Bulk")), None)),
              eta=("ETA", "first"), dead=("이송마감일", "first"), ft=("F/T", "first"),
              ven=("Ven.", "first"), port=("하역항", "first"), chan=("채널", _join),
              models=("Item-Number", _join), qty=("수량", "sum"), nrow=("row", "count")).reset_index()
    by_cntr = c.dropna(subset=["typ"]).drop_duplicates("Container-No").set_index("Container-No")["typ"]
    c["typ"] = c["typ"].fillna(c["Container-No"].map(by_cntr))
    c["lcl"] = c["size"].isin(["LCL", "AIR"]) | (c["counts"] == 0) | c["Container-No"].isin(["LCL"])
    c["month"] = c["date"].dt.month
    c["peak"] = c["month"].isin(sorted(ta.PEAK_MONTHS))
    c["first_model"] = c["models"].str.split("|").str[0]
    return c


def fcl(c: pd.DataFrame) -> pd.DataFrame:
    """실제 컨테이너(P/Bulk, 날짜 있음, LCL 제외)."""
    return c[~c.lcl & c.date.notna() & c.typ.isin(["P", "Bulk"])].copy()


def daily_load(c: pd.DataFrame, centers=("신규통합", "옥천센터", "화성(청원리)")) -> pd.DataFrame:
    """날짜 × (센터, 유형) 입고 대수 표."""
    x = fcl(c)
    x = x[x.center.isin(centers)]
    t = x.pivot_table(index="date", columns=["center", "typ"], values="counts", aggfunc="sum", fill_value=0)
    t.columns = [f"{a}_{b}" for a, b in t.columns]
    return t


# ───────────────────────── 알고리즘 실행(백테스트) ─────────────────────────
def to_records(df: pd.DataFrame):
    keep = ["B/L-No", "Container-No", "Size", "Item-Number", "수량", "ETA", "벌크", "Ven.", "하역항", "F/T", "채널"]
    if "PO#" in df:
        keep.append("PO#")
    x = df[keep].astype(object).where(df[keep].notna(), None)
    recs = x.to_dict("records")
    for r in recs:
        if r["ETA"] is not None:
            r["ETA"] = pd.Timestamp(r["ETA"]).date()
    return recs


def backtest(df: pd.DataFrame) -> pd.DataFrame:
    """모든 행을 '미정'으로 보고 알고리즘으로 배정한 뒤, 컨테이너별로 실제와 나란히 놓는다."""
    recs = to_records(df)
    cs = ta.containers_from_rows(recs)
    res = ta.Allocator().allocate(cs)
    first = {}
    for i, r in enumerate(recs):
        first.setdefault((r["B/L-No"], r["Container-No"]), i)
    cal = np.busdaycalendar(holidays=np.array(sorted(ta.HOLIDAYS), dtype="datetime64[D]"))
    out = []
    for c in cs:
        r = res[c.key]
        i = first[c.key]
        act_d = df["date"].iloc[i]
        act_d = act_d.date() if pd.notna(act_d) else None
        alg_d = r.transfer_date if isinstance(r.transfer_date, date) else None
        diff = np.busday_count(act_d, alg_d, busdaycal=cal) if act_d and alg_d else np.nan
        out.append(dict(bl=c.key[0], cntr=c.key[1], counts=c.counts, typ=c.ctype, vendor=c.vendor,
                        eta=c.eta, start=ta.earliest_transfer(c.eta) if c.eta else None, dead=c.deadline,
                        alg_date=alg_d, alg_center=r.center, reason=r.reason, alg_late=r.late,
                        act_date=act_d, act_center=df["물류센터"].iloc[i],
                        act_late=bool(act_d and c.deadline and act_d > c.deadline), diff=diff))
    return pd.DataFrame(out)


def compare_scope(bt: pd.DataFrame) -> pd.DataFrame:
    """채점 대상: 실제 컨테이너, 광주 제외, 두 날짜가 모두 있는 것."""
    return bt[(bt.counts > 0) & (bt.act_center != "광주공장") & (bt.alg_center != "광주공장") & bt["diff"].notna()]


# ───────────────────────── 실내기·실외기 ─────────────────────────
SET_RE = re.compile(r"^[A-Z]([A-Z]{3})-(\d{3})\d[A-Z0-9]*([OI])$")


def model_side(m: str):
    x = SET_RE.match(str(m))
    return x.group(3) if x else None


def model_family(m: str) -> str:
    """모델 계열(앞 4글자). 예: AAMQ-0651XUSDO → AAMQ"""
    return str(m).split("-")[0][:4] if m else ""


# ───────────────────────── 운영일 부하 벡터(05~07 노트북) ─────────────────────────
LOAD_COLS = ["신규통합_P", "신규통합_Bulk", "옥천센터_P", "옥천센터_Bulk", "화성(청원리)_P", "화성(청원리)_Bulk"]


def daily_vectors() -> pd.DataFrame:
    """2025·2026 운영일별 센터×유형 입고 대수(6개 열) + 연도·월·성수기·합계."""
    parts = []
    for y in (2025, 2026):
        t = daily_load(containers(load_rows(y)))
        t = t.reindex(columns=LOAD_COLS, fill_value=0)
        t["year"] = y
        parts.append(t)
    d = pd.concat(parts)
    d = d[d.index.dayofweek < 5]
    d["month"] = d.index.month
    d["peak"] = d.month.isin(sorted(ta.PEAK_MONTHS))
    d["합계"] = d[LOAD_COLS].sum(axis=1)
    return d
