# %% [markdown]
# # 10. PyTorch 신경망 — 같은 데이터를 딥러닝으로 학습하면 더 잘 맞출까?
#
# 01~09에서 만든 규칙 기반 알고리즘과 로지스틱 회귀를, **PyTorch 신경망(MLP)**과 같은 조건에서 비교합니다.
#
# | 과제 | 질문 | 비교 대상 |
# |---|---|---|
# | **A. 센터 분류** | 일반 P 컨테이너가 신규통합과 옥천 중 어디로 가나? | 규칙 기반 알고리즘, 로지스틱 회귀(04) |
# | **B. 이송 대기일 예측** | 이송 가능일(수입신고 다음 영업일) 뒤 실제로 며칠 기다렸나? | 평균값, 선형 회귀(Ridge), 현재 알고리즘의 날짜 |
#
# **공통 조건**
# - **2025년으로 학습, 2026년으로 평가합니다**(연도 분리). 2025년 마지막 15%(날짜 순)는 검증용으로 떼어 조기 종료에 씁니다.
# - 특징은 **배정 시점에 알 수 있는 정보만** 씁니다. 모델 계열은 **임베딩**(계열마다 학습되는 작은 벡터)으로 넣습니다.
# - 난수 시드를 고정합니다. CPU만으로 1~2분 안에 끝납니다.
#
# 실행 전 설치: `pip install torch` (CPU 버전으로 충분)

# %%
import sys; sys.path.insert(0, "..")
from analysis.common import *
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, mean_absolute_error, roc_auc_score, roc_curve)
setup_plot()
cal = np.busdaycalendar(holidays=np.array(sorted(ta.HOLIDAYS), dtype="datetime64[D]"))
cont = {y: containers(load_rows(y)) for y in (2025, 2026)}


def add_features(c):
    c = c.copy()
    c["family"] = c.first_model.map(model_family).replace("", "기타")
    sides = c.models.map(lambda s: "".join(sorted({model_side(m) or "-" for m in s.split("|")})))
    c["side"] = sides.map({"I": "실내기만", "O": "실외기만", "IO": "실내+실외"}).fillna("기타")
    c["lot"] = c.groupby(["B/L-No", "first_model"]).counts.transform("sum")
    c["eta_wave"] = c.groupby("eta").counts.transform("sum")             # 같은 날 도착한 컨테이너 수
    c["eta_month"] = c.eta.dt.month
    c["peak_eta"] = c.eta_month.isin(sorted(ta.PEAK_MONTHS)).astype(int)
    c["eta_dow"] = c.eta.dt.dayofweek
    c["online"] = c.chan.str.contains("온라인").astype(int)
    c["chan1"] = c.chan.str.split("|").str[0].replace("", "없음")
    c["ft"] = pd.to_numeric(c.ft, errors="coerce").fillna(10)
    c["port"] = c.port.fillna("없음")
    c["ven"] = c.ven.fillna("없음")
    return c


feat = {y: add_features(fcl(cont[y])) for y in (2025, 2026)}
print({y: len(feat[y]) for y in feat})

# %% [markdown]
# ## A-1. 데이터 준비 — 센터 분류
# 04와 같은 대상(실제로 신규통합·옥천으로 간 P 컨테이너, 모두 벤더 C)과 같은 특징을 씁니다.

# %%
A_CAT = ["family", "side", "port", "chan1"]
A_NUM = ["lot", "eta_wave", "peak_eta", "online"]


def subset_a(c):
    c = c[(c.typ == "P") & c.center.isin(["신규통합", "옥천센터"])].copy()
    c["y"] = (c.center == "옥천센터").astype(int)
    return c.sort_values("eta")


trA_all, teA = subset_a(feat[2025]), subset_a(feat[2026])
cut = int(len(trA_all) * 0.85)
trA, vaA = trA_all.iloc[:cut], trA_all.iloc[cut:]


