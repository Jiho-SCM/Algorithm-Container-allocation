# %% [markdown]
# # 08. 백테스트 — 알고리즘을 과거 실적에 돌려 보면 얼마나 맞나?
#
# **질문** 2027년 입고 기준으로 만든 알고리즘을 2025·2026년 실적에 돌리면, 실제 담당자의 배정과 얼마나 같을까요?
# 한 해 데이터로 만든 설정이 다른 해에도 통할까요?
#
# **방법**
# - 각 연도의 모든 컨테이너를 '미정'으로 보고 `transfer_allocator`로 배정한 뒤 실제와 비교합니다.
#   - 광주공장은 이송일을 사람이 정하는 대상이라 채점에서 뺍니다.
# - 지표: 센터 일치율, 화성 판정 정확도, 이송일 일치(정확히 / ±1 / ±2영업일), 이송마감일 초과 대수
# - 연도 간 검증: **2025년 데이터만으로** CAPA·화성 모델을 다시 뽑아 2026년에 적용하고, 2년 합산 설정과 비교합니다.
#
# > 실제 배정에는 담당자의 판단(재고, 일용직 수급, 폭염 등)이 들어 있습니다. 그래서 일치율 100%가 목표는 아닙니다.
# > 목표는 **설명할 수 있는 규칙으로 실제와 비슷한 초안을 만들고, 마감 초과는 줄이는 것**입니다.

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
setup_plot()
rows = {y: load_rows(y) for y in (2025, 2026)}
bt = {y: backtest(rows[y]) for y in (2025, 2026)}

def metrics(b):
    f = compare_scope(b)
    hw_a, hw_r = f.alg_center.eq("화성(청원리)"), f.act_center.eq("화성(청원리)")
    return {"비교 대수": len(f), "센터 일치(%)": f.alg_center.eq(f.act_center).mean() * 100,
            "화성 판정(%)": (hw_a == hw_r).mean() * 100,
            "이송일 정확히(%)": f["diff"].eq(0).mean() * 100, "±1영업일(%)": f["diff"].abs().le(1).mean() * 100,
            "±2영업일(%)": f["diff"].abs().le(2).mean() * 100,
            "마감 초과 알고리즘(대)": int(f.alg_late.sum()), "마감 초과 실제(대)": int(f.act_late.sum())}

summary = pd.DataFrame({y: metrics(bt[y]) for y in (2025, 2026)}).T.round(1)
summary

# %% [markdown]
# ## 8-1. 센터는 얼마나 맞나? (2026년 혼동행렬)

# %%
f = compare_scope(bt[2026])
order = ["신규통합", "옥천센터", "화성(청원리)"]
cm = pd.crosstab(f.act_center, f.alg_center).reindex(index=order, columns=order, fill_value=0)
share = cm.div(cm.sum(axis=1), axis=0) * 100
fig, ax = plt.subplots(figsize=(5.6, 4.2))
ax.imshow(share.values, cmap="Blues", vmin=0, vmax=100)
for i in range(3):
    for j in range(3):
        ax.text(j, i, f"{cm.values[i, j]:,}\n({share.values[i, j]:.0f}%)", ha="center", va="center",
                color="white" if share.values[i, j] > 55 else "#1a1a1a", fontsize=9)
ax.set_xticks(range(3), [f"알고리즘\n{c}" for c in order]); ax.set_yticks(range(3), [f"실제 {c}" for c in order])
ax.grid(False); ax.set_title("2026년: 실제 센터별로 알고리즘은 어디에 배정했나?")
save(fig, "08_center_confusion")
cm

# %% [markdown]
# ## 8-2. 날짜는 얼마나 맞나?

# %%
fig, ax = plt.subplots(figsize=(8, 3.6))
bins = np.arange(-6.5, 7.5, 1)
for y, ls in ((2025, "--"), (2026, "-")):
    dd = compare_scope(bt[y])["diff"].clip(-6, 6)
    ax.hist(dd, bins=bins, histtype="step", lw=2, ls=ls, color=YEAR_COLORS[y], density=True, label=f"{y}년")
ax.axvspan(-2.5, 2.5, color="#fff3d6", zorder=0, label="±2영업일")
ax.set_xticks(range(-6, 7)); ax.set_xlabel("알고리즘 이송일 − 실제 이송일 (영업일, 음수 = 알고리즘이 빠름)")
ax.set_ylabel("비율"); ax.set_title("알고리즘 날짜는 실제보다 빠른가, 늦은가?")
ax.legend(frameon=False)
save(fig, "08_date_diff")
pd.DataFrame({y: compare_scope(bt[y])["diff"].describe()[["mean", "50%"]] for y in (2025, 2026)}).round(2)

