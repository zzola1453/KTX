코레일챗 오프라인 설치 묶음
==========================

인터넷 없는 내부망 Windows PC(64비트)에 설치합니다. 관리자 권한은 없어도 됩니다(방화벽 열기만 필요).

준비
- NVIDIA 그래픽카드 드라이버가 설치돼 있어야 합니다(없으면 CPU로 돌아 매우 느림).
- 디스크 여유: 이 묶음 크기의 약 2배.

설치 (처음, 갱신 모두 같은 명령)
1. 이 폴더를 통째로 서버 PC에 복사합니다 (예: D:\ktx-offline-xxxxxxx).
2. PowerShell을 열고:
     powershell -ExecutionPolicy Bypass -File D:\ktx-offline-xxxxxxx\install.ps1
   설치 폴더를 바꾸려면 -InstallDir D:\ktx 를 붙입니다(기본 C:\ktx).
3. 다른 PC에서 접속하려면 관리자 PowerShell로 한 번 더:
     powershell -ExecutionPolicy Bypass -File D:\ktx-offline-xxxxxxx\install.ps1 -OpenFirewall
4. 끝나면 화면에 나온 주소(http://<이 PC IP>:8000/)로 접속합니다.

설치가 하는 일
- 파이썬·패키지·Qdrant·Ollama·모델을 이 묶음에서 깝니다(인터넷 안 씀).
- 매뉴얼을 색인하고, 로그온할 때 서버가 자동으로 뜨도록 작업 스케줄러(KTX-Server)에 등록합니다.

갱신할 때 그대로 두는 것
- .env(설정), 색인·대화 기록·보고서(Data\using), 자료실에 올린 문서(Data\raw\uploads),
  검수 결과(Data\review\review.json), 코레일 자료, Qdrant 저장소

자주 쓰는 것
- 서버 재시작: Stop-ScheduledTask KTX-Server; Start-ScheduledTask KTX-Server
- 로그: C:\ktx\Data\using\server.log
- 설정: C:\ktx\.env (고친 뒤 서버 재시작)
- 전체 다시 색인: install.ps1 -Reindex

이 묶음에는 내부 자료가 들어 있을 수 있습니다. 외부 메일·클라우드로 보내지 마세요.
