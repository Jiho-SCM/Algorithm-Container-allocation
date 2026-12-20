# %% [markdown]
# # 03. 파라미터 도출 — 데이터에서 알고리즘의 숫자를 뽑기
#
# 배정 알고리즘(`src/transfer_allocator.py`) 맨 위의 설정값은 손으로 정한 숫자가 아닙니다. 2년치 실적에서 아래 방법으로 뽑았습니다.
#
# | 설정 | 뽑은 방법 |
# |---|---|
# | `CAPA`(평균 CAPA) | 센터·유형별 **하루 입고 대수의 평균**(그 유형을 받은 날 기준) |
# | `CAPA_MAX`(최대 CAPA) | 같은 분포의 **90번째 백분위** — 마감이 급할 때만 사용 |
# | P+Bulk 합계 | **P와 Bulk가 같은 날 함께 들어온 날**의 합계 평균 |
# | `BULK_SPLIT_MIN`, `CENTER_B_SHARE` | 같은 B/L·모델 **묶음 크기별 B센터 비율**이 급증하는 지점 |
# | `BULK_MIN`, `BULK_MAX` | Bulk 하루 대수 분포 + 담당자 인터뷰(일용직) |
# | `C센터_전용모델.txt` | 모델별 **C센터 입고 비율 80% 이상** |

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
setup_plot()
cont = {y: containers(load_rows(y)) for y in (2025, 2026)}
both = pd.concat([fcl(cont[y]) for y in (2025, 2026)], ignore_index=True)
both["season"] = np.where(both.peak, "성수기", "비수기")

# %% [markdown]
# ## 3-1. 하루 CAPA — 평균과 90번째 백분위

# %%
x = both[both.center.isin(CENTERS[:3])]
d = x.groupby(["date", "center", "typ", "season"]).counts.sum().reset_index()
capa = d.groupby(["center", "season", "typ"]).counts.agg(평균="mean", p90=lambda s: s.quantile(0.9), 일수="size").round(1)
capa

# %%
fig, axes = plt.subplots(1, 2, figsize=(11, 3.8), sharey=True)
for ax, season in zip(axes, ["비수기", "성수기"]):
    s = d[(d.center == "A센터") & (d.typ == "P") & (d.season == season)].counts
    ax.hist(s, bins=range(0, 30), color=YEAR_COLORS[2026] if season == "비수기" else "#f47230", alpha=0.8, rwidth=0.9)
    mean, p90 = s.mean(), s.quantile(0.9)
    for v, name, ls in ((mean, "평균", "--"), (p90, "90%", ":")):
        ax.axvline(v, color="#444", ls=ls, lw=1.5)
        ax.text(v + 0.3, ax.get_ylim()[1] * 0.92, f"{name} {v:.1f}", fontsize=9)
    ax.set_title(f"A센터 P 하루 입고 — {season}")
    ax.set_xlabel("하루 입고 대수")
axes[0].set_ylabel("일수")
fig.suptitle("평소 CAPA는 평균, 최대 CAPA는 90번째 백분위로 정했다", y=1.03, fontsize=12, fontweight="bold")
save(fig, "03_capa_histogram")

# %% [markdown]
# **알고리즘 설정과 대조** — 실적에서 계산한 값과 `transfer_allocator.CAPA`를 나란히 봅니다(P 기준).

# %%
rows = []
for center in CENTERS[:3]:
    for season in ("비수기", "성수기"):
        p_mean = capa.loc[(center, season, "P"), "평균"] if (center, season, "P") in capa.index else np.nan
        p90 = capa.loc[(center, season, "P"), "p90"] if (center, season, "P") in capa.index else np.nan
        rows.append({"센터": center, "시즌": season, "실적 평균": p_mean, "설정 CAPA(P)": ta.CAPA[season][center][0],
                     "실적 90%": p90, "설정 최대(P)": ta.CAPA_MAX[season][center][0]})
pd.DataFrame(rows)

# %% [markdown]
# ## 3-2. P와 Bulk가 같은 날 섞이면 하루 몇 대까지?

# %%
t = x.groupby(["date", "center", "typ"]).counts.sum().unstack(fill_value=0)
t = t[(t.get("P", 0) > 0) & (t.get("Bulk", 0) > 0)].reset_index()
t["합계"] = t.P + t.Bulk
t["season"] = np.where(t.date.dt.month.isin(sorted(ta.PEAK_MONTHS)), "성수기", "비수기")
mixed = t.groupby(["center", "season"]).agg(섞인날=("합계", "size"), P평균=("P", "mean"), Bulk평균=("Bulk", "mean"),
                                             합계평균=("합계", "mean"), 합계90=("합계", lambda s: s.quantile(0.9))).round(1)
mixed

# %% [markdown]
# - A센터는 섞인 날이 많아 믿을 만합니다(비수기 합계 평균 약 13대, 성수기 약 18대 → 설정 13/18).
# - B센터·C센터는 섞인 날이 적어 참고값으로 썼습니다.

# %% [markdown]
# ## 3-3. '대량' 기준 — 같은 모델이 몇 대부터 B센터로 나뉘나?

