"""說明 › 更新中心 › 新相機的色彩: what the window does with downloaded camera colours (3.2; the file itself: camera_updates)."""
from dataclasses import replace
import json

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QPushButton

from . import camera_updates, cameras
from .i18n import listed, set_text, set_tooltip, tr

SHOWN = 4                               # names of cameras in the line; how many more there are is said
FAILED = '無法下載相機色彩，請稍後再試。'


class ColourUpdates(QObject):
    """The part of the update center that is about them. Nothing is downloaded but by its button."""
    changed = Signal()                  # other colours than before are in use

    def __init__(self, center):
        super().__init__(center)
        self.center = center
        self.manager = self.reply = self.now = None
        self.busy = False
        self.error = ''
        self.box = None
        self.offer = self._offer()
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda: self._abort(FAILED))

    # ---- what there is ----
    @property
    def asked(self):
        """Whether the kept list of releases was ever looked through for colours (one that 3.1 kept was not)."""
        return bool(self.center._get('colours'))

    def _offer(self):
        try:
            return camera_updates.offered(json.loads(self.center._get('colours') or '[]'))
        except ValueError:
            return None

    def take(self, entries):
        """The list of releases came."""
        kept = [entry for entry in entries if str(entry.get('tag_name')).startswith(camera_updates.TAG)]
        best = max(kept, key=lambda entry: (camera_updates.offered([entry]) is not None, entry['tag_name']), default=None)
        if best is not None:
            assets = [{name: file.get(name) for name in ('name', 'state', 'size', 'digest', 'browser_download_url')}
                      for file in best.get('assets') or () if isinstance(file, dict) and file.get('name') == camera_updates.FILE]
            best = {**{name: best.get(name) for name in ('tag_name', 'draft', 'html_url')}, 'assets': assets}
        self.center._set('colours', json.dumps([best] if best else []))
        self.offer = self._offer()

    def _work(self, do, done):
        """`do` on a worker of the window's; `done(result, error)`."""
        job = getattr(self.center.parent(), '_job', None)
        if job is not None:
            job(lambda _: do(), done, busy=False, writes_file=True)
            return
        try:
            result, error = do(), ''
        except Exception as problem:            # noqa: BLE001 - as a worker reports it
            result, error = None, str(problem) or type(problem).__name__
        done(result, error)

    def look(self):
        def seen(result, _error):
            self.now = result
            self.refresh()
            self.center.fit()
        self._work(camera_updates.held, seen)

    # ---- the dialog ----
    def build(self, box, label):
        self.box = box
        row = QHBoxLayout()
        row.addWidget(label('新相機的色彩', 'Section'), 1)
        self.get = QPushButton('下載並使用')
        self.get.clicked.connect(self.download)
        self.back = QPushButton('退回上一份')
        self.back.clicked.connect(lambda: self._change(camera_updates.revert))
        row.addWidget(self.back)
        row.addWidget(self.get)
        box.addLayout(row)
        self.state = label('')
        box.addWidget(self.state)
        self.on = QCheckBox('使用下載的相機色彩')
        self.on.clicked.connect(lambda on: self._change(lambda: camera_updates.use(on)))
        box.addWidget(self.on)
        self.note = label('只用在這個版本還沒有驗證過色彩的新相機。已經編輯過的照片維持原來的色彩。', 'Meta')
        box.addWidget(self.note)

    def refresh(self):
        if self.box is None:
            return
        now, data = self.now, self.now.data if self.now is not None else None
        offer = self.offer
        if offer is not None and data is not None and camera_updates._order(offer.version) <= camera_updates._order(data.version):
            offer = None
        lines = []
        if data is None:
            lines.append(tr('使用程式內建的相機色彩（{version}）。').format(version=cameras.data().get('version', '')))
        elif now.on:
            names = listed(data.names[:SHOWN])
            if len(data.names) > SHOWN:
                names = tr('{names} 等 {count} 台').format(names=names, count=len(data.names))
            lines.append(tr('使用 {version} 的更新：{names}。').format(version=data.version, names=names))
        else:
            lines.append(tr('{version} 的更新已下載，目前沒有使用。').format(version=data.version))
        if self.reply is not None or self.busy:
            lines.append(tr('正在下載…'))
        elif self.error:
            lines.append(tr(self.error))
        elif offer is not None:
            lines.append(tr('有新的相機色彩：{version}（{size} KB）。').format(version=offer.version, size=max(1, round(offer.size / 1000))))
        set_text(self.state, '\n'.join(lines))
        self.get.setVisible(offer is not None)
        self.get.setEnabled(not self.center.offline and self.reply is None and not self.busy)
        if offer is not None:
            set_tooltip(self.get, f'{offer.url}\nSHA-256  {offer.sha256}')
        self.on.setVisible(data is not None)
        self.on.setChecked(now is not None and now.on)
        self.back.setVisible(data is not None)
        set_text(self.back, '退回上一份' if now is not None and now.former else '改回內建的色彩')
        for control in (self.on, self.back):
            control.setEnabled(not self.busy)

    # ---- the file ----
    def _request(self, offer):
        request = QNetworkRequest(QUrl(offer.url))
        request.setTransferTimeout(15000)
        # GitHub hands a file of a release on to another of its hosts. What comes is held against the size and SHA-256 it
        # published for it, whoever sent it.
        request.setMaximumRedirectsAllowed(3)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        for attribute in (QNetworkRequest.Attribute.CookieLoadControlAttribute, QNetworkRequest.Attribute.CookieSaveControlAttribute,
                          QNetworkRequest.Attribute.AuthenticationReuseAttribute):
            request.setAttribute(attribute, QNetworkRequest.LoadControl.Manual)
        request.setRawHeader(b'User-Agent', b'Huewright-UpdateCenter')
        return request

    def download(self):
        offer = self.offer
        if offer is None or self.center.offline or self.reply is not None or self.busy:
            return
        if self.manager is None:
            self.manager = QNetworkAccessManager(self)
        self.error, self.asking = '', offer
        self.reply = self.manager.get(self._request(offer))
        self.reply.setReadBufferSize(offer.size + 1)
        self.reply.readyRead.connect(lambda: self.reply is not None and self.reply.bytesAvailable() > offer.size and self._abort(FAILED))
        self.reply.finished.connect(self._finished)
        self.deadline.start(30000)
        self.refresh()

    def _abort(self, error=''):
        self.deadline.stop()
        reply, self.reply = self.reply, None
        if reply is not None:
            reply.abort()
            reply.deleteLater()
            self.error = error
            self.refresh()
            self.center.fit()

    def stop(self):
        self._abort()

    def _finished(self):
        if self.reply is None or self.reply is not self.sender():
            return
        self.deadline.stop()
        reply, self.reply = self.reply, None
        reply.deleteLater()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if reply.error() != QNetworkReply.NetworkError.NoError or status != 200:
            self.error = FAILED
            self.refresh()
            self.center.fit()
            return
        content, offer = bytes(reply.readAll()), self.asking
        self._change(lambda: camera_updates.install(content, offer.size, offer.sha256))

    def _change(self, do):
        def done(result, error):
            self.busy = False
            self.error = error
            if result is not None:
                self.now = result
            self.refresh()
            self.center.fit()
            if not error:
                self.changed.emit()

        def work():
            do()
            return camera_updates.held()
        self.busy, self.error = True, ''
        self.refresh()
        self._work(work, done)


class DownloadedColours:
    """For `MainWindow`."""

    def _camera_colours_changed(self):
        """Photos nobody has edited get the colours that are in use now; edited ones keep theirs."""
        again = False
        for shot in self.photos:
            if shot.edited:
                continue
            shown = shot.photo is not None and bool(shot.photo.camera_colours or shot.photo.camera_note)
            if shot.raw.camera_colours:
                shot.raw = replace(shot.raw, camera_colours='')
                shown = True
            if shown:
                shot.photo = shot.compare_photo = shot.decoded_options = shot.compare_options = shot.analysis = None
                again = again or shot is self.current
        self.full_frames = {}
        if again:
            self._select(self.photos.index(self.current))
