import streamlit as st
import yfinance as yf
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from datetime import datetime, timedelta
from openai import OpenAI
import pypdf
import io
import requests
import zipfile
import xml.etree.ElementTree as ET
import smtplib
import os
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders

st.set_page_config(
    page_title="국내 주식 대시보드",
    page_icon="📈",
    layout="wide"
)

STOCKS = {
    "삼성전자": "005930.KS",
    "SK하이닉스": "000660.KS",
    "LG에너지솔루션": "373220.KS",
    "삼성바이오로직스": "207940.KS",
    "현대차": "005380.KS",
    "셀트리온": "068270.KS",
    "POSCO홀딩스": "005490.KS",
    "카카오": "035720.KS",
    "NAVER": "035420.KS",
    "기아": "000270.KS",
}

PERIOD_OPTIONS = {
    "1개월": "1mo",
    "3개월": "3mo",
    "6개월": "6mo",
    "1년": "1y",
    "2년": "2y",
}

st.title("📈 국내 주식 대시보드")
st.markdown("KOSPI 주요 종목 10개의 실시간 데이터를 제공합니다.")

with st.sidebar:
    st.header("🔑 API 설정")
    api_key = st.text_input(
        "OpenAI API Key",
        type="password",
        placeholder="sk-...",
        help="OpenAI 플랫폼에서 발급받은 API 키를 입력하면 하단 챗봇을 사용할 수 있습니다.",
    )

    st.divider()
    st.header("⚙️ 설정")
    selected_stocks = st.multiselect(
        "종목 선택",
        options=list(STOCKS.keys()),
        default=list(STOCKS.keys())[:5],
    )
    period_label = st.selectbox("기간 선택", options=list(PERIOD_OPTIONS.keys()), index=2)
    period = PERIOD_OPTIONS[period_label]

    st.divider()
    st.header("🏛️ DART API 설정")
    dart_api_key = st.text_input(
        "OpenDart API Key",
        type="password",
        placeholder="발급받은 DART API 키 입력",
        help="https://opendart.fss.or.kr 에서 발급",
    )

    st.divider()
    st.header("📂 PDF 업로드")
    uploaded_pdf = st.file_uploader(
        "PDF 파일을 업로드하면 챗봇이 내용을 참고합니다.",
        type=["pdf"],
        help="리포트, 공시, 뉴스 등 PDF를 올리면 주가 데이터와 함께 분석합니다.",
    )

    st.divider()
    st.header("📧 이메일 설정")
    smtp_sender  = st.text_input("발신 Gmail 계정", placeholder="example@gmail.com", key="smtp_sender")
    smtp_apppw   = st.text_input("Gmail 앱 비밀번호", type="password", placeholder="앱 비밀번호 16자리", key="smtp_apppw",
                                  help="Google 계정 → 보안 → 2단계 인증 → 앱 비밀번호에서 발급")
    smtp_receiver = st.text_input("수신자 이메일", placeholder="receiver@example.com", key="smtp_receiver")

    st.divider()
    st.markdown("**종목 코드 안내**")
    for name, ticker in STOCKS.items():
        st.caption(f"{name}: `{ticker}`")

if not selected_stocks:
    st.warning("사이드바에서 종목을 하나 이상 선택하세요.")
    st.stop()

@st.cache_data(ttl=300)
def load_stock_data(tickers: list, period: str):
    data = {}
    for name, ticker in tickers:
        try:
            stock = yf.Ticker(ticker)
            hist = stock.history(period=period)
            info = stock.info
            data[name] = {"hist": hist, "info": info}
        except Exception as e:
            data[name] = {"hist": pd.DataFrame(), "info": {}, "error": str(e)}
    return data

@st.cache_data(ttl=600)
def load_news(tickers: list) -> dict:
    """종목별 최신 뉴스 수집 (yfinance .news)"""
    news_data = {}
    for name, ticker in tickers:
        try:
            tk = yf.Ticker(ticker)
            raw = tk.news or []
            articles = []
            for item in raw[:10]:
                content = item.get("content", {})
                title   = content.get("title", item.get("title", ""))
                summary = content.get("summary", item.get("summary", ""))
                pub_at  = content.get("pubDate", "")
                provider= content.get("provider", {})
                source  = provider.get("displayName", "") if isinstance(provider, dict) else str(provider)
                # 링크
                click_url = content.get("clickThroughUrl", {})
                url = click_url.get("url", "") if isinstance(click_url, dict) else ""
                if not url:
                    canon = content.get("canonicalUrl", {})
                    url = canon.get("url", "") if isinstance(canon, dict) else ""
                # 발행 시각 파싱
                pub_str = ""
                if pub_at:
                    try:
                        dt = datetime.fromisoformat(pub_at.replace("Z", "+00:00"))
                        pub_str = dt.strftime("%Y-%m-%d %H:%M")
                    except Exception:
                        pub_str = str(pub_at)[:16]
                if title:
                    articles.append({
                        "title":   title,
                        "summary": summary,
                        "source":  source,
                        "pubDate": pub_str,
                        "url":     url,
                    })
            news_data[name] = articles
        except Exception as e:
            news_data[name] = []
    return news_data

ticker_pairs = [(name, STOCKS[name]) for name in selected_stocks]

with st.spinner("데이터를 불러오는 중..."):
    stock_data = load_stock_data(ticker_pairs, period)

# 현재가 카드
st.subheader("📊 현재 시세")
cols = st.columns(min(len(selected_stocks), 5))
for i, name in enumerate(selected_stocks):
    col = cols[i % 5]
    with col:
        info = stock_data[name]["info"]
        hist = stock_data[name]["hist"]
        if hist.empty:
            st.metric(label=name, value="데이터 없음")
            continue
        current_price = hist["Close"].iloc[-1]
        prev_price = hist["Close"].iloc[-2] if len(hist) > 1 else current_price
        change = current_price - prev_price
        change_pct = (change / prev_price) * 100
        st.metric(
            label=name,
            value=f"₩{current_price:,.0f}",
            delta=f"{change_pct:+.2f}%",
        )