# %% [markdown]
# ## 8-3. 마감 초과는 줄었나? (월별)

# %%
fig, axes = plt.subplots(1, 2, figsize=(12, 3.6))
for ax, y in zip(axes, (2025, 2026)):
    f = compare_scope(bt[y]).copy()
    f["m_act"] = pd.to_datetime(f.act_date).dt.month
    f["m_alg"] = pd.to_datetime(f.alg_date).dt.month
    a = f[f.act_late].groupby("m_act").counts.sum().reindex(range(1, 13), fill_value=0)
    g = f[f.alg_late].groupby("m_alg").counts.sum().reindex(range(1, 13), fill_value=0)
    x = np.arange(1, 13)
    ax.bar(x - 0.2, a, 0.4, color="#b3b3b3", label=f"실제 {a.sum()}대")
    ax.bar(x + 0.2, g, 0.4, color="#257de0", label=f"알고리즘 {g.sum()}대")
    ax.set_xticks(x, [str(i) for i in x]); ax.set_xlabel("월"); ax.set_ylabel("마감 초과(대)")
    ax.set_title(f"{y}년: 이송마감일을 넘긴 컨테이너")
    ax.legend(frameon=False)
save(fig, "08_late_by_month")

# %% [markdown]
# ## 8-4. 연도 간 검증 — 2025년만으로 만든 설정이 2026년에도 통할까?
# 하루 CAPA(평균·90%), P+Bulk 합계, 화성 전용 모델을 **2025년 데이터만으로** 다시 뽑아 2026년에 적용합니다.
# Bulk 4~5대, 이송 가능일 같은 업무 규칙은 그대로 둡니다.

# %%
import copy

def derive_from(year):
    c = fcl(containers(rows[year]))
    c = c[c.center.isin(CENTERS[:3])]
    c["season"] = np.where(c.peak, "성수기", "비수기")
    day = c.groupby(["date", "center", "typ", "season"]).counts.sum().reset_index()
    mix = c.groupby(["date", "center", "season", "typ"]).counts.sum().unstack(fill_value=0)
    mix = mix[(mix.get("P", 0) > 0) & (mix.get("Bulk", 0) > 0)]
    mix["tot"] = mix.P + mix.Bulk
    capa, cmax = copy.deepcopy(ta.CAPA), copy.deepcopy(ta.CAPA_MAX)
    for season in ("비수기", "성수기"):
        for cen in CENTERS[:3]:
            p = day[(day.center == cen) & (day.typ == "P") & (day.season == season)].counts
            t = mix.xs((cen, season), level=("center", "season")).tot if (cen, season) in mix.index.droplevel(0).unique() else pd.Series(dtype=float)
            if len(p) >= 5:
                pm, p90 = int(round(p.mean())), int(round(p.quantile(0.9)))
                tm = max(int(round(t.mean())), pm) if len(t) >= 3 else capa[season][cen][2]
                t90 = max(int(round(t.quantile(0.9))), p90) if len(t) >= 3 else cmax[season][cen][2]
                capa[season][cen] = (pm, ta.BULK_MAX, tm)
                cmax[season][cen] = (p90, ta.BULK_MAX, t90)
    r = rows[year][rows[year]["물류센터"].isin(CENTERS)]
    mc = pd.crosstab(r["Item-Number"], r["물류센터"])
    hw = set(mc.index[(mc.get("화성(청원리)", 0) / mc.sum(axis=1)) >= 0.8])
    return capa, cmax, hw

saved = (ta.CAPA, ta.CAPA_MAX, ta.HWASEONG_MODELS)
try:
    ta.CAPA, ta.CAPA_MAX, ta.HWASEONG_MODELS = derive_from(2025)
    print(f"2025년만으로 뽑은 화성 모델 {len(ta.HWASEONG_MODELS)}개 (2년 합산 {len(saved[2])}개)")
    oos = metrics(backtest(rows[2026]))
finally:
    ta.CAPA, ta.CAPA_MAX, ta.HWASEONG_MODELS = saved
cross = pd.DataFrame({"2년 합산 설정 → 2026": metrics(bt[2026]), "2025년만으로 만든 설정 → 2026": oos}).T.round(1)
cross

# %% [markdown]
# ## 8-5. 규칙을 고칠 때마다 얼마나 나아졌나? (개발 기록)
# 아래 수치는 2026-12-14 개발하면서 단계마다 2026년 실적에 돌려 기록한 값입니다(이전 버전 코드는 저장소에 넣지 않음).
# 마지막 단계는 이 저장소의 현재 코드 결과입니다(위 8-0 표).

