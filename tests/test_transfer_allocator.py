from datetime import date
import transfer_allocator as ta
from transfer_allocator import Container, Allocator


def C(key, eta, typ="P", ft=7, ven="C", port="INCHEON", models=("AARB-0062VUSDO",), n=1):
    return Container(key=key, ctype=typ, eta=eta, free_time=ft, vendor=ven, port=port, models=list(models), counts=n)


def test_eta_plus_2_and_weekend():
    # ETA 2027-01-07(목) → +2 = 01-09(토) → 01-11(월)
    r = Allocator().allocate([C(("B1", "c1"), date(2027, 1, 7))])
    assert r[("B1", "c1")].transfer_date == date(2027, 1, 11)
    # ETA 2027-01-04(월) → 01-06(수)
    r = Allocator().allocate([C(("B1", "c1"), date(2027, 1, 4))])
    assert r[("B1", "c1")].transfer_date == date(2027, 1, 6)


def test_gwangju_undecided():
    cs = [C(("B", "1"), date(2027, 1, 4), port="KWANGYANG"),
          C(("B", "2"), date(2027, 1, 4), models=["서비스자재"]),
          C(("B", "3"), date(2027, 1, 4), models=["RUA-UP421F5K", "SAMPLE"])]
    r = Allocator().allocate(cs)
    for c in cs:
        assert r[c.key].center == "광주공장" and r[c.key].transfer_date == "미정"


def test_hwaseong_vendor_and_model_and_added_model():
    r = Allocator().allocate([C(("B", "1"), date(2027, 1, 4), ven="L"),
                              C(("B", "2"), date(2027, 1, 4), models=["AAMQ-1452XVSXO", "AARB-0062VUSDO"])])
    assert r[("B", "1")].center == "화성(청원리)" and r[("B", "2")].center == "화성(청원리)"
    ta.HWASEONG_MODELS.add("NEW-MODEL-1")
    try:
        r = Allocator().allocate([C(("B", "3"), date(2027, 1, 4), models=["NEW-MODEL-1"])])
        assert r[("B", "3")].center == "화성(청원리)"
    finally:
        ta.HWASEONG_MODELS.discard("NEW-MODEL-1")


def test_singyu_first_then_okcheon_same_day():
    # 비수기 신규통합 P 평균 10대 → 11번째부터 같은 날 옥천 (서로 다른 B/L이라 대량 분할 아님)
    cs = [C((f"B{i}", f"c{i}"), date(2027, 1, 4)) for i in range(15)]
    r = Allocator().allocate(cs)
    got = [(v.transfer_date, v.center) for v in r.values()]
    assert got.count((date(2027, 1, 6), "신규통합")) == 10
    assert got.count((date(2027, 1, 6), "옥천센터")) == 5


def test_bulk_9_singyu5_okcheon4():
    cs = [C((f"B{i}", f"c{i}"), date(2027, 1, 4), typ="Bulk") for i in range(9)]
    r = Allocator().allocate(cs)
    got = [(v.transfer_date, v.center) for v in r.values()]
    assert got.count((date(2027, 1, 6), "신규통합")) == 5
    assert got.count((date(2027, 1, 6), "옥천센터")) == 4


def test_bulk_waits_until_4():
    # 1/6 가능 3대 + 1/7 가능 1대 → 1/7에 4대 함께 (마감 여유 있음)
    cs = [C((f"B{i}", f"c{i}"), date(2027, 1, 4), typ="Bulk", ft=10) for i in range(3)]
    cs.append(C(("B9", "c9"), date(2027, 1, 5), typ="Bulk", ft=10))
    r = Allocator().allocate(cs)
    assert {v.transfer_date for v in r.values()} == {date(2027, 1, 7)}
    assert all(v.center == "신규통합" for v in r.values())


def _days(r):
    from collections import Counter
    return Counter((v.transfer_date, v.center) for v in r.values())


def test_bulk_6_split_3_3_next_day():
    # MBKKS2608030 사례: 6대 → 9/3(목) 3대, 9/4(금) 3대 (신규통합)
    cs = [C(("MBKKS2608030", f"c{i}"), date(2026, 9, 1), typ="Bulk", ven="T", ft=7) for i in range(6)]
    r = Allocator().allocate(cs)
    assert _days(r) == {(date(2026, 9, 3), "신규통합"): 3, (date(2026, 9, 4), "신규통합"): 3}


