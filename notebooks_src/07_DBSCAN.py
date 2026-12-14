# %% [markdown]
# # 07. DBSCAN — 평소와 다른 '예외 운영일'은 언제였고, 규칙의 어디와 부딪히나?
#
# **질문** 규칙(CAPA, Bulk 하루 4~5대)은 평소 운영에서 뽑았습니다. 평소와 크게 다른 날은 언제였고, 왜 그랬을까요?
#
# **방법**
# - 05·06과 같은 운영일 6개 입고 대수를 표준화합니다.
# - DBSCAN은 밀집된 무리를 찾고, 어느 무리에도 속하지 않는 점을 **노이즈(예외)**로 표시합니다. 군집 개수를 미리 정하지 않아 이상치 탐지에 적합합니다.
# - `min_samples`는 6(특징 수), `eps`는 k-거리 그래프의 꺾이는 지점(상위 10% 거리)으로 정합니다.
# - 예외일마다 어떤 규칙을 넘었는지 확인합니다: 센터별 Bulk 5대 초과, P가 최대 CAPA 초과 등.

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
from sklearn.cluster import DBSCAN
from sklearn.decomposition import PCA
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler
setup_plot()
d = daily_vectors()
X = StandardScaler().fit_transform(d[LOAD_COLS])
MIN = 6
dist = np.sort(NearestNeighbors(n_neighbors=MIN).fit(X).kneighbors(X)[0][:, -1])
EPS = float(np.quantile(dist, 0.90))
fig, ax = plt.subplots(figsize=(6.5, 3.2))
ax.plot(dist, color="#257de0")
ax.axhline(EPS, color="#f47230", ls="--", lw=1.2)
ax.text(5, EPS + 0.08, f"eps = {EPS:.2f} (상위 10%)", color="#f47230", fontsize=9)
ax.set_xlabel("운영일(거리 순)"); ax.set_ylabel(f"{MIN}번째 이웃까지 거리")
ax.set_title("k-거리 그래프 — 어디부터 '멀리 떨어진 날'인가?")
save(fig, "07_dbscan_kdistance")
db = DBSCAN(eps=EPS, min_samples=MIN).fit(X)
d["noise"] = db.labels_ == -1
print(f"eps {EPS:.2f}, 군집 {len(set(db.labels_)) - (1 if -1 in db.labels_ else 0)}개, 예외일 {d.noise.sum()}일 / {len(d)}일")

# %% [markdown]
# ## 7-1. 예외일은 어떤 규칙을 넘었나?

# %%
def reasons(r):
    season = "성수기" if r.peak else "비수기"
    out = []
    for cen in ("신규통합", "옥천센터", "화성(청원리)"):
        b, p = r[f"{cen}_Bulk"], r[f"{cen}_P"]
        if b > ta.BULK_MAX:
            out.append(f"{cen} Bulk {b:.0f}대 > {ta.BULK_MAX}")
        if p > ta.CAPA_MAX[season][cen][0]:
            out.append(f"{cen} P {p:.0f}대 > 최대 {ta.CAPA_MAX[season][cen][0]}")
    if not out:
        out.append("상한 이내(센터·유형 조합이 드묾)")
    return "; ".join(out)

ex = d[d.noise].copy()
ex["넘은 규칙"] = ex.apply(reasons, axis=1)
ex["상한 초과"] = ~ex["넘은 규칙"].str.startswith("상한 이내")
print(f"예외일 중 규칙 상한을 넘은 날: {ex['상한 초과'].sum()}일 / {len(ex)}일")
show = ex.sort_values("합계", ascending=False)[LOAD_COLS + ["합계", "넘은 규칙"]]
show.index = show.index.strftime("%Y-%m-%d")
show.head(15)

# %%
normal = d[~d.noise]
print("평소(예외 아닌 날) 최대값:", normal[LOAD_COLS].max().to_dict())
print("예외일 평균 합계 {:.1f}대 / 평소 평균 합계 {:.1f}대".format(ex["합계"].mean(), normal["합계"].mean()))

# %% [markdown]
# ## 7-2. 예외일과 마감 초과는 같은 달에 몰렸나?