st.divider()

# 주가 차트
st.subheader("📉 주가 추이")
tab1, tab2 = st.tabs(["라인 차트", "캔들스틱 차트"])

with tab1:
    fig = go.Figure()
    for name in selected_stocks:
        hist = stock_data[name]["hist"]
        if hist.empty:
            continue
        fig.add_trace(go.Scatter(
            x=hist.index,
            y=hist["Close"],
            name=name,
            mode="lines",
            hovertemplate=f"<b>{name}</b><br>날짜: %{{x|%Y-%m-%d}}<br>종가: ₩%{{y:,.0f}}<extra></extra>",
        ))
    fig.update_layout(
        height=450,
        xaxis_title="날짜",
        yaxis_title="주가 (원)",
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=0, r=0, t=30, b=0),
    )
    st.plotly_chart(fig, use_container_width=True)

with tab2:
    candle_stock = st.selectbox("캔들스틱 종목 선택", selected_stocks, key="candle_select")
    hist = stock_data[candle_stock]["hist"]
    if not hist.empty:
        fig_candle = go.Figure(data=[go.Candlestick(
            x=hist.index,
            open=hist["Open"],
            high=hist["High"],
            low=hist["Low"],
            close=hist["Close"],
            name=candle_stock,
            increasing_line_color="#FF4B4B",
            decreasing_line_color="#1E90FF",
        )])
        fig_candle.update_layout(
            height=450,
            xaxis_title="날짜",
            yaxis_title="주가 (원)",
            xaxis_rangeslider_visible=False,
            margin=dict(l=0, r=0, t=30, b=0),
        )
        st.plotly_chart(fig_candle, use_container_width=True)
    else:
        st.warning(f"{candle_stock} 데이터를 불러올 수 없습니다.")

st.divider()

# 거래량 차트
st.subheader("📦 거래량")
fig_vol = go.Figure()
for name in selected_stocks:
    hist = stock_data[name]["hist"]
    if hist.empty:
        continue
    fig_vol.add_trace(go.Bar(
        x=hist.index,
        y=hist["Volume"],
        name=name,
        opacity=0.7,
    ))
fig_vol.update_layout(
    height=300,
    barmode="group",
    xaxis_title="날짜",
    yaxis_title="거래량",
    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    margin=dict(l=0, r=0, t=30, b=0),
)
st.plotly_chart(fig_vol, use_container_width=True)

st.divider()

# 수익률 비교
st.subheader("📊 수익률 비교")
returns = {}
for name in selected_stocks:
    hist = stock_data[name]["hist"]
    if not hist.empty and len(hist) > 1:
        ret = (hist["Close"].iloc[-1] / hist["Close"].iloc[0] - 1) * 100
        returns[name] = round(ret, 2)

if returns:
    returns_df = pd.DataFrame(list(returns.items()), columns=["종목", "수익률(%)"])
    returns_df = returns_df.sort_values("수익률(%)", ascending=False)
    fig_ret = px.bar(
        returns_df,
        x="종목",
        y="수익률(%)",
        color="수익률(%)",
        color_continuous_scale=["#1E90FF", "#FFFFFF", "#FF4B4B"],
        color_continuous_midpoint=0,
        text="수익률(%)",
    )
    fig_ret.update_traces(texttemplate="%{text:.2f}%", textposition="outside")
    fig_ret.update_layout(
        height=350,
        coloraxis_showscale=False,
        margin=dict(l=0, r=0, t=30, b=0),
    )
    st.plotly_chart(fig_ret, use_container_width=True)

st.divider()

# 상세 데이터 테이블
st.subheader("📋 상세 데이터")
table_data = []
for name in selected_stocks:
    hist = stock_data[name]["hist"]
    if hist.empty:
        continue
    row = {
        "종목명": name,
        "티커": STOCKS[name],
        "현재가 (₩)": f"{hist['Close'].iloc[-1]:,.0f}",
        "시가 (₩)": f"{hist['Open'].iloc[-1]:,.0f}",
        "고가 (₩)": f"{hist['High'].iloc[-1]:,.0f}",
        "저가 (₩)": f"{hist['Low'].iloc[-1]:,.0f}",
        "거래량": f"{hist['Volume'].iloc[-1]:,.0f}",
        f"{period_label} 수익률": f"{returns.get(name, 0):+.2f}%",
    }
    table_data.append(row)

if table_data:
    st.dataframe(pd.DataFrame(table_data), use_container_width=True, hide_index=True)

st.divider()

# ── 기업 뉴스 ──────────────────────────────────────────────────────────────
st.subheader("📰 기업 관련 뉴스")

news_col1, news_col2 = st.columns([2, 1])
with news_col1:
    news_stock = st.selectbox(
        "뉴스 조회 종목",
        options=selected_stocks,
        key="news_stock_select",
    )
with news_col2:
    news_count = st.slider("표시 기사 수", min_value=3, max_value=10, value=5, key="news_count")

with st.spinner("뉴스를 불러오는 중..."):
    all_news = load_news(ticker_pairs)

news_tab1, news_tab2 = st.tabs(["📋 선택 종목 뉴스", "🗞️ 전체 종목 뉴스 모아보기"])

with news_tab1:
    articles = all_news.get(news_stock, [])
    if not articles:
        st.info(f"{news_stock} 관련 뉴스를 찾을 수 없습니다.")
    else:
        for i, art in enumerate(articles[:news_count]):
            with st.container():
                title_md = f"[{art['title']}]({art['url']})" if art["url"] else art["title"]
                st.markdown(f"#### {title_md}")
                meta_parts = []
                if art["source"]:  meta_parts.append(f"🏢 {art['source']}")
                if art["pubDate"]: meta_parts.append(f"🕐 {art['pubDate']}")
                if meta_parts:
                    st.caption("  |  ".join(meta_parts))
                if art["summary"]:
                    st.markdown(f"> {art['summary'][:200]}{'...' if len(art['summary']) > 200 else ''}")
                if i < news_count - 1:
                    st.markdown("---")

