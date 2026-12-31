#!/bin/bash
# 공개 자료를 받아 온다. 사용: tools/fetch_data.sh <받을 폴더> <시작일> <종료일> [<시작일> <종료일> ...]
# 국토교통부 전국 자료는 한 번에 최대 1개월, 하루 100건까지 받을 수 있다.
set -e
D=$1; shift; mkdir -p "$D"; cd "$D"
U="Mozilla/5.0"
session() { curl -s -m 60 -c rt.txt -A "$U" "https://rt.molit.go.kr/pt/xls/xls.do?mobileAt=" -o /dev/null || true; }
# 한 파일 받기: 종류 거래 시작 끝 파일. 표 머리글이 있어야 성공으로 본다.
one() {
  local n
  for n in 1 2 3; do
    curl -s --connect-timeout 20 -m 100 --keepalive-time 10 -b rt.txt -A "$U" -e "https://rt.molit.go.kr/pt/xls/xls.do" "https://rt.molit.go.kr/pt/xls/ptXlsCSVDown.do" -o "$5.part" \
      --data-urlencode "sidoNm=전체" --data-urlencode "sggNm=전체" --data-urlencode "emdNm=전체" --data-urlencode "hsmpNm=전체" --data-urlencode "areaNm=전체" \
      -d "srhThingNo=$1&srhDelngSecd=$2&srhAddrGbn=1&srhLfstsSecd=1&mobileAt=&loadNm=&srhFromDt=$3&srhToDt=$4&srhNewRonSecd=&srhSidoCd=&srhSggCd=&srhEmdCd=&srhRoadNm=&srhLoadCd=&srhHsmpCd=&srhArea=&srhLrArea=&srhFromAmount=&srhToAmount=" \
      && head -c 6000 "$5.part" | grep -aq '^"NO","' && { mv "$5.part" "$5"; echo "$5 $(stat -c%s "$5")"; sleep 3; return 0; }
    echo "다시 시도 $n: $5"; rm -f "$5.part"; sleep $((n * 8)); session
  done
  return 1
}
session
while [ $# -ge 2 ]; do
  for t in A B C D; do for d in 1 2; do
    f=rt_$t${d}_${1//-/}; [ -s "$f.csv" ] && continue
    one $t $d $1 $2 "$f.csv" && continue
    # 서버가 큰 자료를 만들다 끊으면 기간을 반으로 나눈다.
    m=$(( ($(date -d "$2" +%s) - $(date -d "$1" +%s)) / 172800 ))
    a=$(date -d "$1 +$m day" +%F); b=$(date -d "$1 +$((m + 1)) day" +%F)
    if [[ ! "$b" > "$2" ]] && one $t $d $1 $a "$f-1.csv" && one $t $d $b $2 "$f-2.csv"; then continue; fi
    # 이번 달 자료는 달이 막 시작됐을 때 비어 있을 수 있다. 지난달 자료는 반드시 있어야 한다.
    if [ "${1:0:7}" = "$(date +%Y-%m)" ]; then echo "이번 달 자료 없음: $f"; rm -f "$f"-?.csv; else echo "받지 못함: $f"; exit 1; fi
  done; done
  shift 2
done
# 공공데이터포털 파일: 병의원·약국 / 버스정류장 / 상가(주소→좌표, 편의점)
# 서버가 답 없이 끊을 때가 있어 다시 시도하고, 너무 작은 파일은 실패로 본다.
again() { local n; for n in 1 2 3 4 5; do "$@" && return 0; echo "다시 시도 $n: $*"; sleep $((n * 6)); done; echo "받지 못함: $*"; return 1; }
big() { [ "$(stat -c%s "$1" 2>/dev/null || echo 0)" -ge "$2" ]; }
portal() { # 번호 최소크기
  local pk a s
  pk=$(curl -sL -m 60 -A "$U" "https://www.data.go.kr/data/$1/fileData.do" | grep -oE "fn_fileDataDown\('$1', '[^']+'" | head -1 | cut -d"'" -f4); [ -n "$pk" ] || return 1
  read -r a s < <(curl -s -m 60 -A "$U" -X POST "https://www.data.go.kr/tcs/dss/selectFileDataDownload.do" -d "publicDataDetailPk=$pk&publicDataPk=$1&atchFileId=&fileDetailSn=1&publicDataTyCode=PR0051" \
    | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['atchFileId'],d['fileDetailSn'])" 2>/dev/null | tr -d '\r') || return 1
  curl -sL -m 400 -A "$U" "https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId=$a&fileDetailSn=$s&insertDataPrcus=N" -o "f$1.part" && big "f$1.part" "$2" && mv "f$1.part" "f$1.bin" && echo "f$1.bin $(stat -c%s "f$1.bin")"
}
osm() { # 파일 최소크기 질의
  curl -s -m 170 -A "zipdapsa-build/0.1" "https://overpass-api.de/api/interpreter" -o "$1.part" --data-urlencode "data=$3" && big "$1.part" "$2" && mv "$1.part" "$1" && echo "$1 $(stat -c%s "$1")"
}
[ -s f15051059.bin ] || again portal 15051059 10000000
[ -s f15067528.bin ] || again portal 15067528 10000000
[ -s f15083033.bin ] || again portal 15083033 200000000
# 오픈스트리트맵: 학교·마트·공원·역
[ -s osm.csv ] || again osm osm.csv 1000000 '[out:csv(::type,::id,::lat,::lon,name,amenity,shop,leisure;false;"|")][timeout:95][maxsize:800000000];area["ISO3166-1"="KR"]->.a;(nwr[amenity=school](area.a);nwr[shop=supermarket](area.a);nwr[shop=mall](area.a);nwr[leisure=park][name](area.a););out center;'
[ -s st.csv ] || again osm st.csv 40000 '[out:csv(::type,::id,::lat,::lon,name,"name:ko",railway,station;true;"|")][timeout:50];area["ISO3166-1"="KR"]->.a;(node[railway=station](area.a);node[railway=halt](area.a););out;'
