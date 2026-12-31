# 집답사 자료

집답사 앱이 받아 가는 전국 실거래·주변시설 자료와, 그 자료를 만드는 코드입니다. 매일 새벽(한국 시간) 자동으로 다시 만듭니다.

- 받는 곳: [Releases](../../releases/latest) 의 `homes.dat`(gzip 으로 압축한 SQLite)와 `latest.json`(만든 날, 거래 수, SHA-256)
- 직접 만들기: `bash tools/fetch_data.sh dl 2026-11-01 2026-11-30` → `pip install numpy scipy` → `python tools/build_data.py dl out/homes.dat`

## 알아 두기
- 최근 3개월(지지난달 1일부터 어제까지)의 계약입니다.
- 이미 신고된 계약입니다. 지금 나온 매물이 아닙니다.
- 해제된 계약은 뺐습니다. 신고 기한이 30일이라 최근 계약은 덜 들어와 있습니다.
- 원룸·투룸·타운하우스·전원주택은 원자료에 없는 구분이라 면적·이름·지역으로 추정했습니다.
- 거리는 직선거리이고, 상세 번지가 공개되지 않은 집은 길이나 동네의 가운데를 기준으로 합니다.

## 출처
- 국토교통부 실거래가 공개시스템
- 국토교통부 전국 버스정류장 위치정보
- 건강보험심사평가원 전국 병의원 및 약국 현황
- 소상공인시장진흥공단 상가(상권)정보
- 학교·마트·공원·역: © [OpenStreetMap](https://www.openstreetmap.org/copyright) 기여자, [ODbL](https://opendatacommons.org/licenses/odbl/1-0/)

`homes.dat` 에는 OpenStreetMap 자료가 들어 있어 ODbL 조건으로 제공합니다. 나머지 자료는 각 기관의 이용 조건을 따릅니다.