with news_tab2:
    all_articles_flat = []
    for name in selected_stocks:
        for art in all_news.get(name, [])[:3]:
            all_articles_flat.append({"종목": name, **art})

    if not all_articles_flat:
        st.info("뉴스 데이터를 불러올 수 없습니다.")
    else:
        # 발행일 기준 정렬
        all_articles_flat.sort(key=lambda x: x["pubDate"], reverse=True)
        for art in all_articles_flat[:20]:
            col_a, col_b = st.columns([1, 6])
            with col_a:
                st.markdown(f"**{art['종목']}**")
                if art["pubDate"]:
                    st.caption(art["pubDate"])
            with col_b:
                title_md = f"[{art['title']}]({art['url']})" if art["url"] else art["title"]
                st.markdown(title_md)
                if art["source"]:
                    st.caption(art["source"])
            st.markdown("---")

st.divider()

# ── DART 공시 정보 ─────────────────────────────────────────────────────────
st.subheader("🏛️ DART 공시 정보")

# DART 종목명 → corp_code 매핑 (10개 종목 하드코딩 기본값)
# stock_code 기준으로 직접 확인한 corp_code (CSV 매칭 보조용)
DART_CORP_CODE_DEFAULT = {
    "삼성전자":       "00126380",
    "SK하이닉스":     "00164779",
    "LG에너지솔루션": "01515323",
    "삼성바이오로직스":"00877059",
    "현대차":         "00164742",
    "셀트리온":       "00421045",
    "POSCO홀딩스":    "00155319",
    "카카오":         "00258801",
    "NAVER":          "00266961",
    "기아":           "00106641",
}

# 대시보드 종목명 → CSV corp_name 매핑 (표기 불일치 해소)
DART_NAME_ALIAS = {
    "현대차":         "현대자동차",
    "기아":           "기아",
    "LG에너지솔루션": "LG에너지솔루션",
    "POSCO홀딩스":    "POSCO홀딩스",
    "카카오":         "카카오",
}

DART_REPORT_TYPES = {
    "전체":       "",
    "정기보고서": "A",
    "주요사항":   "B",
    "발행공시":   "C",
    "지분공시":   "D",
    "기타공시":   "E",
    "외부감사":   "F",
    "펀드공시":   "G",
    "자산유동화": "H",
    "거래소공시": "I",
    "공정위공시": "J",
}

@st.cache_data(ttl=3600, show_spinner=False)
def load_corpcode_from_dart(api_key: str) -> dict:
    """DART에서 corp_code XML 다운로드 → {회사명: corp_code} 딕셔너리"""
    url = f"https://opendart.fss.or.kr/api/corpCode.xml?crtfc_key={api_key}"
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            xml_data = z.read("CORPCODE.xml")
        root = ET.fromstring(xml_data)
        mapping = {}
        for item in root.findall("list"):
            name     = (item.findtext("corp_name") or "").strip()
            code     = (item.findtext("corp_code") or "").strip()
            stock_cd = (item.findtext("stock_code") or "").strip()
            if name and code:
                mapping[name] = {"corp_code": code, "stock_code": stock_cd}
        return mapping
    except Exception as e:
        return {"error": str(e)}

CORPCODE_CSV_PATH = os.path.join(os.path.dirname(__file__), "corpcode.csv")

@st.cache_data(ttl=3600, show_spinner=False)
def load_corpcode_from_csv(csv_path: str) -> dict:
    """corpcode.csv (corp_code, corp_name, stock_code 컬럼) → {회사명: {corp_code, stock_code}}"""
    try:
        df = pd.read_csv(csv_path, dtype=str, encoding="utf-8-sig")
        df.columns = [c.strip() for c in df.columns]
        result = {}
        for _, row in df.iterrows():
            name  = str(row.get("corp_name", "")).strip()
            code  = str(row.get("corp_code", "")).strip().zfill(8)
            stock = str(row.get("stock_code", "")).strip()
            if name and code:
                result[name] = {"corp_code": code, "stock_code": stock}
        return result
    except Exception as e:
        return {"error": str(e)}

