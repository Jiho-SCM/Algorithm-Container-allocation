# %% [markdown]
# # 04. 로지스틱 회귀 — 일반 P 컨테이너는 A센터와 B센터 중 어디로 가나?
#
# **질문** 배정 규칙 중 실제와 가장 안 맞는 부분은 "일반 P 컨테이너를 A센터와 B센터 중 어디로 보내나"입니다.
# 데이터로 학습한 분류 모델이 규칙보다 이 선택을 더 잘 맞힐 수 있을까요?
#
# **방법**
# - 대상: 실제로 A센터 또는 B센터로 간 P 컨테이너
# - 목표값: B센터 = 1, A센터 = 0
# - 특징: **배정하는 시점에 알 수 있는 정보만** 씁니다(실제 입고 결과에서 나온 값은 쓰지 않음).
#   - 벤더, 모델 계열(앞 4글자), 실내기/실외기 구성, 하역항, 채널(온라인 포함 여부 등)
#   - 같은 B/L·같은 모델 묶음 크기, 같은 날 도착한(같은 ETA) P 컨테이너 수, 성수기(ETA 월)
# - **2025년으로 학습 → 2026년으로 평가**(연도를 나눠 미래 예측과 같은 조건으로 검증)
# - 비교 대상: ① 항상 A센터 ② 현재 규칙 기반 알고리즘 ③ 로지스틱 회귀

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, confusion_matrix, roc_auc_score, roc_curve
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
setup_plot()

def build(year):
    c = fcl(containers(load_rows(year)))
    c = c[(c.typ == "P") & c.center.isin(["A센터", "B센터"])].copy()
    c["y"] = (c.center == "B센터").astype(int)
    c["family"] = c.first_model.map(model_family)
    sides = c.models.map(lambda s: "".join(sorted({model_side(m) or "-" for m in s.split("|")})))
    c["side"] = sides.map({"I": "실내기만", "O": "실외기만", "IO": "실내+실외"}).fillna("기타")
    c["lot"] = c.groupby(["B/L-No", "first_model"]).counts.transform("sum")
    c["eta_wave"] = c.groupby("eta").counts.transform("sum")
    c["peak_eta"] = c.eta.dt.month.isin(sorted(ta.PEAK_MONTHS)).astype(int)
    c["online"] = c.chan.str.contains("온라인").astype(int)
    c["chan1"] = c.chan.str.split("|").str[0].replace("", "없음")
    return c

train, test = build(2025), build(2026)
CAT = ["ven", "family", "side", "port", "chan1"]
NUM = ["lot", "eta_wave", "peak_eta", "online"]
print(f"학습(2025) {len(train):,}대, B센터 비율 {train.y.mean():.1%} / 평가(2026) {len(test):,}대, B센터 비율 {test.y.mean():.1%}")
print("대상 컨테이너의 벤더:", dict(pd.concat([train.ven, test.ven]).value_counts()))

# %%
def make_model(weight=None):
    return Pipeline([
        ("prep", ColumnTransformer([
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=10), CAT),
            ("num", StandardScaler(), NUM)])),
        ("clf", LogisticRegression(max_iter=2000, C=0.5, class_weight=weight, random_state=SEED)),
    ])

model = make_model().fit(train[CAT + NUM], train.y)              # 기본
model_w = make_model("balanced").fit(train[CAT + NUM], train.y)  # B센터(소수)에 가중치
prob = model.predict_proba(test[CAT + NUM])[:, 1]
pred = (prob >= 0.5).astype(int)
pred_w = model_w.predict(test[CAT + NUM])
auc = roc_auc_score(test.y, prob)
print(f"기본 로지스틱(2026 평가): 정확도 {accuracy_score(test.y, pred):.1%}, 균형 정확도 {balanced_accuracy_score(test.y, pred):.1%}, AUC {auc:.3f}")
print(f"가중치 로지스틱(2026 평가): 정확도 {accuracy_score(test.y, pred_w):.1%}, 균형 정확도 {balanced_accuracy_score(test.y, pred_w):.1%}")

# %% [markdown]
# ## 4-1. 규칙 기반 알고리즘과 비교
# 같은 2026년 컨테이너에 대해, 현재 알고리즘(`transfer_allocator`)이 정한 센터와 비교합니다.

# %%
bt = backtest(load_rows(2026))
key = test.set_index(["B/L-No", "Container-No"]).index
rule = bt.set_index(["bl", "cntr"]).alg_center.reindex(key)
mask = rule.isin(["A센터", "B센터"]).values
rule_pred = (rule[mask] == "B센터").astype(int).values
y = test.y.values[mask]
preds = {"① 항상 A센터": np.zeros_like(y), "② 규칙 기반 알고리즘": rule_pred,
         "③ 로지스틱(기본)": pred[mask], "④ 로지스틱(B센터 가중치)": pred_w[mask]}
cmp = pd.DataFrame([{"방법": k, "정확도(%)": (v == y).mean() * 100,
                     "균형 정확도(%)": balanced_accuracy_score(y, v) * 100,
                     "B센터를 맞힌 비율(%)": (v[y == 1] == 1).mean() * 100} for k, v in preds.items()]).round(1)
print(f"비교 대상 {mask.sum():,}대(규칙이 A센터·B센터로 배정한 컨테이너)")
cmp

