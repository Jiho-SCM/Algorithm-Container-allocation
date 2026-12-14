# -*- coding: utf-8 -*-
"""물류센터·이송일자 자동 배정 실행 프로그램 (2027년 입고 기준)

사용법 (명령 프롬프트)
    python run_center_allocation.py            실제 반영
    python run_center_allocation.py --dry-run  미리보기(파일을 바꾸지 않음)

동작
    1. 바탕화면\\컨테이너 이송 폴더에서 'CLK_수입상품_일정'으로 시작하는 엑셀 파일 1개를 찾습니다.
    2. '이송 정보' 시트에서 A열(이송일자)·B열(물류센터)이 '미정'인 행을 배정합니다.
       - A·B 모두 '미정'                → 날짜와 센터를 배정
       - A만 '미정', B가 신규통합·옥천센터·화성(청원리) → 그 센터로 날짜만 배정
       - 그 밖(예: B가 광주공장)           → 그대로 둠
    3. '이송 정보' 시트의 해당 A·B 셀만 바꿉니다. 다른 시트·수식·매크로·피벗은 건드리지 않습니다.
       프로그램이 넣은 이송일자(A열)는 노란색 음영으로 표시합니다(서식 목록 맨 뒤에 노란 서식을 덧붙임).
       (엑셀 파일 내부 XML에서 해당 셀만 직접 고칩니다. openpyxl로 저장하지 않습니다.)
    4. 저장 전에 백업을 만들고, 검증을 통과해야만 원본을 교체합니다.
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import shutil
import sys
import time
import zipfile
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import transfer_allocator as ta  # noqa: E402

try:
    import openpyxl
except ImportError:
    print("[오류] openpyxl이 없습니다. 명령 프롬프트에서 'pip install openpyxl'을 실행한 뒤 다시 실행하세요.")
    sys.exit(1)

# ───────────────────────── 설정 ─────────────────────────
FOLDER_NAME = "컨테이너 이송"
FILE_PREFIX = "CLK_수입상품_일정"
FILE_EXTS = (".xlsm", ".xlsx")
SHEET = "이송 정보"
UNDECIDED = "미정"
LOCK_NAME = "scm_write.lock"          # 인보이스·신고 계획 자동화와 같은 잠금 파일
LOCK_WAIT_SEC = 300                   # 잠금 대기 최대 5분
LOCK_STALE_SEC = 1800                 # 30분 넘은 잠금은 비정상 종료로 보고 무시
BACKUP_DIR = "백업"
LOG_DIR = "로그"
ALGO_CENTERS = (ta.CENTER_SINGYU, ta.CENTER_OKCHEON, ta.CENTER_HWASEONG)
# 프로그램이 넣은 이송일자(A열)에 노란색 음영(2026-12-14 14:49 요청). 물류센터(B열)는 음영 없음.
HIGHLIGHT = True
HIGHLIGHT_RGB = "FFFFFF00"            # 노란색

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


class StopRun(Exception):
    """사용자에게 알리고 저장 없이 멈출 때."""


# ───────────────────────── 로그 ─────────────────────────
class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, msg=""):
        line = f"{datetime.now():%H:%M:%S} {msg}"
        print(msg)
        self.lines.append(line)

    def save(self, folder: Path):
        try:
            d = folder / LOG_DIR
            d.mkdir(exist_ok=True)
            with open(d / f"물류센터배정_{datetime.now():%Y%m%d}.log", "a", encoding="utf-8") as f:
                f.write("\n".join(self.lines) + "\n\n")
        except OSError:
            pass


log = Log()


# ───────────────────────── 파일 찾기·잠금 ─────────────────────────
def find_folder(arg: str | None) -> Path:
    if arg:
        p = Path(arg)
        if not p.is_dir():
            raise StopRun(f"폴더가 없습니다: {p}")
        return p
    home = Path.home()
    cands = [home / "Desktop", home / "바탕 화면"]
    cands += sorted(home.glob("OneDrive*/Desktop")) + sorted(home.glob("OneDrive*/바탕 화면"))
    for d in cands:
        if (d / FOLDER_NAME).is_dir():
            return d / FOLDER_NAME
    raise StopRun(f"바탕화면에서 '{FOLDER_NAME}' 폴더를 찾지 못했습니다. --folder 옵션으로 경로를 지정하세요.")


def find_scm(folder: Path) -> Path:
    files = [p for p in folder.iterdir()
             if p.is_file() and p.name.startswith(FILE_PREFIX) and p.suffix.lower() in FILE_EXTS]
    if len(files) != 1:
        names = ", ".join(p.name for p in files) or "없음"
        raise StopRun(f"'{FILE_PREFIX}' 파일이 정확히 1개여야 합니다(현재 {len(files)}개: {names}).")
    scm = files[0]
    if (folder / ("~$" + scm.name)).exists():
        raise StopRun(f"'{scm.name}'이(가) Excel에서 열려 있습니다. 파일을 닫고 다시 실행하세요.")
    try:
        with open(scm, "r+b"):
            pass
    except PermissionError:
        raise StopRun(f"'{scm.name}'을(를) 다른 프로그램이 사용 중입니다. 닫고 다시 실행하세요.")
    return scm


class FileLock:
    def __init__(self, path: Path):
        self.path = path
        self.fd = None

    def __enter__(self):
        start = time.time()
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, f"center_allocation {os.getpid()} {datetime.now():%Y-%m-%d %H:%M:%S}".encode())
                return self
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except FileNotFoundError:
                    continue
                if age > LOCK_STALE_SEC:
                    log(f"[안내] 오래된 잠금 파일({int(age // 60)}분)을 지우고 진행합니다.")
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    continue
                if time.time() - start > LOCK_WAIT_SEC:
                    raise StopRun("다른 자동화가 SCM을 쓰고 있습니다(잠금 5분 초과). 잠시 후 다시 실행하세요.")
                if int(time.time() - start) % 30 == 0:
                    log("[대기] 다른 자동화가 SCM을 쓰는 중입니다. 기다립니다...")
                time.sleep(2)

    def __exit__(self, *exc):
        if self.fd is not None:
            os.close(self.fd)
            try:
                self.path.unlink()
            except OSError:
                pass


# ───────────────────────── 읽기 ─────────────────────────
def _blank(v):
    return v is None or (isinstance(v, str) and v.strip() == "")


def _key(v):
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def read_lookups(wb):
    """수식 계산값이 비어 있을 때 쓸 조회표. '신고 계획'·'수입요건'은 읽기만 한다."""
    plan = {}
    ws = wb["신고 계획"]
    for r in ws.iter_rows(min_row=2, values_only=True):
        r = list(r) + [None] * 20
        bl = _key(r[7])                                   # H: B/L-NO
        if bl and bl not in plan:
            plan[bl] = {"Ven.": r[1], "ETA": r[9], "F/T": r[10], "하역항": r[12]}   # B, J, K, M
    chan = {}
    if "수입요건" in wb.sheetnames:
        for r in wb["수입요건"].iter_rows(min_row=2, min_col=7, max_col=8, values_only=True):  # G:H
            if r and _key(r[0]) and _key(r[0]) not in chan:
                chan[_key(r[0])] = r[1]
    return plan, chan


def read_rows(path: Path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if SHEET not in wb.sheetnames:
        raise StopRun(f"'{SHEET}' 시트가 없습니다.")
    ws = wb[SHEET]
    it = ws.iter_rows(values_only=True)
    header = [(_key(h) or "") for h in next(it)]
    need = ["이송일자", "물류센터", "B/L-No", "Container-No", "Size", "Item-Number", "수량", "ETA", "벌크",
            "Ven.", "채널", "하역항", "F/T", "PO#"]
    miss = [h for h in need if h not in header]
    if miss:
        raise StopRun(f"'{SHEET}' 머리글을 찾지 못했습니다: {', '.join(miss)}")
    col = {h: header.index(h) for h in need}
    if col["이송일자"] != 0 or col["물류센터"] != 1:
        raise StopRun("이송일자·물류센터가 A·B열이 아닙니다. 시트 구조를 확인하세요.")
    plan, chan = read_lookups(wb)
    rows, filled = [], defaultdict(int)
    for i, vals in enumerate(it, start=2):
        vals = list(vals) + [None] * len(header)
        if all(_blank(v) for v in vals[:7]):
            continue
        r = {h: vals[c] for h, c in col.items()}
        r["_row"] = i
        # 계산값이 비어 있으면 원래 수식과 같은 방식으로 직접 구함
        p = plan.get(_key(r["B/L-No"]), {})
        for h in ("ETA", "Ven.", "F/T", "하역항"):
            if _blank(r[h]) and not _blank(p.get(h)):
                r[h] = p[h]
                filled[h] += 1
        if _blank(r["채널"]) and _key(r["Item-Number"]) in chan:
            r["채널"] = chan[_key(r["Item-Number"])]
            filled["채널"] += 1
        if _blank(r["벌크"]) and not _blank(r["Size"]):    # =IF(AND(OR(Ven="C",Ven="M"),Size),"P","Bulk")
            r["벌크"] = "P" if _key(r["Ven."]) in ("C", "M") else "Bulk"
            filled["벌크"] += 1
        if isinstance(r["ETA"], datetime):
            r["ETA"] = r["ETA"].date()
        rows.append(r)
    wb.close()
    return rows, dict(filled)


# ───────────────────────── 배정 ─────────────────────────
def allocate(rows, today: date):
    by_key = defaultdict(list)
    for r in rows:
        by_key[(r["B/L-No"], r["Container-No"])].append(r)
    cs = ta.containers_from_rows(rows)

    targets, force, skipped = set(), {}, []
    for k, rs in by_key.items():
        a, b = _key(rs[0]["이송일자"]), _key(rs[0]["물류센터"])
        if a == UNDECIDED and b == UNDECIDED:
            targets.add(k)
        elif a == UNDECIDED and b in ALGO_CENTERS:
            targets.add(k)
            force[k] = b
        elif a == UNDECIDED or b == UNDECIDED:
            skipped.append((rs[0]["_row"], k, rs[0]["이송일자"], rs[0]["물류센터"]))

    alloc, known = ta.Allocator(), []
    todo = []
    for c in cs:
        if c.key in targets:
            c.force_center = force.get(c.key)
            todo.append(c)
            continue
        r0 = by_key[c.key][0]
        d, cen = r0["이송일자"], _key(r0["물류센터"])
        if cen in ALGO_CENTERS:
            known.append((c, cen))
            if isinstance(d, (datetime, date)):
                alloc.book_existing(d, cen, c.ctype, c.counts)
    res = alloc.allocate(todo, today=today, known=known)

    changes = {}                                    # 엑셀 행 -> (A값, B값)
    for c in todo:
        r = res[c.key]
        for row in by_key[c.key]:
            changes[row["_row"]] = (r.transfer_date, r.center)
    return todo, res, changes, skipped, by_key


# ───────────────────────── 쓰기(XML에서 해당 셀만) ─────────────────────────
def sheet_part(z: zipfile.ZipFile, sheet_name: str) -> str:
    wbx = z.read("xl/workbook.xml").decode("utf-8")
    m = re.search(r'<sheet\b[^>]*\bname="%s"[^>]*/>' % re.escape(sheet_name), wbx)
    if not m:
        raise StopRun(f"workbook.xml에서 '{sheet_name}' 시트를 찾지 못했습니다.")
    rid = re.search(r'r:id="([^"]+)"', m.group(0)).group(1)
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    t = re.search(r'<Relationship\b[^>]*Id="%s"[^>]*/>' % re.escape(rid), rels).group(0)
    target = re.search(r'Target="([^"]+)"', t).group(1)
    return target.lstrip("/") if target.startswith("/") else "xl/" + target


def _xml_text(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


_FILL_XML = ('<fill><patternFill patternType="solid"><fgColor rgb="%s"/>'
             '<bgColor indexed="64"/></patternFill></fill>')


def _xf_items(styles: str):
    m = re.search(r'(<cellXfs\b[^>]*>)(.*?)(</cellXfs>)', styles, re.S)
    return m, re.findall(r'<xf\b[^>]*?(?:/>|>.*?</xf>)', m.group(2), re.S)


def add_highlight_styles(styles: str, base_ids):
    """styles.xml 맨 뒤에 '기존 서식 + 노란 배경' 서식을 덧붙인다(기존 항목은 그대로). {기존 번호: 새 번호}"""
    fm = re.search(r'(<fills\b[^>]*count=")(\d+)("[^>]*>)(.*?)(</fills>)', styles, re.S)
    fills = re.findall(r'<fill>.*?</fill>|<fill/>', fm.group(4), re.S)
    fill_xml = _FILL_XML % HIGHLIGHT_RGB
    if fill_xml in fills:
        fill_id = fills.index(fill_xml)
    else:
        fill_id = len(fills)
        styles = (styles[:fm.start()] + fm.group(1) + str(fill_id + 1) + fm.group(3) + fm.group(4)
                  + fill_xml + fm.group(5) + styles[fm.end():])
    mapping = {}
    for base in sorted(set(base_ids)):
        xm, items = _xf_items(styles)
        xf = items[base]
        clone = re.sub(r'\sfillId="\d+"', f' fillId="{fill_id}"', xf, count=1)
        if ' applyFill="' in clone:
            clone = re.sub(r'\sapplyFill="\d"', ' applyFill="1"', clone, count=1)
        else:
            clone = clone.replace("<xf ", '<xf applyFill="1" ', 1)
        if clone in items:
            mapping[base] = items.index(clone)
            continue
        mapping[base] = len(items)
        head = re.sub(r'count="\d+"', f'count="{len(items) + 1}"', xm.group(1), count=1)
        styles = styles[:xm.start()] + head + xm.group(2) + clone + xm.group(3) + styles[xm.end():]
    return styles, mapping


def patch_workbook(src: Path, dst: Path, changes: dict):
    z = zipfile.ZipFile(src)
    part = sheet_part(z, SHEET)
    sh = z.read(part).decode("utf-8")
    has_sst = "xl/sharedStrings.xml" in z.namelist()
    ss = z.read("xl/sharedStrings.xml").decode("utf-8") if has_sst else ""
    items = re.findall(r"<si>(.*?)</si>", ss, re.S)
    sst_index = {}
    for i, x in enumerate(items):
        sst_index.setdefault("".join(re.findall(r"<t[^>]*>([^<]*)</t>", x)), i)

    delta = 0                                       # 공유 문자열 참조 수 변화

    styles = z.read("xl/styles.xml").decode("utf-8")
    hl_map = {}
    if HIGHLIGHT:
        base_ids = []
        for row in changes:
            m = re.search(r'<c r="A%d"(?=[\s>/])[^>]*?\ss="(\d+)"' % row, sh)
            base_ids.append(int(m.group(1)) if m else 0)
        styles, hl_map = add_highlight_styles(styles, base_ids)

    def new_cell(ref, style, value):
        nonlocal delta
        if isinstance(value, date):
            return f'<c r="{ref}"{style}><v>{(value - date(1899, 12, 30)).days}</v></c>'
        text = str(value)
        if text in sst_index:
            delta += 1
            return f'<c r="{ref}"{style} t="s"><v>{sst_index[text]}</v></c>'
        return f'<c r="{ref}"{style} t="inlineStr"><is><t>{_xml_text(text)}</t></is></c>'

    for row, (a, b) in sorted(changes.items()):
        for colname, val in (("A", a), ("B", b)):
            ref = f"{colname}{row}"
            m = re.search(r'<c r="%s"(?=[\s>/])([^>]*?)(/>|>.*?</c>)' % ref, sh, re.S)
            if not m:
                raise StopRun(f"{SHEET} {ref} 셀을 XML에서 찾지 못했습니다.")
            attrs = m.group(1)
            st = re.search(r'\ss="(\d+)"', attrs)
            style = st.group(0) if st else ""
            if colname == "A" and HIGHLIGHT:
                style = f' s="{hl_map[int(st.group(1)) if st else 0]}"'
            if re.search(r'\st="s"', attrs):
                delta -= 1
            sh = sh[:m.start()] + new_cell(ref, style, val) + sh[m.end():]

    if has_sst and delta:
        m = re.search(r'(<sst\b[^>]*\bcount=")(\d+)(")', ss)
        if m:
            ss = ss[:m.start()] + m.group(1) + str(int(m.group(2)) + delta) + m.group(3) + ss[m.end():]

    with zipfile.ZipFile(dst, "w") as out:
        for info in z.infolist():
            data = z.read(info.filename)
            if info.filename == part:
                data = sh.encode("utf-8")
            elif info.filename == "xl/sharedStrings.xml" and delta:
                data = ss.encode("utf-8")
            elif info.filename == "xl/styles.xml" and HIGHLIGHT:
                data = styles.encode("utf-8")
            out.writestr(info, data, compress_type=info.compress_type)
    z.close()
    return part


def verify(src: Path, dst: Path, part: str, changes: dict):
    """원본과 비교: '이송 정보' 외 시트·매크로 등은 바이트 단위로 같고, 이송 정보에서는 지정한 A·B 셀만 달라야 한다."""
    zo, zn = zipfile.ZipFile(src), zipfile.ZipFile(dst)
    if zn.testzip() is not None or zo.namelist() != zn.namelist():
        raise StopRun("검증 실패: 엑셀 파일 구성이 원본과 다릅니다.")
    for n in zo.namelist():
        if n not in (part, "xl/sharedStrings.xml", "xl/styles.xml") and zo.read(n) != zn.read(n):
            raise StopRun(f"검증 실패: {n}이(가) 바뀌었습니다.")
    so, sn = zo.read("xl/styles.xml").decode("utf-8"), zn.read("xl/styles.xml").decode("utf-8")
    xo, xn = _xf_items(so)[1], _xf_items(sn)[1]
    fo = re.findall(r'<fill>.*?</fill>|<fill/>', re.search(r'<fills\b.*?</fills>', so, re.S).group(0), re.S)
    fn = re.findall(r'<fill>.*?</fill>|<fill/>', re.search(r'<fills\b.*?</fills>', sn, re.S).group(0), re.S)
    if xn[:len(xo)] != xo or fn[:len(fo)] != fo or re.sub(r'<fills\b.*?</fills>|<cellXfs\b.*?</cellXfs>', '', so, flags=re.S) \
            != re.sub(r'<fills\b.*?</fills>|<cellXfs\b.*?</cellXfs>', '', sn, flags=re.S):
        raise StopRun("검증 실패: 기존 서식이 바뀌었습니다.")
    zo.close(), zn.close()

    def cells(path, data_only):
        wb = openpyxl.load_workbook(path, read_only=True, data_only=data_only)
        out = {}
        for name in wb.sheetnames:
            for i, row in enumerate(wb[name].iter_rows(values_only=True), start=1):
                for j, v in enumerate(row, start=1):
                    if v is not None:
                        out[(name, i, j)] = (type(v).__name__, getattr(v, "text", v))
        wb.close()
        return out

    allowed = {(SHEET, r, c) for r in changes for c in (1, 2)}
    for data_only in (False, True):
        a, b = cells(src, data_only), cells(dst, data_only)
        bad = [k for k in set(a) | set(b) if a.get(k) != b.get(k) and k not in allowed]
        if bad:
            raise StopRun(f"검증 실패: 바꾸지 않아야 할 셀 {len(bad)}개가 달라졌습니다(예: {sorted(bad)[:3]}).")
    wb = openpyxl.load_workbook(dst, read_only=True, data_only=True)
    ws = wb[SHEET]
    for r, (a_val, b_val) in changes.items():
        got = [c.value for c in next(ws.iter_rows(min_row=r, max_row=r, max_col=2))]
        ga = got[0].date() if isinstance(got[0], datetime) else got[0]
        if ga != a_val or got[1] != b_val:
            raise StopRun(f"검증 실패: {r}행 값이 기대와 다릅니다({got} ≠ {a_val}, {b_val}).")
    if HIGHLIGHT:
        sh = zipfile.ZipFile(dst).read(part).decode("utf-8")
        xfs = _xf_items(zipfile.ZipFile(dst).read("xl/styles.xml").decode("utf-8"))[1]
        for r in changes:
            sid = int(re.search(r'<c r="A%d"[^>]*?\ss="(\d+)"' % r, sh).group(1))
            fid = int(re.search(r'fillId="(\d+)"', xfs[sid]).group(1))
            fills = re.findall(r'<fill>.*?</fill>|<fill/>', re.search(r'<fills\b.*?</fills>',
                               zipfile.ZipFile(dst).read("xl/styles.xml").decode("utf-8"), re.S).group(0), re.S)
            if HIGHLIGHT_RGB not in fills[fid]:
                raise StopRun(f"검증 실패: A{r} 노란색 음영이 적용되지 않았습니다.")
    wb.close()


# ───────────────────────── 실행 ─────────────────────────
def fmt(d):
    return d.strftime("%m/%d(%a)").replace("Mon", "월").replace("Tue", "화").replace("Wed", "수") \
        .replace("Thu", "목").replace("Fri", "금").replace("Sat", "토").replace("Sun", "일") if isinstance(d, date) else str(d)


def main(argv=None):
    ap = argparse.ArgumentParser(description="물류센터·이송일자 자동 배정")
    ap.add_argument("--dry-run", action="store_true", help="미리보기만 하고 파일은 바꾸지 않음")
    ap.add_argument("--folder", help="SCM 폴더(기본: 바탕화면\\컨테이너 이송)")
    ap.add_argument("--today", help="배정 기준일 YYYY-MM-DD(기본: 오늘)")
    args = ap.parse_args(argv)
    today = date.fromisoformat(args.today) if args.today else date.today()
    folder = None
    try:
        folder = find_folder(args.folder)
        log(f"=== 물류센터 배정 ({ta.RULE_YEAR}년 입고 기준) | 기준일 {today} | {'미리보기' if args.dry_run else '실제 반영'} ===")
        log(f"화성 전용 모델 {len(ta.HWASEONG_MODELS)}개, 광주 전용 모델 {len(ta.GWANGJU_MODELS)}개")
        if not any(h.year == today.year + (1 if today.month == 12 else 0) for h in ta.HOLIDAYS):
            log("[주의] 다음 해 공휴일이 transfer_allocator.py의 HOLIDAYS에 없습니다. 공휴일을 추가하세요.")
        scm = find_scm(folder)
        log(f"대상 파일: {scm.name}")

        with FileLock(folder / LOCK_NAME):
            rows, filled = read_rows(scm)
            if filled:
                log("[안내] 수식 계산값이 비어 있어 신고 계획·수입요건에서 직접 구한 값: "
                    + ", ".join(f"{k} {v}칸" for k, v in filled.items()))
            todo, res, changes, skipped, by_key = allocate(rows, today)
            for row, k, a, b in skipped:
                log(f"[그대로 둠] {row}행 {k[0]} {k[1]}: 이송일자={a}, 물류센터={b}")
            if not changes:
                log("배정할 '미정' 행이 없습니다. 파일을 바꾸지 않았습니다.")
                return 0

            log(f"\n배정 결과: 컨테이너 {len(todo)}개, 행 {len(changes)}개")
            log(f"{'행':>6}  {'B/L':<15} {'컨테이너':<13} 유형  ETA      → 이송일      센터        사유")
            report = []
            for c in sorted(todo, key=lambda c: (str(res[c.key].transfer_date), c.key[0])):
                r = res[c.key]
                first_row = by_key[c.key][0]["_row"]
                flag = " [마감초과]" if r.late else ""
                log(f"{first_row:>6}  {str(c.key[0]):<15} {str(c.key[1]):<13} {str(c.ctype or ''):<4} "
                    f"{fmt(c.eta):<9}→ {fmt(r.transfer_date):<11} {r.center:<10} {r.reason}{flag}")
                report.append([first_row, c.key[0], c.key[1], c.counts, c.ctype, c.eta, c.deadline,
                               r.transfer_date, r.center, r.reason, "Y" if r.late else ""])
            summary = defaultdict(int)
            for c in todo:
                summary[(res[c.key].transfer_date, res[c.key].center)] += c.counts
            log("\n날짜·센터별 대수: " + ", ".join(f"{fmt(d)} {cen} {n}대" for (d, cen), n in sorted(summary.items(), key=lambda x: str(x[0]))))

            (folder / LOG_DIR).mkdir(exist_ok=True)
            rpt = folder / LOG_DIR / f"배정결과_{datetime.now():%Y%m%d_%H%M%S}.csv"
            with open(rpt, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["행", "B/L", "컨테이너", "대수", "유형", "ETA", "이송마감일", "이송일자", "물류센터", "사유", "마감초과"])
                w.writerows(report)
            log(f"결과표: {rpt}")

            if args.dry_run:
                log("\n[미리보기] 파일은 바꾸지 않았습니다. 실제 반영하려면 --dry-run 없이 실행하세요.")
                return 0

            bdir = folder / BACKUP_DIR
            bdir.mkdir(exist_ok=True)
            backup = bdir / f"{scm.stem}_{datetime.now():%Y%m%d_%H%M%S}{scm.suffix}"
            shutil.copy2(scm, backup)
            log(f"\n백업: {backup}")
            tmp = folder / f"~tmp_{scm.name}"
            try:
                part = patch_workbook(scm, tmp, changes)
                verify(scm, tmp, part, changes)
                find_scm(folder)                    # 그사이 사용자가 열지 않았는지 다시 확인
                os.replace(tmp, scm)
            finally:
                if tmp.exists():
                    tmp.unlink()
            log(f"저장 완료: '{SHEET}' 시트 A·B열 {len(changes)}행만 바뀌었습니다(검증 통과)."
                + (" 이송일자에 노란색 음영을 넣었습니다." if HIGHLIGHT else ""))
        return 0
    except StopRun as e:
        log(f"[중단] {e}")
        return 2
    except Exception as e:                          # 예상 못 한 오류: 원본은 그대로
        log(f"[오류] {type(e).__name__}: {e}")
        log("원본 파일은 바뀌지 않았습니다.")
        return 1
    finally:
        if folder:
            log.save(folder)


if __name__ == "__main__":
    code = main()
    if os.name == "nt" and sys.stdin.isatty():
        input("\n엔터를 누르면 창이 닫힙니다...")
    sys.exit(code)
