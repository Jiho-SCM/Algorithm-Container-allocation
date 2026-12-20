# %% [markdown]
# # 02. 탐색적 분석(EDA) — 2년치 입고 실적은 어떤 모양인가
#
# 알고리즘에 넣을 규칙을 찾기 전에, 데이터를 여러 방향에서 봅니다.
#
# | 질문 | 그래프 |
# |---|---|
# | 언제 바쁜가? | 월별 물량 2025 vs 2026 |
# | 어느 센터가 무엇을 받나? | 센터 × P/Bulk 열지도 |
# | 요일 차이가 있나? | 요일별 물량 |
# | 센터는 하루 몇 대를 받나? | 센터별 하루 입고 대수 분포 |

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
setup_plot()
cont = {y: containers(load_rows(y)) for y in (2025, 2026)}
both = pd.concat([fcl(cont[y]) for y in (2025, 2026)], ignore_index=True)
print(f"분석 대상 컨테이너: {len(both):,}대 (2025 {len(fcl(cont[2025])):,} / 2026 {len(fcl(cont[2026])):,})")

# %% [markdown]
# ## 2-1. 월별 물량 — 성수기는 언제인가?

# %%
m = both.pivot_table(index="month", columns="year", values="counts", aggfunc="sum").reindex(range(1, 13)).fillna(0)
fig, ax = plt.subplots(figsize=(8, 3.6))
ax.axvspan(3.5, 7.5, color="#fff3d6", zorder=0, label="성수기 정의(4~7월)")
for y in (2025, 2026):
    ax.plot(m.index, m[y], marker="o", lw=2, color=YEAR_COLORS[y], label=f"{y}년", ls="-" if y == 2026 else "--")
ax.set_xticks(range(1, 13), [f"{i}월" for i in range(1, 13)])
ax.set_ylabel("컨테이너(대)")
ax.set_title("월별 입고 물량 — 언제 바쁜가?")
ax.legend(frameon=False, ncol=3)
save(fig, "02_monthly_volume")
m.T

# %% [markdown]
# - 2025년은 5~8월, 2026년은 3~6월이 가장 많았습니다. 두 해가 겹치는 **4~7월을 성수기**로 정했습니다(담당자 확인).
# - 성수기를 4~8월로 넓히는 안도 시험했지만, 2026년 결과가 나빠져 4~7월로 두었습니다.

# %% [markdown]
# ## 2-2. 센터 × 컨테이너 유형

# %%
ct = pd.crosstab([both.year, both.center], both.typ).reindex(columns=["P", "Bulk"]).fillna(0).astype(int)
ct = ct.loc[[(y, c) for y in (2025, 2026) for c in CENTERS if (y, c) in ct.index]]
fig, ax = plt.subplots(figsize=(5.2, 4.2))
im = ax.imshow(ct.values, cmap="Blues", aspect="auto")
ax.set_xticks([0, 1], ["P(팔레트)", "Bulk(무팔레트)"])
ax.set_yticks(range(len(ct)), [f"{y} {c}" for y, c in ct.index])
for i in range(ct.shape[0]):
    for j in range(ct.shape[1]):
        v = ct.values[i, j]
        ax.text(j, i, f"{v:,}", ha="center", va="center", color="white" if v > ct.values.max() * 0.5 else "#1a1a1a", fontsize=9)
ax.grid(False)
ax.set_title("센터별로 어떤 유형을 받았나?")
save(fig, "02_center_type_heatmap")
ct

# %% [markdown]
# - **B센터의 Bulk**: 2026년 0대, 2025년 90대였습니다. 담당자 설명은 "B센터도 Bulk를 받을 수 있지만 운송비 때문에 A센터에서 처리했다"였습니다. 그래서 규칙은 "A센터 먼저, 부족하면 B센터"으로 정했습니다.
# - C센터·D공장은 물량이 적고 특정 벤더·모델에 몰려 있습니다. 그래서 "전용 모델 목록" 규칙을 두었습니다(03 노트북).

# %% [markdown]
# ## 2-3. 요일별 물량

# %%
dow = both.groupby([both.date.dt.dayofweek, "year"]).counts.sum().unstack().reindex(range(5))
fig, ax = plt.subplots(figsize=(6.5, 3.2))
w = 0.38
for i, y in enumerate((2025, 2026)):
    b = ax.bar(np.arange(5) + (i - 0.5) * w, dow[y], w * 0.95, color=YEAR_COLORS[y], label=f"{y}년")
ax.set_xticks(range(5), ["월", "화", "수", "목", "금"])
ax.set_ylabel("컨테이너(대)")
ax.set_title("요일별 입고 — 주말 입고가 있나?")
ax.legend(frameon=False)
save(fig, "02_weekday")
print("주말 입고:", int(both.date.dt.dayofweek.ge(5).sum()), "대")

# %% [markdown]
# - 주말 입고는 7,748대 중 21대(0.3%)뿐입니다. 2025년 7~8월 성수기의 토요일 몇 번이고, 2026년은 0대입니다. 그래서 알고리즘은 주말·공휴일을 건너뜁니다(`HOLIDAYS`).
# - 금요일 물량이 가장 적습니다. 담당자 답변에 따라 요일별 상한은 두지 않았습니다.

# %% [markdown]
# ## 2-4. 센터별 하루 입고 대수 분포

# %%
d = both[both.center.isin(CENTERS[:3])].groupby(["date", "center", "typ"]).counts.sum().reset_index()
fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), sharey=True)
for ax, typ in zip(axes, ["P", "Bulk"]):
    data = [d[(d.center == c) & (d.typ == typ)].counts for c in CENTERS[:3]]
    bp = ax.boxplot(data, patch_artist=True, widths=0.55, medianprops=dict(color="#1a1a1a"))
    for patch, c in zip(bp["boxes"], CENTERS[:3]):
        patch.set_facecolor(CENTER_COLORS[c]); patch.set_alpha(0.75)
    ax.set_xticks([1, 2, 3], CENTERS[:3])
    ax.set_title(f"{typ}: 센터는 하루 몇 대를 받나?")
axes[0].set_ylabel("하루 입고 대수(그 유형을 받은 날)")
save(fig, "02_daily_per_center")
d.groupby(["center", "typ"]).counts.describe()[["count", "mean", "50%", "max"]].round(1)

# %% [markdown]
# **결과 → 알고리즘 반영**
# - A센터 P는 하루 평균 약 11대지만, 많은 날은 20대가 넘습니다. 담당자는 "CAPA는 반드시 지킬 상한이 아니다"라고 했습니다.
#   - 그래서 CAPA를 두 단계로 정했습니다: 평균값(보통 쓰는 CAPA)과 90번째 백분위(마감이 급할 때만 쓰는 최대 CAPA). 03 노트북에서 계산합니다.
# - Bulk가 하루 4~5대에 몰리는 이유는 담당자 인터뷰로 알았습니다. 일용직을 이틀 전에 구하기 때문입니다.
