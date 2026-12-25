<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a></p>
<p align="center"><img src="docs/banner.svg" alt="Tongji DDL · 本机 Canvas 作业看板" width="100%"></p>
<p align="center"><strong>同济 Canvas 作业、公告截止与手动事项，放进同一张本机看板。</strong></p>
<p align="center"><a href="#上手">快速开始</a> · <a href="#连接-canvas">连接 Canvas</a> · <a href="#功能">功能</a> · <a href="#数据与限制">隐私与边界</a></p>

打开看板，先看哪些作业快到期了。点开卡片读说明，必要时回 Canvas 核实。只在课堂上提过的报告或考试，也可以手动记下来。

![内置虚构示例的看板界面](docs/board-demo.png)

### 上手

需要 **Python 3.10+**。添加手动事项或看示例，不需要账号、令牌或第三方 Python 包。

```sh
git clone https://github.com/Zg964/tongji-ddl.git
cd tongji-ddl
python local-web/server.py --open-edge
```

Windows 也可以双击 **`start.cmd`**。若浏览器没有自动打开，访问 [localhost:8765](http://localhost:8765/)。点「试用示例」查看虚构任务；「返回本机作业」退出示例。**Ctrl+C** 关闭服务，`--port 8766` 可换用其他端口。

### 连接 Canvas

**方式一：本人登录学校页面。** 用与启动看板相同的 Python 安装浏览器支持：

```sh
python -m pip install -r requirements-browser.txt
```

Windows 使用 Microsoft Edge；其他平台另运行 `python -m playwright install chromium`。点「同步作业」，提示未登录后点「登录 Canvas」。在独立浏览器窗口完成学校登录与二次验证，看板不收集学校密码。之后可直接点同步；会话过期时重新登录。

**方式二：自有 Canvas API 令牌。** 如果学校允许生成个人令牌，通过本机环境变量 `CANVAS_TOKEN` 注入，再从该环境启动看板。无需 Playwright。不要把令牌写进仓库、聊天、截图或命令历史。可用性和有效期以学校设置为准。

### 功能

| 想做什么 | 在看板上怎么做 |
| --- | --- |
| 找紧急事项 | 看临期／逾期，再按课程筛选 |
| 看作业状态 | 切换待处理、公告、无截止日期和已完成／已提交 |
| 核对细节 | 展开说明，有来源链接时直接回 Canvas |
| 记课堂口头通知 | 添加、编辑、标记完成或删除本机事项，不改 Canvas |
| 换个更好读的外观 | 选浅／深色、调整配色，或上传本机背景图 |

同步查询活跃课程与作业，优先使用 `due_at`；只有锁定时间时取 `lock_at`。默认整理未来 45 天及近 14 天的逾期作业。公告日期来自文本提取，不等同于老师在系统里设置的截止时间。

### 数据与限制

- 服务只监听 `127.0.0.1`。没有多用户账号系统，请勿开放到公网或反向代理此服务。
- 登录使用专用浏览器配置，不接管日常浏览器，不导出 Cookie。令牌和 API 请求只发给同济 Canvas 的 HTTPS 接口；交互登录由学校页面处理。
- 快照、手动事项、主题背景与浏览器会话保存在本机 `data/`，默认被 Git 忽略。该目录可能含私人数据，**没有独立加密**，请勿分享。
- 这是本机看板，不是服务器邮件提醒服务，不发通知邮件、不代交作业。公告附件或班群消息可能未覆盖，课程原页与老师通知优先。
- 本项目是独立学生工具，与同济大学及 Canvas 无官方隶属关系。仅用自己的账号，在学校允许的范围内访问自己的课程。

### 开发与检查

```sh
python -m unittest discover -s tests -v
```

`local-web/` 是本机服务与前端，`canvas_ddl.py` 负责同步，`tests/` 只使用虚构数据。反馈问题时请提供可复现的步骤及脱敏报错，不要附上 `data/`。