def test_bulk_6_split_before_chuseok():
    # MBKKS2609017 사례: 6대, ETA 9/18(금) → 신고 9/21(월) → 가능일 9/22(화), 마감 9/24(추석) → 9/22 3대, 9/23 3대
    cs = [C(("MBKKS2609017", f"c{i}"), date(2026, 9, 18), typ="Bulk", ven="T", ft=7) for i in range(6)]
    r = Allocator().allocate(cs)
    assert _days(r) == {(date(2026, 9, 22), "신규통합"): 3, (date(2026, 9, 23), "신규통합"): 3}


def test_bulk_split_sizes():
    for n, want in ((7, [4, 3]), (8, [4, 4]), (11, [4, 4, 3]), (10, [5, 5])):
        cs = [C(("BL", f"c{i}"), date(2027, 1, 4), typ="Bulk", ft=20) for i in range(n)]
        got = sorted(_days(Allocator().allocate(cs)).values(), reverse=True)
        assert got == want, (n, got)


def test_bulk_single_leftover_on_last_workday_before_holiday_deadline():
    # 1대, 마감이 휴일(2026-09-24 추석)이면 마감 전 마지막 영업일 9/23에 배정 (마감 넘기지 않음)
    r = Allocator().allocate([C(("B", "1"), date(2026, 9, 18), typ="Bulk", ft=7)])
    assert r[("B", "1")].transfer_date == date(2026, 9, 23) and not r[("B", "1")].late


def test_bulk_without_deadline_exception_stays_undecided():
    ta.BULK_SMALL_AT_DEADLINE = False
    try:
        r = Allocator().allocate([C(("B", "1"), date(2027, 1, 4), typ="Bulk")])
        assert r[("B", "1")].transfer_date == "미정"
    finally:
        ta.BULK_SMALL_AT_DEADLINE = True


def test_bulk_tops_up_existing_day_without_min():
    a = Allocator()
    a.book_existing(date(2027, 1, 6), "신규통합", "Bulk", 3)
    r = a.allocate([C(("B", "1"), date(2027, 1, 4), typ="Bulk")])
    assert r[("B", "1")].transfer_date == date(2027, 1, 6) and r[("B", "1")].center == "신규통합"


def test_bulk_notice_two_days():
    # 오늘 1/5 → Bulk는 1/7부터. 가능일 1/6이어도 1/7에 배정
    cs = [C((f"B{i}", f"c{i}"), date(2027, 1, 4), typ="Bulk") for i in range(4)]
    r = Allocator().allocate(cs, today=date(2027, 1, 5))
    assert {v.transfer_date for v in r.values()} == {date(2027, 1, 7)}


def test_bulk_hwaseong_separate():
    cs = [C((f"H{i}", f"h{i}"), date(2027, 1, 4), typ="Bulk", ven="L") for i in range(4)]
    cs += [C((f"G{i}", f"g{i}"), date(2027, 1, 4), typ="Bulk") for i in range(4)]
    r = Allocator().allocate(cs)
    assert all(r[(f"H{i}", f"h{i}")].center == "화성(청원리)" for i in range(4))
    assert all(r[(f"G{i}", f"g{i}")].center == "신규통합" for i in range(4))


def test_large_same_model_split():
    cs = [C(("BL", f"c{i}"), date(2027, 1, 4)) for i in range(10)]
    r = Allocator().allocate(cs)
    got = [v.center for v in r.values()]
    assert got.count("옥천센터") == 4 and got.count("신규통합") == 6


def test_deadline_order():
    # 마감 빠른 컨테이너가 먼저 자리를 받는다
    late_dl = [C((f"L{i}", f"l{i}"), date(2027, 1, 4), ft=30) for i in range(11)]
    early = C(("E", "e"), date(2027, 1, 4), ft=3)
    a = Allocator()
    r = a.allocate(late_dl + [early])
    assert r[("E", "e")].center == "신규통합" and r[("E", "e")].transfer_date == date(2027, 1, 6)


def test_existing_booking_counts():
    a = Allocator()
    a.book_existing(date(2027, 1, 6), "신규통합", "P", 10)
    r = a.allocate([C(("B", "1"), date(2027, 1, 4))])
    assert r[("B", "1")].center == "옥천센터"


