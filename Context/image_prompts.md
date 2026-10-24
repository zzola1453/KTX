# 그림 생성 목록 (GPT 이미지 생성용)

> 임의 생성(가상) 매뉴얼에 들어갈 그림 38장. 각 항목의 **프롬프트**를 GPT에 넣어 생성하고,
> **파일명 그대로** `Data/raw/synthetic/images/` 에 PNG로 저장하면 매뉴얼·챗봇 답변·자료실에 자동으로 연결된다.
> 목차와 섹션 번호는 `Context/synthetic_spec.md` 기준.

## 공통 규칙 (모든 프롬프트 앞에 붙이기)

```
Technical maintenance-manual illustration, clean vector line drawing, white background,
thin dark-gray outlines with flat muted colors (gray, steel blue, safety yellow/orange accents only),
no photo realism, no logos, no brand names, no watermark.
Do NOT write any words in the image. Mark parts only with circled numbers ①②③… placed next to thin leader lines.
Fictional equipment (not a real manufacturer's model).
```

- **이미지 안에 한글·영문 글자를 넣지 않는다** — 번호(①…)만. 부품 이름은 매뉴얼 본문의 범례가 맡는다(생성 모델의 한글 깨짐 방지). 화면 그림(TCMS·수신반)처럼 글자가 꼭 필요한 것은 "placeholder text blocks"로 두고 실제 문구는 본문 표로 설명한다.
- 비율: 구조도·계통도 `1536x1024`(가로), 화면 `1536x1024`, 세로형 구조 `1024x1536` 로 표기한 것만 세로.
- 번호 개수는 범례와 정확히 같아야 한다. 생성 결과의 번호가 틀리면 재생성하거나 범례 쪽을 맞춰 수정한다.
- 생성 후 체크: 번호 위치가 해당 부품을 가리키는지, 실존 회사 로고·글자가 없는지.

## 진행 체크

| 파일명 | 생성 | 검수 | 메모 |
|---|---|---|---|
| M01-01 | ✅ | ✅ |  |
| M01-02 | ✅ | ✅ |  |
| M01-03 | ✅ | ✅ |  |
| M01-04 | ✅ | ✅ | CI 기호가 정류기(~→=)처럼 그려짐(경미) |
| M01-05 | ✅ | ⚠ | 번호 ①~⑧ 정상. 차량 외형이 고속차량이 아닌 화물·통근형 객차(경미, 재생성 선택) |
| M01-06 | ✅ | ✅ |  |
| M01-07 | ✅ | ✅ |  |
| M01-08 | ✅ | ✅ |  |
| M01-09 | ✅ | ✅ |  |
| M01-10 | ✅ | ✅ | ③이 양쪽 열차에 2회 표기(허용) |
| M02-01 | ✅ | ✅ | SSP가 SP보다 변전소 쪽이어야 해서 범례 ④⑤를 ④ 보조구분소(SSP) ⑤ 구분소(SP)로 교정(매뉴얼 M02 1.2 동일 반영) |
| M02-02 | ✅ | ⚠ | 순서 화살표에 주황 ①②가 따로 그려져 범례 ①(접지봉)·②(레일측 클램프)와 혼동. ④ 지시선이 안전모·조끼를 가리키고 절연장갑은 안 가리킴 → 재생성 권장 |
| M02-03 | ✅ | ✅ |  |
| M02-04 | ✅ | ✅ |  |
| M02-05 | ✅ | ✅ | ⑤ 2회 표기(급전 차단기 2대, 허용). 변압기가 3상 Y-Δ로 그려짐(경미) |
| M02-06 | ✅ | ✅ |  |
| M03-01 | ✅ | ✅ |  |
| M03-02 | ✅ | ✅ |  |
| M03-03 | ✅ | ✅ |  |
| M03-04 | ✅ | ✅ | 아래 패널 차축 원근이 어색(경미) |
| M03-05 | ✅ | ✅ |  |
| M03-06 | ✅ | ✅ |  |
| M04-01 | ✅ | ✅ |  |
| M04-02 | ✅ | ✅ |  |
| M04-03 | ✅ | ✅ |  |
| M04-04 | ✅ | ✅ |  |
| M04-05 | ✅ | ✅ |  |
| M04-06 | ✅ | ⚠ | 분기기 형상 오류: 크로싱(④)이 레일 교차점에 있지 않고 떠 있음, ③ 지시선 2개, 가드레일 1개만 번호 → 재생성 권장 |
| M05-01 | ✅ | ✅ | 권상기가 기계실처럼 상부 슬래브 위에 그려짐(MRL 설명과 약간 다름, 경미) |
| M05-02 | ✅ | ✅ |  |
| M05-03 | ✅ | ⚠ | ③ 지시선 끝이 구동기가 아니라 상부 승강구 판 모서리를 가리킴(경미) |
| M05-04 | ✅ | ✅ |  |
| M05-05 | ✅ | ✅ |  |
| M05-06 | ✅ | ✅ |  |
| M06-01 | ✅ | ⚠ | ⑥ 국토교통부 분기 화살표가 ④ 지역본부에서 나감(규정상 ⑤ 본사 안전처가 보고) → 재생성 권장 |
| M06-02 | ✅ | ✅ |  |
| M06-03 | ✅ | ⚠ | ⑤ 절연장갑이 일반 가죽 작업장갑처럼 보임(경미) |
| M07-01 | ✅ | ⚠ | 편성이 약 11량, 판토그래프 1기만 보임(3·8호차 2기여야 함), 번호 ①~⑧이 점선 보행 경로 순서와 맞지 않음 → 재생성 필요 |

