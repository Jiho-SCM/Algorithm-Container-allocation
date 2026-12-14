# %% [markdown]
# # 01. 전처리 — 엑셀 행을 '컨테이너' 단위로 정형화하기
#
# **질문** 원본 엑셀의 한 행은 '컨테이너 안의 모델 한 줄'입니다. 물류센터 CAPA와 배정은 **컨테이너 한 대** 단위로 이뤄집니다. 행을 어떻게 묶어야 실제 운영 단위가 될까요?
#
# **방법**
# 1. `B/L-No + Container-No`를 한 컨테이너로 묶습니다.
# 2. 컨테이너 대수는 `Size`가 적힌 행 수로 셉니다(한 컨테이너가 B/L 2개로 나뉘면 한쪽에만 Size가 있음).
# 3. LCL·AIR(여러 화주 화물을 함께 싣는 소량 화물)과 Size 없는 분할 B/L 짝은 CAPA 계산에서 뺍니다.
# 4. 오타(`2OGP` → `20GP`), 모델명 앞뒤 공백·탭을 정리합니다.

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
setup_plot()

raw = {y: load_rows(y) for y in (2025, 2026)}
cont = {y: containers(raw[y]) for y in (2025, 2026)}
for y in (2025, 2026):
    print(f"{y}년: 원본 {len(raw[y]):,}행 → 컨테이너 묶음 {len(cont[y]):,}개 → 실제 컨테이너(FCL) {len(fcl(cont[y])):,}대")

# %% [markdown]
# ## 1-1. 정형화 전후 비교

# %%
rows = []
for y in (2025, 2026):
    r, c = raw[y], cont[y]
    rows.append({
        "연도": y, "원본 행": len(r), "B/L 수": r["B/L-No"].nunique(), "컨테이너 묶음": len(c),
        "실제 컨테이너(FCL)": len(fcl(c)), "LCL·AIR·분할 짝": int(c.lcl.sum()),
        "컨테이너당 평균 행(모델 줄)": round(c.nrow.mean(), 2),
        "P": int((fcl(c).typ == "P").sum()), "Bulk": int((fcl(c).typ == "Bulk").sum()),
    })
summary = pd.DataFrame(rows).set_index("연도")
summary

# %% [markdown]
# ## 1-2. 정리한 값들

# %%
for y in (2025, 2026):
    r = pd.read_csv(DATA / f"transfer_{y}.csv", encoding="utf-8-sig", low_memory=False)
    typo = r["Size"].isin(["2OGP", "20FT"]).sum()
    tabs = r["Item-Number"].astype(str).str.match(r"^\s|.*\s$").sum()
    undecided = (r["이송일자"].astype(str) == "미정").sum()
    print(f"{y}: Size 오타 {typo}행, 모델명 앞뒤 공백·탭 {tabs}행, 이송일자 '미정' {undecided}행, "
          f"ETA 없음 {r['ETA'].isna().sum()}행")

# %% [markdown]
# ## 1-3. 한 컨테이너 예시 — 여러 행이 하나로 묶이는 모습

# %%
ex = raw[2026][raw[2026]["B/L-No"] == raw[2026]["B/L-No"].value_counts().index[3]]
display(ex[["이송일자", "물류센터", "B/L-No", "Container-No", "Size", "Item-Number", "수량", "벌크", "Ven."]].head(8))
cont[2026][cont[2026]["B/L-No"] == ex["B/L-No"].iloc[0]][["B/L-No", "Container-No", "counts", "typ", "center", "models", "qty"]]

# %% [markdown]
# ## 1-4. 그래프: 원본 행 vs 컨테이너

# %%
fig, ax = plt.subplots(figsize=(7.5, 3.6))
labels = ["원본 행", "컨테이너 묶음", "실제 컨테이너(FCL)"]
x = np.arange(len(labels))
for i, y in enumerate((2025, 2026)):
    vals = [summary.loc[y, "원본 행"], summary.loc[y, "컨테이너 묶음"], summary.loc[y, "실제 컨테이너(FCL)"]]
    b = ax.bar(x + (i - 0.5) * 0.36, vals, 0.34, color=YEAR_COLORS[y], label=f"{y}년")
    ax.bar_label(b, labels=[f"{v:,}" for v in vals], fontsize=8, padding=2)
ax.set_xticks(x, labels)
ax.set_ylabel("건수")
ax.set_title("엑셀 행을 컨테이너 단위로 묶으면 얼마나 줄어드나?")
ax.legend(frameon=False)
save(fig, "01_rows_to_containers")

# %% [markdown]
# **결과 → 알고리즘 반영**
# - 한 컨테이너에는 평균 1.7~1.8개 모델 줄이 있습니다. 행 단위로 세면 CAPA가 두 배 가까이 부풀려집니다.
#   - 그래서 `transfer_allocator.containers_from_rows()`가 컨테이너 단위로 묶고, `Size` 개수로 대수를 셉니다.
# - 분할 B/L(같은 컨테이너, B/L 2개)은 1대로 세고, 짝 B/L은 같은 날·같은 센터로 보냅니다.
# - 모델명 앞 탭(`\tRUA-…`) 때문에 광주공장 판정이 빠지던 문제를 이 단계에서 찾아 고쳤습니다.
