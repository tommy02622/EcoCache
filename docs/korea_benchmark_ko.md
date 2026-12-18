# 발전량에 따라 캐시를 얼마나 열어도 될까?

02fdca3의 KPX 입력과 TOPCIT 검색기를 연결한 별도 실험이다. 기존 run_eval의 기본 모드는 유지했다. 새 명령은 한국 발전량을 한 번 읽어 같은 조건에서 정책을 비교한다.

~~~sh
python -m pip install python-dotenv
python korea_benchmark.py --threshold 0.7249
python korea_benchmark.py
python korea_benchmark.py --ask "제25회 TOPCIT 시험을 언제 치나요?"
python -m unittest test_korea_benchmark -q
~~~

[저장한 입력](kpx-run.json)은 2026-12-19 00:15 KST의 [전력거래소 발전원별 공개 차트](https://new.kpx.or.kr/powerSource.es?device=chart&mid=a10606030000)에서 왔다. 배출계수를 매핑한 발전량 비율은 93.83%, 가중 추정치는 450.12 gCO₂e/kWh, 유사도 임계값은 0.7249였다. 공식 실측 배출량 API와 구분한다. [입력 산식과 한계](live_carbon_signal.md). 20분 초과, 미래 시각, 90% 미만 매핑, 통신·형식 오류는 0.90으로 복귀한다.

## 실험 1 · 80개 질문의 출처

원본 공지·홍보 문서 136건, QA 136건을 사용했다. URL은 105개로 중복이 있어 문서 ID와 URL을 각각 채점한다. 정답 출처가 없는 2개는 분모에서 빼고 범위 밖 캐시 사용을 별도로 기록했다. 이 실행에서 두 질문의 캐시 사용은 0건이다.

| 정책 | 캐시 사용 / 80 | 잘못된 URL 재사용 | 1위 URL 일치 / 78 | 1위 문서 ID 일치 / 78 |
| --- | ---: | ---: | ---: | ---: |
| 캐시 끔 | 0 | 0 | 49 | 47 |
| 고정 0.90 | 0 | 0 | 49 | 47 |
| KPX 0.7249 | 10 | 3 | 48 | 47 |
| KPX + 제목 검색과 URL 일치 | 9 | 2 | 49 | 48 |

q045에서 2024년 에세이 공모전 공지가 재사용됐다. 제목 검색과 원문 주소가 다르면 캐시를 건너뛰도록 하자 이 사례는 사라졌다. q017·q020은 두 경로가 같은 잘못된 URL을 골랐다. 연도·학기 구분과 시점이 불명확할 때 되묻는 기능을 다음 실험 대상으로 남긴다. 이 규칙은 사례를 본 뒤 만든 탐색 결과다.

[랭킹 재생 파일](../fixtures/bge-policy.json)은 dragonkue/BGE-m3-ko의 고정 리비전과 CPU를 사용했다. 질문, 제목, Q+A를 최대 192토큰으로 별도 인코딩한 후 정규화 내적으로 각각 상위 5개를 저장했다. 원본 질의와 코퍼스 지문을 재생 전에 확인한다. 모델 설치 후 다시 계산하려면 아래 명령을 사용한다.

~~~sh
python -m pip install sentence-transformers
python encode_policy_inputs.py local-ranks.json --download
python korea_benchmark.py --rankings local-ranks.json --threshold 0.7249
~~~

점수는 오프라인에서 미리 계산한다. 제목 인덱스와 기존 Qdrant 본문 청킹의 성능이 같다고 가정하지 않는다. URL 일치 정책은 별도 제목 조회가 필요하므로 캐시 적중 수를 비용 절감으로 환산할 수 없다.

## 실험 2 · 근거가 있는 실제 답변

[TOPCIT 고정 질문](../fixtures/topcit-snapshot-v1.json)의 9개 답변은 회차, 질문 유형, 날짜, 잠정 여부, 출처 ID가 모두 맞아야 통과한다. 나머지 5개는 답변을 보류해야 한다. 세 정책 모두 14/14였으며 고정 정책의 문서 검색 14회가 KPX에서 12회였다. 답변은 원문에서 날짜를 뽑는 방식이다. 매번 검색한 문서와 실제로 재사용한 항목을 [결과 파일](kpx-run.json)에 나눠 기록했다. LLM 생성 품질이나 전력·탄소 절감량은 측정하지 않았다.