# %%
fig, ax = plt.subplots(figsize=(8, 3.8))
yy = np.arange(len(cmp))[::-1]
ax.barh(yy + 0.18, cmp["정확도(%)"], 0.34, color="#b3b3b3", label="정확도")
b = ax.barh(yy - 0.18, cmp["균형 정확도(%)"], 0.34, color="#257de0", label="균형 정확도(A센터·B센터 각각 맞힌 비율의 평균)")
ax.bar_label(b, labels=[f"{v:.1f}%" for v in cmp["균형 정확도(%)"]], padding=3, fontsize=9)
ax.axvline(50, color="#444", ls=":", lw=1); ax.text(50.5, yy[0] + 0.45, "무작위 수준 50%", fontsize=8)
ax.set_yticks(yy, cmp.방법); ax.set_xlim(0, 100)
ax.set_xlabel("2026년 A센터/B센터 구분(%)")
ax.set_title("학습 모델이 규칙보다 센터 구분을 잘 맞힐까?")
ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2, fontsize=8.5)
save(fig, "04_logit_vs_rule")

# %% [markdown]
# ## 4-2. 혼동행렬과 ROC

# %%
fig, axes = plt.subplots(1, 3, figsize=(13, 3.8))
for ax, (name, p_) in zip(axes[:2], [("규칙 기반", rule_pred), ("로지스틱(B센터 가중치)", pred_w[mask])]):
    cm = confusion_matrix(y, p_, labels=[0, 1])
    ax.imshow(cm, cmap="Blues")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, f"{cm[i, j]:,}", ha="center", va="center", color="white" if cm[i, j] > cm.max() / 2 else "#1a1a1a")
    ax.set_xticks([0, 1], ["예측 A센터", "예측 B센터"]); ax.set_yticks([0, 1], ["실제 A센터", "실제 B센터"])
    ax.grid(False); ax.set_title(f"{name} 혼동행렬")
fpr, tpr, _ = roc_curve(test.y, prob)
axes[2].plot(fpr, tpr, color="#f47230", lw=2, label=f"로지스틱 AUC {auc:.2f}")
axes[2].plot([0, 1], [0, 1], color="#878787", ls="--", lw=1, label="무작위(0.5)")
axes[2].set_xlabel("거짓 양성 비율"); axes[2].set_ylabel("참 양성 비율")
axes[2].set_title("ROC — B센터를 얼마나 가려내나?"); axes[2].legend(frameon=False, loc="lower right")
save(fig, "04_confusion_roc")

# %% [markdown]
# ## 4-3. 어떤 특징이 B센터 쪽으로 기울게 하나? (계수)

# %%
names = model_w.named_steps["prep"].get_feature_names_out()
coef = pd.Series(model_w.named_steps["clf"].coef_[0], index=names)
coef.index = coef.index.str.replace("cat__", "").str.replace("num__", "").str.replace("infrequent_sklearn", "기타(드문 값)")
top = pd.concat([coef.nlargest(8), coef.nsmallest(8)]).sort_values()
fig, ax = plt.subplots(figsize=(7.5, 5))
ax.barh(top.index, top.values, color=["#f47230" if v > 0 else "#257de0" for v in top.values])
ax.axvline(0, color="#444", lw=0.8)
ax.set_xlabel("계수(+면 B센터 쪽, −면 A센터 쪽)")
ax.set_title("로지스틱 회귀가 본 B센터 배정 신호")
save(fig, "04_logit_coefficients")
top.round(2)

# %% [markdown]
# **결과 해석 → 알고리즘 반영**
# - **정확도의 착시:** 기본 로지스틱의 정확도(약 65%)는 "항상 A센터"과 거의 같습니다. A센터이 65%를 차지해서 대부분 A센터로 답하면 정확도가 높게 나오기 때문입니다.
#   - B센터를 맞힌 비율은 10% 남짓이고 AUC는 약 0.6입니다. **시점 정보만으로는 A센터와 B센터를 거의 가르지 못한다**는 뜻입니다.
# - **B센터에 가중치를 준 로지스틱**은 균형 정확도 57.6%로, 규칙(55.9%)보다 1.7%p 높습니다.
#   - 다만 차이가 작고, 둘 다 무작위(50%)에서 크게 벗어나지 못합니다. 이 정도 차이로는 설명할 수 있는 업무 규칙을 버릴 이유가 되지 않아, 규칙을 유지했습니다.
# - **벤더로는 구분할 수 없습니다.** 이 대상은 모두 벤더 C입니다. SCM의 '벌크' 수식이 "벤더 C·M이면 P"로 정의돼 있어서, P 컨테이너는 원래 벤더 C뿐입니다.
#   - "B센터는 벤더 C만 받는다"는 규칙은 이 모델이 아니라 전체 컨테이너 교차표와 담당자 확인으로 정했습니다(02 노트북·결정 기록).
# - 계수가 큰 항목은 일부 모델 계열(예: NRCA·DAMC는 B센터 쪽, WARB·온라인 채널은 A센터 쪽)입니다. 다만 값이 작고 평가 성능이 낮아 규칙으로 채택하지 않았습니다.
#   - 온라인 채널이 A센터 쪽인 것은, 나중에 담당자가 정한 "온라인 → A센터" 규칙과 방향이 같습니다.
# - **결론:** A센터·B센터 구분은 담당자가 센터별 **재고 현황**을 보고 정하는 부분이 크고, 그 정보가 데이터에 없습니다.
#   - 그래서 알고리즘은 업무 규칙(A센터 우선, 대량 5대 이상 분할, 벤더 C 조건, 실내기·실외기 세트)으로 초안을 내고, 담당자가 고치는 방식으로 운영합니다.
#   - 2027년 운영 기록과 재고 자료가 쌓이면, 같은 방법으로 다시 평가합니다.