@st.cache_data(ttl=300, show_spinner=False)
def fetch_dart_disclosures(api_key: str, corp_code: str, bgn_de: str, end_de: str, pblntf_ty: str) -> list:
    """DART 공시목록 조회"""
    params = {
        "crtfc_key": api_key,
        "corp_code":  corp_code,
        "bgn_de":     bgn_de,
        "end_de":     end_de,
        "page_count": "20",
    }
    if pblntf_ty:
        params["pblntf_ty"] = pblntf_ty
    try:
        resp = requests.get(
            "https://opendart.fss.or.kr/api/list.json",
            params=params, timeout=10
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") == "000":
            return data.get("list", [])
        return []
    except Exception:
        return []

@st.cache_data(ttl=300, show_spinner=False)
def fetch_dart_financial(api_key: str, corp_code: str, bsns_year: str, reprt_code: str) -> list:
    """DART 단일회사 재무정보 조회"""
    try:
        resp = requests.get(
            "https://opendart.fss.or.kr/api/fnlttSinglAcntAll.json",
            params={
                "crtfc_key":  api_key,
                "corp_code":  corp_code,
                "bsns_year":  bsns_year,
                "reprt_code": reprt_code,
                "fs_div":     "CFS",  # 연결재무제표
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("status") == "000":
            return data.get("list", [])
        return []
    except Exception:
        return []

# ── UI ────────────────────────────────────────────────────
if not dart_api_key:
    st.info("👈 사이드바에서 OpenDart API Key를 입력하면 공시 정보를 조회할 수 있습니다.")
else:
    # corp_code 매핑 로드 — 고정 경로 CSV 우선, 실패 시 DART API 다운로드
    if os.path.exists(CORPCODE_CSV_PATH):
        corp_map = load_corpcode_from_csv(CORPCODE_CSV_PATH)
        if "error" not in corp_map:
            st.caption(f"📁 corpcode.csv 로드 완료 — {len(corp_map):,}개 기업 ({CORPCODE_CSV_PATH})")
        else:
            st.warning(f"CSV 로드 실패: {corp_map['error']} — DART API로 재시도합니다.")
            corp_map = {}
    else:
        corp_map = {}

    if not corp_map:
        with st.spinner("DART에서 기업코드 다운로드 중..."):
            corp_map = load_corpcode_from_dart(dart_api_key)
        if "error" in corp_map:
            st.warning(f"기업코드 로드 실패: {corp_map['error']} — 하드코딩 기본값 사용")
            corp_map = {}
        else:
            st.caption(f"☁️ DART 기업코드 다운로드 완료 — {len(corp_map):,}개 기업")

    # stock_code → corp_code 역방향 인덱스 (빠른 조회용)
    stock_code_index = {
        v["stock_code"]: v["corp_code"]
        for v in corp_map.values()
        if v.get("stock_code") and v["stock_code"] not in ("nan", "")
    }

    def resolve_corp_code(name: str) -> str:
        """회사명으로 corp_code 조회.
        순서: ① 정확히 일치 ② alias 이름으로 재시도 ③ stock_code 역인덱스 ④ 부분 일치 ⑤ 하드코딩
        """
        # ① 정확 일치
        if name in corp_map:
            return corp_map[name]["corp_code"]
        # ② alias 매핑
        alias = DART_NAME_ALIAS.get(name, "")
        if alias and alias in corp_map:
            return corp_map[alias]["corp_code"]
        # ③ stock_code 역인덱스 (STOCKS 딕셔너리의 티커 앞 6자리)
        ticker_6 = STOCKS.get(name, "").replace(".KS", "").replace(".KQ", "")
        if ticker_6 in stock_code_index:
            return stock_code_index[ticker_6]
        # ④ 부분 일치 (corp_map이 클 경우 느릴 수 있으므로 마지막)
        for key, val in corp_map.items():
            if name in key or key in name:
                return val["corp_code"]
        # ⑤ 하드코딩 기본값
        return DART_CORP_CODE_DEFAULT.get(name, "")

    dart_tab1, dart_tab2 = st.tabs(["📋 공시 목록", "💰 재무 정보"])

    # ── 탭1: 공시 목록 ────────────────────────────────────
    with dart_tab1:
        d_col1, d_col2, d_col3, d_col4 = st.columns([2, 1, 1, 1])
        with d_col1:
            dart_stock = st.selectbox("종목 선택", selected_stocks, key="dart_stock")
        with d_col2:
            report_type_label = st.selectbox("공시 유형", list(DART_REPORT_TYPES.keys()), key="dart_rtype")
        with d_col3:
            bgn_date = st.date_input("시작일", value=datetime.now().replace(month=1, day=1).date(), key="dart_bgn")
        with d_col4:
            end_date = st.date_input("종료일", value=datetime.now().date(), key="dart_end")

        corp_code = resolve_corp_code(dart_stock)

        if not corp_code:
            st.warning(f"'{dart_stock}'의 corp_code를 찾을 수 없습니다.")
        else:
            st.caption(f"corp_code: `{corp_code}`")
            with st.spinner("공시 목록 조회 중..."):
                disclosures = fetch_dart_disclosures(
                    dart_api_key, corp_code,
                    bgn_date.strftime("%Y%m%d"),
                    end_date.strftime("%Y%m%d"),
                    DART_REPORT_TYPES[report_type_label],
                )

            if not disclosures:
                st.info("조회된 공시가 없습니다.")
            else:
                st.success(f"총 **{len(disclosures)}건** 조회됨")
                disc_rows = []
                for d in disclosures:
                    rcp_no = d.get("rcept_no", "")
                    url    = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcp_no}" if rcp_no else ""
                    disc_rows.append({
                        "접수일":    d.get("rcept_dt", ""),
                        "공시유형":  d.get("pblntf_ty_nm", ""),
                        "보고서명":  d.get("report_nm", ""),
                        "제출인":    d.get("flr_nm", ""),
                        "링크":      url,
                        "접수번호":  rcp_no,
                    })
                disc_df = pd.DataFrame(disc_rows)

                # 링크 클릭 가능한 형태로 표시
                for _, row in disc_df.iterrows():
                    c1, c2, c3, c4 = st.columns([1, 1.5, 4, 1.5])
                    with c1: st.caption(row["접수일"])
                    with c2: st.caption(row["공시유형"])
                    with c3:
                        if row["링크"]:
                            st.markdown(f"[{row['보고서명']}]({row['링크']})")
                        else:
                            st.markdown(row["보고서명"])
                    with c4: st.caption(row["제출인"])
                    st.markdown("---")

    # ── 탭2: 재무 정보 ───────────────────────────────────
    with dart_tab2:
        f_col1, f_col2, f_col3 = st.columns([2, 1, 1])
        with f_col1:
            fin_stock = st.selectbox("종목 선택", selected_stocks, key="dart_fin_stock")
        with f_col2:
            current_year = datetime.now().year
            bsns_year = st.selectbox("사업연도", [str(y) for y in range(current_year, current_year - 5, -1)], key="dart_year")
        with f_col3:
            reprt_map = {"1분기보고서": "11013", "반기보고서": "11012", "3분기보고서": "11014", "사업보고서": "11011"}
            reprt_label = st.selectbox("보고서 종류", list(reprt_map.keys()), index=3, key="dart_reprt")

        fin_corp_code = resolve_corp_code(fin_stock)
        if not fin_corp_code:
            st.warning(f"'{fin_stock}'의 corp_code를 찾을 수 없습니다.")
        else:
            st.caption(f"corp_code: `{fin_corp_code}`")
            with st.spinner("재무 데이터 조회 중..."):
                fin_data = fetch_dart_financial(dart_api_key, fin_corp_code, bsns_year, reprt_map[reprt_label])

            if not fin_data:
                st.info("재무 데이터가 없습니다. 사업연도·보고서 종류를 변경해보세요.")
            else:
                KEY_ACCOUNTS = {
                    "매출액": ["ifrs-full_Revenue", "dart_SalesOfGoods", "ifrs_Revenue"],
                    "영업이익": ["dart_OperatingIncomeLoss", "ifrs-full_ProfitLossFromOperatingActivities"],
                    "당기순이익": ["ifrs-full_ProfitLoss", "dart_ProfitLoss"],
                    "자산총계": ["ifrs-full_Assets"],
                    "부채총계": ["ifrs-full_Liabilities"],
                    "자본총계": ["ifrs-full_Equity"],
                }

                fin_df = pd.DataFrame(fin_data)
                # 주요 계정 필터링
                summary_rows = []
                for label, acnt_ids in KEY_ACCOUNTS.items():
                    row = fin_df[fin_df["account_id"].isin(acnt_ids)]
                    if not row.empty:
                        r = row.iloc[0]
                        summary_rows.append({
                            "계정명":   label,
                            "당기":     r.get("thstrm_amount", ""),
                            "전기":     r.get("frmtrm_amount", ""),
                            "전전기":   r.get("bfefrmtrm_amount", ""),
                        })

                if summary_rows:
                    st.markdown(f"**{fin_stock} — {bsns_year} {reprt_label} 주요 재무지표** (연결재무제표, 단위: 원)")
                    sum_df = pd.DataFrame(summary_rows)

                    def fmt_amount(val):
                        try:
                            v = int(str(val).replace(",", ""))
                            if abs(v) >= 1e12: return f"{v/1e12:.2f}조"
                            if abs(v) >= 1e8:  return f"{v/1e8:.0f}억"
                            return f"{v:,}"
                        except Exception:
                            return val

                    for col in ["당기", "전기", "전전기"]:
                        sum_df[col] = sum_df[col].apply(fmt_amount)
                    st.dataframe(sum_df, use_container_width=True, hide_index=True)

                # 전체 계정 펼치기
                with st.expander("📊 전체 재무 계정 보기"):
                    display_cols = ["account_nm", "thstrm_amount", "frmtrm_amount", "bfefrmtrm_amount"]
                    avail_cols   = [c for c in display_cols if c in fin_df.columns]
                    rename_map   = {
                        "account_nm": "계정명",
                        "thstrm_amount": "당기",
                        "frmtrm_amount": "전기",
                        "bfefrmtrm_amount": "전전기",
                    }
                    st.dataframe(
                        fin_df[avail_cols].rename(columns=rename_map),
                        use_container_width=True, hide_index=True,
                    )

st.divider()

# ── AI 챗봇 ────────────────────────────────────────────────────────────────
st.subheader("🤖 AI 주식 애널리스트")
st.markdown("불러온 주식 데이터를 기반으로 GPT-4o-mini가 질문에 답변합니다.")

def build_stock_context(data: dict, period_label: str, selected: list) -> str:
    lines = [
        f"[데이터 기준일: {datetime.now().strftime('%Y-%m-%d %H:%M')}  /  조회 기간: {period_label}]",
        "아래는 현재 대시보드에 로드된 국내 주식 종목들의 데이터입니다.\n",
    ]
    for name in selected:
        d = data.get(name, {})
        hist = d.get("hist", pd.DataFrame())
        info = d.get("info", {})
        ticker = STOCKS.get(name, "")
        lines.append(f"### {name} ({ticker})")
        if hist.empty:
            lines.append("  - 데이터 없음\n")
            continue
        close  = hist["Close"]
        volume = hist["Volume"]
        cur    = close.iloc[-1]
        prev   = close.iloc[-2] if len(close) > 1 else cur
        start  = close.iloc[0]
        ret    = (cur / start - 1) * 100
        chg    = (cur - prev) / prev * 100
        lines.append(f"  - 현재가: {cur:,.0f}원  (전일 대비 {chg:+.2f}%)")
        lines.append(f"  - {period_label} 수익률: {ret:+.2f}%")
        lines.append(f"  - 기간 최고가: {close.max():,.0f}원 / 최저가: {close.min():,.0f}원")
        lines.append(f"  - 최근 거래량: {volume.iloc[-1]:,.0f}주  /  평균 거래량: {volume.mean():,.0f}주")
        mktcap = info.get("marketCap")
        per    = info.get("trailingPE")
        pbr    = info.get("priceToBook")
        div    = info.get("dividendYield")
        if mktcap: lines.append(f"  - 시가총액: {mktcap/1e8:,.0f}억원")
        if per:    lines.append(f"  - PER: {per:.2f}")
        if pbr:    lines.append(f"  - PBR: {pbr:.2f}")
        if div:    lines.append(f"  - 배당수익률: {div*100:.2f}%")
        lines.append("")
    return "\n".join(lines)

SYSTEM_PROMPT = """당신은 국내 주식 전문 AI 애널리스트입니다.
실시간 주가 데이터, 최신 뉴스, 사용자가 업로드한 PDF 문서를 종합하여 분석적이고 유익한 답변을 제공합니다.

답변 원칙:
1. 주가 데이터·뉴스·PDF 내용을 교차 분석하여 답변합니다.
2. 출처를 명확히 구분합니다 — "주가 데이터에 따르면" / "최신 뉴스에 따르면" / "PDF 문서에 따르면".
3. 데이터에 없는 내용은 추측임을 명시합니다.
4. 수치는 구체적으로 언급하며, 항상 한국어로 답변합니다.
5. 본 답변은 투자 권유가 아닌 정보 제공 목적임을 필요 시 고지합니다.
"""

def build_news_context(news_data: dict, selected: list) -> str:
    """뉴스 전문을 챗봇 컨텍스트로 변환 — 요약 전체 포함, 종목당 최대 5건"""
    lines = [f"[최신 뉴스  /  수집 시각: {datetime.now().strftime('%Y-%m-%d %H:%M')}]\n"]
    total = 0
    for name in selected:
        articles = news_data.get(name, [])
        if not articles:
            lines.append(f"### {name}: 뉴스 없음\n")
            continue
        lines.append(f"### {name} ({len(articles)}건)")
        for idx, art in enumerate(articles[:5], 1):
            lines.append(f"\n[기사 {idx}]")
            lines.append(f"  제목: {art['title']}")
            if art["pubDate"]: lines.append(f"  발행: {art['pubDate']}  |  출처: {art['source']}")
            if art["summary"]: lines.append(f"  내용: {art['summary']}")
            total += 1
        lines.append("")
    lines.insert(1, f"(총 {total}건 수집)\n")
    return "\n".join(lines)

def extract_pdf_text(file) -> str:
    """업로드된 PDF에서 텍스트 추출 (최대 8000자)"""
    try:
        reader = pypdf.PdfReader(io.BytesIO(file.read()))
        pages_text = []
        for i, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            if text.strip():
                pages_text.append(f"[{i+1}페이지]\n{text.strip()}")
        full_text = "\n\n".join(pages_text)
        # 컨텍스트 한도 초과 방지: 8000자 제한
        if len(full_text) > 8000:
            full_text = full_text[:8000] + "\n\n...(이하 생략, 문서가 너무 깁니다)"
        return full_text
    except Exception as e:
        return f"PDF 텍스트 추출 실패: {e}"

# PDF 텍스트 추출 (세션에 캐싱)
pdf_text = ""
if uploaded_pdf is not None:
    pdf_key = f"pdf_{uploaded_pdf.name}_{uploaded_pdf.size}"
    if st.session_state.get("pdf_key") != pdf_key:
        with st.spinner("PDF 텍스트 추출 중..."):
            st.session_state["pdf_text"] = extract_pdf_text(uploaded_pdf)
            st.session_state["pdf_key"] = pdf_key
            st.session_state["pdf_name"] = uploaded_pdf.name
    pdf_text = st.session_state.get("pdf_text", "")

if not api_key:
    st.info("👈 사이드바에서 OpenAI API Key를 입력하면 챗봇을 사용할 수 있습니다.")
else:
    # ── 컨텍스트 상태 배지 ────────────────────────────────
    badge_cols = st.columns(3)
    with badge_cols[0]:
        news_total = sum(len(v) for v in all_news.values())
        st.success(f"📰 뉴스 {news_total}건 로드됨")
    with badge_cols[1]:
        if pdf_text:
            st.success(f"📄 PDF 로드됨: {st.session_state.get('pdf_name', '')}")
        else:
            st.info("📄 PDF 없음 (사이드바에서 업로드)")
    with badge_cols[2]:
        st.success(f"📊 주가 데이터 {len(selected_stocks)}개 종목")

    st.markdown("")

    # ── 공통 응답 생성 함수 ────────────────────────────────
    def stream_response(client, api_messages: list, history_key: str):
        full_response = ""
        placeholder = st.empty()
        try:
            response = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=api_messages,
                temperature=0.4,
                max_tokens=1500,
                stream=True,
            )
            for chunk in response:
                delta = chunk.choices[0].delta.content or ""
                full_response += delta
                placeholder.markdown(full_response + "▌")
            placeholder.markdown(full_response)
            st.session_state[history_key].append({"role": "assistant", "content": full_response})
        except Exception as e:
            err = f"오류: {str(e)}"
            st.error(err)
            st.session_state[history_key].append({"role": "assistant", "content": err})

    def render_chat(tab_key: str, examples: list, placeholder_text: str, build_messages_fn):
        """공통 채팅 UI 렌더러"""
        if tab_key not in st.session_state:
            st.session_state[tab_key] = []

        # 예시 질문
        st.markdown("**💡 예시 질문**")
        ex_cols = st.columns(3)
        for i, ex in enumerate(examples):
            with ex_cols[i % 3]:
                if st.button(ex, key=f"{tab_key}_ex_{i}", use_container_width=True):
                    st.session_state[tab_key].append({"role": "user", "content": ex})
                    st.rerun()

        st.markdown("")

        # 대화 이력
        for msg in st.session_state[tab_key]:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        # 입력창
        if prompt := st.chat_input(placeholder_text, key=f"{tab_key}_input"):
            st.session_state[tab_key].append({"role": "user", "content": prompt})
            with st.chat_message("user"):
                st.markdown(prompt)

        # 응답 생성
        msgs = st.session_state[tab_key]
        if msgs and msgs[-1]["role"] == "user":
            with st.chat_message("assistant"):
                with st.spinner("분석 중..."):
                    client = OpenAI(api_key=api_key)
                    api_messages = build_messages_fn()
                    for m in msgs[-10:]:
                        api_messages.append({"role": m["role"], "content": m["content"]})
                    stream_response(client, api_messages, tab_key)

        # 초기화
        if st.session_state.get(tab_key):
            if st.button("🗑️ 대화 초기화", key=f"{tab_key}_clear", type="secondary"):
                st.session_state[tab_key] = []
                st.rerun()

    # ── 3개 탭 ────────────────────────────────────────────
    chat_tab1, chat_tab2, chat_tab3 = st.tabs([
        "📊 주식 데이터 분석",
        "📰 뉴스 분석",
        "📄 PDF 문서 분석",
    ])

    stock_context = build_stock_context(stock_data, period_label, selected_stocks)
    news_context  = build_news_context(all_news, selected_stocks)

    # ── 탭 1: 주식 데이터 ─────────────────────────────────
    with chat_tab1:
        def build_stock_messages():
            return [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "system", "content": f"[실시간 주가 데이터]\n{stock_context}"},
            ]
        render_chat(
            tab_key="chat_stock",
            examples=[
                "선택된 종목 중 수익률 1위는?",
                "각 종목의 현재가와 등락률 요약해줘",
                "PER·PBR 기준 저평가 종목은?",
                "거래량이 가장 많은 종목은?",
                "전체 종목 투자 매력도 비교해줘",
                "가장 변동성이 큰 종목은?",
            ],
            placeholder_text="주가 데이터에 대해 질문하세요...",
            build_messages_fn=build_stock_messages,
        )

    # ── 탭 2: 뉴스 분석 ───────────────────────────────────
    with chat_tab2:
        # 뉴스 미리보기 (접기 가능)
        with st.expander(f"📋 챗봇에 전달되는 뉴스 원문 보기 ({news_total}건)"):
            st.code(news_context, language="markdown")

        def build_news_messages():
            return [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "system", "content": f"[실시간 주가 데이터]\n{stock_context}"},
                {"role": "system", "content": news_context},
            ]
        render_chat(
            tab_key="chat_news",
            examples=[
                "전체 뉴스를 종목별로 요약해줘",
                "가장 긍정적인 뉴스가 많은 종목은?",
                "부정적·리스크 뉴스가 있는 종목은?",
                "최신 뉴스 기반 주목할 종목 추천해줘",
                "뉴스와 주가 흐름을 연결해서 분석해줘",
                "이번 주 가장 이슈가 된 종목은?",
            ],
            placeholder_text="수집된 뉴스에 대해 질문하세요...",
            build_messages_fn=build_news_messages,
        )

    # ── 탭 3: PDF 문서 ────────────────────────────────────
    with chat_tab3:
        if not pdf_text:
            st.info("👈 사이드바에서 PDF 파일을 업로드하면 문서 내용 기반 Q&A를 사용할 수 있습니다.")
        else:
            pdf_name = st.session_state.get("pdf_name", "업로드 문서")
            with st.expander(f"📋 추출된 PDF 텍스트 미리보기 — {pdf_name}"):
                st.text(pdf_text[:2000] + ("..." if len(pdf_text) > 2000 else ""))

            def build_pdf_messages():
                return [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "system", "content": f"[실시간 주가 데이터]\n{stock_context}"},
                    {"role": "system", "content": news_context},
                    {"role": "system", "content": f"[업로드된 PDF 문서: {pdf_name}]\n{pdf_text}"},
                ]
            render_chat(
                tab_key="chat_pdf",
                examples=[
                    "PDF 문서의 핵심 내용을 요약해줘",
                    "PDF에서 언급된 투자 위험 요소는?",
                    "PDF에 나온 종목들의 현재 주가는?",
                    "PDF 내용과 최신 뉴스를 비교해줘",
                    "PDF 내용 기반으로 투자 시사점은?",
                    "PDF에서 가장 중요한 수치나 지표는?",
                ],
                placeholder_text="PDF 내용에 대해 질문하세요...",
                build_messages_fn=build_pdf_messages,
            )

