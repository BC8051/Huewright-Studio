# Update Center · Build 20300

**繁體中文**　「說明 → 更新中心」可手動檢查或切換正式版與測試版。更新提示在視窗下方，不會打斷編輯。開啟離線模式會停止更新連線。選取「前往 GitHub 下載」後，請保留舊版，核對安裝包的 SHA-256，再自行安裝。

**简体中文**　“帮助 → 更新中心”可手动检查或选择正式版与测试版。窗口下方的提醒不会打断编辑。离线模式停止更新连接。点击“前往 GitHub 下载”后，请保留旧版，核对安装包的 SHA-256，再手动安装。

**English**　Open Help → Update Center to check now or opt into Beta / RC notifications. A footer button announces updates without interrupting an edit. Offline mode disables update requests. Download from GitHub opens a browser. Keep the old version, compare the ZIP with the listed SHA-256 and install manually.

## Privacy and release policy

- A supported desktop checks the first page of [public releases](https://docs.github.com/en/rest/releases/releases#list-releases) asynchronously at startup when due and every 12 hours. A saved preference disables automatic checks. Set `TONERELAY_OFFLINE=1` before first launch to prevent even the initial update check. This control applies to Update Center. Separately requested model downloads are independent.
- The client sends no photos, edits, access tokens or hardware details. The service sees normal HTTP request metadata including IP address. Qt verifies TLS, disables cookie and credential replay, rejects redirects and caps the response at 2 MiB. The only automatic request is a GET to the fixed repository releases API. A conditional ETag request reuses the last valid release records on HTTP 304. Rate limits and transient errors back off across restarts. Timeouts are 15 seconds of inactivity and 22 seconds total.
- Only published releases with an explicit Build in the title, exact repository tag URL, channel-consistent tag, uploaded UPDATE_MANIFEST.json and matching platform ZIP with GitHub SHA-256 digests are eligible. This is a notification gate. No code or manifest downloaded from a release is executed. The user should verify the ZIP independently. There is no transaction-based installer, signature validation or automatic replacement.
- The client compares [SemVer](https://semver.org/) first and Studio build second. The stable channel is the default. A release candidate can receive the stable release with the same core version. A skipped version can be restored or replaced by a later build. Remind later suppresses its badge for 12 hours. Checks beyond the first 30 releases, Linux packages, Windows ARM and public support-lifecycle dates are outside this release.

## Validation and rollback

Base `b4abf23158211f372497d688ac3bdf03abd508ff`. Run `QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -p 'test_updates23.py' -v`. Linux x86-64, Python 3.12 and PySide6 6.10.2 ran 11 offline cases covering channel and build ordering, malformed releases, asset selection, unexpected links, rate limits, timeout, retry, preference persistence, skip, reminder, explicit browser action and network suppression. The packaged smoke entry exercises simulated public release data in the actual Qt runtime. The simulation does not contact GitHub.

With the desktop platform selector set to Mac Apple Silicon for a **Linux** live transport check, a public GET returned HTTP 200 in 8.59 seconds and its ETag yielded HTTP 304 in 0.14 seconds. Earlier 8-second attempts timed out, so the final timeout was increased. The repository had no eligible 2.3 release at the time. End-to-end future release discovery and physical-device TLS checks remain open. Disable automatic checking or reopen the previous application to roll back. The updater only changes preferences under `updates/` and never modifies the catalog.