검수 기준: 번호 개수·위치가 범례와 맞는지, 글자·로고 없음(38장 모두 글자·로고 없음 확인, 2026-10 검수).

### 재생성 시 프롬프트 보정

- M02-02: 끝에 `Show the connection order with two plain arrows only, with no numbers or letters on the arrows. Callout ④ leader lines point to the helmet and to the thick rubber insulating gloves.` 추가
- M04-06: 끝에 `Draw correct turnout geometry: the diverging closure rail must physically cross the opposite rail exactly at the frog ④; one guard rail ⑤ on each stock rail opposite the frog; each number has exactly one leader line.` 추가
- M06-01: `plus a side branch to a government building icon` → `plus a side branch arrow going down from the head office building ⑤ to a government building icon ⑥`
- M07-01: 끝에 `Exactly 10 cars, pantographs on the roofs of car 3 and car 8 only. Place callouts in walking order along the dashed path: ① front nose of car 1, ② bogie of car 1, ③ pantograph of car 3, ④ doors along the left side, ⑤ an intermediate car connection, ⑥ front nose of car 10, ⑦ doors along the right side on the way back, ⑧ end point next to ①.` 추가
- M06-03: `insulating gloves` → `thick orange rubber electrical insulating gloves`
- M01-05: `along the train` → `along a streamlined high-speed trainset`
- M05-03: `drive machine at top` 뒤에 `(callout ③ leader line ends on the motor)` 추가

---

## M01 고속차량 KH-300형 고장조치 매뉴얼

### M01-01_운전실_배치도.png
- 위치: M01 1.3 운전실 구성 · 가로
- 프롬프트: `Top-down cutaway view of a modern high-speed train driver's cab. Central driver seat, curved console with two flat display screens, master controller lever on the left, brake handle on the right, overhead switch panel, emergency brake mushroom button, radio handset, windshield across the front. Numbered callouts ①–⑩.`
- 범례: ① 운전자 조작대 ② 주간제어기(견인 핸들) ③ 제동핸들 ④ TCMS 표시기(좌) ⑤ ATP 표시기(우) ⑥ 비상제동 버튼 ⑦ 열차무선 송수화기 ⑧ 머리 위 스위치 패널(판토·VCB) ⑨ 출입문 취급 스위치 ⑩ 경적 페달