# %%
p = both[(both.typ == "P") & both.center.isin(["A센터", "B센터"])]
g = p.groupby(["year", "B/L-No", "first_model"]).agg(n=("center", "size"), ok=("center", lambda s: (s == "B센터").sum()))
g["bin"] = pd.cut(g.n, [0, 2, 4, 5, 7, 10, 100], labels=["1~2", "3~4", "5", "6~7", "8~10", "11+"])
curve = g.groupby(["year", "bin"], observed=True).agg(묶음수=("n", "size"), B센터섞인비율=("ok", lambda s: (s > 0).mean() * 100),
                                                     B센터대수비율=("ok", "sum"))
curve["B센터대수비율"] = (curve["B센터대수비율"] / g.groupby(["year", "bin"], observed=True).n.sum() * 100)
curve = curve.round(1)
fig, ax = plt.subplots(figsize=(7, 3.6))
for y in (2025, 2026):
    s = curve.loc[y, "B센터섞인비율"]
    ax.plot(s.index.astype(str), s.values, marker="o" if y == 2026 else "D", lw=2, color=YEAR_COLORS[y],
            ls="-" if y == 2026 else "--", label=f"{y}년")
ax.axvline(2, color="#444", ls=":", lw=1.2)
ax.text(2.08, 8, "대량 기준 5대", fontsize=9)
ax.set_ylim(0, 100)
ax.set_xlabel("같은 B/L·같은 모델 P 묶음 크기(대)")
ax.set_ylabel("B센터이 섞인 묶음 비율(%)")
ax.set_title("같은 모델이 몇 대부터 B센터로 나뉘나?")
ax.legend(frameon=False)
save(fig, "03_bulk_lot_threshold")
curve

# %% [markdown]
# - 두 해 모두 **5대에서 B센터이 섞이는 비율이 크게 오릅니다**(26~38% → 47~60%). 그래서 `BULK_SPLIT_MIN = 5`로 정했습니다.
# - 대량일 때 B센터로 간 대수 비율(31~44%)을 보고 `CENTER_B_SHARE = 0.4`로 정했습니다.

# %% [markdown]
# ## 3-4. Bulk는 하루 몇 대씩 받나?

# %%
b = x[x.typ == "Bulk"].groupby(["date", "center"]).counts.sum()
dist = b.clip(upper=10).value_counts().sort_index()
fig, ax = plt.subplots(figsize=(7, 3.4))
colors = ["#f2a600" if i in (4, 5) else "#b3b3b3" for i in dist.index]
bars = ax.bar([str(i) if i < 10 else "10+" for i in dist.index], dist.values, color=colors)
ax.bar_label(bars, fontsize=8)
ax.set_xlabel("센터별 하루 Bulk 대수")
ax.set_ylabel("일수")
ax.set_title("Bulk는 하루 몇 대씩 받나? (노란색 = 4~5대)")
save(fig, "03_bulk_per_day")
print(f"4대 이상인 날 {(b >= 4).mean() * 100:.0f}%, 4~5대인 날 {b.between(4, 5).sum()}일 / 전체 {len(b)}일")

# %% [markdown]
# - 실적에서도 4~5대가 가장 많았습니다. 담당자 설명은 "Bulk는 외주 일용직이 하역하고 이틀 전에 사람을 구하므로 하루 4~5대가 적당하다"였습니다.
#   - 그래서 `BULK_MIN = 4`, `BULK_MAX = 5`, `BULK_NOTICE_DAYS = 2`로 정했습니다.
# - 6대 이상인 날은 현장 사정으로 넘긴 경우입니다. 이 예외는 07 노트북(DBSCAN)에서 다시 봅니다.

# %% [markdown]
# ## 3-5. C센터 전용 모델 — 모델별 C센터 비율

# %%
rows = pd.concat([load_rows(y) for y in (2025, 2026)], ignore_index=True)
rows = rows[rows["물류센터"].isin(CENTERS)]
mc = pd.crosstab(rows["Item-Number"], rows["물류센터"])
mc["n"] = mc.sum(axis=1)
mc["C센터비율"] = mc.get("C센터", 0) / mc.n * 100
fig, ax = plt.subplots(figsize=(7, 3.8))
sel = mc.C센터비율 >= 80
ax.scatter(mc.n[~sel], mc.C센터비율[~sel], s=12, color="#b3b3b3", label="일반 모델")
ax.scatter(mc.n[sel], mc.C센터비율[sel], s=22, color=CENTER_COLORS["C센터"], marker="D", label=f"C센터 전용(80% 이상) {sel.sum()}개")
ax.axhline(80, color="#444", ls=":", lw=1.2)
ax.set_xscale("log")
ax.set_xlabel("모델별 입고 행 수(로그)")
ax.set_ylabel("C센터로 간 비율(%)")
ax.set_title("어떤 모델이 C센터로 가나?")
ax.legend(frameon=False, loc="center right")
save(fig, "03_center_c_models")
print("C센터 전용 모델 수:", sel.sum(), "/ 파일(C센터_전용모델.txt):", len(ta.CENTER_C_MODELS))

# %% [markdown]
# **결과 → 알고리즘 반영**
# - C센터로 가는 모델은 대부분 0% 아니면 100%로 뚜렷하게 갈립니다. 그래서 "80% 이상 = 전용 모델" 규칙으로 51개를 뽑아 `C센터_전용모델.txt`에 넣었습니다.
# - 해마다 새 모델이 생기므로(2026년에만 있는 모델 23개), 관리자가 이 파일에 모델을 추가해 관리합니다.