class Encoder:
    """범주형 → 정수 번호(임베딩용), 숫자형 → 표준화. 학습 데이터 기준으로만 맞춘다(평가 데이터 누설 방지)."""
    def __init__(self, cat, num, min_count=5):
        self.cat, self.num, self.min_count = cat, num, min_count

    def fit(self, df):
        self.vocab = {}
        for c in self.cat:
            vc = df[c].astype(str).value_counts()
            keep = vc[vc >= self.min_count].index
            self.vocab[c] = {v: i + 1 for i, v in enumerate(sorted(keep))}   # 0 = 드문 값·처음 보는 값
        self.mu = df[self.num].astype(float).mean()
        self.sd = df[self.num].astype(float).std().replace(0, 1)
        return self

    def transform(self, df):
        xc = np.stack([df[c].astype(str).map(self.vocab[c]).fillna(0).astype(int).values for c in self.cat], axis=1)
        xn = ((df[self.num].astype(float) - self.mu) / self.sd).fillna(0).values.astype(np.float32)
        return xc, xn

    def sizes(self):
        return [len(self.vocab[c]) + 1 for c in self.cat]


encA = Encoder(A_CAT, A_NUM).fit(trA)
XA = {k: encA.transform(v) for k, v in (("train", trA), ("val", vaA), ("test", teA))}
yA = {"train": trA.y.values, "val": vaA.y.values, "test": teA.y.values}
print(f"학습 {len(trA):,} / 검증 {len(vaA):,} / 평가(2026) {len(teA):,}대, 옥천 비율 학습 {trA.y.mean():.1%}, 평가 {teA.y.mean():.1%}")
print("범주 크기(임베딩 표 크기):", dict(zip(A_CAT, encA.sizes())))

# %% [markdown]
# ## PyTorch 모델 — 임베딩 + MLP
#
# ```
# 범주형(모델 계열·실내외·하역항·채널) ─ 임베딩 ─┐
#                                              ├─ 이어 붙이기 ─ Linear(64) ─ ReLU ─ Dropout ─ Linear(32) ─ ReLU ─ 출력
# 숫자형(묶음 크기·도착 물량·성수기·온라인) ────┘
# ```
# - A(분류): 출력 1개, 손실 `BCEWithLogitsLoss`(옥천에 `pos_weight`로 가중치 — 04의 가중치 로지스틱과 같은 조건)
# - B(회귀): 출력 1개, 손실 `SmoothL1Loss`(이상치에 덜 민감)
# - 최적화 `AdamW`, 검증 손실이 15에폭 동안 좋아지지 않으면 멈추고 가장 좋았던 가중치로 되돌립니다(조기 종료).

# %%
import torch
from torch import nn

torch.manual_seed(SEED)
np.random.seed(SEED)
torch.set_num_threads(2)
print("PyTorch", torch.__version__)


