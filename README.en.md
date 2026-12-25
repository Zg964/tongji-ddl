<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong></p>
<p align="center"><img src="docs/banner.svg" alt="Tongji DDL" width="100%"></p>

A local board for Tongji Canvas assignments, announcement deadlines and tasks you add yourself. Switch courses, inspect task details, follow the original link, or mark a personal item done without changing your Canvas submissions.

![Board in demo mode; all tasks are fictional](docs/board-demo.png)

**Start (Python 3.10+).** Clone this repository and run `python local-web/server.py --open-edge`, or double-click `start.cmd` on Windows. Open [localhost:8765](http://localhost:8765/) and click 试用示例 for fictional sample data. Personal tasks and demo mode use the standard library only. Press Ctrl+C to stop.

**Sync.** Install `python -m pip install -r requirements-browser.txt`. Windows uses Microsoft Edge; on other platforms also run `python -m playwright install chromium`. Click 同步作业 and, when prompted, 登录 Canvas. Sign in and complete MFA yourself in the dedicated school login window. If your account supports issuing an official Canvas token, you may provide it via `CANVAS_TOKEN` in the launching environment instead. Never put credentials in a repository or issue.

**Privacy.** The server listens on loopback only. Session, tasks, preferences and snapshots remain in ignored `data/`; it is not encrypted. No access to your everyday browser profile, no cookie export, no email notifications and no submission changes. Dates inferred from announcements can be incomplete; check the original course page.

**Tests:** `python -m unittest discover -s tests -v`. This independent student project is not affiliated with Tongji University or Instructure.
