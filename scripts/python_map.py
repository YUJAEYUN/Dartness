"""Generate the Python navigation index from the Git index without importing modules."""

import argparse
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
GITHUB = "https://github.com/YUJAEYUN/Dartness/blob/main"
FOLDERS = {"src/dartness": "구현", "scripts": "개발 도구", "tests": "테스트"}
AREAS = {
    ".": "실행 명령과 패키지 설정",
    "query": "조회 조건과 추가 질문",
    "companies": "법인 명부와 기업 정보",
    "disclosures": "공시 수집과 원문 검색",
    "corrections": "정정공시와 원본 연결",
    "finance": "계정 이름과 금액 단위",
    "cash": "현금 조회 기준과 결과",
    "cash/extraction": "현금 금액과 기간 읽기",
    "cash/verification": "현금 금액과 원문 대조",
    "cash/corrections": "정정 전후 현금 금액 비교",
    "cash/workflows": "현금 조회 순서와 재개",
    "debt": "채무증권 발행과 주관 이력",
    "review": "에이전트 검토와 실행 권한",
    "evaluation": "조회 결과 평가",
    "architecture": "코드 의존성 검사",
    "tooling": "개발과 검증 도구",
}


def _files(root: Path, directory: str) -> list[Path]:
    """Only publish paths of regular files included in this commit."""
    entries = subprocess.check_output(
        ["git", "ls-files", "--stage", "-z", "--", directory], cwd=root
    ).decode("utf-8")
    files = []
    for entry in entries.split("\0"):
        if not entry.startswith(("100644 ", "100755 ")):
            continue
        path = Path(entry.split("\t", 1)[1])
        if any(p.startswith(".") or p in {"__pycache__", "fixtures", "work"} for p in path.parts):
            continue
        if path.suffix in {".py", ".sql"}:
            files.append(path)
    return sorted(files, key=Path.as_posix)


def render(root: Path) -> str:
    groups: dict[str, dict[str, list[str]]] = {area: {} for area in AREAS}
    for directory, role in FOLDERS.items():
        for relative in _files(root, directory):
            area = relative.parent.relative_to(directory).as_posix()
            if directory == "scripts":
                area = "tooling"
            label = f"**{role}** · `{relative.parent.as_posix()}/`"
            url = f"{GITHUB}/{quote(relative.as_posix())}"
            groups.setdefault(area, {}).setdefault(label, []).append(f"[`{relative.name}`]({url})")
    lines = [
        "# Python 코드와 테스트 찾기",
        "",
        "작업별 시작점과 기준 문서는 [Python 코드 구조](python-layout.md)에서 확인하세요.",
        "업무별로 구현과 테스트를 모았습니다. 파일을 누르면 GitHub에서 열립니다.",
        "",
        "커밋할 파일을 기준으로 만듭니다. [갱신 방법](python-layout.md#refresh-map) 참조.",
    ]
    for area, folders in groups.items():
        if not folders:
            continue
        lines.extend(["", f"## {AREAS.get(area, area)}"])
        for label, links in folders.items():
            lines.extend(["", label, "", " ·\n".join(links)])
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None, *, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Report drift without writing files.")
    args = parser.parse_args(argv)
    output = root / "docs/design/python-files.md"
    content = render(root)
    if args.check:
        if not output.is_file() or output.read_text(encoding="utf-8") != content:
            print(
                "docs/design/python-files.md가 최신 상태가 아닙니다.\npython -m scripts.python_map",
                file=sys.stderr,
            )
            return 1
    else:
        output.write_text(content, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