st.divider()

# ── 이메일 보고서 ──────────────────────────────────────────────────────────
st.subheader("📧 AI 보고서 이메일 발송")
st.markdown("주식 데이터와 뉴스를 기반으로 AI가 보고서를 작성하고 이메일로 발송합니다.")

# ── 보고서 생성 함수 ───────────────────────────────────────
def generate_report(client: OpenAI, stock_ctx: str, news_ctx: str, report_type: str) -> str:
    prompts = {
        "종합 시장 분석": (
            "아래 주가 데이터와 뉴스를 종합하여 다음 구조로 한국어 시장 분석 보고서를 작성하세요.\n\n"
            "1. 📌 핵심 요약 (3줄)\n"
            "2. 📊 종목별 주가 현황 (현재가·등락률·수익률 표 형식)\n"
            "3. 📰 주요 뉴스 하이라이트 (종목별 핵심 뉴스 1~2줄)\n"
            "4. 🔍 투자 시사점 및 주목 종목\n"
            "5. ⚠️ 리스크 요인\n"
            "6. 📅 작성일: " + datetime.now().strftime("%Y년 %m월 %d일")
        ),
        "뉴스 기반 분석": (
            "아래 뉴스 데이터를 중심으로 다음 구조로 한국어 뉴스 분석 보고서를 작성하세요.\n\n"
            "1. 📌 이번 주 핵심 이슈 요약\n"
            "2. 📰 종목별 주요 뉴스 분석 (긍정/부정/중립 분류)\n"
            "3. 🔥 가장 주목받는 종목과 이유\n"
            "4. 💬 시장 센티먼트 종합 평가\n"
            "5. 📅 작성일: " + datetime.now().strftime("%Y년 %m월 %d일")
        ),
        "주간 수익률 리포트": (
            "아래 주가 데이터를 기반으로 다음 구조로 한국어 주간 수익률 리포트를 작성하세요.\n\n"
            "1. 📌 이번 주 성과 요약\n"
            "2. 🏆 수익률 순위 (상위→하위 정렬, 수치 포함)\n"
            "3. 📈 최고 상승 종목 분석\n"
            "4. 📉 최대 하락 종목 분석\n"
            "5. 💡 다음 주 관심 종목 제안\n"
            "6. 📅 작성일: " + datetime.now().strftime("%Y년 %m월 %d일")
        ),
    }
    messages = [
        {"role": "system", "content": "당신은 전문 주식 애널리스트입니다. 데이터에 근거한 보고서를 작성하며, 본 보고서는 투자 권유가 아닌 정보 제공 목적입니다."},
        {"role": "system", "content": f"[주가 데이터]\n{stock_ctx}"},
        {"role": "system", "content": f"[뉴스 데이터]\n{news_ctx}"},
        {"role": "user",   "content": prompts[report_type]},
    ]
    resp = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=messages,
        temperature=0.3,
        max_tokens=2500,
    )
    return resp.choices[0].message.content