# %%
late = []
for y in (2025, 2026):
    c = fcl(containers(load_rows(y)))
    c = c[c.dead.notna()]
    late.append(c[c.date > c.dead].groupby([c.date.dt.year, c.date.dt.month]).counts.sum())
late = pd.concat(late)
noise_m = ex.groupby([ex.index.year, ex.index.month]).size()
idx = pd.MultiIndex.from_product([[2025, 2026], range(1, 13)])
tab = pd.DataFrame({"예외일": noise_m.reindex(idx, fill_value=0), "실제 마감 초과(대)": late.reindex(idx, fill_value=0)})
fig, axes = plt.subplots(1, 2, figsize=(12, 3.6), sharey=False)
for ax, y in zip(axes, (2025, 2026)):
    t = tab.loc[y]
    ax.bar(t.index, t["실제 마감 초과(대)"], color="#d1d1d1", label="실제 마감 초과(대)")
    ax.plot(t.index, t["예외일"] * 10, color="#f47230", marker="o", lw=2, label="DBSCAN 예외일 수 ×10")
    ax.set_xticks(range(1, 13), [f"{i}" for i in range(1, 13)]); ax.set_xlabel("월"); ax.set_ylabel("대 (예외일은 일수×10)")
    ax.set_title(f"{y}년: 예외일과 마감 초과가 같은 달에 몰렸나?")
    ax.legend(frameon=False, fontsize=8)
save(fig, "07_dbscan_vs_late")
print("월별 상관계수(예외일 수 vs 마감 초과):", round(tab["예외일"].corr(tab["실제 마감 초과(대)"]), 2))
tab.T

# %% [markdown]
# ## 7-3. 05의 PCA 평면에 예외일 표시

# %%
Z = PCA(n_components=2, random_state=SEED).fit_transform(X)
fig, ax = plt.subplots(figsize=(7, 4.2))
ax.scatter(Z[~d.noise.values, 0], Z[~d.noise.values, 1], s=14, color="#b3b3b3", label="평소 운영일")
ax.scatter(Z[d.noise.values, 0], Z[d.noise.values, 1], s=40, color="#ec4647", marker="X", label="DBSCAN 예외일")
ax.set_xlabel("PC1 (P 물량)"); ax.set_ylabel("PC2 (Bulk)")
ax.set_title("예외일은 운영 지도의 어디에 있나?")
ax.legend(frameon=False)
save(fig, "07_dbscan_pca")

# %% [markdown]
# **결과 해석 → 알고리즘 반영**
# - 385일 중 **28일(약 7%)**이 예외로 잡혔고, 그중 **22일은 규칙 상한을 넘은 날**입니다.
#   - 가장 흔한 것은 **센터별 Bulk 5대 초과**입니다(예: 2026-04-13·14 신규통합 Bulk 15~16대, 2025-07-11 13대).
#   - 담당자는 "성수기에도 Bulk는 하루 5대"로 정했습니다. 이 날들은 현장 판단으로 넘긴 날이라, 알고리즘은 상한을 지키고 넘치는 분량은 다음 날이나 옥천으로 보냅니다.
# - P가 최대 CAPA(90번째 백분위)를 넘은 날은 2025년 7~8월에 몰려 있습니다. 2025년 성수기가 2026년보다 무거웠다는 05 노트북의 결과와 맞습니다.
# - **예외일과 마감 초과의 월별 상관은 약합니다(0.25).**
#   - 2025년 6월(마감 초과 100대), 2026년 5~6월(141·107대)처럼, 마감 초과는 하루짜리 극단적인 날보다 **물량이 많은 상태가 몇 주 이어질 때** 생겼습니다.
#   - 그래서 알고리즘은 하루 상한만 보지 않습니다. 이송마감일이 빠른 컨테이너부터 배정하고, 평균 CAPA로 마감을 못 맞출 때만 최대 CAPA를 씁니다.
#   - 08 노트북에서 이 방식으로 마감 초과가 얼마나 줄었는지 확인합니다.
# - 6일은 상한 안이지만 센터·유형 조합이 드문 날입니다(예: 옥천·화성이 동시에 바쁜 날). 규칙을 바꿀 근거는 아니어서 참고로만 기록했습니다.
