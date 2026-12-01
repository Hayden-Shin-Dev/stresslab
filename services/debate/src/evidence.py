"""근거 묶음(evidence bundle) 조립.

입력
  stress_run : Stress Engine 결과. assets[]는 scenario_examples.json의 종목 레코드 형식
               (analytics/validation/tail_reliability_20261103/scenario_examples.json).
               portfolio는 ML에서 추가 예정인 포트폴리오 블록(VaR/ES, ES 기여도, 분산 효과). 없으면 None.
  snapshot   : 시장 상태 스냅샷 (contracts/realtime market_state_snapshot v2). 없으면 None.
  disclosures: DART 공시 조회 결과 (disclosures.DartDisclosures.recent). 없으면 None.
  news       : 웹 뉴스 검색 결과 (news.WebNews.recent). 없으면 None.

출력
  묶음 전체(dict). D_sources/S_sources에 ID(D1, S1 …)를 붙이고 역할별 범위(role_scope)를 표시합니다.
  묶음은 만든 뒤 바꾸지 않고, 같은 토론의 모든 발언이 같은 묶음을 봅니다.

숫자는 계산하지 않고 원본 값을 그대로 옮깁니다. (도구 API README: 별도 손익 계산 금지)
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Optional

ALL = ["macro", "market", "risk", "portfolio"]
MAX_ASSETS = 20          # 한 묶음에 넣을 종목 수 상한 (보유 금액 큰 순)
MAX_HISTORY_PER_ASSET = 2

SHOCK_UNITS = {"shock_fx": ("scenario_shock_usdkrw", "%"), "shock_rate": ("scenario_shock_us10y", "bp"),
               "shock_oil": ("scenario_shock_wti", "%"), "shock_vix": ("scenario_shock_vix", "pt")}
MACRO_FEATURES = {  # input_features 중 시장 공통 상태 (종목마다 같은 값)
    "market_trend20": "%", "market_vol20": "%", "fx_trend20": "%", "rate_level": "%",
    "oil_level": "USD/bbl", "vix_level": "pt", "kr3y_level": "%", "kr3y_change20": "bp",
}


# 모델이 본문에서 쓸 한국어 지표 이름. metric_id가 접두어로 시작하면 해당 이름을 씁니다.
LABELS = {
    "dart_detail": "DART 주요사항보고서 상세 항목(원본 항목명, 원·주·% 혼재)",
    "scenario_shock_usdkrw": "원/달러 환율의 5거래일 누적 변화 가정(오늘 대비 5거래일 뒤)",
    "scenario_shock_us10y": "미국 10년 금리의 5거래일 누적 변화 가정(오늘 대비 5거래일 뒤)",
    "scenario_shock_wti": "국제 유가(WTI)의 5거래일 누적 변화 가정(오늘 대비 5거래일 뒤)",
    "scenario_shock_vix": "미국 증시 불안 지수(VIX)의 5거래일 누적 변화 가정(오늘 대비 5거래일 뒤)",

    "model_service_mode": "모델 운영 상태",
    "model_nominal_probability_approved": "모델 구간을 실제 확률로 읽어도 되는지",
    "model_joint_support_certified": "여러 충격이 한꺼번에 온 경우의 신뢰도",
    "model_contributions_are_causal": "충격별 기여를 원인으로 읽어도 되는지",

    "state_market_trend20": "시장 20일 흐름",
    "state_market_vol20": "시장 20일 변동 폭",
    "state_fx_trend20": "환율 20일 흐름",
    "state_rate_level": "미국 10년 금리 수준",
    "state_oil_level": "국제 유가(WTI) 수준",
    "state_vix_level": "미국 증시 불안 지수(VIX) 수준",
    "state_kr3y_level": "한국 3년 국채 금리",
    "state_kr3y_change20": "한국 3년 국채 금리 20일 변화",

    "conditional_center_return": "시나리오 예상 수익률",
    "zero_shock_center_return": "충격이 없을 때 예상 수익률",
    "scenario_difference": "충격으로 달라진 수익률",
    "model_contribution_shock_fx": "환율 충격 기여",
    "model_contribution_shock_rate": "금리 충격 기여",
    "model_contribution_shock_oil": "유가 충격 기여",
    "model_contribution_shock_vix": "미국 증시 불안 지수(VIX) 충격 기여",

    "model_q10_return": "하위 10% 예상 수익률",
    "model_q90_return": "상위 10% 예상 수익률",
    "model_interval_lower_return": "모델 90% 구간 하단 수익률",
    "model_interval_upper_return": "모델 90% 구간 상단 수익률",
    "model_interval_lower_pnl": "모델 90% 구간 하단 손익",
    "model_return_basis": "수익률 기준",
    "model_package": "모델 패키지·입력 기준",
    "conservative_lower_reference_return": "보수적으로 본 하단 참고 수익률",
    "outside_training_marginal_range": "학습 범위를 벗어난 충격",
    "historical_observed_return": "비슷한 과거 상황의 실제 수익률",

    "holding_value": "보유 금액",
    "center_pnl": "예상 손익",
    "conservative_lower_pnl": "보수적으로 본 하단 참고 손익",

    "holding_weight": "보유 비중(전체 보유 금액 대비)",
    "center_pnl_share": "전체 예상 손익 중 이 종목 몫(종목 손익 ÷ 전체 손익)",

    "portfolio_holding_value_krw": "전체 보유 금액",
    "portfolio_center_pnl_krw": "전체 예상 손익(종목별 예상 손익의 합)",
    "portfolio_center_return": "전체 예상 수익률(전체 예상 손익 ÷ 전체 보유 금액)",
    "portfolio_asset_count": "보유 종목 수",

    "intraday_market_phase": "분석 시점의 장 상태",
    "intraday_valid_asset_count": "장중 분석된 종목 수",
    "intraday_universe": "장중 분석 대상 종목",
    "intraday_declining_ratio": "장중 최근 5분간 하락한 종목 비율",
    "intraday_mean_return_5m": "장중 최근 5분 평균 수익률",
    "intraday_mean_return_since_previous_close": "장중 전일 종가 대비 평균 수익률",
    "intraday_mean_return_since_open": "장중 오늘 시가 대비 평균 수익률",
    "intraday_mean_correlation_60m": "장중 최근 1시간 종목 간 움직임 유사도",
    "intraday_joint_down_ratio_60m": "장중 최근 1시간 중 대부분 종목이 함께 떨어진 시간 비율",
    "intraday_sector_mean_return_5m": "장중 업종 최근 5분 평균 수익률",
    "intraday_sector_mean_return_since_previous_close": "장중 업종 전일 종가 대비 수익률",
    "intraday_asset_return_since_previous_close": "장중 종목 전일 종가 대비 수익률",
    "intraday_asset_return_since_open": "장중 종목 오늘 시가 대비 수익률",
    "intraday_signal_": "장중 시장 경고 신호",
    "intraday_applied_to_daily_ml": "오늘 장중 흐름이 5거래일 예측에 들어갔는지",
}


# 참·거짓 값은 모델이 true/false를 그대로 옮기지 않도록 사람이 읽는 문장으로 바꿔서 넣습니다.
# 원래 값은 flag_value에 남겨 규칙 판단에 씁니다.
FLAG_TEXT = {
    "model_nominal_probability_approved": ("모델 구간을 실제 확률처럼 읽어도 됨",
                                           "모델 구간은 참고용이며 실제 확률로 단정하면 안 됨"),
    "model_joint_support_certified": ("이번처럼 여러 충격이 함께 온 경우도 과거 자료로 확인됨",
                                      "이번처럼 여러 충격이 한꺼번에 오는 경우는 과거 자료에 드물어 결과를 강하게 일반화하기 어려움"),
    "model_contributions_are_causal": ("충격별 기여를 원인으로 읽어도 됨",
                                       "충격별 기여는 모델 계산상의 몫이며 원인이라고 단정할 수 없음"),
    "intraday_applied_to_daily_ml": ("오늘 장중 흐름이 5거래일 예측에 반영됨",
                                     "오늘 장중 흐름은 5거래일 예측에 들어가지 않으며 따로 참고하는 정보임"),
    "intraday_signal_": ("경고 신호가 켜짐", "경고 신호가 꺼져 있음"),
}
HORIZON_TEXT = {"scenario_assumption": "오늘부터 5거래일 뒤까지의 누적 변화", "state_at_t0": "분석 기준일의 시장 상태",
                "intraday_snapshot": "오늘 장중", "disclosure": "공시"}


def plain_flag(metric_id: str, value: bool) -> str:
    for key, (yes, no) in FLAG_TEXT.items():
        if metric_id == key or (key.endswith("_") and metric_id.startswith(key)):
            return yes if value else no
    return "예" if value else "아니오"


def plain_horizon(h: str) -> str:
    if isinstance(h, str) and h.startswith("D+") and h[2:].isdigit():
        return f"{h[2:]}거래일 뒤"
    return HORIZON_TEXT.get(h, h)


def plain_time(t):
    """ISO 시각(2026-11-18T06:20:00Z)을 한국 시각 '11월 18일 15시 20분'으로. 날짜만 있으면 그대로."""
    if not isinstance(t, str) or "T" not in t:
        return t
    from datetime import datetime, timedelta, timezone
    try:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        return t
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    k = dt.astimezone(timezone(timedelta(hours=9)))
    return f"{k.month}월 {k.day}일 {k.hour}시 {k.minute}분"


SHOCK_NAMES = {"shock_fx": "원/달러 환율", "shock_rate": "미국 10년 금리", "shock_oil": "국제 유가(WTI)",
               "shock_vix": "미국 증시 불안 지수(VIX)", "fx_pct": "원/달러 환율", "us_rate_bp": "미국 10년 금리",
               "wti_pct": "국제 유가(WTI)", "vix_points": "미국 증시 불안 지수(VIX)"}
OUT_OF_RANGE_UNKNOWN = "확인할 수 없음(이 모델 결과에는 충격이 학습 범위 안인지 알려 주는 정보가 없음)"


def out_of_range(v) -> tuple:
    """학습 범위를 벗어난 충격: (value, unit, checked 여부). 없음과 확인 불가를 구별합니다."""
    if v is None:
        return OUT_OF_RANGE_UNKNOWN, "text"
    if isinstance(v, str):
        v = [x for x in v.replace("|", ";").split(";") if x.strip()]
    if not isinstance(v, (list, tuple)):
        return OUT_OF_RANGE_UNKNOWN, "text"
    if not v:
        return "없음(이번 충격은 모두 학습 자료 범위 안)", "text"
    return [SHOCK_NAMES.get(str(x).strip(), str(x).strip()) for x in v], "list"


def label_for(metric_id: str) -> str:
    if metric_id in LABELS:
        return LABELS[metric_id]
    for key, name in LABELS.items():
        if key.endswith("_") and metric_id.startswith(key):
            return f"{name}({metric_id[len(key):]})"
    return metric_id


class _Builder:
    def __init__(self, as_of: str, horizon: str):
        self.d: list[dict] = []
        self.s: list[dict] = []
        self.as_of = as_of
        self.horizon = horizon

    def add_d(self, metric_id, value, unit, roles, record_id, asset=None, horizon=None, **extra):
        if value is None:   # 제공되지 않은 값은 근거에 넣지 않음 (모델마다 주는 항목이 다름)
            return
        if isinstance(value, bool):
            extra["flag_value"] = value
            value, unit = plain_flag(metric_id, value), "text"
        for k, v in list(extra.items()):
            if isinstance(v, bool) and k != "flag_value":
                extra[k] = "예" if v else "아니오"
        item = {
            "id": f"D{len(self.d) + 1}",
            "metric_id": metric_id,
            "label": label_for(metric_id),
            "value": value,
            "unit": unit,
            "horizon": plain_horizon(horizon or self.horizon),
            "as_of": plain_time(extra.pop("as_of", self.as_of)),
            "quality": extra.pop("quality", "model_output"),
            "record_id": record_id,
            "role_scope": list(roles),
        }
        if asset:
            item["asset_id"], item["asset_name"] = asset
        item.update(extra)
        self.d.append(item)

    def add_s(self, doc_id, title, excerpt, roles, source_uri, **extra):
        self.s.append({"id": f"S{len(self.s) + 1}", "doc_id": doc_id, "title": title, "excerpt": excerpt,
                       "source_uri": source_uri, **extra, "role_scope": list(roles)})


# 공통 API 분석 결과에는 종목 이름이 없어서 근거 문장용 이름을 둡니다 (코스피 시가총액 상위 20).
ASSET_NAMES = {
    "005930": "삼성전자", "000660": "SK하이닉스", "373220": "LG에너지솔루션", "207940": "삼성바이오로직스",
    "005380": "현대차", "005935": "삼성전자우", "000270": "기아", "068270": "셀트리온", "105560": "KB금융",
    "012450": "한화에어로스페이스", "034020": "두산에너빌리티", "055550": "신한지주", "028260": "삼성물산",
    "012330": "현대모비스", "402340": "SK스퀘어", "032830": "삼성생명", "086790": "하나금융지주",
    "006400": "삼성SDI", "009150": "삼성전기", "034730": "SK",
}


def _holding(rec: dict) -> float:
    return float(rec.get("holding_value_krw") or rec.get("holding_krw_example") or 0)


def bundle_assets(stress_run: dict) -> list[str]:
    """근거 묶음에 들어갈 종목 코드 (보유 금액 큰 순, 최대 MAX_ASSETS). 공시 조회 대상과 같습니다."""
    return [a for a, _ in bundle_asset_names(stress_run)]


def bundle_asset_names(stress_run: dict) -> list[tuple[str, str]]:
    """(종목코드, 종목명). 웹 뉴스 검색어에 씁니다."""
    top = sorted(stress_run.get("assets", []), key=_holding, reverse=True)[:MAX_ASSETS]
    return [(a["asset"], a.get("name") or ASSET_NAMES.get(a["asset"], a["asset"])) for a in top]


def _num(v) -> Optional[float]:
    try:
        return None if v is None or isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        return None


def _add_portfolio(b: "_Builder", run_id: str, stress_run: dict, all_assets: list[dict], shown: list[dict]) -> None:
    held = [a for a in all_assets if _holding(a) > 0]
    pf = stress_run.get("portfolio") or {}
    total = _num(pf.get("holding_value_krw"))
    if total is None and held:
        total = sum(_holding(a) for a in held)
    pnl = _num(pf.get("center_pnl_krw"))
    if pnl is None and held and all(_num(a.get("center_pnl_krw")) is not None for a in held):
        pnl = sum(float(a["center_pnl_krw"]) for a in held)
    if not total:
        return
    source = "portfolio_block" if "holding_value_krw" in pf else "sum_of_assets"
    roles = ["portfolio", "risk"]
    b.add_d("portfolio_holding_value_krw", round(total), "KRW", roles, f"{run_id}/portfolio/holding_value_krw",
            quality="user_input", computed_from=source)
    b.add_d("portfolio_asset_count", len(held), "count", roles, f"{run_id}/portfolio/asset_count", quality="user_input")
    if pnl is not None:
        b.add_d("portfolio_center_pnl_krw", round(pnl), "KRW", roles, f"{run_id}/portfolio/center_pnl_krw",
                computed_from="portfolio_block" if "center_pnl_krw" in pf else "sum_of_assets")
        b.add_d("portfolio_center_return", round(pnl / total * 100, 2), "%", roles,
                f"{run_id}/portfolio/center_return", computed_from="center_pnl_krw/holding_value_krw")
    for rec in shown:
        h = _holding(rec)
        if not h:
            continue
        asset = (rec["asset"], rec.get("name") or ASSET_NAMES.get(rec["asset"], rec["asset"]))
        rid = f"{run_id}/assets/{rec['asset']}"
        b.add_d("holding_weight", round(h / total * 100, 2), "%", ["portfolio"], rid + "/weight", asset,
                quality="computed")
        p = _num(rec.get("center_pnl_krw"))
        if pnl and p is not None:
            b.add_d("center_pnl_share", round(p / pnl * 100, 1), "%", ["portfolio"], rid + "/pnl_share", asset,
                    quality="computed", note="종목 손익과 전체 손익의 부호가 다르면 음수, 손익이 섞이면 100%를 넘을 수 있음")


DISCLOSURE_ROLES = ["market", "risk", "portfolio"]
NEWS_ROLES = list(ALL)


def _add_regime(b: _Builder, snap: dict) -> dict:
    version, as_of, current = snap["snapshot_version"], snap["as_of"], snap["current"]
    names = {row["code"]: row["name"] for row in snap.get("regimes", [])}
    pending = current.get("pending_switch") or {}
    model = snap.get("model") or {}
    direction_rules = model.get("labeling") == "direction_v2"
    title = f"시장국면 스냅샷 · {as_of}"
    excerpt = [
        f"기준 거래일 {as_of} · 스냅샷 {version} · 확정 일별 자료",
        f"현재 확정 국면: {current.get('regime_name') or names.get(current.get('regime_code'), '미제공')}",
        f"현재 국면 시작일: {current.get('regime_since') or '미제공'}",
        f"판정 구간: {'순차 검증' if current.get('label_basis') == 'walk_forward' else '초기 학습 구간' if current.get('label_basis') == 'initial_in_sample' else '미제공'}",
        f"전환 확인 중: {pending.get('to_name') or names.get(pending.get('to_code'), '해당 없음')}",
        f"모델: {model.get('model_version') or '미제공'} · {model.get('method') or '방법 미제공'}",
    ]
    if direction_rules:
        state = current.get("vol_state") or {}
        excerpt.append(f"현재 변동성 상태: {state.get('name') or '미제공'}. 확정 국면 라벨은 방향 규칙으로 표시됩니다.")
    warnings = (snap.get("quality") or {}).get("warnings") or []
    excerpt.extend(f"자료 경고: {str(warning)[:240]}" for warning in warnings[:4])
    b.add_s(version, title, "\n".join(excerpt), ALL, "", kind="selected_regime",
            content_status="snapshot", published_at=as_of)
    source_id = b.s[-1]["id"]

    def number(metric, label, value, unit, horizon="확정 일별 자료"):
        if type(value) in (int, float) and math.isfinite(value):
            b.add_d(f"regime_{metric}", value, unit, ALL, f"regime/{version}/{metric}",
                    label=label, horizon=horizon, quality="valid", source_ref=source_id)

    probabilities = current.get("probabilities") or {}
    if direction_rules:
        state = current.get("vol_state") or {}
        number("vol_confidence", "현재 변동성 상태의 HMM 확률", state.get("probability"), "ratio")
        vol_probabilities = current.get("vol_probabilities") or {
            "low": probabilities.get("bull"), "mid": probabilities.get("sideways"), "high": probabilities.get("bear"),
        }
        for code, label in (("low", "저변동"), ("mid", "중변동"), ("high", "고변동")):
            number(f"vol_probability_{code}", f"{label} 상태의 HMM 확률", vol_probabilities.get(code), "ratio")
    else:
        number("confidence", "현재 확정 국면의 모델 확률", current.get("confidence"), "ratio")
        for code, value in probabilities.items():
            if code in names:
                number(f"probability_{code}", f"{names[code]} 현재 상태 모델 확률", value, "ratio")
    number("days", "현재 국면 지속 거래일", current.get("days_in_regime"), "거래일")
    number("changes_252d", "최근 252거래일 국면 전환 횟수", current.get("changes_last_252d"), "회")
    number("switch_days", "전환 후보 연속 거래일", pending.get("consecutive_days"), "거래일")
    number("switch_required", "전환 확정 필요 거래일", pending.get("required_days"), "거래일")
    for indicator in (current.get("indicators") or [])[:20]:
        metric, label = indicator["id"], indicator["label"]
        number(f"indicator_{metric}", label, indicator.get("value"), indicator.get("unit") or "")
        if metric != "kospi_close":
            number(f"percentile_{metric}", f"{label} 과거 백분위", indicator.get("percentile"), "%")

    for summary in (snap.get("summary") or [])[:3]:
        code = summary.get("regime_code")
        name = summary.get("regime_name") or names.get(code, code)
        for key, label, unit in (
            ("day_share", "관측일 비중", "ratio"), ("avg_run_days", "평균 지속 기간", "거래일"),
            ("ann_return_pct", "연환산 과거 수익률", "%"), ("ann_vol_pct", "연환산 과거 변동성", "%"),
        ):
            number(f"summary_{code}_{key}", f"{name} · {label}", summary.get(key), unit, "스냅샷 과거 표본")

    transitions = snap.get("transitions") or {}
    order = transitions.get("order") or []
    matrix = transitions.get("daily_frequency") or []
    for origin, row in zip(order[:3], matrix[:3]):
        for target, value in zip(order[:3], row[:3]):
            if origin in names and target in names:
                number(f"transition_{origin}_{target}", f"과거 빈도 · {names[origin]} → {names[target]}",
                       value, "ratio", "과거 인접 거래일")

    neighbors = (snap.get("similar") or {}).get("neighbors") or []
    if neighbors:
        lines = ["시장 지표가 가까웠던 과거 날짜와 당시 판정입니다. 이후 수익률은 제공되지 않습니다."]
        for row in neighbors[:5]:
            name = row.get("regime_name") or names.get(row.get("regime_code"), "미제공")
            date = row.get("date") or "날짜 미제공"
            basis = {"walk_forward": "순차 검증", "initial_in_sample": "초기 학습 구간"}.get(row.get("label_basis"), "판정 구간 미제공")
            lines.append(f"{date} · {name} · {basis}")
            number(f"similar_{date}_distance", f"{date} 유사도 거리", row.get("distance"), "표준화 거리", "유사 과거 날짜")
        b.add_s(f"{version}/similar", "시장국면 유사 과거 날짜", "\n".join(lines), ALL, "",
                kind="selected_regime", content_status="snapshot", published_at=as_of)

    return {"kind": "regime", "id": version, "title": title, "status": "ready",
            "content_status": "snapshot", "source_id": source_id, "published_at": as_of}


def build_bundle(debate_id: str, stress_run: dict, snapshot: Optional[dict],
                 disclosures: Optional[dict] = None, news: Optional[dict] = None, selected: Optional[list[dict]] = None,
                 *, regime: Optional[dict] = None) -> dict:
    run_id = stress_run["run_id"]
    all_assets = sorted(stress_run.get("assets", []), key=_holding, reverse=True)
    omitted = [a["asset"] for a in all_assets[MAX_ASSETS:]]
    assets = all_assets[:MAX_ASSETS]
    first = assets[0] if assets else {}
    b = _Builder(as_of=stress_run.get("state_date") or first.get("state_date", ""),
                 horizon=f"D+{stress_run.get('horizon_trading_days', 5)}")

    # ---- 공통: 시나리오 충격, 모델 상태 ------------------------------------
    shocks = stress_run.get("shocks") or first.get("shocks") or {}
    for key, (metric, unit) in SHOCK_UNITS.items():
        if key in shocks:
            b.add_d(metric, shocks[key], unit, ALL, f"{run_id}/shocks/{key}", horizon="scenario_assumption")
    for flag in ("service_mode", "nominal_probability_approved", "joint_support_certified", "contributions_are_causal"):
        if flag in first:
            b.add_d(f"model_{flag}", first[flag], "flag", ALL, f"{run_id}/model/{flag}", quality="model_metadata")
    if any(a.get("model_interval_90_return_pct") for a in assets):
        basis = (f"모델의 {stress_run.get('horizon_trading_days', 5)}거래일 단순수익률"
                 if first.get("return_basis") == "simple"
                 else "모델의 5거래일 로그수익률을 단순수익률로 바꾼 값(손익도 단순수익률 기준)")
        b.add_d("model_return_basis", basis, "label",
                ALL, f"{run_id}/model/return_basis", quality="model_metadata")
    mc = stress_run.get("model_context") or {}
    if mc.get("dataset_version") or mc.get("package_id"):
        b.add_d("model_package", " / ".join(str(x) for x in (mc.get("package_id"), mc.get("dataset_version"),
                                                              mc.get("as_of_trading_date")) if x),
                "label", ALL, f"{run_id}/model/package", quality="model_metadata")

    # ---- 거시: 시장 공통 입력 상태 -----------------------------------------
    feats = first.get("input_features", {})
    for key, unit in MACRO_FEATURES.items():
        if key in feats:
            b.add_d(f"state_{key}", feats[key], unit, ["macro"], f"{run_id}/state/{key}",
                    horizon="state_at_t0", quality="observed_input")

    # ---- 종목별 -----------------------------------------------------------
    for rec in assets:
        asset = (rec["asset"], rec.get("name") or ASSET_NAMES.get(rec["asset"], rec["asset"]))
        rid = f"{run_id}/assets/{rec['asset']}"
        b.add_d("conditional_center_return", rec["conditional_center_return_pct"], "%", ALL, rid + "/center", asset)
        b.add_d("zero_shock_center_return", rec.get("zero_shock_center_pct"), "%", ["macro", "risk"], rid + "/zero", asset)
        b.add_d("scenario_difference", rec.get("scenario_difference_pp"), "%p", ["macro", "risk", "portfolio"], rid + "/diff", asset)
        for shock, v in (rec.get("model_contributions_pp") or {}).items():
            if v:  # 0인 충격 기여는 넣지 않음
                b.add_d(f"model_contribution_{shock}", v, "%p", ["macro", "risk", "portfolio"], f"{rid}/contrib/{shock}", asset)
        b.add_d("model_q10_return", rec.get("model_q10_pct"), "%", ["risk"], rid + "/q10", asset)
        b.add_d("model_q90_return", rec.get("model_q90_pct"), "%", ["risk"], rid + "/q90", asset)
        iv = rec.get("model_interval_90_return_pct") or {}
        if iv.get("lower") is not None:   # 연구용 ML(공통 API): 종목별 90% 명목 구간 (q10/q90 아님)
            b.add_d("model_interval_lower_return", round(iv["lower"], 4), "%", ["risk", "portfolio"],
                    rid + "/interval_lower", asset, interval_level_pct=90)
            b.add_d("model_interval_upper_return", None if iv.get("upper") is None else round(iv["upper"], 4),
                    "%", ["risk"], rid + "/interval_upper", asset, interval_level_pct=90)
            if _holding(rec):
                b.add_d("model_interval_lower_pnl", round(_holding(rec) * iv["lower"] / 100), "KRW",
                        ["portfolio", "risk"], rid + "/interval_lower_pnl", asset)
        b.add_d("conservative_lower_reference_return", rec.get("conservative_lower_reference_pct"), "%",
                ["risk", "portfolio"], rid + "/guard", asset)
        # 필드가 없으면(현재 CatBoost API) '없음'이 아니라 '확인할 수 없음'으로 넣습니다.
        # 빈 목록으로 바꾸면 AI가 "학습 범위를 벗어난 충격은 없다"고 잘못 말할 수 있습니다.
        b.add_d("outside_training_marginal_range", *out_of_range(rec.get("outside_training_marginal_range")),
                ["macro", "risk"], rid + "/support", asset, quality="model_metadata")
        for i, h in enumerate((rec.get("historical_examples") or [])[:MAX_HISTORY_PER_ASSET]):
            b.add_d("historical_observed_return", h.get("actual_return_pct"), "%", ["risk"], f"{rid}/history/{i}",
                    asset, horizon=f"{h.get('start')}~{h.get('end')}", quality="observed_history",
                    observed_shocks=h.get("actual_shocks"))
        if _holding(rec):
            b.add_d("holding_value", _holding(rec), "KRW", ["portfolio"], rid + "/holding", asset, quality="user_input")
            b.add_d("center_pnl", rec.get("center_pnl_krw"), "KRW", ["portfolio"], rid + "/pnl", asset)
            b.add_d("conservative_lower_pnl", rec.get("conservative_lower_pnl_krw"), "KRW", ["portfolio", "risk"],
                    rid + "/guard_pnl", asset)

    # ---- 포트폴리오 합계 ---------------------------------------------------
    # 포트폴리오 쪽에서 받는 값은 전체 보유 금액(holding_value_krw)과 전체 중심 손익(center_pnl_krw) 둘뿐입니다.
    # VaR95·ES95·ES 기여도·분산 효과는 받지 않습니다(모델이 직접 계산하지도 않도록 프롬프트에 명시).
    # 블록이 없으면 종목 값을 더해 만듭니다. 비중·손익 몫·전체 수익률은 여기서 계산해 근거로 넣습니다
    # (검증기가 근거에 없는 숫자를 거절하므로 모델이 나눗셈을 하지 않게 합니다).
    _add_portfolio(b, run_id, stress_run, all_assets, assets)

    if first.get("interpretation"):
        b.add_s("stress-run-interpretation", "스트레스 결과 해석 기준", first["interpretation"], ALL, f"stress-run:{run_id}")

    # ---- 장중 시장 상태 ---------------------------------------------------
    snap_id = None
    if snapshot:
        snap_id = snapshot["snapshot_id"]
        m = snapshot.get("market", {})
        q = snapshot.get("quality_status", "unknown")
        def add_m(metric, value, unit, roles=("market",), **kw):
            key = (kw.get("asset") or (None,))[0] or kw.get("sector_id")
            rid = f"{snap_id}/{metric}" + (f"/{key}" if key else "")
            b.add_d(f"intraday_{metric}", value, unit, roles, rid, horizon="intraday_snapshot",
                    as_of=snapshot["as_of"], quality=q, **kw)
        add_m("market_phase", snapshot.get("market_phase"), "label")
        add_m("valid_asset_count", f"{snapshot.get('valid_asset_count')}/{snapshot.get('expected_asset_count')}", "count")
        add_m("universe", snapshot.get("universe_id"), "label", whole_kospi=snapshot.get("whole_kospi"))
        add_m("declining_ratio", snapshot.get("declining_ratio"), "ratio")
        add_m("mean_return_5m", m.get("mean_return_5m_pct"), "%")
        add_m("mean_return_since_previous_close", m.get("mean_return_since_previous_close_pct"), "%",
              previous_close_coverage=m.get("previous_close_coverage"))
        add_m("mean_return_since_open", m.get("mean_return_since_open_pct"), "%")
        add_m("mean_correlation_60m", m.get("mean_correlation_60m"), "corr", ("market", "risk", "portfolio"))
        add_m("joint_down_ratio_60m", m.get("joint_down_ratio_60m"), "ratio", ("market", "risk", "portfolio"))
        for sec in snapshot.get("sectors", []):
            add_m("sector_mean_return_5m", sec.get("mean_return_5m_pct"), "%", sector_id=sec.get("sector_id"),
                  direction=sec.get("recent_direction"), declining_ratio=sec.get("declining_ratio"))
            add_m("sector_mean_return_since_previous_close", sec.get("mean_return_since_previous_close_pct"), "%",
                  sector_id=sec.get("sector_id"), previous_close_coverage=sec.get("previous_close_coverage"))
        # 근거 묶음에 들어간 종목(보유 종목)의 오늘 움직임: 일봉 시나리오 결과와 맞대어 보기 위함
        names = {a["asset"]: a.get("name", a["asset"]) for a in assets}
        for row in snapshot.get("assets", []):
            aid = row.get("asset_id")
            if aid in names:
                add_m("asset_return_since_previous_close", row.get("return_since_previous_close_pct"), "%",
                      ("market", "portfolio"), asset=(aid, names[aid]))
                add_m("asset_return_since_open", row.get("return_since_open_pct"), "%",
                      ("market", "portfolio"), asset=(aid, names[aid]))
        for sig in snapshot.get("signals", []):
            add_m(f"signal_{sig.get('kind')}", sig.get("triggered"), "flag", value_observed=sig.get("value"),
                  threshold=sig.get("threshold"), rule_status=sig.get("status"))
        add_m("applied_to_daily_ml", snapshot.get("applied_to_daily_ml"), "flag", ALL)
        for i, text in enumerate(snapshot.get("limitations", [])):
            b.add_s(f"market-state-limitation-{i}", "장중 시장 상태의 한계", text, ["market"], f"market-state:{snap_id}")

    # ---- DART 공시 (제목·날짜·링크만) ---------------------------------------
    disc = disclosures or {"status": "not_requested", "window": None, "items": [], "errors": []}
    names = {a["asset"]: a.get("name", a["asset"]) for a in assets}
    for it in disc["items"]:
        if it["asset_id"] not in names:
            continue
        b.add_s(f"dart-{it['rcept_no']}", it["report_name"],
                f"{it['corp_name']}({it['asset_id']})이(가) {it['received_date']}에 DART에 낸 공시입니다. "
                f"제출인: {it.get('filer') or '미상'}. 공시 본문은 포함하지 않았습니다.",
                DISCLOSURE_ROLES, it["url"], kind="dart_disclosure", asset_id=it["asset_id"],
                asset_name=names[it["asset_id"]], published_date=it["received_date"], remark=it.get("remark"),
                **({"detail_type": it["detail_type"]} if it.get("detail_type") else {}))
        if it.get("detail"):
            b.add_d("dart_detail", it["detail"]["fields"], "mixed", DISCLOSURE_ROLES,
                    f"dart/{it['rcept_no']}/{it['detail']['endpoint']}", (it["asset_id"], names[it["asset_id"]]),
                    horizon="disclosure",
                    as_of=it["received_date"], quality="official_disclosure", report_type=it["detail_type"],
                    source_ref=b.s[-1]["id"])

    # ---- 웹 뉴스 (AI 요약 + 인용 링크) ---------------------------------------
    nw = news or {"status": "not_requested", "window": None, "items": [], "errors": [], "search_requests": 0}
    for it in nw["items"]:
        if it["asset_id"] not in names:
            continue
        b.add_s(f"news-{it['asset_id']}-{(nw['window'] or {}).get('to', '')}",
                f"{names[it['asset_id']]} 최근 뉴스 요약 (웹 검색, AI 요약)", it["summary"], NEWS_ROLES,
                it["citations"][0]["url"], kind="web_news", asset_id=it["asset_id"],
                asset_name=names[it["asset_id"]], window=nw["window"], citations=it["citations"],
                search_queries=it["search_queries"], search_query_urls=it["search_query_urls"])

    selected_status = []
    if regime is not None:
        b.as_of = regime["as_of"]
        selected_status.append(_add_regime(b, regime))
    for item in selected or []:
        status = {k: v for k, v in item.items() if k != "excerpt"}
        if item.get("status") == "ready" and item.get("excerpt"):
            b.add_s("selected-" + str(len(b.s)), item["title"], item["excerpt"], ALL,
                    item["url"], kind="selected_" + item["kind"], content_status=item.get("content_status"),
                    **{key: item[key] for key in ("preview_id", "publisher", "published_at", "truncated") if key in item})
            status["source_id"] = b.s[-1]["id"]
        selected_status.append(status)
    core = {
        "selected_sources": selected_status,
        "debate_id": debate_id,
        "run_id": run_id,
        "snapshot_id": snap_id,
        "state_date": b.as_of,
        "model_sha256": first.get("model_sha256"),
        "omitted_assets": omitted,
        "disclosure_status": {"status": disc["status"], "window": disc["window"], "errors": disc["errors"]},
        "news_status": {"status": nw["status"], "window": nw["window"], "errors": nw["errors"],
                        "search_requests": nw.get("search_requests", 0)},
        "D_sources": b.d,
        "S_sources": b.s,
    }
    digest = hashlib.sha256(json.dumps(core, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    core["evidence_bundle_id"] = "E-" + digest[:16]
    core["sha256"] = digest
    return core


def for_role(bundle: dict, role: str) -> tuple[list[dict], list[dict]]:
    """역할에게 보여줄 D/S 근거. role_scope는 모델 입력에서 뺍니다."""
    def strip(items):
        return [{k: v for k, v in it.items() if k != "role_scope"} for it in items if role in it["role_scope"]]
    return strip(bundle["D_sources"]), strip(bundle["S_sources"])


def ids_for_role(bundle: dict, role: str) -> set[str]:
    return {it["id"] for it in bundle["D_sources"] + bundle["S_sources"] if role in it["role_scope"]}