class TabularMLP(nn.Module):
    def __init__(self, cat_sizes, n_num, hidden=(64, 32), dropout=0.2):
        super().__init__()
        self.embs = nn.ModuleList([nn.Embedding(n, min(8, (n + 1) // 2)) for n in cat_sizes])
        d_in = sum(e.embedding_dim for e in self.embs) + n_num
        layers = []
        for h in hidden:
            layers += [nn.Linear(d_in, h), nn.ReLU(), nn.Dropout(dropout)]
            d_in = h
        layers.append(nn.Linear(d_in, 1))
        self.mlp = nn.Sequential(*layers)

    def forward(self, xc, xn):
        z = torch.cat([e(xc[:, i]) for i, e in enumerate(self.embs)] + [xn], dim=1)
        return self.mlp(z).squeeze(1)


def to_t(x, y=None):
    xc, xn = x
    # np.array(...)로 쓰기 가능한 사본을 만든 뒤 넘긴다(pandas 값은 읽기 전용이라 PyTorch가 경고함)
    out = [torch.from_numpy(np.array(xc, dtype=np.int64)), torch.from_numpy(np.array(xn, dtype=np.float32))]
    if y is not None:
        out.append(torch.from_numpy(np.array(y, dtype=np.float32)))
    return out


def train(model, X, Y, loss_fn, epochs=300, lr=3e-3, batch=256, patience=15):
    xc, xn, yt = to_t(X["train"], Y["train"])
    vxc, vxn, vy = to_t(X["val"], Y["val"])
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    g = torch.Generator().manual_seed(SEED)
    hist, best, best_state, wait = [], float("inf"), None, 0
    for ep in range(epochs):
        model.train()
        perm = torch.randperm(len(yt), generator=g)
        tot = 0.0
        for i in range(0, len(yt), batch):
            idx = perm[i:i + batch]
            opt.zero_grad()
            loss = loss_fn(model(xc[idx], xn[idx]), yt[idx])
            loss.backward()
            opt.step()
            tot += loss.item() * len(idx)
        model.eval()
        with torch.no_grad():
            vl = loss_fn(model(vxc, vxn), vy).item()
        hist.append((tot / len(yt), vl))
        if vl < best - 1e-4:
            best, wait = vl, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            wait += 1
            if wait >= patience:
                break
    model.load_state_dict(best_state)
    return pd.DataFrame(hist, columns=["학습 손실", "검증 손실"])


def predict(model, X):
    model.eval()
    xc, xn = to_t(X)
    with torch.no_grad():
        return model(xc, xn).numpy()

# %% [markdown]
# ## A-2. 학습 — 센터 분류

# %%
pos_w = torch.tensor([(yA["train"] == 0).sum() / max((yA["train"] == 1).sum(), 1)], dtype=torch.float32)
netA = TabularMLP(encA.sizes(), len(A_NUM))
histA = train(netA, XA, yA, nn.BCEWithLogitsLoss(pos_weight=pos_w))
probA = 1 / (1 + np.exp(-predict(netA, XA["test"])))
predA = (probA >= 0.5).astype(int)
print(f"에폭 {len(histA)}회에서 멈춤(검증 손실 최저 {histA['검증 손실'].min():.4f})")
print(f"PyTorch MLP(2026 평가): 정확도 {accuracy_score(yA['test'], predA):.1%}, "
      f"균형 정확도 {balanced_accuracy_score(yA['test'], predA):.1%}, AUC {roc_auc_score(yA['test'], probA):.3f}")

fig, ax = plt.subplots(figsize=(6.5, 3.2))
ax.plot(histA.index + 1, histA["학습 손실"], color="#257de0", lw=2, label="학습(2025 앞 85%)")
ax.plot(histA.index + 1, histA["검증 손실"], color="#f47230", lw=2, ls="--", label="검증(2025 뒤 15%)")
ax.set_xlabel("에폭"); ax.set_ylabel("손실(BCE)")
ax.set_title("A. 학습 곡선 — 언제 더 배우지 못하나?")
ax.legend(frameon=False)
save(fig, "10_torch_A_loss")

# %% [markdown]
# ## A-3. 비교 — 규칙 vs 로지스틱 vs PyTorch
# 세 방법을 **같은 2026년 컨테이너**(규칙이 신규·옥천으로 배정한 것)에서 채점합니다.

# %%
import warnings
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

warnings.filterwarnings("ignore", message=".*'C' was deprecated.*", category=FutureWarning)  # scikit-learn 1.10+ 안내 문구
logit = Pipeline([
    ("prep", ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=10), A_CAT + ["ven"]),
                                ("num", StandardScaler(), A_NUM)])),
    ("clf", LogisticRegression(max_iter=2000, C=0.5, class_weight="balanced", random_state=SEED)),
]).fit(trA_all[A_CAT + ["ven"] + A_NUM], trA_all.y)
predL = logit.predict(teA[A_CAT + ["ven"] + A_NUM])