def test_overflow_uses_max_then_earliest_even_if_late():
    a = Allocator()
    # 마감(01-06) 하루뿐. 평균 CAPA를 미리 다 채워 둠 → 최대 CAPA로 같은 날 배정
    a.book_existing(date(2027, 1, 6), "신규통합", "P", 10)
    a.book_existing(date(2027, 1, 6), "옥천센터", "P", 7)
    r = a.allocate([C(("B", "1"), date(2027, 1, 4), ft=3)])
    assert r[("B", "1")].transfer_date == date(2027, 1, 6) and not r[("B", "1")].late
    # 최대 CAPA까지 차 있으면 마감을 넘겨 가장 빠른 날
    a.book_existing(date(2027, 1, 6), "신규통합", "P", 6)
    a.book_existing(date(2027, 1, 6), "옥천센터", "P", 3)
    r = a.allocate([C(("B", "2"), date(2027, 1, 4), ft=3)])
    assert r[("B", "2")].transfer_date == date(2027, 1, 7) and r[("B", "2")].late


def test_split_bl_counts_once():
    rows = [
        {"B/L-No": "X-A", "Container-No": "NSSU1", "Size": "40HQ", "Item-Number": "AARB-0062VUSDO", "ETA": date(2027, 1, 4), "벌크": "P", "Ven.": "C", "하역항": "INCHEON", "F/T": 7},
        {"B/L-No": "X-B", "Container-No": "NSSU1", "Size": None, "Item-Number": "AARB-0061VUSDO", "ETA": date(2027, 1, 4), "벌크": None, "Ven.": "C", "하역항": "INCHEON", "F/T": 7},
    ]
    cs = ta.containers_from_rows(rows)
    assert sorted(c.counts for c in cs) == [0, 1]
    assert all(c.ctype == "P" for c in cs)


def test_split_partner_follows():
    rows = [
        {"B/L-No": "X-A", "Container-No": "NSSU1", "Size": "40HQ", "Item-Number": "AARB-0062VUSDO", "ETA": date(2027, 1, 4), "벌크": "P", "Ven.": "C", "하역항": "INCHEON", "F/T": 7},
        {"B/L-No": "X-B", "Container-No": "NSSU1", "Size": None, "Item-Number": "AARB-0061VUSDO", "ETA": date(2027, 1, 4), "벌크": None, "Ven.": "C", "하역항": "INCHEON", "F/T": 7},
    ]
    r = Allocator().allocate(ta.containers_from_rows(rows))
    assert r[("X-A", "NSSU1")].transfer_date == r[("X-B", "NSSU1")].transfer_date == date(2027, 1, 6)


def test_bulk_many_split_across_centers_same_day():
    # 8대 이상(두 센터 모두 4대 이상 가능)이면 같은 날 신규통합·옥천센터로 나눔
    for n, want in ((8, {"신규통합": 4, "옥천센터": 4}), (10, {"신규통합": 5, "옥천센터": 5})):
        cs = [C(("BL", f"c{i}"), date(2026, 9, 1), typ="Bulk", ven="C", ft=10) for i in range(n)]
        got = _days(Allocator().allocate(cs))
        assert got == {(date(2026, 9, 3), k): v for k, v in want.items()}, (n, got)


def test_bulk_6_then_new_arrivals_join_second_day():
    # 6대(a날 3대) + 다음 날 2대 추가 → a+1날 3+2=5대
    cs = [C(("A", f"a{i}"), date(2026, 9, 1), typ="Bulk", ven="T", ft=10) for i in range(6)]
    cs += [C(("B", f"b{i}"), date(2026, 9, 2), typ="Bulk", ven="T", ft=10) for i in range(2)]
    got = _days(Allocator().allocate(cs))
    assert got == {(date(2026, 9, 3), "신규통합"): 3, (date(2026, 9, 4), "신규통합"): 5}


def test_mixed_day_total_cap():
    # 비수기 신규통합: Bulk 5대가 잡힌 날은 합계 13 → P는 8대까지, 9번째부터 옥천
    a = Allocator()
    a.book_existing(date(2027, 1, 6), "신규통합", "Bulk", 5)
    cs = [C((f"B{i}", f"c{i}"), date(2027, 1, 4)) for i in range(9)]
    got = _days(a.allocate(cs))
    assert got == {(date(2027, 1, 6), "신규통합"): 8, (date(2027, 1, 6), "옥천센터"): 1}


# ── 2026-12-14 11:13 답변 반영 ──

def test_okcheon_only_vendor_c_bulk():
    # 벤더 T Bulk 8대 → 옥천 불가 → 신규통합 4 + 다음 날 4
    cs = [C(("BL", f"c{i}"), date(2026, 9, 1), typ="Bulk", ven="T", ft=10) for i in range(8)]
    got = _days(Allocator().allocate(cs))
    assert got == {(date(2026, 9, 3), "신규통합"): 4, (date(2026, 9, 4), "신규통합"): 4}