### M01-02_TCMS_고장표시_화면.png
- 위치: M01 1.4 TCMS 고장표시 판독 · 가로
- 프롬프트: `Flat UI mockup of a train control monitoring screen. Top status bar, center a schematic of a 10-car train as small rectangles with one car highlighted red and one yellow, below it a fault list table with 4 rows of placeholder text blocks (gray bars, no readable text) each starting with a colored severity square (red, yellow, yellow, gray), right side vertical soft-key buttons. Dark navy background UI. Numbered callouts ①–⑥ around the screen edge.`
- 범례: ① 편성 상태도(차량별 색: 빨강=운행불가, 노랑=중고장) ② 고장코드 목록 ③ 고장 등급 색 표시 ④ 발생 시각 ⑤ 상세보기 소프트키 ⑥ 고장 확인(ACK) 키

### M01-03_판토그래프_구조도.png
- 위치: M01 2.1 판토그래프 상승 불능 · 가로
- 프롬프트: `Side view of a single-arm railway pantograph mounted on a train roof, raised against an overhead contact wire. Show base frame on insulators, lower arm, upper arm, pan head with carbon strip, air-bellows lifting actuator at the base, air supply pipe with valve, damper. Numbered callouts ①–⑧.`
- 범례: ① 집전판(카본 습판) ② 상부 암 ③ 하부 암 ④ 상승용 공기 벨로우즈 ⑤ 공기 공급관·전자밸브 ⑥ 지지 애자 ⑦ 댐퍼 ⑧ 전차선

### M01-04_주회로_계통도.png
- 위치: M01 2.3 주차단기(VCB) 트립 · 가로
- 프롬프트: `Simple single-line electrical block diagram for a train main circuit, left to right: overhead line symbol, pantograph symbol, circuit breaker symbol, transformer symbol, power converter box, four motor circle symbols; a ground/return path at the bottom. Clean schematic style, boxes and lines only. Numbered callouts ①–⑥.`
- 범례: ① 판토그래프 ② 주차단기(VCB) ③ 주변압기 ④ 주변환장치(CI) ⑤ 견인전동기 ⑥ 접지·귀선 경로

### M01-05_제동_계통도.png
- 위치: M01 4.1 제동장치 구성 · 가로
- 프롬프트: `Pneumatic schematic for a train brake system: air compressor, air dryer, main reservoir tank, brake pipe running along the train, brake control unit box, brake cylinder acting on a disc brake at a wheel, isolating cocks drawn as small valve symbols, pressure gauge. Numbered callouts ①–⑧.`
- 범례: ① 공기압축기 ② 제습기 ③ 주공기통(MR) ④ 제동관(BP) ⑤ 제동제어장치 ⑥ 제동실린더 ⑦ 디스크 제동장치 ⑧ 제동 차단코크

### M01-06_제동_차단코크_위치.png
- 위치: M01 4.5 제동 차단코크 취급 · 가로
- 프롬프트: `Under-floor side view of one train car bogie area, an access panel opened showing two quarter-turn valve handles: one in the open position (handle parallel to pipe) and an inset showing the closed position (handle perpendicular). Arrow showing turning direction. Numbered callouts ①–④.`
- 범례: ① 점검 덮개 ② 제동 차단코크(열림 — 핸들이 배관과 평행) ③ 닫힘 상태(핸들이 배관과 직각) ④ 회전 방향

### M01-07_출입문_구동장치.png
- 위치: M01 5.1 출입문 닫힘 불능 · 가로
- 프롬프트: `Front view of a train plug-type sliding passenger door from inside with the top cover removed: electric door motor, spindle drive, door leaves, door edge rubber sensor strip, limit switch, door control unit box. Numbered callouts ①–⑥.`
- 범례: ① 도어 구동모터 ② 스핀들(구동축) ③ 도어 제어장치(DCU) ④ 닫힘 검지 스위치 ⑤ 도어 끝단 고무(장애물 감지) ⑥ 문짝