bt26 = backtest(load_rows(2026))
rule = bt26.set_index(["bl", "cntr"]).alg_center.reindex(teA.set_index(["B/L-No", "Container-No"]).index)
mask = rule.isin(["신규통합", "옥천센터"]).values
y = yA["test"][mask]
preds = {"규칙 기반 알고리즘": (rule[mask] == "옥천센터").astype(int).values,
         "로지스틱(옥천 가중치)": predL[mask],
         "PyTorch MLP(옥천 가중치)": predA[mask]}
cmpA = pd.DataFrame([{"방법": k, "정확도(%)": (v == y).mean() * 100, "균형 정확도(%)": balanced_accuracy_score(y, v) * 100,
                      "옥천을 맞힌 비율(%)": (v[y == 1] == 1).mean() * 100} for k, v in preds.items()]).round(1)

fig, axes = plt.subplots(1, 2, figsize=(12, 3.8))
colors = ["#b3b3b3", "#257de0", "#f47230"]
b = axes[0].barh(cmpA.방법[::-1], cmpA["균형 정확도(%)"][::-1], color=colors[::-1], height=0.55)
axes[0].bar_label(b, labels=[f"{v:.1f}%" for v in cmpA["균형 정확도(%)"][::-1]], padding=3)
axes[0].axvline(50, color="#444", ls=":", lw=1); axes[0].set_xlim(0, 100)
axes[0].set_xlabel("2026년 균형 정확도(%)"); axes[0].set_title("A. 신경망이 규칙·로지스틱보다 잘 맞힐까?")
fpr, tpr, _ = roc_curve(yA["test"], probA)
fpr2, tpr2, _ = roc_curve(yA["test"], logit.predict_proba(teA[A_CAT + ["ven"] + A_NUM])[:, 1])
axes[1].plot(fpr, tpr, color="#f47230", lw=2, label=f"PyTorch AUC {roc_auc_score(yA['test'], probA):.2f}")
axes[1].plot(fpr2, tpr2, color="#257de0", lw=2, ls="--",
             label=f"로지스틱 AUC {roc_auc_score(yA['test'], logit.predict_proba(teA[A_CAT + ['ven'] + A_NUM])[:, 1]):.2f}")
axes[1].plot([0, 1], [0, 1], color="#878787", ls=":", lw=1, label="무작위")
axes[1].set_xlabel("거짓 양성 비율"); axes[1].set_ylabel("참 양성 비율"); axes[1].set_title("A. ROC 비교")
axes[1].legend(frameon=False, loc="lower right")
save(fig, "10_torch_A_compare")
cmpA

# %% [markdown]
# ## B-1. 데이터 준비 — 이송 대기일
# - 목표값: **이송 가능일부터 실제 이송일까지 영업일 수**. 0 = 가능일 당일 이송. 실제가 가능일보다 빠른 경우(0일 미만)는 0으로, 10일 넘는 경우는 10으로 자릅니다.
# - 대상: 신규통합·옥천·화성으로 간 컨테이너(광주는 사람이 정하는 대상이라 제외)
# - 특징: 센터·유형·벤더·모델 계열(임베딩), ETA 요일, 성수기, 같은 날 도착 물량, 묶음 크기, F/T

# %%
B_CAT = ["center", "typ", "ven", "family", "eta_dow"]
B_NUM = ["eta_wave", "lot", "peak_eta", "ft", "online"]


def subset_b(c):
    c = c[c.center.isin(["신규통합", "옥천센터", "화성(청원리)"]) & c.eta.notna() & c.date.notna()].copy()
    start = c.eta.dt.date.map(ta.earliest_transfer)
    c["wait"] = [np.busday_count(s, d.date(), busdaycal=cal) for s, d in zip(start, c.date)]
    c["wait"] = c.wait.clip(0, 10).astype(float)
    return c.sort_values("eta")


