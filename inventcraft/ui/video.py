"""Frames written to an MP4, with the encoder Qt brings along."""
from __future__ import annotations

import os
from typing import Optional

from PySide6 import QtCore, QtGui


class VideoWriter:
    """An H.264 MP4 written a picture at a time.

        video = VideoWriter("slider.mp4", 1920, 1080, 30)
        video.add(image)          # as many times as there are frames
        video.close()

    ``add`` waits until the encoder has taken the picture, so memory does
    not fill with them; ValueError says what went wrong.
    """

    WAIT = 20000                        # ms for one picture, then it is stuck

    def __init__(self, path: str, width: int, height: int,
                 fps: int = 30, bitrate: int = 0) -> None:
        try:
            from PySide6 import QtMultimedia as M
        except ImportError as exc:
            raise ValueError("this computer cannot write videos (%s); "
                             "PNG pictures work" % exc) from exc
        self._m = M
        # an encoder takes even sizes only
        self.width, self.height = int(width) // 2 * 2, int(height) // 2 * 2
        self.fps = max(1, int(fps))
        self.path = os.path.abspath(path)
        self.count = 0
        self.error = ""
        # not told the frames' format: said beforehand, it takes none
        self._input = M.QVideoFrameInput()
        self._session = M.QMediaCaptureSession()
        self._recorder = M.QMediaRecorder()
        self._session.setVideoFrameInput(self._input)
        self._session.setRecorder(self._recorder)
        kind = M.QMediaFormat(M.QMediaFormat.FileFormat.MPEG4)
        kind.setVideoCodec(M.QMediaFormat.VideoCodec.H264)
        self._recorder.setMediaFormat(kind)
        self._recorder.setVideoResolution(self.width, self.height)
        self._recorder.setVideoFrameRate(self.fps)
        # about a tenth of a bit a pixel, twice that for small pictures
        self._recorder.setEncodingMode(
            M.QMediaRecorder.EncodingMode.AverageBitRateEncoding)
        self._recorder.setVideoBitRate(int(bitrate or max(
            4_000_000, self.width * self.height * self.fps * 0.18)))
        self._recorder.setOutputLocation(QtCore.QUrl.fromLocalFile(self.path))
        self._recorder.errorOccurred.connect(self._failed)
        self._recorder.record()

    def _failed(self, _code, text: str) -> None:
        self.error = text or "the video could not be written"

    def _until(self, done, signal=None) -> bool:
        clock = QtCore.QElapsedTimer()
        clock.start()
        while not done():
            if self.error or clock.elapsed() > self.WAIT:
                return False
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(5, loop.quit)
            loop.exec(QtCore.QEventLoop.ExcludeUserInputEvents)
        return True

    def add(self, image: QtGui.QImage) -> None:
        if image.width() != self.width or image.height() != self.height:
            image = image.scaled(self.width, self.height,
                                 QtCore.Qt.KeepAspectRatioByExpanding,
                                 QtCore.Qt.SmoothTransformation).copy(
                                     0, 0, self.width, self.height)
        frame = self._m.QVideoFrame(image.convertToFormat(
            QtGui.QImage.Format_RGB32))
        step = 1_000_000 / self.fps
        frame.setStartTime(int(self.count * step))
        frame.setEndTime(int((self.count + 1) * step))
        if not self._until(lambda: self._input.sendVideoFrame(frame)):
            raise ValueError(self.error or "the video encoder is stuck")
        self.count += 1

    def close(self) -> str:
        """Finish the file; its path."""
        # an empty picture says there are no more, and what is still
        # waiting is written before the recorder stops
        self._until(lambda: self._input.sendVideoFrame(self._m.QVideoFrame()))
        self._recorder.stop()
        stopped = self._m.QMediaRecorder.RecorderState.StoppedState
        self._until(lambda: self._recorder.recorderState() == stopped)
        if self.error:
            raise ValueError(self.error)
        return self.path


def seconds(path: str) -> Optional[float]:
    """How long a video is, in seconds, as a player sees it; None when it
    cannot be played."""
    from PySide6 import QtMultimedia as M
    player = M.QMediaPlayer()
    player.setSource(QtCore.QUrl.fromLocalFile(os.path.abspath(path)))
    clock = QtCore.QElapsedTimer()
    clock.start()
    while player.duration() <= 0 and clock.elapsed() < 8000:
        QtCore.QCoreApplication.processEvents()
    return player.duration() / 1000.0 if player.duration() > 0 else None