### M01-08_출입문_비상_수동취급.png
- 위치: M01 5.2 출입문 비상 수동취급 · 세로(1024x1536)
- 프롬프트: `Three-step instruction illustration stacked vertically: (1) hand opening a small cover beside a train door, (2) hand turning an emergency release handle 90 degrees, (3) two hands pushing the door leaf sideways open. Simple hands, step numbers drawn as large circled numbers ①②③ only.`
- 범례: ① 비상 덮개 개방 ② 비상 핸들 90° 회전 ③ 문짝 수동 개방

### M01-09_객실_비상통화장치.png
- 위치: M01 5.5 객실 비상통화장치 · 가로
- 프롬프트: `Interior view of a train passenger car near the vestibule wall: a wall-mounted emergency intercom unit with speaker grille and a call button, a fire extinguisher cabinet below, an emergency door handle cover near the door. Numbered callouts ①–④.`
- 범례: ① 비상통화장치 ② 통화 버튼 ③ 소화기함 ④ 출입문 비상핸들 덮개

### M01-10_구원연결.png
- 위치: M01 6.3 구원연결 운전 · 가로
- 프롬프트: `Side view of two high-speed train noses approaching each other for rescue coupling: nose covers opened, automatic couplers extended, electrical coupler head and air connection, a worker with a hand signal flag standing beside the track at a safe distance. Numbered callouts ①–⑤.`
- 범례: ① 고장 열차 ② 구원 열차 ③ 전두부 덮개(개방) ④ 자동연결기 ⑤ 유도 신호 담당자

---

## M02 전철전력설비 긴급보수 매뉴얼

### M02-01_급전계통도.png
- 위치: M02 1.2 전철전력설비 구성 · 가로
- 프롬프트: `Block diagram of a railway electrification feeding system: utility grid tower on the left, a traction substation building, feeder lines to the overhead catenary above a track, a sub-sectioning (parallel) post in the middle, a sectioning post further right, return current via rails. Numbered callouts ①–⑥.`
- 범례: ① 한전 수전 ② 변전소(SS) ③ 급전선 ④ 보조구분소(SSP) ⑤ 구분소(SP) ⑥ 레일 귀선

### M02-02_접지기구_설치.png
- 위치: M02 1.3 단전 및 접지 안전절차 · 세로(1024x1536)
- 프롬프트: `Worker in safety helmet and insulating gloves attaching a portable earthing rod with a clamp to an overhead contact wire from the ground, the other end of the cable clamped to the rail first. Show sequence arrows: rail clamp first, then wire clamp. Numbered callouts ①–④.`
- 범례: ① 접지봉 ② 레일측 클램프(먼저 연결) ③ 전차선측 훅(나중 연결) ④ 절연장갑·안전모

### M02-03_전차선_가선구성.png
- 위치: M02 2.1 전차선 단선 · 가로
- 프롬프트: `Side elevation of an overhead catenary system span between two masts: messenger wire on top, droppers hanging down, contact wire below, cantilever arms with insulators on each mast, tensioning weights on one mast. Numbered callouts ①–⑦.`
- 범례: ① 조가선 ② 드로퍼 ③ 전차선 ④ 가동브래킷 ⑤ 현수 애자 ⑥ 전주 ⑦ 장력조정장치(추)

### M02-04_애자_섬락.png
- 위치: M02 2.4 애자 섬락 및 파손 · 가로
- 프롬프트: `Close-up comparison of three porcelain/polymer insulators side by side: left normal, middle with dark scorch marks of flashover, right with a cracked broken shed. Numbered callouts ①–③.`
- 범례: ① 정상 애자 ② 섬락 흔적(그을음) ③ 파손 애자(갓 깨짐)