def report_to_html(report_text: str, report_type: str, stocks: list) -> str:
    """보고서 텍스트를 HTML 이메일 본문으로 변환"""
    paragraphs = ""
    for line in report_text.split("\n"):
        line = line.strip()
        if not line:
            paragraphs += "<br>"
        elif line.startswith("##"):
            paragraphs += f"<h3 style='color:#1a73e8'>{line.lstrip('#').strip()}</h3>"
        elif line.startswith("#"):
            paragraphs += f"<h2 style='color:#1a73e8'>{line.lstrip('#').strip()}</h2>"
        elif line.startswith(("1.","2.","3.","4.","5.","6.")):
            paragraphs += f"<h3 style='color:#333;margin-top:16px'>{line}</h3>"
        elif line.startswith("-") or line.startswith("•"):
            paragraphs += f"<li style='margin:4px 0'>{line[1:].strip()}</li>"
        else:
            paragraphs += f"<p style='margin:4px 0'>{line}</p>"

    now_str = datetime.now().strftime("%Y년 %m월 %d일 %H:%M")
    stocks_str = ", ".join(stocks)
    return f"""
    <html><body style="font-family:'Malgun Gothic',Arial,sans-serif;max-width:720px;margin:auto;padding:24px;color:#222">
      <div style="background:#1a73e8;padding:20px 24px;border-radius:8px 8px 0 0">
        <h1 style="color:#fff;margin:0;font-size:22px">📈 국내 주식 AI 분석 보고서</h1>
        <p style="color:#cfe2ff;margin:6px 0 0">{report_type} &nbsp;|&nbsp; {now_str}</p>
      </div>
      <div style="background:#f8f9fa;padding:12px 24px;border-left:4px solid #1a73e8;margin:0">
        <p style="margin:0;font-size:13px;color:#555">📊 대상 종목: <b>{stocks_str}</b></p>
      </div>
      <div style="padding:20px 24px;background:#fff;border:1px solid #e0e0e0;border-top:none;border-radius:0 0 8px 8px">
        {paragraphs}
      </div>
      <p style="font-size:11px;color:#999;text-align:center;margin-top:16px">
        본 보고서는 투자 권유가 아닌 정보 제공 목적으로 작성되었습니다. © 국내 주식 대시보드
      </p>
    </body></html>
    """