trB_all, teB = subset_b(feat[2025]), subset_b(feat[2026])
cut = int(len(trB_all) * 0.85)
trB, vaB = trB_all.iloc[:cut], trB_all.iloc[cut:]
encB = Encoder(B_CAT, B_NUM).fit(trB)
XB = {k: encB.transform(v) for k, v in (("train", trB), ("val", vaB), ("test", teB))}
yB = {"train": trB.wait.values, "val": vaB.wait.values, "test": teB.wait.values}
print(f"학습 {len(trB):,} / 검증 {len(vaB):,} / 평가(2026) {len(teB):,}대")
pd.DataFrame({"2025 대기일": trB_all.wait.describe(), "2026 대기일": teB.wait.describe()}).round(2).T

# %% [markdown]
# ## B-2. 학습과 비교

# %%
netB = TabularMLP(encB.sizes(), len(B_NUM))
histB = train(netB, XB, yB, nn.SmoothL1Loss())
predB = np.clip(predict(netB, XB["test"]), 0, 10)

oh = OneHotEncoder(handle_unknown="ignore", min_frequency=5).fit(trB_all[B_CAT].astype(str))
sc = StandardScaler().fit(trB_all[B_NUM].astype(float))
mk = lambda df: np.hstack([oh.transform(df[B_CAT].astype(str)).toarray(), sc.transform(df[B_NUM].astype(float))])
ridge = Ridge(alpha=1.0).fit(mk(trB_all), trB_all.wait)
predR = np.clip(ridge.predict(mk(teB)), 0, 10)

alg = bt26.set_index(["bl", "cntr"]).reindex(teB.set_index(["B/L-No", "Container-No"]).index)
predAlg = np.array([np.busday_count(s, d, busdaycal=cal) if (pd.notna(s) and pd.notna(d)) else np.nan
                    for s, d in zip(alg.start, alg.alg_date)], dtype=float).clip(0, 10)
ok = ~np.isnan(predAlg)
yt = yB["test"]
cmpB = pd.DataFrame([
    {"방법": "평균값(2025 평균 대기일)", "MAE(영업일)": mean_absolute_error(yt, np.full_like(yt, trB_all.wait.mean())),
     "±1일 이내(%)": (np.abs(yt - round(trB_all.wait.mean())) <= 1).mean() * 100},
    {"방법": "현재 알고리즘(규칙)", "MAE(영업일)": mean_absolute_error(yt[ok], predAlg[ok]),
     "±1일 이내(%)": (np.abs(yt[ok] - predAlg[ok]) <= 1).mean() * 100},
    {"방법": "선형 회귀(Ridge)", "MAE(영업일)": mean_absolute_error(yt, predR), "±1일 이내(%)": (np.abs(yt - np.round(predR)) <= 1).mean() * 100},
    {"방법": "PyTorch MLP", "MAE(영업일)": mean_absolute_error(yt, predB), "±1일 이내(%)": (np.abs(yt - np.round(predB)) <= 1).mean() * 100},
]).round(2)
print(f"B 에폭 {len(histB)}회에서 멈춤")

fig, axes = plt.subplots(1, 3, figsize=(16, 3.8), gridspec_kw={"wspace": 0.6})
axes[0].plot(histB.index + 1, histB["학습 손실"], color="#257de0", lw=2, label="학습")
axes[0].plot(histB.index + 1, histB["검증 손실"], color="#f47230", lw=2, ls="--", label="검증")
axes[0].set_xlabel("에폭"); axes[0].set_ylabel("손실(Smooth L1)"); axes[0].set_title("B. 학습 곡선"); axes[0].legend(frameon=False, loc="lower left")
colors = ["#b3b3b3", "#878787", "#257de0", "#f47230"]
b = axes[1].barh(cmpB.방법[::-1], cmpB["MAE(영업일)"][::-1], color=colors[::-1], height=0.55)
axes[1].bar_label(b, labels=[f"{v:.2f}" for v in cmpB["MAE(영업일)"][::-1]], padding=3)
axes[1].set_xlabel("2026년 평균 절대 오차(영업일, 낮을수록 좋음)"); axes[1].set_title("B. 대기일을 누가 더 정확히 맞히나?")
bins = np.arange(-0.5, 11.5, 1)
axes[2].hist(yt, bins=bins, color="#b3b3b3", label="실제")
axes[2].hist(np.round(predB), bins=bins, histtype="step", lw=2, color="#f47230", label="PyTorch 예측")
axes[2].set_xlabel("대기일(영업일)"); axes[2].set_ylabel("컨테이너(대)"); axes[2].set_title("B. 실제 vs 예측 분포")
axes[2].legend(frameon=False)
save(fig, "10_torch_B_compare")
cmpB