### M02-05_변전소_단선결선도.png
- 위치: M02 3.2 변전소 차단기 트립 · 가로
- 프롬프트: `Single-line diagram of a traction substation: incoming line, disconnector, circuit breaker, main transformer, feeder busbar, two outgoing feeder breakers, protection relay box connected by dashed line. Standard electrical symbols only. Numbered callouts ①–⑥.`
- 범례: ① 수전 인입 ② 단로기 ③ 수전 차단기 ④ 주변압기 ⑤ 급전 차단기 ⑥ 보호계전기

### M02-06_비상발전기.png
- 위치: M02 4.2 비상발전기 기동 · 가로
- 프롬프트: `Station emergency diesel generator room: generator set, control panel with start button and gauges, fuel tank, automatic transfer switch cabinet, exhaust pipe. Numbered callouts ①–⑤.`
- 범례: ① 발전기 본체 ② 제어반(수동 기동 버튼) ③ 연료탱크 ④ 자동절체스위치(ATS) ⑤ 배기관

---

## M03 신호설비 고장조치 매뉴얼

### M03-01_신호설비_개요도.png
- 위치: M03 1.2 신호설비 구성 · 가로
- 프롬프트: `Overview illustration of railway signalling along a track: a signal mast with colored lights, a point machine at a turnout, track circuit insulated joints, a balise between rails, a trackside equipment cabinet, and a distant control center building connected by a cable. Numbered callouts ①–⑥.`
- 범례: ① 신호기 ② 선로전환기 ③ 궤도회로 절연이음 ④ ATP 발리스 ⑤ 현장 기기함 ⑥ 관제센터(CTC)

### M03-02_전기선로전환기_구조.png
- 위치: M03 2.1 전환 불능 · 가로
- 프롬프트: `Top view of an electric point machine beside a railway turnout: motor housing with lid open, throw rod connected to switch rails, detection rods, switch blade touching stock rail, manual crank insertion hole. Numbered callouts ①–⑥.`
- 범례: ① 전환기 본체(모터) ② 동작간 ③ 표시간(검지봉) ④ 텅레일 ⑤ 기본레일 ⑥ 수동핸들 삽입구

### M03-03_수동전환_취급.png
- 위치: M03 2.3 수동 전환 취급 · 세로(1024x1536)
- 프롬프트: `Three-step illustration stacked vertically: (1) worker unlocking the point machine cover with a key, (2) inserting a hand crank into the machine and turning it, (3) inserting a padlock clamp at the switch blade to secure it. Circled step numbers ①②③ only.`
- 범례: ① 덮개 잠금 해제 ② 수동핸들로 전환 ③ 텅레일 쇄정(클램프 고정)

### M03-04_궤도회로_원리.png
- 위치: M03 3.1 궤도회로 낙하 · 가로
- 프롬프트: `Schematic of a railway track circuit: two rails with insulated joints at each end, power supply box at one end, relay box at the other; upper panel shows no train (relay energized), lower panel shows train wheelset shorting the rails (relay dropped). Numbered callouts ①–⑤.`
- 범례: ① 송신기(전원) ② 수신기(궤도계전기) ③ 절연이음 ④ 열차 차축(단락) ⑤ 계전기 낙하 상태

### M03-05_레일본드.png
- 위치: M03 3.2 레일본드 탈락 · 가로
- 프롬프트: `Close-up of a rail joint with a copper rail bond cable welded across it; inset shows a detached bond with broken end. Numbered callouts ①–③.`
- 범례: ① 정상 레일본드 ② 레일 이음부 ③ 탈락된 본드(단선)

### M03-06_ATP_발리스.png
- 위치: M03 4.2 ATP 지상장치 고장 · 가로
- 프롬프트: `Railway track view with a flat yellow balise transponder mounted between the rails on a sleeper, cable running to a trackside encoder box (LEU), a train antenna under the passing train. Numbered callouts ①–④.`
- 범례: ① 발리스 ② 선로변 제어유닛(LEU) ③ 연결 케이블 ④ 차상 안테나

---

## M04 궤도·시설물 긴급보수 매뉴얼

