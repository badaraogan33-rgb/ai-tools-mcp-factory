# ai-tools-mcp-factory — 무료 AI 도구·오픈소스 & AI API·MCP 변경·장애 0원 수집 공장

해외·국내의 **새 무료 AI 도구/오픈소스 이슈**와 **AI API·MCP 변경·장애·릴리즈 공지**를 하루 2번(08:00 · 20:00 KST) 자동 수집해 GitHub Issue와 `drafts/YYYY-MM-DD.md`로 정리해 두는 0원 파이프라인입니다.

- **의존성 없음**: 파이썬 3.12 표준 라이브러리만 사용 (`pip install` 없음)
- **수집 대상**:
  - 공식 GitHub Releases (`modelcontextprotocol/*`, `openai-python`, `anthropic-sdk-python`, `python-genai`, `litellm`, `ollama`)
  - 공식 RSS (`OpenAI News`, `OpenAI Status`, `Anthropic Status`, `Simon Willison`, `Google Developers Blog`)
  - Hacker News Algolia API (Show HN, AI 오픈소스, MCP, API 중단·장애)
- **요약 두뇌**: 무료 티어 Gemini API (`gemini-2.5-flash-lite` → `gemini-2.5-flash` → `gemini-2.0-flash` 자동 전환)
- **저장 결과**: `drafts/YYYY-MM-DD.md` 커밋 · GitHub Issue 자동 생성 · `state/seen.json` 중복 방지

## 3단계 세팅

1. **공개(public) 저장소**에 이 폴더 내용을 올립니다. (public 저장소는 GitHub Actions 무료 무제한)
2. 저장소 `Settings → Secrets and variables → Actions → New repository secret`에서 `GEMINI_API_KEY` 이름으로 Google AI Studio 무료 키를 등록합니다. (같은 구글 계정이라도 새 프로젝트에서 따로 발급하면 한도가 분리됩니다.)
3. `Actions` 탭 → `daily-ai-tools-mcp-collect` → **Run workflow**로 1회 수동 실행해 `Issues` 탭에 초안이 생성되는지 확인합니다.
