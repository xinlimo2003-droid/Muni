"""Reproduce the Challenge 17 report offline, writing only into a NEW destination."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ARCHIVE = Path(__file__).resolve().parent
RUN = "20261225-123513-373048"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New directory for an independent working copy")
    parser.add_argument("--full", action="store_true", help="Also rerun historical analysis and backtests")
    args = parser.parse_args()
    work = args.destination.resolve()
    if work == ARCHIVE or ARCHIVE in work.parents:
        parser.error("Choose a destination outside the archive.")
    work.mkdir(parents=True, exist_ok=False)
    for folder in ("execution", "backtesting", "research", "tests", "docs"):
        shutil.copytree(ARCHIVE / folder, work / folder)
    for file in ("config.py", "main.py", "requirements.txt"):
        shutil.copyfile(ARCHIVE / file, work / file)
    for src, dst in (("data", "data/17"), ("logs", "logs/17/" + RUN), ("results", "results/17")):
        shutil.copytree(ARCHIVE / src, work / dst)
    (work / "results/17/challenge_summary.csv").rename(work / "results/challenge_summary.csv")
    report = work / "results/17/live_trading" / RUN / "live_report.md"
    report.write_text(report.read_text(encoding="utf-8").replace("../../../docs/", "../../../../docs/"), encoding="utf-8")

    def offline(*cmd):
        subprocess.run([sys.executable, *cmd], check=True, cwd=work,
                       env={**os.environ, "MPLBACKEND": "Agg"})

    if args.full:
        offline("main.py", "--challenge", "17")
    offline("execution/my_bot.py", "--challenge", "17", "--replay")
    offline("-m", "research.review_17")
    offline("execution/quiz_report.py", "--challenge", "17", "--run", RUN)
    print(report.with_name("quiz_report.pdf"))


if __name__ == "__main__":
    main()