### M04-01_궤도_단면도.png
- 위치: M04 1.2 궤도 구성 · 가로
- 프롬프트: `Cross-section of a ballasted railway track: two rails on concrete sleepers with elastic fastenings, ballast layer, subballast, subgrade, drainage ditch at the side. Numbered callouts ①–⑥.`
- 범례: ① 레일 ② 체결장치 ③ 침목 ④ 도상자갈 ⑤ 노반 ⑥ 배수로

### M04-02_레일절손_유형.png
- 위치: M04 2.1 레일 절손 · 가로
- 프롬프트: `Four side-by-side close-ups of rail defects: transverse full break with gap, oblique crack, broken weld joint, head spalling/chip. Numbered callouts ①–④.`
- 범례: ① 횡방향 완전 절손 ② 경사 균열 ③ 용접부 절손 ④ 레일 두부 박리

### M04-03_응급이음매판.png
- 위치: M04 2.3 응급 이음매판 체결 · 가로
- 프롬프트: `Side view of a broken rail temporarily repaired with emergency fishplates clamped on both sides by C-clamps/bolts, wooden wedge supports below. Numbered callouts ①–④.`
- 범례: ① 절손부 ② 응급 이음매판 ③ 클램프 볼트 ④ 받침 쐐기

### M04-04_장대레일_좌굴.png
- 위치: M04 3.2 장대레일 좌굴 · 가로
- 프롬프트: `Aerial view of a continuous welded rail track buckled sideways in an S-shaped lateral kink on a hot sunny day, ballast displaced, a thermometer icon in the corner. Numbered callouts ①–③.`
- 범례: ① 좌굴부(횡방향 굴곡) ② 흐트러진 도상자갈 ③ 레일 온도 측정 위치

### M04-05_낙석_토사유입.png
- 위치: M04 4.1 낙석 및 토사 유입 · 가로
- 프롬프트: `Railway track running beside a steep rock cut slope; rocks and soil have fallen onto the track; a rockfall protection fence partly damaged, a detection wire sensor along the fence. Numbered callouts ①–④.`
- 범례: ① 절개 사면 ② 낙석 방지책 ③ 낙석 검지선 ④ 선로 위 낙석

### M04-06_분기기_구조.png
- 위치: M04 5.1 분기기 결함 · 가로
- 프롬프트: `Top view schematic of a railway turnout: switch blades, stock rails, closure rails, crossing frog, check rails (guard rails). Numbered callouts ①–⑤.`
- 범례: ① 텅레일 ② 기본레일 ③ 리드레일 ④ 크로싱(망간) ⑤ 가드레일

---

## M05 역사설비 유지관리 매뉴얼

### M05-01_승강기_구조.png
- 위치: M05 2.1 승강기 갇힘 구출 · 세로(1024x1536)
- 프롬프트: `Vertical cutaway of a machine-room-less passenger elevator shaft: car, counterweight, traction machine at the top, governor, landing doors on three floors, buffer at the pit. Numbered callouts ①–⑥.`
- 범례: ① 카(승강실) ② 균형추 ③ 권상기 ④ 조속기 ⑤ 승강장 문 ⑥ 피트 완충기

### M05-02_승강기_수동구출.png
- 위치: M05 2.1 승강기 갇힘 구출 · 가로
- 프롬프트: `Two-panel illustration: left, technician at a control panel turning a brake release lever while watching a level indicator; right, technician using a triangular unlocking key to open a landing door at floor level. Numbered callouts ①–④.`
- 범례: ① 제어반 ② 브레이크 개방 레버 ③ 착상 표시 ④ 비상 해정키(삼각키)

### M05-03_에스컬레이터_구조.png
- 위치: M05 3.1 비상정지 및 역주행 · 가로
- 프롬프트: `Side cutaway of an escalator: steps, handrail, drive machine at top, step chain, comb plate at landing, emergency stop button at the bottom newel, skirt brush. Numbered callouts ①–⑥.`
- 범례: ① 디딤판 ② 핸드레일 ③ 구동기 ④ 스텝 체인 ⑤ 콤 플레이트 ⑥ 비상정지 버튼

