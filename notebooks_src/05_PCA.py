# %% [markdown]
# # 05. PCA — 하루 운영은 몇 가지 축으로 설명되나?
#
# **질문** 운영일 하루는 "센터 3곳 × P/Bulk" 6개 숫자로 표현됩니다. 이 6개가 실제로는 몇 개의 큰 흐름(축)으로 움직일까요?
# 그 축이 성수기·비수기를 가를까요?
#
# **방법**
# - 운영일별 6개 입고 대수를 표준화(평균 0, 표준편차 1)합니다.
# - 주성분 분석(PCA)으로 2~3개 축으로 줄입니다.
# - 설명 분산 비율, 2차원 산점도(색 = 성수기 여부), 적재값(각 축이 어떤 센터·유형으로 이뤄졌나)을 봅니다.

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
from sklearn.decomposition import PCA
from sklearn.preprocessing import StandardScaler
setup_plot()
d = daily_vectors()
X = StandardScaler().fit_transform(d[LOAD_COLS])
pca = PCA(n_components=6, random_state=SEED).fit(X)
Z = pca.transform(X)
d["PC1"], d["PC2"] = Z[:, 0], Z[:, 1]
print(f"운영일 {len(d)}일 (2025 {(d.year == 2025).sum()} / 2026 {(d.year == 2026).sum()})")
pd.Series(pca.explained_variance_ratio_ * 100, index=[f"PC{i}" for i in range(1, 7)]).round(1).rename("설명 분산(%)")

# %%
fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), gridspec_kw={"width_ratios": [1, 1.6]})
ev = pca.explained_variance_ratio_ * 100
axes[0].bar([f"PC{i}" for i in range(1, 7)], ev, color="#257de0")
axes[0].plot([f"PC{i}" for i in range(1, 7)], ev.cumsum(), color="#f47230", marker="o", label="누적")
axes[0].set_ylabel("설명 분산(%)"); axes[0].set_title("축 몇 개로 하루 운영을 설명하나?"); axes[0].legend(frameon=False)
for peak, color, label in ((False, "#257de0", "비수기"), (True, "#f47230", "성수기(4~7월)")):
    for y, mk in ((2025, "D"), (2026, "o")):
        s = d[(d.peak == peak) & (d.year == y)]
        axes[1].scatter(s.PC1, s.PC2, s=16, color=color, marker=mk, alpha=0.65, label=f"{label} {y}")
axes[1].set_xlabel(f"PC1 ({ev[0]:.0f}%)"); axes[1].set_ylabel(f"PC2 ({ev[1]:.0f}%)")
axes[1].set_title("운영일을 2개 축에 펼치면 성수기가 갈리나?")
axes[1].legend(frameon=False, fontsize=8, ncol=2)
save(fig, "05_pca_scatter")

# %% [markdown]
# ## 5-1. 적재값 — 각 축은 무엇인가?

# %%
load = pd.DataFrame(pca.components_[:3].T, index=LOAD_COLS, columns=["PC1", "PC2", "PC3"]).round(2)
fig, ax = plt.subplots(figsize=(5.5, 3.6))
im = ax.imshow(load.values, cmap="RdBu_r", vmin=-0.8, vmax=0.8, aspect="auto")
ax.set_xticks(range(3), load.columns); ax.set_yticks(range(len(load)), load.index)
for i in range(load.shape[0]):
    for j in range(load.shape[1]):
        ax.text(j, i, f"{load.values[i, j]:+.2f}", ha="center", va="center", fontsize=9)
ax.grid(False); fig.colorbar(im, ax=ax, shrink=0.8)
ax.set_title("각 축은 어느 센터·유형으로 이뤄졌나?")
save(fig, "05_pca_loadings")
load

# %%
by = d.groupby(["year", "peak"])[["PC1", "PC2", "합계"]].mean().round(2)
by.index = [f"{y} {'성수기' if p else '비수기'}" for y, p in by.index]
by

# %% [markdown]
# **결과 해석 → 알고리즘 반영**
# - **PC1(약 29%) = P 물량 축:** A센터 P와 B센터 P가 함께 커집니다. 물량이 많은 날 두 센터가 같이 바빠집니다.
#   - 이 관계가 "A센터이 차면 같은 날 B센터로" 규칙과 대량 분할 규칙의 근거입니다.
# - **PC2(약 18%) = Bulk 축:** A센터·B센터의 Bulk가 함께 움직이고, P와는 거의 따로 움직입니다.
#   - 그래서 Bulk는 P와 별도로, 일용직 기준(하루 4~5대)으로 먼저 배정합니다.
# - **PC3 = C센터 P 축:** C센터는 다른 센터와 따로 움직입니다. 특정 벤더·모델이 들어오는 날에만 바쁘기 때문이고, 이것이 "C센터 전용 모델" 규칙과 맞습니다.
# - **분산이 한 축에 몰리지 않습니다**(PC1~PC5가 각각 14~29%). 센터·유형마다 CAPA를 따로 둔 설계가 데이터 구조와 맞습니다.
# - **성수기 구분:** 2025년 성수기는 PC1이 뚜렷하게 높지만(+0.87), 2026년 성수기는 비수기와 큰 차이가 없습니다(−0.04).
#   - 두 해의 성수기 모양이 달랐다는 뜻이라, CAPA는 두 해를 합쳐 평균을 냈습니다. 해마다 다시 계산하는 것이 좋습니다.
