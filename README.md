# 알프스공조 견적 비교

견적서를 업로드해 문서 글자와 금액 후보를 확인하는 초기 버전입니다.

## 파일 구성
- `index.html`: 견적서 업로드 화면
- `backend/main.py`: 파일 분석 API
- `backend/requirements.txt`: 서버 실행에 필요한 패키지

## 지원 파일
- 엑셀: `.xls`, `.xlsx`
- 워드: `.docx`
- PDF: 글자 선택이 가능한 PDF
- 구형 워드 `.doc`와 JPG/PNG 사진, 스캔 이미지 PDF는 아직 지원하지 않습니다.

## 내 컴퓨터에서 실행
Python 3.10 이상이 설치된 상태에서 명령창을 열고 아래를 실행합니다.

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8000
```

그다음 `index.html`을 웹브라우저로 열고 분석 서버 주소에 `http://127.0.0.1:8000`을 입력합니다.

서버 확인: `http://127.0.0.1:8000/health`

## 주의
현재는 문서에서 숫자 후보와 원문을 추출하는 단계입니다. 품목·수량·단가·금액을 정확히 자동 분류하거나 전국 시세와 비교하는 기능은 아직 완성되지 않았습니다. 자동 추출값은 원본과 대조해야 합니다.


