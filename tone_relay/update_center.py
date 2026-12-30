"""Non-modal update preferences and a focus-safe notification in the editor footer."""
from datetime import datetime
import json
import os
import re
import time

from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QVBoxLayout)

import tone_relay
from . import __build__
from .camera_updates_panel import ColourUpdates
from .i18n import localize, tr
from .updates import (API, RELEASES, INTERVAL, MAX_BODY, TARGETS, latest_update, platform_id,
                      read_feed, retry_delay)


CURRENT = getattr(tone_relay, "__release__", tone_relay.__version__)
WIDTH = 490                 # pixels of the window at least


def _label(text, role='Muted'):
    widget = QLabel(text)
    widget.setObjectName(role)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    return widget


def _time(stamp):
    return datetime.fromtimestamp(stamp).strftime('%Y-%m-%d %H:%M') if stamp else tr('尚未檢查')


class UpdateCenter(QObject):
    def __init__(self, parent, *, automatic=True):
        super().__init__(parent)
        self.settings = parent.settings
        self.target = platform_id()
        self.automatic = automatic
        self.forced_offline = os.environ.get('TONERELAY_OFFLINE') == '1'
        self.center = None
        self.manager = self.reply = None
        self.action = QAction(self)
        self.action.triggered.connect(self.show_center)
        self.badge = QPushButton(parent)
        self.badge.setStyleSheet('QPushButton {color: #f5cf9e; background: #372e25; padding: 2px 7px;}')
        self.badge.clicked.connect(self.show_center)
        self.badge.hide()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._poll)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self._timeout)
        self.colours = ColourUpdates(self)      # 3.2: colours of new cameras, in the same list of releases
        self.cache = None
        self.error = ''
        raw = self._get('feed')
        if raw and self._get('target') == self.target:
            try:
                self.cache = read_feed(raw.encode(), self.target)
            except (ValueError, RecursionError):
                pass
        self._refresh()
        self._schedule()

    def _get(self, key, default=''):
        return self.settings.value('updates/' + key, default, type=type(default))

    def _set(self, key, value):
        self.settings.setValue('updates/' + key, value)

    @property
    def offline(self):
        return self.forced_offline or self._get('offline', False)

    @property
    def enabled(self):
        return bool(self.target) and not self.offline and self._get('auto', True)

    def _schedule(self):
        self.timer.stop()
        if self.automatic and self.enabled and not self.reply:
            wait = self._get('next', 0) - int(time.time())
            self.timer.start(max(2000, min(86400, wait) * 1000))

    def _poll(self):
        if self.enabled and self.automatic:
            self._check()

    def _check(self):
        if self.offline or not self.target or self.reply or self._get('rate', 0) > time.time():
            self._refresh()
            self._schedule()
            return
        self.timer.stop()
        if self.manager is None:
            self.manager = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(API))
        request.setTransferTimeout(15000)
        # GitHub answers a renamed repository with a redirect on the same host. Any other host is refused.
        request.setMaximumRedirectsAllowed(3)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy)
        for attr in (QNetworkRequest.Attribute.CookieLoadControlAttribute,
                     QNetworkRequest.Attribute.CookieSaveControlAttribute,
                     QNetworkRequest.Attribute.AuthenticationReuseAttribute):
            request.setAttribute(attr, QNetworkRequest.LoadControl.Manual)
        request.setRawHeader(b'Accept', b'application/vnd.github+json')
        request.setRawHeader(b'User-Agent', b'Huewright-UpdateCenter')
        etag = self._get('etag')
        if self.cache is not None and self.colours.asked and re.fullmatch(r'(?:W/)?"[a-zA-Z0-9._-]{1,128}"', etag):
            request.setRawHeader(b'If-None-Match', etag.encode('ascii'))
        self.reply = self.manager.get(request)
        self.reply.setReadBufferSize(MAX_BODY + 1)
        self.reply.readyRead.connect(self._limit)
        self.reply.finished.connect(self._finished)
        self.deadline.start(22000)
        self._refresh()

    def _limit(self):
        if self.reply and self.reply.bytesAvailable() > MAX_BODY:
            self._abort()
            self._receive(413)

    def _timeout(self):
        if self.reply:
            self._abort()
            self._receive(408)

    def _abort(self):
        self.deadline.stop()
        reply, self.reply = self.reply, None
        if reply:
            reply.abort()
            reply.deleteLater()

    def stop(self):
        self.automatic = False
        self.timer.stop()
        self._abort()
        self.colours.stop()
        if self.center:
            self.center.close()

    def _finished(self):
        if not self.reply or self.reply is not self.sender():
            return
        self.deadline.stop()
        reply, self.reply = self.reply, None
        reply.deleteLater()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if reply.error() == QNetworkReply.NetworkError.TimeoutError:
            status = 408
        elif reply.error() != QNetworkReply.NetworkError.NoError and status not in (403, 404, 429, 503):
            status = 0

        def header(name):
            return bytes(reply.rawHeader(name)).decode('ascii', errors='ignore')

        self._receive(status, bytes(reply.readAll()) if status == 200 else b'', header('ETag'),
                      header('Retry-After'), header('X-RateLimit-Reset') if header('X-RateLimit-Remaining') == '0' else '')

    def _receive(self, status, payload=b'', etag='', retry='', reset=''):
        if self.offline:
            return
        now = int(time.time())
        if status == 200:
            try:
                self.cache = read_feed(payload, self.target)
            except (ValueError, RecursionError):
                status = 422
            else:
                self._set('feed', json.dumps(self.cache, ensure_ascii=True))
                self._set('target', self.target)
                self._set('etag', etag[:140])
                self.colours.take(json.loads(payload))
        if status == 304 and self.cache is None:
            self._set('etag', '')
            status = 422
        if status in (200, 304):
            self._set('checked', now)
            self._set('failures', 0)
            self._set('next', now + INTERVAL)
            self._set('rate', 0)
            self.error = ''
        else:
            failures = min(12, self._get('failures', 0) + 1)
            self._set('failures', failures)
            due = now + retry_delay(status, failures, now, retry, reset)
            self._set('next', due)
            if status in (403, 429, 503):
                self._set('rate', due)
            self.error = {404: '找不到公開版本頁面。', 408: '連線逾時，請稍後重試。',
                          413: '更新資料過大。', 422: '無法讀取更新資料。'}.get(status, '無法連上 GitHub。')
        self._refresh()
        self._schedule()

    def _preference(self, key, value):
        self._set(key, value)
        if not self.enabled:
            self._abort()
        if self.offline:
            self.colours.stop()
        self._refresh()
        self._schedule()

    def _skip(self):
        self._set('skip', '' if self._get('skip') == self.update.key else self.update.key)
        self._refresh()

    def _later(self):
        self._set('later', self.update.key)
        self._set('reminder', int(time.time()) + INTERVAL)
        self._refresh()
        self.center.close()

    def _link(self, download):
        if not self.offline:
            url = (self.update.download if download else self.update.page) if self.update else RELEASES
            QDesktopServices.openUrl(QUrl(url))

    def title(self):
        return tr('更新中心')

    def retranslate(self):
        if self.center:
            localize(self.center)
        self._refresh()

    def _refresh(self):
        self.update = latest_update(self.cache or [], self.target, CURRENT, __build__, self._get('beta', False))
        new = self.update
        now = int(time.time())
        skipped = new and self._get('skip') == new.key
        snoozed = new and self._get('later') == new.key and self._get('reminder', 0) > now
        notify = bool(new and self.enabled and not skipped and not snoozed)
        self.action.setText(self.title() + ('  •' if notify else '…'))
        self.badge.setVisible(notify)
        if notify:
            self.badge.setText(tr('可更新') + '  ' + new.version)
            self.badge.setToolTip(tr('查看更新內容與下載選項'))
        if not self.center:
            return
        self.center.setWindowTitle(self.title())
        self.info.setText('Huewright Studio ' + CURRENT + f'   ·   Build {__build__}   ·   ' +
                          TARGETS.get(self.target, tr('目前平台沒有安裝包')))
        self.auto.setEnabled(not self.offline and bool(self.target))
        self.manual.setEnabled(bool(self.target) and not self.offline and not self.reply)
        self.history.setEnabled(not self.offline)
        checked = self._get('checked', 0)
        self.checked.setText(tr('最近成功檢查') + '   ' + _time(checked))
        if self.offline:
            status = tr('離線模式已開啟，不會檢查更新。')
        elif not self.target:
            status = tr('請至 GitHub 查看其他平台的版本。')
        elif self.reply:
            status = tr('正在檢查更新…')
        elif self._get('rate', 0) > now:
            status = tr('GitHub 暫停接受請求，請稍後再試。') + '   ' + _time(self._get('rate', 0))
        elif self.error:
            status = tr(self.error)
        elif new:
            status = tr('已略過此版本') if skipped else tr('有新版本可用')
        elif self.cache is not None:
            status = tr('目前頻道沒有較新的相容版本。')
        else:
            status = tr('檢查此電腦可用的更新。')
        self.status.setText(status)
        for control in (self.details, self.notes, self.skip, self.later, self.download):
            control.setVisible(bool(new))
        if new:
            self.details.setText(f'{new.version}   ·   Build {new.build}   ·   {new.published}   ·   '
                                 f'{new.size / 1e6:.1f} MB')
            self.notes.setPlainText(new.notes + '\n\nSHA-256  ' + new.sha256)
            self.skip.setText(tr('恢復提醒') if skipped else tr('略過此版本'))
            self.later.setEnabled(not skipped)
            self.download.setEnabled(not self.offline)
            self.download.setToolTip(new.download)
        self.colours.refresh()
        self.fit()

    def fit(self):
        """The dialog as wide as its rows need, with the letters of this language and system, and as high as its lines."""
        if self.center is None:
            return
        self.center.layout().activate()
        self.center.setMinimumWidth(max(WIDTH, self.center.layout().totalMinimumSize().width()))
        self.center.adjustSize()
        # (that goes by the lines before they are wrapped, and by the height of the screen: a line was cut)
        needed = self.center.layout().totalHeightForWidth(self.center.width())
        if needed > self.center.height():
            self.center.resize(self.center.width(), needed)

    def show_center(self):
        if self.center is None:
            self._create_dialog()
        self._refresh()
        self.colours.look()
        self.center.show()
        self.center.raise_()
        self.center.activateWindow()

    def _create_dialog(self):
        self.center = QDialog(self.parent())
        self.center.setMinimumWidth(WIDTH)
        box = QVBoxLayout(self.center)
        box.setContentsMargins(22, 20, 22, 18)
        box.setSpacing(12)
        self.status = _label('', 'Heading')
        self.info = _label('')
        self.details = _label('', 'Section')
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(130)
        self.notes.setStyleSheet('border: 1px solid #393d42; border-radius: 6px; padding: 6px;')
        self.notes.setAccessibleName('更新內容')
        for control in (self.status, self.info, self.details, self.notes):
            box.addWidget(control)
        actions = QHBoxLayout()
        self.skip = QPushButton()
        self.skip.clicked.connect(self._skip)
        self.later = QPushButton('稍後提醒')
        self.later.clicked.connect(self._later)
        self.download = QPushButton('前往 GitHub 下載')
        self.download.setObjectName('Primary')
        self.download.clicked.connect(lambda: self._link(True))
        actions.addWidget(self.skip)
        actions.addWidget(self.later)
        actions.addStretch()
        actions.addWidget(self.download)
        box.addLayout(actions)
        row = QHBoxLayout()
        row.addWidget(_label('更新頻道', 'Section'))
        self.channel = QComboBox()
        self.channel.setAccessibleName('更新頻道')
        self.channel.addItems(['僅正式版', '正式版與測試版（Beta／RC）'])
        self.channel.setCurrentIndex(int(self._get('beta', False)))
        self.channel.currentIndexChanged.connect(lambda value: self._preference('beta', bool(value)))
        row.addWidget(self.channel, 1)
        self.manual = QPushButton('立即檢查')
        self.manual.clicked.connect(self._check)
        row.addWidget(self.manual)
        box.addLayout(row)
        self.auto = QCheckBox('每 12 小時自動檢查')
        self.auto.setChecked(self._get('auto', True))
        self.auto.toggled.connect(lambda value: self._preference('auto', value))
        self.disconnect = QCheckBox('離線模式')
        self.disconnect.setChecked(self.offline)
        self.disconnect.setEnabled(not self.forced_offline)
        self.disconnect.toggled.connect(lambda value: self._preference('offline', value))
        options = QHBoxLayout()
        options.addWidget(self.auto)
        options.addWidget(self.disconnect)
        box.addLayout(options)
        self.colours.build(box, _label)
        box.addWidget(_label('只向 GitHub 查詢公開版本。照片和編輯資料均留在本機，更新需自行安裝。', 'Meta'))
        footer = QHBoxLayout()
        self.checked = _label('', 'Meta')
        footer.addWidget(self.checked, 1)
        self.history = QPushButton('完整更新紀錄')
        self.history.setObjectName('Quiet')
        self.history.clicked.connect(lambda: self._link(False))
        footer.addWidget(self.history)
        close = QPushButton('完成')
        close.clicked.connect(self.center.accept)
        footer.addWidget(close)
        close.setDefault(True)
        box.addLayout(footer)
        localize(self.center)
