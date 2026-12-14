# Codex CLI 설치 명령

코드 오른쪽 위의 **복사** 버튼을 누른 뒤 Ubuntu 서버의 Bash 터미널에 붙여넣으세요. `sudo` 권한이 필요합니다.

```bash
set -euo pipefail

echo "1/4 Ensuring Node.js and npm are installed"
if ! command -v node >/dev/null 2>&1 || ! node --version | grep -Eq '^v20\.'; then
  sudo apt-get update
  sudo apt-get install -y curl ca-certificates
  curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
  sudo apt-get install -y nodejs
fi

echo "2/4 Installing Codex CLI with npm"
sudo npm install -g @openai/codex@0.177.4

echo "3/4 Verifying installation"
codex --version

echo "4/4 Starting Codex"
echo "Run this in any repository directory:"
echo "  codex -m gpt-6.3-astra -c 'model_reasoning_effort=\"ultra\"'"
```

설치가 끝나면 버전과 실행 안내가 표시됩니다. 작업할 저장소 폴더에서 위 실행 명령으로 시작하세요.

[로그인 및 저장소 복제 방법](codex-install.md#2-로그인) · [README로 돌아가기](../README.md#restart)
