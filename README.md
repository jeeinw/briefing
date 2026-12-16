# Daily Finance Briefing

매일 아침 전 거래일 시장 지표와 Bloomberg, Financial Times, The Economist 헤드라인을 한 화면에 모은 터미널 스타일 브리핑 페이지를 만들고 GitHub Pages로 배포합니다.
지표는 [FinanceDataReader](https://github.com/FinanceData/FinanceDataReader), 뉴스는 각 매체 공개 RSS, 한국어 요약은 Claude API, 실행은 GitHub Actions.
[solaris33/daily_finance_briefing](https://github.com/solaris33/daily_finance_briefing) 구조를 기반으로 확장했습니다.

## 화면 구성

| 패널 | 내용 |
|---|---|
| 명령줄 + 티커 테이프 | 서울 시각, 패널 이동(1~5), 주요 지표 흐름 |
| 헤드라인 | AI가 지표와 뉴스를 묶어 쓴 오늘의 한 줄 |
| BRIEF 오늘 알아야 할 것 | 지표와 기사를 엮은 3~5개 항목 + WATCH(향후 체크포인트). 항목을 누르면 근거 기사가 하이라이트됨 |
| MON 전일 대비 등락 | 25개 지표 히트맵 |
| WEI / WIR / CMD | 주식, 금리·환율, 원자재·가상자산 테이블 (1D, 1M, YTD, 60일 스파크라인) |
| MOV 국내 대형주 | 시총 상위 200개 중 등락 상위/하위, 코스피·코스닥 상승/하락 종목 수 |
| TOP 뉴스 | 매체별 컬럼. 한국어 제목, 1~2문장 요약, 중요도(■■■), 주제 태그 필터 |
| DEAL 딜 밸류에이션 카드 | 더벨 딜 헤드라인을 공개 자료로 조사해 100% 지분가치, Pre/Post-money, EV, 멀티플, 시총 대비 프리미엄, 비상장 현재가치 범위를 계산 |
| TB 더벨 3일 헤드라인 | 최근 3일 더벨 헤드라인 전체를 날짜별로. 분류 필터, 딜만 보기, 카드로 바로 이동 |

## 원본 대비 달라진 점

| 항목 | 원본 | 이 버전 |
|---|---|---|
| 커버리지 | 지수 6, 환율 2, 상품 3 | 지수 10, 금리 2 + VIX, 환율 5, 원자재 4, 가상자산 3, 국내 대형주 등락 |
| 뉴스 | 없음 | Bloomberg 4개 섹션, FT 3개, Economist 4개 피드 |
| AI 요약 | 없음 | Claude가 기사 중요도 판정, 한국어 제목/요약, 시장 브리핑 작성 |
| 기간 수익률 | 1D만 | 1D, 1W, 1M, YTD + 60일 스파크라인 (금리는 bp 단위) |
| 데이터 소스 | 단일 심볼 | 심볼 후보 중 가장 최신 소스 자동 채택, 7일 넘게 멈춘 종목은 날짜를 노란색으로 표시 |
| 디자인 | 기본 표 | 블랙/앰버 터미널 스타일, 모바일 대응 |
| 배포 | `output/`에 HTML 커밋 | GitHub Pages + 날짜별 아카이브 + 원천 JSON 보관 |
| 알림 | 없음 | 텔레그램 요약(선택), 실패 시 알림 |
| 실행 시각 | KST 10:17 | KST 07:10 (미국장 마감 후, 국내장 개장 전) |

## 구조

```
.github/workflows/daily-briefing.yml   스케줄 실행 → 커밋 → Pages 배포
config/instruments.yaml                 지표/심볼/패널/색상 설정
config/news.yaml                        뉴스 피드, 기사 수, AI 모델 설정
src/main.py                             진입점
src/fetch.py                            FDR 조회, 수익률 계산, KRX 등락 상위
src/news.py                             RSS 수집, 중복 제거, 매체별 선별
src/summarize.py                        Claude API 요약 (tool use로 구조화 출력)
src/thebell.py                          더벨 헤드라인 수집 (Google 뉴스 RSS 경유)
src/research.py                         헤드라인 분류 + 웹 검색 딜 리서치
src/valuation.py                        밸류에이션 계산 → 카드 데이터
src/render.py                           포맷, 스파크라인, 텔레그램 텍스트
src/notify.py                           텔레그램 전송
templates/                              brief / archive 템플릿
site/                                   생성물 (index.html, briefs/, data/, data/ai/, archive.html)
```

## 설정 (최초 1회)

1. 새 저장소를 만들고 이 폴더 전체를 push
2. **Settings → Pages → Build and deployment → Source: GitHub Actions** 선택
3. **Settings → Secrets and variables → Actions → Secrets** 에 `ANTHROPIC_API_KEY` 등록 ([console.anthropic.com](https://console.anthropic.com)에서 발급)
4. **Actions 탭 → Daily Finance Briefing → Run workflow** 로 한 번 수동 실행
5. 완료 후 `https://<계정>.github.io/<저장소명>/` 접속

`ANTHROPIC_API_KEY` 가 없어도 페이지는 생성됩니다. 이때는 BRIEF 패널이 비고, 뉴스는 영어 원문 제목과 리드 문장이 최신순으로 표시됩니다.

모델은 `config/news.yaml` 의 `ai.model` (기본 `claude-sonnet-5-5`)이고, 저장소 **Variables** 에 `ANTHROPIC_MODEL` 을 넣으면 그 값이 우선합니다. 비용을 줄이려면 `claude-haiku-5-5` 로 바꾸세요. 하루 1회, 기사 후보 약 75건 기준입니다.

비공개 저장소에서 Pages를 쓰려면 GitHub 유료 플랜이 필요합니다. 무료 계정이면 공개 저장소로 두세요 (시크릿은 공개 저장소에서도 노출되지 않습니다).

### 텔레그램 알림 (선택)

1. 텔레그램에서 `@BotFather` → `/newbot` 으로 봇 생성, 토큰 복사
2. 만든 봇에게 아무 메시지나 보낸 뒤 `https://api.telegram.org/bot<토큰>/getUpdates` 에서 `chat.id` 확인
3. Secrets에 `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` 등록

AI 요약이 켜져 있으면 텔레그램 메시지에 헤드라인과 BRIEF 항목도 함께 들어갑니다.

## 더벨 헤드라인과 딜 카드

**수집 방식.** 더벨 robots.txt는 검색엔진을 뺀 모든 자동 수집을 막습니다(`User-agent: * Disallow: /`). 그래서 이 앱은 더벨 사이트에 접속하지 않습니다. 더벨이 색인을 허용한 Google 뉴스 RSS에서 제목·시각·링크만 받습니다. 날짜별 쿼리와 딜 키워드 쿼리를 합쳐 3일치 약 200건이 잡힙니다. 구글이 아직 색인하지 않은 기사는 빠질 수 있습니다. 유료 본문은 읽지 않고, 이미지 텍스트 인식(OCR)도 하지 않습니다.

**리서치.** 딜로 분류된 헤드라인은 Claude API 웹 검색으로 같은 거래를 다룬 공개 자료(DART 공시, 타 매체, 회사 발표)를 찾습니다. 검색에서 `thebell.co.kr`은 제외합니다. AI는 출처에 나온 숫자만 넘기고, 계산은 `src/valuation.py`가 합니다.

**계산 항목.**

| 항목 | 계산 |
|---|---|
| 100% 지분가치 | 거래금액 ÷ 거래 지분율 |
| Post / Pre-money (신주) | 투자금 ÷ 발행 후 지분율, Post − 투자금 |
| EV | 지분가치 (신주면 Pre-money) + 순차입금 |
| EV/EBITDA, EV/Sales, PER, PBR | EV·지분가치 ÷ 최근 연간 실적 |
| 상장사 프리미엄 | 딜 지분가치 ÷ 현재 시총 − 1, 거래단가 ÷ 현재가 − 1 (KRX 직전 거래일) |
| 메자닌 희석률 | 발행액 ÷ (시총 + 발행액), 전액 전환 가정 |
| 비상장 현재가치 | 이번 거래가와 피어 멀티플 적용값(EV/EBITDA, PER, PSR, PBR)의 최저~최고, 중앙값 |
| 직전 라운드 대비 | 이번 Post ÷ 직전 Post |

카드의 숫자마다 `공시`(출처 기재), `계산`(공시값으로 계산), `추정`(가정 포함) 표시와 계산식이 붙습니다. 투자 판단용이 아닙니다.

**필요한 설정.** `ANTHROPIC_API_KEY`와 함께 [Anthropic Console](https://console.anthropic.com)에서 조직의 웹 검색 사용을 켜야 합니다. 웹 검색은 검색 횟수만큼 별도 과금됩니다. `config/news.yaml`의 `thebell` 항목으로 실행당 새 리서치 건수(기본 10건)와 건당 검색 횟수(기본 5회)를 제한합니다. 조사 결과는 `site/data/thebell/cache.json`에 쌓여서, 3일 창 안에서 같은 기사를 다시 검색하지 않습니다.

## 뉴스와 요약의 범위

- 세 매체 모두 공개 RSS는 **제목과 리드 1~2문장**만 제공합니다. 본문은 구독이 필요하므로, AI 요약은 제목·리드와 전일 지표만 근거로 씁니다. 프롬프트에서 입력에 없는 수치·원인·인용을 만들지 않도록 제한했습니다
- 기사 제목은 원문 링크로 연결됩니다. 구독 중이면 바로 본문을 볼 수 있습니다
- Economist는 주간지라 최근 8일, Bloomberg/FT는 최근 30시간 기사만 후보로 씁니다
- AI는 후보 전체에 중요도(0~3)를 매기고, 매체별 상위 기사만 표시합니다 (Bloomberg 10, FT 8, Economist 6)
- 같은 날짜로 다시 실행하면 `site/data/ai/<날짜>.json` 캐시를 재사용해 API 비용이 다시 나가지 않습니다. 요약을 새로 만들려면 그 파일을 지우고 실행하세요
- 매체 피드 주소가 바뀌면 `config/news.yaml` 만 고치면 됩니다

## 로컬 실행

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...           # 선택
python src/main.py                            # 오늘 실행일 기준
python src/main.py --no-news                  # 지표만
python src/main.py --target-date 2026-09-25   # 특정 실행일 재현 (지표만)
open site/index.html
```

`--target-date` 로 과거를 백필하면 뉴스, AI 요약, KRX 대형주 섹션은 제외됩니다 (RSS와 KRX 스냅샷은 과거 시점 재현이 안 됨). 최신본(`index.html`)도 덮어쓰지 않습니다.

## 커스터마이즈

지표 추가는 `config/instruments.yaml` 에 한 줄:

```yaml
- { name: 엔비디아, symbols: ["NVDA"], kind: index, decimals: 2 }
- { name: 삼성전자, symbols: ["005930", "YAHOO:005930.KS"], kind: index, decimals: 0 }
```

- `symbols` 에 후보를 여러 개 넣으면 가장 최신 데이터를 주는 소스가 선택됩니다
- `kind: rate` 는 등락을 bp로 표시
- `headline: true` 는 티커 테이프와 텔레그램 메시지에 포함
- `panel` 이 같은 섹션끼리 한 패널로 묶입니다
- `display.colors: kr` 로 바꾸면 상승 빨강/하락 파랑 (기본은 터미널식 상승 초록/하락 빨강)

## 운영 메모

- GitHub 스케줄 실행은 부하에 따라 수십 분 늦어질 수 있습니다
- 공휴일에도 실행되지만 페이지에는 시장별 실제 기준 거래일이 표시됩니다
- 일부 지표나 피드가 실패해도 페이지는 생성되고, 하단 상태줄에 실패 항목이 표시됩니다. 전 지표 실패 시에만 워크플로가 실패 처리됩니다
- KRX 대형주 데이터는 FDR이 쓰는 캐시 저장소에서 실행일 직전 거래일 파일을 직접 읽습니다 (`fdr.StockListing('KRX')` 는 장중에 당일 파일을 찾다 404가 남)
- 저장소 활동이 60일간 없으면 GitHub가 스케줄을 비활성화할 수 있습니다. 비활성화 메일을 받으면 Actions 탭에서 다시 켜세요
- 기사 저작권은 각 매체에 있습니다. 페이지에는 공개 RSS의 제목과 링크, 자체 요약만 싣습니다