def send_email(sender: str, app_password: str, receiver: str,
               subject: str, html_body: str, plain_body: str) -> tuple[bool, str]:
    try:
        msg = MIMEMultipart("alternative")
        msg["From"]    = sender
        msg["To"]      = receiver
        msg["Subject"] = subject
        msg.attach(MIMEText(plain_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body,  "html",  "utf-8"))
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15) as server:
            server.login(sender, app_password)
            server.sendmail(sender, receiver, msg.as_string())
        return True, "발송 성공"
    except smtplib.SMTPAuthenticationError:
        return False, "인증 실패 — Gmail 앱 비밀번호를 확인하세요."
    except Exception as e:
        return False, str(e)

# ── UI ─────────────────────────────────────────────────────
email_ready   = smtp_sender and smtp_apppw and smtp_receiver
openai_ready  = bool(api_key)

if not openai_ready:
    st.info("👈 사이드바에서 OpenAI API Key를 입력하면 보고서를 생성할 수 있습니다.")
else:
    em_col1, em_col2 = st.columns([2, 1])
    with em_col1:
        report_type = st.selectbox(
            "보고서 유형",
            ["종합 시장 분석", "뉴스 기반 분석", "주간 수익률 리포트"],
            key="report_type",
        )
    with em_col2:
        include_news = st.checkbox("뉴스 포함", value=True, key="report_news")

    # 이메일 수신자 설정 (사이드바와 별도로 여기서도 입력 가능)
    if not email_ready:
        st.warning("📧 사이드바에서 발신 Gmail 계정, 앱 비밀번호, 수신자 이메일을 입력하면 발송 기능이 활성화됩니다.")

    btn_col1, btn_col2 = st.columns([1, 1])
    with btn_col1:
        generate_btn = st.button("✍️ 보고서 생성", type="primary", use_container_width=True, key="gen_report")
    with btn_col2:
        send_btn = st.button(
            "📤 보고서 생성 후 발송",
            type="primary" if email_ready else "secondary",
            use_container_width=True,
            key="send_report",
            disabled=not email_ready,
        )

    # 보고서 생성
    if generate_btn or send_btn:
        with st.spinner("AI가 보고서를 작성 중입니다..."):
            try:
                client   = OpenAI(api_key=api_key)
                s_ctx    = build_stock_context(stock_data, period_label, selected_stocks)
                n_ctx    = build_news_context(all_news, selected_stocks) if include_news else "[뉴스 미포함]"
                report   = generate_report(client, s_ctx, n_ctx, report_type)
                st.session_state["last_report"]      = report
                st.session_state["last_report_type"] = report_type
            except Exception as e:
                st.error(f"보고서 생성 실패: {e}")
                report = None

        if report and send_btn:
            subject   = f"[주식 대시보드] {report_type} — {datetime.now().strftime('%Y-%m-%d')}"
            html_body = report_to_html(report, report_type, selected_stocks)
            with st.spinner("이메일 발송 중..."):
                ok, msg = send_email(smtp_sender, smtp_apppw, smtp_receiver, subject, html_body, report)
            if ok:
                st.success(f"✅ **{smtp_receiver}** 으로 발송 완료!")
            else:
                st.error(f"❌ 발송 실패: {msg}")

    # 생성된 보고서 미리보기
    if st.session_state.get("last_report"):
        rtype = st.session_state.get("last_report_type", "")
        st.markdown(f"---\n**📄 생성된 보고서 미리보기 — {rtype}**")
        with st.container():
            st.markdown(st.session_state["last_report"])

        # 재발송 버튼 (보고서가 이미 있을 때)
        if email_ready:
            if st.button("📤 이 보고서 다시 발송", key="resend_report"):
                subject   = f"[주식 대시보드] {rtype} — {datetime.now().strftime('%Y-%m-%d')}"
                html_body = report_to_html(st.session_state["last_report"], rtype, selected_stocks)
                ok, msg   = send_email(smtp_sender, smtp_apppw, smtp_receiver, subject, html_body,
                                       st.session_state["last_report"])
                st.success("✅ 재발송 완료!") if ok else st.error(f"❌ {msg}")

        if st.button("🗑️ 보고서 초기화", key="clear_report", type="secondary"):
            del st.session_state["last_report"]
            st.rerun()

st.caption(f"마지막 업데이트: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | 데이터: Yahoo Finance | 모델: gpt-4o-mini | 캐시 TTL: 5분")
