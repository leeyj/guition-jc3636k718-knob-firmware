# PC agent — 다이얼로 쓰는 원형 메뉴 (Windows)

**버전 0.1.0** · [English](README.md)

<img src="../docs/screens/agent-in-use.png" width="640" alt="PowerPoint 위에 뜬 원형 메뉴">

다이얼을 **Radial** 모드로 두고 돌리면 PC 화면에 단축키 원형 메뉴가 뜹니다.
돌려서 고르고, 다이얼 화면을 탭하면 실행, 다이얼 위를 가로로 쓸면 세트가 바뀝니다
(예: "PowerPoint 정렬" / "Excel"). 다이얼 없이도 됩니다. 단축키(``Alt+` ``)로 같은 메뉴를 열고,
마우스 휠로 고르고, 단축키를 다시 누르면 실행됩니다.

```
다이얼 (Radial 모드)  --USB 벤더 HID: 돌림·탭·쓸기 사건-->  pc_agent  --config.json 의 키-->  앞에 있는 앱
```

- 다이얼은 **사건만** 보내고 키는 보내지 않습니다. 무슨 키를 보낼지는 PC 의 `config.json` 이 정합니다.
- Radial 은 **USB 로만** 됩니다 (블루투스 안 됨). agent 가 꺼져 있으면 다이얼 이름줄이 회색 `Radial (no agent)`.
- agent·설정 화면 문구는 지금 **한국어만** 있습니다. 영어는 다음 버전에 추가합니다.

## 필요한 것

- Windows 11 (Windows 10 은 시험 안 함)
- Python 3.12 (소스로 실행하거나 exe 를 만들 때)
- 다이얼 펌웨어 1.2.0 이상 (`Radial` 모드)
- 설정 화면: Microsoft Edge WebView2 런타임 (Windows 11 에는 기본으로 있음)

## 소스로 실행

```
cd pc_agent
py -3.12 -m pip install -r requirements.txt
pythonw agent.py          # 평소: 콘솔 없이 트레이 아이콘. 출력은 agent.log (1MB 넘으면 .old)
python agent.py           # 고칠 때: 콘솔에 출력, Ctrl+C 로 끝
python config_editor.py   # 설정 화면. 저장하면 켜져 있는 agent 가 1초 안에 다시 읽음
python hid_log.py         # 다이얼 사건만 찍기 (키 안 보냄). --list = HID 컬렉션 목록
```

- 처음 켤 때 `config.json` 이 없으면 `config.json.sample` (예시 세트 2개) 을 복사해서 시작합니다.
- 트레이 아이콘: 왼쪽 클릭 = 설정, 오른쪽 클릭 = 메뉴 (지금 세트·메뉴 키·다이얼 연결 상태, 설정 열기, 다시 읽기, 끝내기).
  Windows 11 은 새 아이콘을 `^` 안에 숨기니 작업 표시줄로 끌어 두세요.
- 한 번에 하나만 켜집니다 (두 번째는 '이미 실행 중' 창을 띄우고 끝).
- `t0_mouse.py` 는 다이얼 없는 단축키 전용판입니다. `agent.py` 와 같이 켜지 마세요 (같은 단축키를 잡음).

### 쓰는 법

| 조작 | 메뉴 닫혀 있음 | 메뉴 열려 있음 |
|---|---|---|
| 다이얼 돌림 | 열기 | 칸 고르기 (시계 = 다음) |
| 다이얼 탭 | 아무것도 안 함 | 고른 칸 실행 |
| 다이얼 쓸기 | 다음·앞 세트로 열기 | 세트 바꾸기 |
| ``Alt+` `` | 열기 | 고른 칸 실행 (키를 뗄 때 보냄) |
| 마우스 휠 | — | 칸 고르기 |
| `Esc` / `idle_close_s` 동안 가만 | — | 닫기 |

켤 때는 맨 위 세트, 지금 세트는 저장하지 않습니다. 쓸기: 손가락 ← 다음 세트, → 앞 세트 (끝에서 처음으로).

## exe 만들기 (Python 없는 PC)

```
build_exe.bat            # dist\desk_agent\desk_agent.exe  (폴더째, 약 20MB) — 권장
build_exe.bat onefile    # dist\desk_agent.exe               (한 파일, 약 10MB)
```

- 임시 venv 에 버전을 고정해 설치 → `desk_agent.spec` 으로 빌드 → venv 지움.
- exe 하나가 둘 다 합니다: `desk_agent.exe` = agent (트레이), `desk_agent.exe --settings` = 설정 화면.
- 쓰는 파일은 **exe 옆 폴더**: `config.json`, `usage_log.csv`, `agent.log`. 그 폴더에 못 쓰면
  (Program Files 등) `%LOCALAPPDATA%\desk_agent`.
- 로그인 때 켜기: `shell:startup` 에 바로 가기.
- exe 는 **서명이 없습니다**. 내려받은 exe 는 SmartScreen 경고가 뜰 수 있고, 보안 프로그램(EDR 등)이 막을 수 있습니다.
  이 소스로 직접 빌드하는 것을 기본으로 하고, 미리 빌드한 exe 는 (아직) 올리지 않습니다.
- 폴더째 판은 켤 때 `%TEMP%` 에 풀지 않아 보안 프로그램이 덜 의심하는 편입니다.

## config.json

**칸마다 어떤 키든, 키 여러 개를 차례로 누르는 것이든 넣을 수 있습니다** — agent 의 핵심입니다. 설정 화면에서 '녹화' 를 누르고
키를 치거나 직접 적고, 오른쪽 미리 보기로 메뉴 모양을 바로 봅니다.

<img src="../docs/screens/agent-settings.png" width="760" alt="설정 화면: 세트, 칸마다 아이콘·이름·키, 미리 보기">

설정 화면으로 고치거나 손으로 고칩니다 (켜져 있는 agent 가 1초 안에 다시 읽고, 틀리면 이전 설정을 그대로 씀).

```json
{"label": "화면 캡처", "icon": "E722", "keys": "win+shift+s"}
```

- `label` — 가운데 표시. 길면 글자가 작아집니다 (한글 6~7자 안쪽 권장).
- `keys` — `+` = 동시에, `,` = 차례로. 예 `ctrl+shift+l`, `alt,h,o,i` (오피스 리본 키)
  - 수정키: `ctrl` `shift` `alt` `win`
  - 이름 키: `space enter tab esc backspace delete insert home end pgup pgdn left up right down f1`~`f24` `apps`
  - 기호: `=` `-` `.` `/` `;` `'` `[` `]` `\` `` ` ``, 쉼표 = `comma`, `+` 키 자체 = `plus`
  - 틀린 이름은 시작할 때 오류로 알려 줍니다 (틀린 파일로는 켜지지 않음)
- 키 시간 (ms, 0~1000): `hold_ms` = 키를 누르고 있는 시간, `gap_ms` = `,` 사이 쉬는 시간.
  칸·세트(`"key_timing": {...}`)·맨 위 중 가까운 것이 이깁니다. 기본 0 / 30.
  리본 키(`alt,h,...`)가 중간에 끊기면 `gap_ms` 부터 늘려 보세요.
- `icon` — Segoe Fluent Icons 글리프 코드 (16진수 4자리). 예 `E7A7` 실행 취소, `E8C8` 복사, `E77F` 붙여넣기,
  `E74E` 저장, `E722` 카메라, `E721` 찾기, `E710` 더하기, `E74D` 삭제, `E71C` 필터, `E713` 설정.
  전체: Microsoft Learn "Segoe Fluent Icons font". 설정 화면에서 골라도 됩니다 (`editor/glyphs.json`).
- 세트당 칸: 최대 12, 4~8 권장.
- 맨 위: `hotkey` (메뉴 키), `idle_close_s` (닫힘 초), `size_px` (지름, 100% 배율 기준).
- agent 없이 모양 보기: `python draw.py 2` → `preview.png` (2 = 고른 칸 번호, 0부터).

## 하는 일과 안 하는 일

- 키는 `SendInput` 으로, `config.json` 에 적힌 것만, 칸을 실행할 때만 보냅니다.
- 다이얼의 벤더 HID 보고서만 읽습니다 (VID `303A`, usage page `FF00`, 보고서 ID 6). 1초마다 출력 보고서를 하나 보내
  다이얼이 'agent 살아 있음' 을 표시하게 합니다. 다이얼은 그 내용을 읽지 않습니다.
- 네트워크를 쓰지 않습니다. exe 는 OpenSSL 없이 빌드됩니다.
- `usage_log.csv` (이 PC 에만): 시각, open·run·cancel·timeout, 칸 이름, 앞 창의 exe 이름 (창 제목은 안 남김).
  언제 지워도 되고 `.gitignore` 에 들어 있습니다.
- 관리자 권한으로 뜬 앱에는 키가 가지 않습니다. 잠금·UAC 화면, 전체 화면 독점 게임 위에는 메뉴가 뜨지 않습니다.
