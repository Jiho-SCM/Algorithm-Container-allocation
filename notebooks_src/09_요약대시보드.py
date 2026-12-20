# %% [markdown]
# # 09. 요약 — 데이터로 배정 알고리즘을 만든 과정 한 장 보기
#
# | 단계 | 무엇을 했나 | 노트북 |
# |---|---|---|
# | 1. 정형화 | 엑셀 행 13,664개 → 컨테이너 7,748대 | 01 |
# | 2. 탐색 | 월·요일·센터·유형별 패턴, 성수기(4~7월) | 02 |
# | 3. 값 추정 | CAPA = 평균, 최대 CAPA = 90%, 대량 = 5대, Bulk = 4~5대, C센터 모델 = 80% | 03 |
# | 4. 분류 검증 | 로지스틱 회귀로 A센터·B센터 구분 → 데이터 밖 정보(재고)가 필요하다는 결론 | 04 |
# | 5. 구조 탐색 | PCA(P 물량·Bulk·C센터 축), K-means(운영일 5유형), DBSCAN(예외일 7%) | 05~07 |
# | 6. 백테스트 | 2025·2026 실적에 재현, 연도 간 검증, 개선 단계 기록 | 08 |

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
import matplotlib.image as mpimg
setup_plot()
panels = [
    ("02_monthly_volume", "① 언제 바쁜가 → 성수기 4~7월"),
    ("03_capa_histogram", "② 하루 CAPA = 평균 / 최대 = 90%"),
    ("03_bulk_lot_threshold", "③ 같은 모델 5대부터 B센터 분할"),
    ("04_logit_vs_rule", "④ 로지스틱 vs 규칙: A센터·B센터 구분의 한계"),
    ("06_kmeans_month_mix", "⑤ K-means: 운영일 5유형과 성수기"),
    ("08_improvement_steps", "⑥ 규칙 개선 단계별 일치율·마감 초과"),
]
fig, axes = plt.subplots(3, 2, figsize=(16, 15))
for ax, (name, title) in zip(axes.flat, panels):
    ax.imshow(mpimg.imread(FIG / f"{name}.png"))
    ax.set_title(title, fontsize=14, loc="left")
    ax.axis("off")
fig.suptitle("2025·2026 실적으로 물류센터·이송일자 배정 알고리즘을 만든 과정", fontsize=18, fontweight="bold", y=0.995)
fig.tight_layout()
save(fig, "09_dashboard", source=False)

# %% [markdown]
# ## 핵심 숫자

# %%
rows = {y: load_rows(y) for y in (2025, 2026)}
out = []
for y in (2025, 2026):
    f = compare_scope(backtest(rows[y]))
    out.append({"연도": y, "컨테이너(채점 대상)": len(f), "센터 일치(%)": f.alg_center.eq(f.act_center).mean() * 100,
                "C센터 판정(%)": (f.alg_center.eq("C센터") == f.act_center.eq("C센터")).mean() * 100,
                "이송일 ±2영업일(%)": f["diff"].abs().le(2).mean() * 100,
                "마감 초과 알고리즘 / 실제": f"{int(f.alg_late.sum())} / {int(f.act_late.sum())}"})
pd.DataFrame(out).set_index("연도").round(1)