# %%
steps = pd.DataFrame([
    ("1차: 2026 데이터로 CAPA", 59.1, 29),
    ("2025 데이터 추가", 59.6, 33),
    ("Bulk 하루 4~5대", 59.9, 70),
    ("Bulk 6대 → 3+3 나눠 입고", 59.3, 56),
    ("P+Bulk 섞인 날 합계 CAPA", 59.6, 35),
    ("옥천=벤더 C, 실내외 세트(B/L)", 65.2, 84),
    ("실내외 세트(PO 기준)", 61.8, 82),
    ("온라인 채널 규칙", 64.3, 75),
    ("이송가능일 = 수입신고 다음 영업일", round(summary.loc[2026, "센터 일치(%)"], 1), int(summary.loc[2026, "마감 초과 알고리즘(대)"])),
], columns=["단계", "센터 일치(%)", "마감 초과(대)"])
fig, axes = plt.subplots(1, 2, figsize=(13, 4))
x = np.arange(len(steps))
axes[0].plot(x, steps["센터 일치(%)"], marker="o", lw=2, color="#257de0")
for i, v in enumerate(steps["센터 일치(%)"]):
    axes[0].text(i, v + 0.3, f"{v:.1f}", ha="center", fontsize=8)
axes[0].set_ylim(55, 68); axes[0].set_ylabel("2026년 센터 일치(%)")
axes[0].set_title("규칙을 고칠수록 실제 배정과 가까워졌나?")
axes[1].bar(x, steps["마감 초과(대)"], color="#257de0")
axes[1].axhline(int(summary.loc[2026, "마감 초과 실제(대)"]) / 5, color="#444", ls="--", lw=1)
axes[1].text(len(steps) - 1, int(summary.loc[2026, "마감 초과 실제(대)"]) / 5 + 2,
             f"실제 {int(summary.loc[2026, '마감 초과 실제(대)'])}대의 1/5", ha="right", fontsize=8)
axes[1].set_ylabel("2026년 마감 초과(대)"); axes[1].set_title("마감 초과는 실제보다 얼마나 적은가?")
for ax in axes:
    ax.set_xticks(x, [f"{i + 1}" for i in x]); ax.set_xlabel("개선 단계(아래 표)")
save(fig, "08_improvement_steps")
steps.index = steps.index + 1
steps

# %% [markdown]
# **결과 해석**
# - **날짜:** 실제와 ±2영업일 안에 맞는 비율은 2025년 83.9%, 2026년 79.2%입니다.
#   - 평균 차이는 2025년 +0.22영업일(알고리즘이 조금 늦음), 2026년 −0.35영업일(조금 빠름)입니다. 두 해 모두 가운데값(중앙값)은 0일입니다.
# - **마감 초과:**
#   - 2026년은 알고리즘 87대로 실제(495대)보다 크게 적습니다.
#   - 2025년은 알고리즘 279대로 실제(217대)보다 많습니다. 대부분 물량이 몰린 6월이며(07 노트북의 '몇 주 이어진 고물량'과 같은 시기), Bulk 하루 5대 상한과 금·토 ETA의 수입신고 규칙을 지키면서 생긴 결과입니다. 실제 운영은 이때 Bulk를 하루 10대 넘게 받았습니다.
# - **센터:** 화성 판정은 97~99% 맞습니다. 가장 어려운 것은 신규통합·옥천 구분입니다. 혼동행렬에서 실제 옥천 964대 중 439대만 옥천으로 배정했습니다(04 노트북: 데이터 밖의 재고 판단).
# - **연도 간 검증:** 2025년 데이터만으로 만든 설정을 2026년에 적용했습니다.
#   - 2년 합산 설정보다 센터 일치 −2.5%p, ±2영업일 −1.0%p, 마감 초과 +44대로 조금 나쁩니다.
#   - 2025년 목록에는 2026년 신모델이 없어 화성 판정이 떨어진 것이 주된 이유입니다(모델 28개 vs 51개).
#   - 그래도 실제(495대)보다 마감 초과가 훨씬 적어서, 규칙 자체는 다른 해에도 통한다고 봤습니다. 다만 **화성 모델 목록과 CAPA는 해마다 갱신**해야 한다는 근거입니다.
# - **개선 과정:** 모든 단계가 지표를 올린 것은 아닙니다.
#   - 'Bulk 4~5대'와 'PO 세트'는 일치율이나 마감 초과를 나쁘게 했지만, 실제 업무 규칙(일용직 수급, 실내기·실외기 세트 출고)이라 채택했습니다.
#   - 이 저장소가 보여 주려는 것은 높은 일치율 자체가 아닙니다. **데이터로 확인하고 담당자와 합의한 규칙을 하나씩 쌓은 과정**입니다.
