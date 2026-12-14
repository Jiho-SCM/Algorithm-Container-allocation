# %% [markdown]
# # 06. K-means — 운영일은 어떤 유형으로 나뉘나? 성수기 정의는 맞나?
#
# **질문** 운영일을 하루 입고 패턴으로 묶으면 어떤 무리가 생길까요? 그 무리가 성수기(4~7월) 정의와 맞을까요?
#
# **방법**
# - 05와 같은 6개 입고 대수를 표준화한 뒤 K-means로 군집화합니다.
# - k = 2~8에서 엘보(관성)와 실루엣 점수로 k를 고릅니다.
# - 군집별 평균 입고량으로 이름을 붙이고, 월별로 어떤 군집이 많은지 성수기 구간과 비교합니다.

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler
setup_plot()
d = daily_vectors()
X = StandardScaler().fit_transform(d[LOAD_COLS])
ks = range(2, 9)
inertia, sil = [], []
for k in ks:
    km = KMeans(n_clusters=k, n_init=20, random_state=SEED).fit(X)
    inertia.append(km.inertia_); sil.append(silhouette_score(X, km.labels_))
fig, axes = plt.subplots(1, 2, figsize=(10, 3.4))
axes[0].plot(list(ks), inertia, marker="o", color="#257de0"); axes[0].set_title("엘보: 군집이 늘면 오차가 얼마나 줄까?"); axes[0].set_xlabel("k")
axes[1].plot(list(ks), sil, marker="o", color="#f47230"); axes[1].set_title("실루엣: 군집이 얼마나 잘 갈리나?"); axes[1].set_xlabel("k")
save(fig, "06_kmeans_k_selection")
pd.DataFrame({"k": list(ks), "관성": np.round(inertia, 0), "실루엣": np.round(sil, 3)}).set_index("k")

# %% [markdown]
# k는 실루엣 점수와 해석하기 쉬운지를 함께 보고 정합니다(아래 셀의 `K`).

# %%
K = 5                                    # 실루엣 점수가 가장 높은 k
km = KMeans(n_clusters=K, n_init=50, random_state=SEED).fit(X)
d["cluster"] = km.labels_
prof = d.groupby("cluster")[LOAD_COLS + ["합계"]].mean().round(1)
prof["일수"] = d.cluster.value_counts().sort_index()
prof["성수기 비율(%)"] = (d.groupby("cluster").peak.mean() * 100).round(0)
prof["2025년 비율(%)"] = (d.groupby("cluster").year.apply(lambda s: (s == 2025).mean()) * 100).round(0)

def name(r):                              # 군집 평균을 보고 붙인 이름
    if r["옥천센터_Bulk"] >= 3:
        return "옥천 Bulk일"
    if r["화성(청원리)_Bulk"] >= 3:
        return "화성 Bulk 혼잡일"
    if r["화성(청원리)_P"] >= 3:
        return "화성 P 혼잡일"
    if r["합계"] < 15:
        return "한산일"
    return "P 보통일"

names = {c: name(prof.loc[c]) for c in prof.index}
d["유형"] = d.cluster.map(names)
prof.index = [names[c] for c in prof.index]
prof.sort_values("합계")

# %%
mtab = pd.crosstab(d.month, d["유형"], normalize="index") * 100
kinds = list(prof.sort_values("합계").index)
palette = dict(zip(kinds, ["#d1d1d1", "#257de0", "#00b894", "#f47230", "#6a4ce2"]))
fig, ax = plt.subplots(figsize=(9, 3.8))
bottom = np.zeros(len(mtab))
for k_ in kinds:
    if k_ in mtab:
        ax.bar(mtab.index, mtab[k_], bottom=bottom, color=palette[k_], label=k_, edgecolor="white", linewidth=1)
        bottom += mtab[k_].values
ax.axvspan(3.5, 7.5, facecolor="none", edgecolor="#444", ls="--", lw=1.2)
ax.text(5.5, 102, "성수기 정의(4~7월)", ha="center", fontsize=9)
ax.set_xticks(range(1, 13), [f"{i}월" for i in range(1, 13)]); ax.set_ylim(0, 108)
ax.set_ylabel("그 달 운영일 중 비율(%)"); ax.set_title("달마다 어떤 유형의 날이 많은가? (2025·2026 합산)")
ax.legend(frameon=False, ncol=len(kinds), loc="upper center", bbox_to_anchor=(0.5, -0.12), fontsize=9)
save(fig, "06_kmeans_month_mix")
pd.crosstab(d["유형"], d.peak.map({True: "성수기", False: "비수기"}))

# %% [markdown]
# **결과 해석 → 알고리즘 반영**
# - 운영일은 다섯 유형으로 나뉩니다: **한산일**(하루 약 10대), **P 보통일**(약 23대), **화성 P 혼잡일**, **화성 Bulk 혼잡일**(약 31대), **옥천 Bulk일**.
# - **화성 Bulk 혼잡일은 81%가 성수기**에 몰립니다. 4~7월을 성수기로 두고 CAPA를 높인 설정과 맞습니다.
# - **성수기에도 한산일이 꽤 있습니다**(한산일의 약 3분의 1이 성수기). 월만으로 바쁜 날을 정할 수는 없다는 뜻입니다.
#   - 그래서 알고리즘은 월별 CAPA만 보지 않습니다. 날마다 이미 잡힌 물량을 세고(`book_existing`), 평균 CAPA로 마감을 못 맞출 때만 최대 CAPA를 씁니다.
# - **옥천 Bulk일은 2025년에만 17일** 있습니다. 2026년에는 운송비 때문에 신규통합에서 처리했습니다(담당자 설명).
#   - 그래서 규칙은 "옥천도 Bulk 가능, 단 신규통합 먼저"입니다.
# - 실루엣 점수는 0.25~0.34로 높지 않습니다. 운영일이 딱 잘라 나뉘기보다 연속적으로 퍼져 있다는 뜻이라, 군집은 "경향"으로만 해석했습니다.
