# waveshare-knob-s3-firmware

[English](README.md) | **한국어**

**Waveshare ESP32-S3-Knob-Touch-LCD-1.8**(1.8인치 원형 360×360 LCD, 노브, 터치, 진동, 하단 LED 링)용
Arduino 펌웨어입니다. 책상 위 USB 노브로 씁니다. PC 음량, 마우스 휠 스크롤, 타이머가 있고,
가만히 두면 고양이가 나옵니다.

<img src="docs/cat_face.png" width="240" alt="대기 화면 고양이">

> **만든 이유:** 제 보드는 **핀이 공개 회로도와 Waveshare 예제와 거의 다 다릅니다.** 그래서 예제를 구우면 화면이 까맣습니다.
> 아래 핀 표는 실기기에서 확인한 값입니다. 판(revision)마다 다를 수 있으니 [내 보드 확인](#내-보드-확인)부터 해 보세요.

## 핀 (실기기 확인)

| 신호 | 회로도·예제 | **이 보드** |
|---|---|---|
| LCD QSPI CLK | 13 | **11** |
| LCD D0 / D1 / D2 / D3 | 15 / 16 / 17 / 18 | **13 / 14 / 15 / 16** |
| LCD CS | 14 | **12** |
| LCD RST | 21 | **17** |
| 백라이트 (PWM) | 47 | **21** |
| I2C SDA / SCL | 11 / 12 | **9 / 10** |
| 터치 INT / RST (CST816, 0x15) | 9 / 10 | **7 / 8** |
| 노브 | 인코더 A/B 8 / 7 | **GPIO 1 = 시계 방향, GPIO 2 = 반시계** (아래 설명) |
| 하단 LED 링 | 회로도에 없음 | **GPIO 0, WS2812 12개, 색 순서 GRB** |
| 진동 | DRV2605, 예제는 ERM·라이브러리 1 | **DRV2605L (0x5A), LRA 모드, 라이브러리 6** |

시간을 많이 잡아먹은 것들:

- **LCD** 는 QSPI 로 붙은 ST77916 입니다. 여기서는 Espressif `esp_lcd_sh8601` QSPI 드라이버에 Waveshare 예제의
  ST77916 초기화 표를 넣어 씁니다. 그리는 영역은 짝수에서 시작해 홀수에서 끝나야 합니다 (rounder 콜백).
- **노브는 사분 위상 인코더가 아닙니다.** 방향별 스위치 두 개라서, 한 칸 돌리면 *한쪽* 핀에만 Low 펄스가 한 번 옵니다.
  천천히 한 칸이면 45~255ms, 살짝 건드리면 12~33ms 입니다. 첫 칸에서는 짧은 펄스를 버리세요.
- **GPIO 0 (LED 링)은 부트 스트래핑 핀입니다.** 깊은 잠 동안 펌웨어가 High 로 붙잡아 둡니다.
- **진동은 LRA 모드, 라이브러리 6** 이 훨씬 좋습니다 (한 칸 = 효과 7 "Soft Bump").
- **VBUS 를 감지하지 않습니다.** USB 선을 뽑아도 버스 SUSPEND 만 오고 스택은 계속 "연결됨"이라고 합니다.
  SUSPEND 를 뽑힘으로 보세요.
- 패널을 초기화하기 전에 USB CDC 포트를 최대 4초 기다립니다. 이 기다림을 뺀 빌드는 화면이 안 나왔습니다.
- 보드에 두 번째 칩(ESP32-U4WDH)이 있습니다. 이 펌웨어는 건드리지 않습니다.
  **USB-C 방향:** [Waveshare 위키](https://www.waveshare.com/wiki/ESP32-S3-Knob-Touch-LCD-1.8)는 플러그를 뒤집으면
  ESP32-S3 와 ESP32 가 바뀐다고 합니다. **제 보드는 그렇지 않습니다.** 두 방향 모두(C-to-C, A-to-C 케이블)
  ESP32-S3 에만 붙고, ESP32 쪽 USB-UART 는 한 번도 나타나지 않았습니다. 이 펌웨어는 ESP32-S3 만 쓰니 문제없습니다.
  뒤집었을 때 ESP32 가 잡히는 보드라면 이슈로 알려 주세요 — 판마다 어떻게 다른지 모으고 싶습니다.

## 내 보드 확인

구운 뒤 시리얼 포트(115200, **DTR·RTS 둘 다 켜고**)에서 이 줄을 보세요.

```
[i2c] DRV2605 ok, CST816 ok
```

둘 다 `MISSING` 이면 I2C 가 SDA 9 / SCL 10 에 없는 것이고, 다른 판(공개 회로도와 같은 판 등)입니다. 그럴 땐 회로도 핀을 쓰세요.

## 기능

| 모드 | 돌리기 | 탭 | 그 밖 |
|---|---|---|---|
| **PC volume** | 음량 올리기·내리기 (한 칸 = 키 한 번) | 재생/멈춤 | 스피커 아이콘 = 음소거 |
| **Scroll** | 마우스 휠, 고해상도 + 가속 | 세로 ↔ 가로 | 가로 = AC Pan (엑셀 넓은 시트 등) |
| **Timer** | 분 맞추기 (0~60) | 시작 / 멈춤 | LED 링 = 남은 시간, 끝나면 진동 |

- 화면 길게 누르기 → 모드 목록 (돌리거나 쓸어서 고르고 탭). 마지막 모드는 기억합니다.
- 하단 LED 링은 평소 모드 색으로 어둡게 켜 있다가 돌릴 때 밝아집니다.
- 5분 동안 안 만지면 고양이가 나옵니다 (깜빡이고 가끔 옆을 봄). 첫 터치·돌리기는 화면만 깨웁니다.
- **배터리로 쓸 때** (PC 가 USB 를 안 잡고 있을 때): 30초 뒤 어둡게, 3분 뒤 깊은 잠, 노브나 터치로 깨어납니다.
  지난번 배터리로 버틴 시간이 아래에 보입니다 (`bat 5h12m`).
- 숫자 조정(칸 크기, 가속, 진동 효과, 색, 시간)은 모두 `knob/modes.h` 에 있습니다.

안전 선택: Wi-Fi 는 기본 꺼짐, 블루투스·OTA·열린 포트 없음, **HID 키보드 없음** (마우스는 휠 값만 보냄).
뭔가 잘못돼도 음량과 스크롤만 바꿀 수 있습니다.

### 선택: Wi-Fi + HTTP 모드 (홈 어시스턴트 등)

기본은 꺼져 있습니다. 켜려면:

1. `knob/secrets.example.h` 를 `knob/secrets.h` 로 복사하고 Wi-Fi 와 `HTTP_URL` 을 채웁니다. **`secrets.h` 는 git 에서 제외돼 있습니다. 절대 커밋하지 마세요.**
2. `knob/knob.ino` 에서 `#define KNOB_WIFI 1` 로 바꾸고 빌드합니다.

네 번째 모드 **HTTP** 가 생깁니다. 돌리면 `HTTP_URL` 로 `{"event":"turn","delta":-3}`, 탭하면 `{"event":"tap"}` 을
POST 합니다 (요청 중에 돌린 칸은 합쳐서 다음에 보냄). 응답 JSON 에 `"value": 42` 가 있으면 화면에 숫자로 보여 줍니다
(예: 지금 조명 밝기를 돌려 주기). 홈 어시스턴트 [웹훅 트리거](https://www.home-assistant.io/docs/automation/trigger/#webhook-trigger)에 바로 붙습니다.

이때도 나가는 연결만 씁니다. 기기에서 듣는 포트는 없고, 응답이 USB 입력으로 바뀌는 일도 없습니다.
배터리로 쓸 때 20초 동안 접속을 못 하면 Wi-Fi 를 끄고, PC 에 다시 꽂으면 다시 시도합니다.

## 준비물

| | 무엇 | 메모 |
|---|---|---|
| 1 | **USB-C 데이터 케이블** | 충전 전용 케이블이면 COM 포트가 안 보입니다. USB 드라이버는 필요 없습니다 (ESP32-S3 내장 USB) |
| 2 | **Arduino IDE 2.x** ([내려받기](https://www.arduino.cc/en/software)) 또는 `arduino-cli` | arduino-cli 1.5.1 에서 확인 |
| 3 | **ESP32 보드 패키지 (Espressif), 3.3.x** | IDE: *보드 매니저* → `esp32` 검색 → *esp32 by Espressif Systems* 설치. 3.3.10 에서 확인 |
| 4 | **LVGL 9.2.2** | IDE: *라이브러리 매니저* → `lvgl` 검색 → **9.2.2** 설치 (8.x, 9.3 이상 아님) |
| 5 | 이 저장소의 **`lvgl_config/lv_conf.h`** | `lvgl` 라이브러리 폴더 **옆에** 복사: `문서/Arduino/libraries/lv_conf.h` |
| 6 | **esptool** | ESP32 패키지에 이미 들어 있습니다: `%LOCALAPPDATA%\Arduino15\packages\esp32\tools\esptool_py\<버전>\esptool.exe` (Windows). 또는 `pip install esptool`. 옛 버전은 이름이 `esptool.py` 이고 명령에 `_` 를 씁니다 (`read_flash`, `write_flash`) |
| 7 | Windows PowerShell | `tools/flash.ps1` 쓸 때만. macOS·리눅스는 아래 esptool 명령을 그대로 쓰세요 |
| 8 | *(선택)* Python 3 + Pillow + Chrome | 고양이를 다시 그릴 때만 (`tools/face/make_face.py`) |

## 빌드

1. IDE 에서 `knob/knob.ino` 를 열고 보드 **ESP32S3 Dev Module** 을 고른 뒤:
   USB CDC On Boot = **Enabled**, USB Mode = **USB-OTG (TinyUSB)**, Flash Size = **16MB**,
   Partition Scheme = **Custom**, PSRAM = **OPI PSRAM**.
2. *스케치 → 컴파일된 바이너리 내보내기*, 또는 arduino-cli 로:

```
arduino-cli compile --fqbn esp32:esp32:esp32s3:CDCOnBoot=cdc,USBMode=default,UploadMode=cdc,FlashMode=qio,FlashSize=16M,PartitionScheme=custom,PSRAM=opi --output-dir knob/build knob
```

`knob/partitions.csv` 는 자동으로 쓰입니다 (6MB 앱 하나, OTA 없음). 결과물: `knob/build/knob.ino.bin`,
`knob.ino.bootloader.bin`, `knob.ino.partitions.bin` (IDE 의 *내보내기* 는 한 단계 아래
`knob/build/esp32.esp32.esp32s3/` 에 둡니다 — 아래 명령의 경로를 그렇게 바꾸거나, 스크립트에는 `-Bin` 으로 주세요).

## 굽기

IDE 의 *업로드* 버튼과 `arduino-cli upload` 는 이 USB 구성에서 **안 됩니다.** esptool (또는 스크립트)을 쓰세요.

**1. 다운로드 모드 들어가기:** **BOOT** 를 누른 채 **리셋** (또는 전원 켜기) → 새 COM 포트가 생깁니다.
배터리가 있어서 선을 뽑아도 다운로드 모드가 **유지됩니다** — 빠져나오려면 전원을 껐다 켜세요.

그 포트가 두 번째 ESP32 칩이 아니라 **ESP32-S3** 인지 확인하세요:

```
esptool --port COMx chip-id
```

`ESP32-S3` 로 나와야 합니다. `ESP32` 로 나오면 꽂는 방향에 따라 칩이 바뀌는 보드입니다 (제 보드는 아님 —
위 하드웨어 메모 참고). 뽑아서 USB-C 를 180° 뒤집어 다시 꽂고 해 보시고, 이슈로도 알려 주세요.

**2. 기본 펌웨어 백업 (권장).** Waveshare 가 공장 펌웨어를 공개하고 있지만
([BIN 파일](https://files.waveshare.com/wiki/ESP32-S3-Knob-Touch-LCD-1.8/ESP32-S3-Knob-Touch-LCD-1.8-BIN.zip)),
내 보드에 들어 있는 빌드와 다를 수 있습니다. 내 보드 백업이 가장 정확하게 되돌리는 방법입니다:

```
esptool --port COMx read-flash 0 0x1000000 stock_16MB.bin
```

**3. 기본 펌웨어 위에 처음 굽기** — 기본 펌웨어의 파티션 표가 달라서 세 파일을 같이 씁니다:

```
esptool --port COMx write-flash 0x0 knob/build/knob.ino.bootloader.bin 0x8000 knob/build/knob.ino.partitions.bin 0x10000 knob/build/knob.ino.bin
```

그다음 전원을 껐다 켜세요. (Windows 에서는 `tools\flash.ps1 -RomPort COMx -First` 가 같은 일을 합니다.)

> ⚠️ 3단계를 **기본 펌웨어 상태의 보드**에서는 아직 직접 시험하지 못했습니다 — 제 보드는 이미 이 구성이었습니다.
> 파일과 주소는 Arduino ESP32 표준 그대로입니다. 되든 안 되든 이슈로 알려 주시면 고치겠습니다.

**4. 그 다음 업데이트 — 버튼 필요 없음.** 스크립트가 돌고 있는 펌웨어에 1200bps 신호를 보내 다운로드 모드로
재부팅시킨 뒤 앱만 씁니다:

```
powershell -File tools\flash.ps1 -Mac aa:bb:cc:dd:ee:ff
```

`-Mac` (`esptool --port COMx read-mac` 으로 확인)을 주면 ESP32 보드가 여러 개 꽂혀 있어도 엉뚱한 보드에 굽지 않습니다
(모두 같은 USB ID 를 씀). 스크립트 없이: 다운로드 모드에서 `esptool --port COMx write-flash 0x10000 knob/build/knob.ino.bin`.

**기본 펌웨어로 되돌리기:** 다운로드 모드에서 내 백업으로 —
`esptool --port COMx write-flash 0 stock_16MB.bin` — 하거나, 공식 BIN 을 받아 위키의
[BIN File Flashing](https://www.waveshare.com/wiki/ESP32-S3-Knob-Touch-LCD-1.8#BIN_File_Flashing) 절대로 굽습니다
(ESP32 용이 아니라 ESP32-S3 용 파일을 고르세요).

## 고양이

`tools/face/cat.html` 이 그림 원본(SVG)입니다. `python tools/face/make_face.py` 가 헤드리스 Chrome 으로 그려서
`knob/face_cat.c` (360×360 RGB565)를 만듭니다. 눈은 깜빡이도록 펌웨어가 그립니다 (`knob.ino` 의 `cat_eye`).
마음대로 내 고양이로 바꿔 보세요.

## 라이선스

MIT — `LICENSE` 참고. 함께 들어 있는 몇 파일은 원래 라이선스를 따릅니다
(Espressif 드라이버 Apache-2.0, 글꼴 OFL 1.1, Waveshare 초기화 표) — `THIRD_PARTY_NOTICES.md` 참고.

Waveshare 와 관계없는 개인 프로젝트입니다. 판마다 하드웨어가 다를 수 있으니 직접 확인하고 쓰세요.
