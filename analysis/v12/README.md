# v12 분석(제안서 3·8·10쪽 수치)
- calc_v6.py → calc_v6.json : 2026.1.1~11.22(326일) ECMWF 바람·MFWAM 파랑 시간자료(w_b31.json·m_35.415.json)로
  일본 국토교통성 STS LNG 이송 가이드라인 제3회 개정(2025.3) p.16 규칙(① 5m/s·1.0m 또는 ② 상대동요 허용치)을 적용한 작업 가능 시간.
  선종 3종×적재 2종 2체 계류 동요는 pipeline/motion.py(경계요소법 결과). 민감도: 바람 +0.83·+1.5m/s, 파고 보정 없음, 파 주기 ×1.29, 허용치 ±25%.
- calc_wait.py → calc_wait.json : 요청 시각마다 6·10시간 작업의 첫 시작까지 대기(①만 vs ① 또는 ②).
- econ_v12.py → econ_v12.json : 10년 현재가치·손익분기 작업 건수·손실 상한.
- 바람 대표성: ../../pipeline/wind_repr.py → ../../ops/data/train/wind_repr.json