def test_okcheon_only_vendor_c_p():
    # 벤더 A P 15대: 신규통합 평균 10대가 차도 옥천으로 가지 않고 신규통합 최대 CAPA(16) 안에서 처리
    cs = [C((f"B{i}", f"c{i}"), date(2027, 1, 4), ven="A") for i in range(15)]
    got = _days(Allocator().allocate(cs))
    assert all(cen == "신규통합" for (_, cen) in got)


def test_csv_plx_okcheon_only_when_deadline_at_risk():
    a = Allocator()
    a.book_existing(date(2027, 1, 6), "신규통합", "P", 10)      # 1/6 신규통합 평균 CAPA 다 참
    # 마감 여유(F/T 10 → 1/13): 신규통합 다음 날(1/7)
    r = a.allocate([C(("B", "1"), date(2027, 1, 4), models=["CSV-X1"], ft=10)])
    assert r[("B", "1")].transfer_date == date(2027, 1, 7) and r[("B", "1")].center == "신규통합"
    # 마감 1/6(F/T 3): 신규통합 평균 CAPA로 못 맞추니 옥천
    a2 = Allocator()
    a2.book_existing(date(2027, 1, 6), "신규통합", "P", 10)
    r = a2.allocate([C(("B", "2"), date(2027, 1, 4), models=["PLX-Y2"], ft=3)])
    assert r[("B", "2")].transfer_date == date(2027, 1, 6) and r[("B", "2")].center == "옥천센터"


def test_set_pairing_keeps_indoor_outdoor_same_center():
    # 같은 B/L: 실외기만 실린 컨테이너 6대 + 실내기만 실린 컨테이너 6대 (대량 분할 대상)
    cs = []
    for i in range(6):
        cs.append(Container(key=("SET1", f"o{i}"), ctype="P", eta=date(2027, 1, 4), free_time=7, vendor="C",
                            port="INCHEON", models=["AARP-0071VVSDO"], qty={"AARP-0071VVSDO": 224}))
        cs.append(Container(key=("SET1", f"i{i}"), ctype="P", eta=date(2027, 1, 4), free_time=7, vendor="C",
                            port="INCHEON", models=["DARP-0071GAWSDI"], qty={"DARP-0071GAWSDI": 224}))
    r = Allocator().allocate(cs)
    from collections import defaultdict
    q = defaultdict(float)
    for i in range(6):
        q[r[("SET1", f"o{i}")].center] += 224
        q[r[("SET1", f"i{i}")].center] -= 224
    assert all(v == 0 for v in q.values()), dict(q)          # 센터마다 실외기 = 실내기
    assert len(q) == 2                                         # 그래도 두 센터로 나뉨


def test_set_bundles_pair_by_3digit_key():
    a = Container(key=("B", "o"), ctype="P", eta=date(2027, 1, 4), free_time=7, vendor="C", port="INCHEON",
                  models=["AAMQ-0651XUSDO"], qty={"AAMQ-0651XUSDO": 320})
    b = Container(key=("B", "i"), ctype="P", eta=date(2027, 1, 4), free_time=7, vendor="C", port="INCHEON",
                  models=["DAMQ-0653DAWSDI"], qty={"DAMQ-0653DAWSDI": 320})
    both = Container(key=("B", "x"), ctype="P", eta=date(2027, 1, 4), free_time=7, vendor="C", port="INCHEON",
                     models=["AARB-0062VUSDO", "DARB-0062FAWSDI"], qty={"AARB-0062VUSDO": 48, "DARB-0062FAWSDI": 48})
    bd = ta.set_bundles([a, b, both])
    assert bd[("B", "o")] == bd[("B", "i")] and ("B", "x") not in bd


def test_hwaseong_models_file(tmp_path):
    f = tmp_path / "화성_전용모델.txt"
    f.write_text("# 화성 전용\nNEW-ONLY-1\n  NEW-ONLY-2  # 메모\n", encoding="utf-8")
    old = set(ta.HWASEONG_MODELS)
    try:
        got = ta.load_hwaseong_models(f)
        assert got == {"NEW-ONLY-1", "NEW-ONLY-2"}
        r = Allocator().allocate([C(("B", "1"), date(2027, 1, 4), models=["NEW-ONLY-2"])])
        assert r[("B", "1")].center == "화성(청원리)"
    finally:
        ta.HWASEONG_MODELS = old