# %% [markdown]
# ## 결과 해석 (2026-12-14 실행, PyTorch 2.15.0 CPU)
#
# **A. 센터 분류 — 신경망도 거의 나아지지 않았습니다.**
# - 2026년 균형 정확도: 규칙 55.9%, 로지스틱 57.3%, PyTorch 56.7%. AUC는 PyTorch 0.60, 로지스틱 0.59입니다.
# - 세 방법 모두 무작위(50%)보다 조금 나은 수준이고, 서로의 차이는 1~2%p로 작습니다.
# - PyTorch의 일반 정확도(62.1%)가 가장 높아 보이지만, 신규통합으로 더 많이 찍은 결과입니다. 실제 옥천 건을 맞힌 비율은 37.9%로 세 방법 중 가장 낮습니다.
# - 해석: 신규통합과 옥천을 가르는 이유(그날의 재고·현장 사정 같은 담당자 판단)가 데이터에 없기 때문입니다. 모델을 더 복잡하게 만들어도 없는 정보는 배울 수 없습니다.
#
# **B. 이송 대기일 예측 — 신경망이 가장 부정확했습니다.**
# - 2026년 평균 절대 오차(MAE): 현재 알고리즘 1.42영업일(±1일 이내 62.5%) < Ridge 1.67 < 평균값 1.69 < PyTorch 1.76(±1일 이내 47.6%).
# - 학습 곡선을 보면 학습 손실은 계속 줄지만 검증 손실은 2에폭 이후 0.65~0.74에서 오르내리기만 합니다. 컨테이너 한 대의 정보만으로는 더 배울 것이 없다는 뜻이고, 그래서 17에폭에서 조기 종료됐습니다.
# - 예측값이 1~2일에 몰려 있어 실제 분포(0일이 가장 많고 길게는 10일)를 따라가지 못합니다. 2026년은 대기일 평균(1.98일)과 흩어짐(표준편차 2.08)이 2025년(1.74일, 1.50)보다 커서, 2025년으로 배운 모델에 더 불리했습니다.
# - 해석: 대기일은 그날 몇 대가 몰렸는지, 센터 CAPA가 얼마나 남았는지에 따라 정해집니다. 현재 알고리즘은 날짜별 CAPA를 한 대씩 채워 가며 이 줄 서기를 직접 계산하므로, 개별 특징만 보는 회귀·신경망보다 정확합니다.
#
# **결론**
# - 배정 로직은 지금처럼 **규칙 기반 알고리즘을 유지**합니다. PyTorch 신경망은 같은 조건(2025 학습 → 2026 평가)에서 규칙을 넘지 못했습니다.
# - 정확도를 더 올리려면 모델보다 **데이터**가 필요합니다. 예: 센터별 재고·작업 인원, 담당자가 센터를 바꾼 이유.
# - 신경망을 다시 쓴다면 개별 예측보다, 같은 날 도착 물량과 남은 CAPA를 특징으로 넣은 '줄 서기' 정보와 함께 쓰는 쪽이 의미가 있습니다.

# %%
summary = {
    "A 균형 정확도(%)": cmpA.set_index("방법")["균형 정확도(%)"].to_dict(),
    "B MAE(영업일)": cmpB.set_index("방법")["MAE(영업일)"].to_dict(),
    "A 에폭": len(histA), "B 에폭": len(histB), "PyTorch": torch.__version__,
}
summary
