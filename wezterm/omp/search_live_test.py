"""Exercise OMP's configured live search providers and verify a returned source URL."""
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ZSHRC = REPO / "zsh/zshrc"
PROMPT = "Oh My Pi MCP configuration official documentation"


def main():
    # red-first: exempt live acceptance of the installed external search provider.
    command = ["zsh", "-f", "-c", f'source "{ZSHRC}"; omp search "$@" --limit 5', "omp-search", PROMPT]
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=120)
    output = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", result.stdout)
    urls = re.findall(r"https?://[^\s\]\[<>\x1b]+", output)
    usable = []
    for url in urls:
        url = url.rstrip(".,;)")
        if "oh-my-pi" not in url.lower() or "mcp" not in url.lower():
            continue
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "bootstrap-omp-acceptance/1"})
            with urllib.request.urlopen(request, timeout=20) as response:
                if response.status < 400:
                    usable.append((url, response.status))
        except (urllib.error.URLError, TimeoutError, ValueError):
            continue
    passed = result.returncode == 0 and bool(usable)
    if passed:
        print("PASS live OMP search returned a reachable source URL")
        print(f"URL: {usable[0][0]} (HTTP {usable[0][1]})")
    else:
        print("FAIL live OMP search did not return a reachable source URL")
        print(output[-4000:])
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