# ── 2026-12-14 11:29 답변 반영 ──

def _pc(key, eta, model, qty, po):
    return Container(key=key, ctype="P", eta=eta, free_time=7, vendor="C", port="INCHEON",
                     models=[model], qty={model: qty}, po_qty={(po, model): qty})


def test_set_pairing_across_bls_by_po():
    # 실외기 B/L과 실내기 B/L이 다르지만 PO가 같으면 같은 센터
    o = _pc(("BL-OUT", "o1"), date(2027, 1, 4), "AAMQ-0651XUSDO", 320, "4600001")
    i = _pc(("BL-IN", "i1"), date(2027, 1, 11), "DAMQ-0653DAWSDI", 320, "4600001")
    other = _pc(("BL-X", "x1"), date(2027, 1, 11), "DAMQ-0653DAWSDI", 320, "4600009")   # PO 다름 → 짝 아님
    bd = ta.set_bundles([o, i, other])
    assert bd[("BL-OUT", "o1")] == bd[("BL-IN", "i1")] and ("BL-X", "x1") not in bd


def test_cross_bl_partner_follows_first_center():
    a = Allocator()
    a.book_existing(date(2027, 1, 13), "신규통합", "P", 10)   # 실내기 도착일 신규통합 평균 CAPA 다 참
    o = _pc(("BL-OUT", "o1"), date(2027, 1, 4), "AAMQ-0651XUSDO", 320, "4600001")
    i = _pc(("BL-IN", "i1"), date(2027, 1, 11), "DAMQ-0653DAWSDI", 320, "4600001")
    r = a.allocate([o, i])
    assert r[("BL-OUT", "o1")].center == "신규통합"
    # 실내기는 1/13 신규통합이 차 있어도 옥천이 아니라 짝을 따라 신규통합(최대 CAPA)
    assert r[("BL-IN", "i1")].center == "신규통합"


def test_known_partner_center_is_used():
    # 실외기는 이미 옥천으로 배정돼 있음 → 새로 들어온 실내기도 옥천
    o = _pc(("BL-OUT", "o1"), date(2027, 1, 4), "AAMQ-0651XUSDO", 320, "4600001")
    i = _pc(("BL-IN", "i1"), date(2027, 1, 11), "DAMQ-0653DAWSDI", 320, "4600001")
    r = Allocator().allocate([i], known=[(o, "옥천센터")])
    assert r[("BL-IN", "i1")].center == "옥천센터"


def test_gwangju_models_file(tmp_path):
    f = tmp_path / "광주_전용모델.txt"
    f.write_text("# 광주 전용\nDARB-0061GAWSDI\n", encoding="utf-8")
    try:
        ta.load_gwangju_models(f)
        r = Allocator().allocate([C(("B", "1"), date(2027, 1, 4), models=["DARB-0061GAWSDI", "AARB-0061WVSDO"])])
        assert r[("B", "1")].center == "광주공장" and r[("B", "1")].transfer_date == "미정"
    finally:
        ta.GWANGJU_MODELS = set()


def test_po_read_from_rows():
    rows = [
        {"B/L-No": "B1", "Container-No": "c1", "Size": "40HQ", "Item-Number": "AAMQ-0651XUSDO", "수량": 320, "PO#": 4600001,
         "ETA": date(2027, 1, 4), "벌크": "P", "Ven.": "C", "하역항": "INCHEON", "F/T": 7},
        {"B/L-No": "B2", "Container-No": "c2", "Size": "40HQ", "Item-Number": "DAMQ-0653DAWSDI", "수량": 320, "PO#": "4600001",
         "ETA": date(2027, 1, 6), "벌크": "P", "Ven.": "C", "하역항": "INCHEON", "F/T": 7},
    ]
    bd = ta.set_bundles(ta.containers_from_rows(rows))
    assert bd[("B1", "c1")] == bd[("B2", "c2")]


# ── 2026-12-14 11:42: 채널 '온라인'은 모두 신규통합 ──

def _ch(key, eta, ch, **kw):
    c = C(key, eta, **kw)
    c.channels = ch
    return c


def test_online_p_stays_singyu_even_when_full():
    cs = [_ch((f"B{i}", f"c{i}"), date(2027, 1, 4), ["온라인"]) for i in range(15)]
    got = _days(Allocator().allocate(cs))
    assert all(cen == "신규통합" for (_, cen) in got)