### M05-04_승강장안전문_구성.png
- 위치: M05 4.1 안전문 개폐 불능 · 가로
- 프롬프트: `Platform view of platform screen doors: sliding glass doors, fixed panels, emergency exit door panel, door operator header box above, local control panel on the platform end, a train on the other side. Numbered callouts ①–⑥.`
- 범례: ① 가동문 ② 고정문 ③ 비상문 ④ 문 구동부(상부) ⑤ 승강장 제어반(PSL) ⑥ 열차

### M05-05_안전문_수동개방.png
- 위치: M05 4.2 안전문 수동 개방 · 가로
- 프롬프트: `Two-panel: left, staff on platform inserting a key into a platform screen door manual release lock; right, passenger inside train side pushing a green emergency release bar on the door. Numbered callouts ①–③.`
- 범례: ① 수동개방 키 구멍(승강장측) ② 비상 개방 바(선로측) ③ 문 수동 밀기 방향

### M05-06_화재수신반.png
- 위치: M05 5.1 화재수신반 경보 · 가로
- 프롬프트: `Front panel of a fire alarm control panel: zone indicator lamps grid, main LCD with placeholder text bars, buttons row (silence, reset, test), a key switch, a printer slot. No readable text. Numbered callouts ①–⑥.`
- 범례: ① 경계구역 표시등 ② 표시창 ③ 경보 정지 버튼 ④ 복구(리셋) 버튼 ⑤ 시험 버튼 ⑥ 조작 키스위치

---

## M06 철도안전 사고보고 및 작업안전 규정

### M06-01_보고계통도.png
- 위치: M06 3.2 보고 체계 · 가로
- 프롬프트: `Organizational flow chart drawn with icons, no text: train driver icon → control center icon → depot office icon → regional headquarters building icon → head office building icon, plus a side branch to a government building icon. Arrows between them. Numbered callouts ①–⑥.`
- 범례: ① 현장(기관사·작업책임자) ② 철도교통관제센터 ③ 소속 사업소 ④ 지역본부 ⑤ 본사 안전처 ⑥ 국토교통부(외부 보고)

### M06-02_열차감시원_배치.png
- 위치: M06 4.2 열차감시원 배치 · 가로
- 프롬프트: `Railway track maintenance site seen from above: work group on the track, lookout person standing at a curve with a flag and whistle with clear sight line, another lookout far down the track, safety distance arrows. Numbered callouts ①–④.`
- 범례: ① 작업 구간 ② 열차감시원 ③ 보조 감시원(시야 불량 구간) ④ 대피 위치

### M06-03_개인보호구.png
- 위치: M06 4.4 개인보호구 · 세로(1024x1536)
- 프롬프트: `Full-body front view of a railway maintenance worker wearing: safety helmet, high-visibility orange vest, insulating gloves, safety boots, safety glasses, a radio on the chest, ear protection hanging. Numbered callouts ①–⑦.`
- 범례: ① 안전모 ② 보안경 ③ 무전기 ④ 고시인성 조끼 ⑤ 절연장갑 ⑥ 안전화 ⑦ 귀마개

---

## M07 KH-300형 일상점검 표준지침

### M07-01_외부점검_순서도.png
- 위치: M07 2.1 외부 점검 · 가로
- 프롬프트: `Top view of a 10-car high-speed trainset drawn as a long simplified outline on a depot track, with a dashed walking path around the whole train and numbered stop points along it; small icons at stops for wheel, pantograph, coupler, door. Numbered callouts ①–⑧ at stop points.`
- 범례: ① 1호차 전두부 ② 1호차 대차 ③ 판토그래프(지붕) ④ 출입문(좌측) ⑤ 중간 연결부 ⑥ 10호차 전두부 ⑦ 출입문(우측) ⑧ 점검 종료 위치