def test_online_priority_2027():
    # 온라인: ① 화성 전용 모델 → 화성 ② 그 외(벤더 L 포함) → 신규통합. 온라인이 아니면 기존 화성 규칙
    r = Allocator().allocate([
        _ch(("B", "1"), date(2027, 1, 4), ["온라인"], models=["AAMQ-1452XVSXO"]),        # 화성 전용 모델 → 화성
        _ch(("B", "2"), date(2027, 1, 4), ["온라인"], ven="L"),                           # 벤더 L이지만 목록 밖 → 신규통합
        _ch(("B", "3"), date(2027, 1, 4), ["공용", "온라인"]),                            # 채널 섞여도 → 신규통합
        _ch(("B", "4"), date(2027, 1, 4), ["공용"], ven="L"),                             # 온라인 아님 → 화성(벤더 L)
    ])
    assert r[("B", "1")].center == "화성(청원리)"
    assert r[("B", "2")].center == "신규통합" and r[("B", "3")].center == "신규통합"
    assert r[("B", "4")].center == "화성(청원리)"


def test_online_bulk_not_to_okcheon():
    cs = [_ch(("BL", f"c{i}"), date(2026, 9, 1), ["온라인"], typ="Bulk", ft=10) for i in range(8)]
    got = _days(Allocator().allocate(cs))
    assert got == {(date(2026, 9, 3), "신규통합"): 4, (date(2026, 9, 4), "신규통합"): 4}


def test_gwangju_still_first_over_online():
    r = Allocator().allocate([_ch(("B", "1"), date(2027, 1, 4), ["온라인"], port="KWANGYANG")])
    assert r[("B", "1")].center == "광주공장"


def test_channels_read_from_rows():
    rows = [
        {"B/L-No": "B1", "Container-No": "c1", "Size": "40HQ", "Item-Number": "AARB-0062VUSDO", "수량": 10, "채널": "공용",
         "ETA": date(2027, 1, 4), "벌크": "P", "Ven.": "C", "하역항": "INCHEON", "F/T": 7},
        {"B/L-No": "B1", "Container-No": "c1", "Size": None, "Item-Number": "DARB-0062FAWSDI", "수량": 10, "채널": "온라인 ",
         "ETA": date(2027, 1, 4), "벌크": None, "Ven.": "C", "하역항": "INCHEON", "F/T": 7},
    ]
    c = ta.containers_from_rows(rows)[0]
    assert c.channels == ["공용", "온라인"] and ta.fixed_center(c)[0] == "신규통합"



# ── 2026-12-14 13:03: 이송 가능일 = 수입신고(ETA 다음 영업일) 다음 영업일 ──

def test_earliest_transfer_by_weekday():
    # 2027-01-04(월)~01-10(일)
    want = {
        date(2027, 1, 4): date(2027, 1, 6),    # 월 → 신고 화 → 이송 수
        date(2027, 1, 5): date(2027, 1, 7),    # 화 → 수 → 목
        date(2027, 1, 6): date(2027, 1, 8),    # 수 → 목 → 금
        date(2027, 1, 7): date(2027, 1, 11),   # 목 → 신고 금 → 이송 월
        date(2027, 1, 8): date(2027, 1, 12),   # 금 → 신고 월 → 이송 화
        date(2027, 1, 9): date(2027, 1, 12),   # 토 → 신고 월 → 이송 화
        date(2027, 1, 10): date(2027, 1, 12),  # 일 → 신고 월 → 이송 화
    }
    for eta, exp in want.items():
        assert ta.earliest_transfer(eta) == exp, (eta, ta.earliest_transfer(eta))


def test_earliest_transfer_holiday():
    # ETA 2026-09-23(수) → 9/24·25 추석 → 신고 9/28(월) → 이송 9/29(화)
    assert ta.customs_date(date(2026, 9, 23)) == date(2026, 9, 28)
    assert ta.earliest_transfer(date(2026, 9, 23)) == date(2026, 9, 29)


def test_force_center_date_only():
    c = C(("B", "1"), date(2027, 1, 4))
    c.force_center = "옥천센터"
    r = Allocator().allocate([c])
    assert r[("B", "1")].center == "옥천센터" and r[("B", "1")].transfer_date == date(2027, 1, 6)


def test_model_file_cp949(tmp_path):
    f = tmp_path / "m.txt"
    f.write_bytes("# 메모\nAAA-1\n".encode("cp949"))
    assert ta._read_model_file(f) == {"AAA-1"}
